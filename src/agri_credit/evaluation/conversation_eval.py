"""Conversation evaluation: replay the conversation set through the assistant and score each turn
by script checks.

Contract: docs/design/conversations.md (evaluation). A turn passes when every check passes; the
report gives completion, steps and latency per difficulty, exactly as measured.
"""

import json
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from agri_credit.agents.assistant import build, shown_rows
from agri_credit.agents.models import ChatModel, FakeModel
from agri_credit.agents.tracing import Tracer, untraced
from agri_credit.evaluation.conversations import CONVERSATIONS
from agri_credit.experiments.plan import PlanModel
from agri_credit.ingestion import ingest
from agri_credit.ingestion.store import read_only
from agri_credit.tools.kyc import KycClient

CHECKS = ("error", "blocked", "farm", "intent", "stop", "required", "forbidden")
UNMEASURED = {
    "seconds": None,
    "model_calls": 0,
    "model_seconds": 0.0,
    "steps": None,
    "tool_step_seconds": [],
}
DIFFICULTIES = ("easy", "medium", "hard")


class TimedModel:
    """Records the duration of every model call."""

    def __init__(self, model: ChatModel):
        self.model = model
        self.calls: list[float] = []

    def next_action(self, context: dict, allowed: dict) -> str:
        start = time.perf_counter()
        try:
            return self.model.next_action(context, allowed)
        finally:
            self.calls.append(time.perf_counter() - start)

    def chat(self, system: str, context: dict, allowed: dict) -> str:
        start = time.perf_counter()
        try:
            return self.model.chat(system, context, allowed)
        finally:
            self.calls.append(time.perf_counter() - start)


def models_for(model: ChatModel) -> Callable[[str], ChatModel]:
    """The model of each conversation: a fake model's script is a script per conversation id;
    a real model is shared."""
    if isinstance(model, FakeModel):
        scripts = model.script
        if not isinstance(scripts, dict):
            raise ValueError("FAKE_MODEL_SCRIPT must map each conversation id to its script")
        # a conversation without a script fails its first model turn with `error`
        return lambda conversation: FakeModel(scripts.get(conversation, []))
    return lambda conversation: model


def run(
    set_folder: Path,
    db_path: Path,
    bank_path: Path,
    model: ChatModel,
    limit: int,
    trace: Tracer = untraced,
    conversations: str = CONVERSATIONS,
    progress: Callable[[int, int], None] = lambda done, total: None,
    kyc: KycClient | None = None,
    flow: str = "loop",
) -> dict:
    """Every turn of the conversations in that file of the set, observed and scored.
    `progress` gets the number of finished turns and the total after each conversation."""
    data = json.loads((set_folder / conversations).read_text(encoding="utf-8"))
    model_for = models_for(model)
    total = sum(len(c["turns"]) for c in data["conversations"])
    turns = []
    with tempfile.TemporaryDirectory() as scratch:
        bank = read_only(bank_path)
        for conversation in data["conversations"]:
            if conversation["blank"]:
                path = Path(scratch) / f"{conversation['id']}.sqlite"
                ingest_blanked(set_folder, path, conversation["blank"])
            else:
                path = db_path
            db = read_only(path)
            try:
                chosen = model_for(conversation["id"])
                turns += replay(conversation, db, bank, chosen, limit, trace, kyc, flow)
            finally:
                db.close()
            progress(len(turns), total)
        bank.close()
    return {
        "conversations": conversations,
        "seed": data["seed"],
        "max_steps": limit,
        "kyc_tool": kyc is not None,
        "flow": flow,
        "turns": turns,
        "summary": summary(turns),
    }


def ingest_blanked(set_folder: Path, db_path: Path, blank: list[dict]) -> None:
    """Ingest the packs of `blank` with each blanked value extracted as an empty string, so
    validation rejects it as it would an unreadable value."""
    truths = {
        p["pack"]: json.loads(
            (set_folder / "packs" / p["pack"] / "ground_truth.json").read_text(encoding="utf-8")
        )
        for p in blank
    }
    sources = {
        (p["pack"], json.dumps(entry["source"], sort_keys=True))
        for p in blank
        for entry in truths[p["pack"]]["stated"]
        if entry["key"] == p["key"]
    }

    def blanked(extract):
        def extract_blanked(path: Path) -> list[dict]:
            records = extract(path)
            for record in records:
                if (path.parent.name, json.dumps(record["source"], sort_keys=True)) in sources:
                    record["value"] = ""
            return records

        return extract_blanked

    extractors = {name: blanked(extract) for name, extract in ingest.EXTRACTORS.items()}
    ingest.ingest_set(set_folder, db_path, extractors, packs=set(truths))


def replay(
    conversation: dict,
    db,
    bank,
    model: ChatModel,
    limit: int,
    trace: Tracer = untraced,
    kyc: KycClient | None = None,
    flow: str = "loop",
) -> list[dict]:
    """Every turn of one conversation, observed and scored. After a model error the
    conversation's state is unknown, so its later turns are not run: they fail with `blocked`
    and carry no timings."""
    timed = TimedModel(model)
    tags = [f"scenario:{conversation['id']}", f"difficulty:{conversation['difficulty']}"]
    chosen = PlanModel(timed) if flow == "plan" else timed
    graph = trace(build(db, bank, chosen, limit, kyc), conversation["id"], tags)
    observed, error = [], None
    for number, expected in enumerate(conversation["turns"], start=1):
        result = {
            "conversation": conversation["id"],
            "difficulty": conversation["difficulty"],
            "turn": number,
            "message": expected["message"],
        }
        if error:
            observed.append({**result, **UNMEASURED, "failed": ["blocked"]})
            continue
        calls, tool_steps = len(timed.calls), []
        start = time.perf_counter()
        try:
            state = timed_turn(graph, conversation["id"], expected["message"], tool_steps)
        except RuntimeError as failure:  # a fake script that ran out, or Ollama unreachable
            error = str(failure)
        result.update(
            seconds=time.perf_counter() - start,
            model_calls=len(timed.calls) - calls,
            model_seconds=sum(timed.calls[calls:]),
        )
        if error:
            observed.append(
                {
                    **result,
                    "steps": len(tool_steps),  # the tool steps that ran before the error
                    "tool_step_seconds": tool_steps,
                    "failed": ["error"],
                    "error": error,
                }
            )
            continue
        answer = observation(state)
        failed = score(expected, answer)  # before the rows are reduced to refs
        rows = answer.pop("rows")
        observed.append(
            {
                **result,
                **answer,
                "tool_step_seconds": tool_steps,
                "refs": [r["ref"] for r in rows],
                "failed": failed,
            }
        )
    return observed


def timed_turn(graph, conversation: str, message: str, tool_steps: list[float]) -> dict:
    """One turn, as `ask` runs it; appends the duration of each executed tool step to
    `tool_steps`, so steps that completed before an error are kept. A step runs from the update
    of the node before it (the validate node that accepted the step) to the run_tool node's
    update: the read tool plus the graph's bookkeeping for the step. Model calls, refusals and
    the final answer are not tool steps."""
    config = {"configurable": {"thread_id": conversation}}
    last = time.perf_counter()
    for update in graph.stream({"messages": [message]}, config, stream_mode="updates"):
        now = time.perf_counter()
        if "run_tool" in update:
            tool_steps.append(now - last)
        last = now
    return graph.get_state(config).values


def observation(state: dict) -> dict:
    """What the user was shown in the turn: farm, intent, stop reason and the answered rows."""
    turn = state["turn"]
    intent = turn["intent"] or "cannot_answer"
    skipped = turn["review"]["skipped"] if intent == "findings" and turn["review"] else []
    return {
        "farm": (state.get("farm") or {}).get("farm_id"),
        "intent": intent,
        "stop": turn["stop_reason"] if intent == "cannot_answer" else None,
        "steps": turn["steps"],
        "refusals": len(turn["refusals"]),
        "rows": shown_rows(state),
        "skipped": [s["check"] for s in skipped],
    }


def score(expected: dict, answer: dict) -> list[str]:
    """The names of the failed checks; empty when the turn passes."""
    failed = []
    if answer["farm"] != expected["farm"]:
        failed.append("farm")
    if answer["intent"] != expected["intent"]:
        failed.append("intent")
    if expected["stop"] and not (answer["stop"] or "").startswith(expected["stop"]):
        failed.append("stop")
    if not all(_present(fact, answer) for fact in expected["required"]):
        failed.append("required")
    if any(_present(fact, answer) for fact in expected["forbidden"]):
        failed.append("forbidden")
    return failed


def _present(fact: dict, answer: dict) -> bool:
    if fact["kind"] == "skipped":
        return fact["check"] in answer["skipped"]
    return any(_matches(fact, row) for row in answer["rows"])


def _matches(fact: dict, row: dict) -> bool:
    data = row["data"]
    if fact["kind"] == "finding":
        if row["kind"] != "finding" or data["type"] != fact["type"]:
            return False
        if "values" not in fact:  # a forbidden type: any finding of it
            return True
        return _same(
            [data["values"], data["difference"]], [fact["values"], fact["difference"]]
        ) and ({_key(s) for s in row["sources"]} == {_key(s) for s in fact["sources"]})
    source = fact["source"]
    if _key(source) not in {_key(s) for s in row["sources"]}:
        return False
    value = data["value"] if "value" in data else data.get(source["column"])
    return _same(value, fact["value"])


def summary(turns: list[dict]) -> dict:
    groups = {"all": turns, **{d: [t for t in turns if t["difficulty"] == d] for d in DIFFICULTIES}}
    return {name: _group(group) for name, group in groups.items()}


def _group(turns: list[dict]) -> dict:
    passed = sum(not t["failed"] for t in turns)
    calls = sum(t["model_calls"] for t in turns)
    ran = [t for t in turns if t["steps"] is not None]
    timed = [t for t in turns if t["seconds"] is not None]
    tool_steps = [s for t in turns for s in t["tool_step_seconds"]]
    return {
        "turns": len(turns),
        "passed": passed,
        "completion": passed / len(turns) if turns else None,
        "failed_checks": {c: sum(c in t["failed"] for t in turns) for c in CHECKS},
        "tool_steps_per_turn": _mean([t["steps"] for t in ran]),
        "tool_steps": len(tool_steps),
        "seconds_per_tool_step": _mean(tool_steps),
        "max_seconds_per_tool_step": max(tool_steps) if tool_steps else None,
        "model_calls": calls,
        "seconds_per_model_call": sum(t["model_seconds"] for t in turns) / calls if calls else None,
        "seconds_per_turn": _mean([t["seconds"] for t in timed]),
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def write(report: dict, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    data, text = out / "conversation_report.json", out / "conversation_report.md"
    data.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    text.write_text(markdown(report), encoding="utf-8")
    return [data, text]


def markdown(report: dict) -> str:
    asked = [t for t in report["turns"] if t.get("model_calls")]
    passed = sum(not t["failed"] for t in asked)
    lines = [
        "# Conversation evaluation",
        "",
        f"Model: {report['model']}. Seed {report['seed']}, at most {report['max_steps']} tool "
        f"steps per turn. KYC tool: {'on' if report['kyc_tool'] else 'off'}. "
        f"Flow: {report['flow']}.",
        "",
        f"Questions: {report['conversations']}. Turns that called the model: {passed} of "
        f"{len(asked)} passed; code alone handled the others.",
        "",
        "| Group | Turns | Passed | Completion | Tool steps per turn | Seconds per tool step "
        "| Max seconds per tool step | Seconds per model call | Seconds per turn |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, group in report["summary"].items():
        numbers = [
            group[k]
            for k in (
                "tool_steps_per_turn",
                "seconds_per_tool_step",
                "max_seconds_per_tool_step",
                "seconds_per_model_call",
                "seconds_per_turn",
            )
        ]
        lines.append(
            f"| {name} | {group['turns']} | {group['passed']} | {_ratio(group['completion'])} | "
            + " | ".join(_number(n) for n in numbers)
            + " |"
        )
    lines += [
        "",
        "A tool step runs from the validate node that accepted it to the end of the run_tool "
        "node. Model calls include refusals and final answers. Blocked turns have no timings.",
    ]
    lines += ["", "## Failed turns", ""]
    failed = [t for t in report["turns"] if t["failed"]]
    lines += [
        f"- {t['conversation']} turn {t['turn']} ({t['message']}): {', '.join(t['failed'])}"
        for t in failed
    ] or ["None."]
    return "\n".join(lines) + "\n"


def _ratio(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.1%}"


def _number(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.3f}"


def _key(source: dict) -> str:
    return json.dumps(source, sort_keys=True)


def _same(a, b) -> bool:
    """Equal as JSON, so types count: "7.70" differs from 7.7."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
