"""The bounded assistant loop as a LangGraph state graph, one run per user turn.

Contract: docs/design/assistant.md. Code resolves the applicant, validates every model action,
runs the read tools for the bound farm only and renders the answer; the model only proposes
one JSON action at a time.
"""

import operator
import os
import re
import sqlite3
from dataclasses import asdict
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from agri_credit.agents import filters, render, steps
from agri_credit.agents.models import ChatModel
from agri_credit.tools import read
from agri_credit.tools.kyc import KycClient, kyc_check

DEFAULT_MAX_STEPS = 6
MAX_NAMED_PACKS = 3  # listed when a business name is shared
SWITCH = re.compile(r"\s*(?:now\s+)?(?:review|switch\s+to)\b\s*", re.IGNORECASE)
NEGATIONS = {"not", "no", "don't", "without", "except", "instead", "skip"}
NEGATIONS |= {"cancel", "never", "nevermind", "forget"}
# Doubt about the documents, not about the applicant: "tell me what does not add up".
DOUBT = re.compile(r"\b(?:not|don't) (?:add up|match|make sense|trust)\b")
FILTER_NOT_UNDERSTOOD = (
    "filter not understood: write only <finding type>, <file> or a bound such as under 8"
)


class State(TypedDict, total=False):
    messages: Annotated[list[str], operator.add]
    farm: dict | None
    result_set: dict | None
    next_set: int
    turn: dict
    proposal: str | None
    answer: str


def max_steps(environ=os.environ) -> int:
    """`MAX_STEPS` from the environment: a positive integer, default 6."""
    value = environ.get("MAX_STEPS", str(DEFAULT_MAX_STEPS))
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"MAX_STEPS must be a positive integer, got {value!r}")
    return int(value)


def build(
    db: sqlite3.Connection,
    bank: sqlite3.Connection,
    model: ChatModel,
    limit: int,
    kyc: KycClient | None = None,
):
    """The compiled graph over one set's packs database and bank records, at most `limit`
    tool steps per turn. An in-memory checkpointer keeps each conversation's state between
    turns, keyed by conversation id (see `ask`). Without `kyc` the model has no KYC tool."""
    catalogue = steps.KYC_CATALOGUE if kyc else steps.CATALOGUE
    intents = steps.KYC_INTENTS if kyc else steps.MODEL_INTENTS

    def resolve(state: State) -> dict:
        message, farm = state["messages"][-1], state.get("farm")
        turn = {
            "number": len(state["messages"]),
            "kind": None,
            "steps": 0,
            "ran": [],
            "refusals": [],
            "fresh": [],
            "review": None,
            "kyc": None,
            "missing": [],
            "filtered": None,
            "intent": None,
            "stop_reason": None,
        }
        outcome = binding(message, read.resolve_applicant(db, message), farm)
        if isinstance(outcome, str):
            return {"turn": {**turn, "stop_reason": outcome}, "proposal": None}
        kind, applicant = outcome
        update = {"turn": {**turn, "kind": kind}, "proposal": None}
        if applicant is not None and (farm is None or applicant.farm_id != farm["farm_id"]):
            number = state.get("next_set", 1)
            update["farm"] = asdict(applicant)
            update["result_set"] = {
                "id": f"s{number}",
                "farm_id": applicant.farm_id,
                "rows": [],
                "review": None,
                "tool_turn": None,  # the latest turn that ran a tool, even one without rows
            }
            update["next_set"] = number + 1
        return update

    def propose(state: State) -> dict:
        turn = state["turn"]
        fresh = set(turn["fresh"])
        context = {
            "turn": turn["number"],
            "message": state["messages"][-1],
            "tools": catalogue,
            "intents": intents,
            "applicant": state["farm"],
            "rows": [
                {k: row[k] for k in ("ref", "kind", "data")}  # sources stay with the code
                for row in state["result_set"]["rows"]
                if row["ref"] in fresh
            ],
            "missing": turn["missing"],
            "steps": turn["steps"],
            "review": _review_context(turn["review"]),
            "refusal": turn["refusals"][-1] if turn["refusals"] else None,
        }
        return {"proposal": model.next_action(context, steps.allowed_actions(turn, catalogue))}

    def validate(state: State) -> dict:
        turn = dict(state["turn"])
        parsed = steps.parse(state["proposal"])
        if parsed is None:
            reason = "not an action"
        elif parsed[0] == "tool":
            bound = state.get("farm") is not None
            reason = steps.step_refusal(parsed[1], bound, turn["ran"], catalogue)
            if reason is None and turn["steps"] >= limit:
                return {"turn": {**turn, "stop_reason": f"step limit of {limit} tool steps"}}
        else:
            rows = {r["ref"]: r for r in state["result_set"]["rows"]}
            reason = steps.answer_refusal(parsed[1], turn, rows)
            if reason is None:
                return {"turn": {**turn, "intent": parsed[1]["intent"], "answer": parsed[1]}}
        if reason is None:
            return {"turn": {**turn, "step": parsed[1]}}
        turn["refusals"] = [*turn["refusals"], reason]
        if len(turn["refusals"]) >= 2:
            turn["stop_reason"] = "refused step"  # reasons stay in state: they quote the model
        return {"turn": turn}

    def run_tool(state: State) -> dict:
        turn, result_set = dict(state["turn"]), dict(state["result_set"])
        step = turn.pop("step")
        farm_id = state["farm"]["farm_id"]
        tool, params = step["tool"], step["params"]

        def call(params: dict) -> dict:
            if tool == "review":
                return read.review(db, bank, farm_id)
            if tool == "bank_loans":
                return read.bank_loans(bank, farm_id)
            if tool == "kyc_check":
                return kyc_check(db, kyc, farm_id)
            if tool == "farm_facts":
                return read.farm_facts(db, farm_id)
            return read.list_values(db, farm_id, params["entity"])

        result = RunnableLambda(call, name=tool).invoke(params)  # its own span in a trace

        start = len(result_set["rows"]) + 1
        rows = [
            {"ref": f"{result_set['id']}.r{n}", "turn": turn["number"], **row}
            for n, row in enumerate(result["rows"], start=start)
        ]
        refs = [r["ref"] for r in rows]
        result_set["rows"] = [*result_set["rows"], *rows]
        turn["fresh"] = [*turn["fresh"], *refs]
        turn["missing"] = [*turn["missing"], *result.get("missing", [])]
        turn["steps"] += 1
        turn["ran"] = [*turn["ran"], step]
        if "unavailable" in result:  # no result to filter later, and nothing the model can add
            turn["stop_reason"] = f"the KYC service gave no result: {result['unavailable']}"
            return {"turn": turn}
        result_set["tool_turn"] = turn["number"]
        if tool == "review":
            review = {
                "refs": refs,
                "completeness": result["completeness"],
                "skipped": result["skipped"],
                "turn": turn["number"],
            }
            turn["review"] = review
            result_set["review"] = review
        if tool == "kyc_check":
            turn["kyc"] = {"refs": refs, "outcome": result["outcome"]}
        return {"turn": turn, "result_set": result_set}

    def filter_rows(state: State) -> dict:
        turn, result_set = dict(state["turn"]), state.get("result_set")
        if not result_set or result_set["tool_turn"] is None:
            return {"turn": {**turn, "intent": "nothing_to_filter"}}
        rows = previous_result(result_set)
        predicate = filters.parse(state["messages"][-1])
        if predicate is None:
            return {"turn": {**turn, "stop_reason": FILTER_NOT_UNDERSTOOD}}
        refs = [r["ref"] for r in rows if filters.matches(r, predicate)]
        turn["filtered"] = {"predicate": predicate, "refs": refs, "of": len(rows)}
        turn["intent"] = "filtered" if refs else "no_match"
        return {"turn": turn}

    def render_turn(state: State) -> dict:
        turn, farm = state["turn"], state.get("farm")
        if turn["intent"] in ("filtered", "no_match", "nothing_to_filter"):
            rows = {r["ref"]: r for r in state["result_set"]["rows"]} if turn["filtered"] else {}
            refs = turn["filtered"]["refs"] if turn["filtered"] else []
            text = render.filtered(farm, turn["filtered"], [rows[ref] for ref in refs])
        elif turn["intent"] in (None, "cannot_answer"):
            reason = turn["stop_reason"] or ("missing data" if turn["missing"] else "out of scope")
            text = render.cannot_answer(farm, reason, turn["missing"])
            turn = {**turn, "stop_reason": reason}  # the reason the user read
        else:
            rows = {r["ref"]: r for r in state["result_set"]["rows"]}
            cited = [rows[ref] for ref in turn["answer"]["refs"]]
            text = render.answer(farm, turn["intent"], cited, turn["review"], turn["kyc"])
        return {"answer": text, "turn": turn}

    def after_resolve(state: State) -> str:
        turn = state["turn"]
        if turn["stop_reason"]:
            return "render"
        return "filter" if turn["kind"] == "filter" else "propose"

    def after_validate(state: State) -> str:
        turn = state["turn"]
        if turn["stop_reason"] or turn["intent"]:
            return "render"
        return "run_tool" if "step" in turn else "propose"

    def after_tool(state: State) -> str:
        return "render" if state["turn"]["stop_reason"] else "propose"

    graph = StateGraph(State)
    for name, node in [
        ("resolve", resolve),
        ("propose", propose),
        ("validate", validate),
        ("run_tool", run_tool),
        ("filter", filter_rows),
        ("render", render_turn),
    ]:
        graph.add_node(name, node)
    graph.add_edge(START, "resolve")
    graph.add_conditional_edges("resolve", after_resolve, ["render", "filter", "propose"])
    graph.add_edge("filter", "render")
    graph.add_edge("propose", "validate")
    graph.add_conditional_edges("validate", after_validate, ["render", "run_tool", "propose"])
    graph.add_conditional_edges("run_tool", after_tool, ["render", "propose"])
    graph.add_edge("render", END)
    compiled = graph.compile(checkpointer=InMemorySaver())
    return compiled.with_config(recursion_limit=_recursion_limit(limit))


def ask(graph, conversation: str, message: str) -> dict:
    """One user turn in a conversation; the state after it, with the rendered `answer`."""
    return graph.invoke({"messages": [message]}, {"configurable": {"thread_id": conversation}})


def shown_rows(state: dict) -> list[dict]:
    """The rows the user was shown in the latest turn: a filter's matches or the cited rows."""
    turn = state["turn"]
    if turn["filtered"]:
        refs = turn["filtered"]["refs"]
    elif turn["intent"] in ("findings", "values", "kyc"):
        refs = turn["answer"]["refs"]
    else:
        return []
    rows = {r["ref"]: r for r in state["result_set"]["rows"]}
    return [rows[ref] for ref in refs]


def previous_result(result_set: dict) -> list[dict]:
    """The rows of the current result set's latest turn that ran tools: what a filter reads.
    Empty when that turn's tools returned no rows; older rows never count."""
    return [r for r in result_set["rows"] if r["turn"] == result_set["tool_turn"]]


def _review_context(review: dict | None) -> dict | None:
    """This turn's review as the model sees it: completeness, finding refs, skipped checks."""
    if review is None:
        return None
    return {k: review[k] for k in ("completeness", "refs", "skipped")}


def _recursion_limit(limit: int) -> int:
    """Graph supersteps of the longest turn: resolve, `limit` tool steps (propose, validate,
    run tool), two refused actions and a final action (propose, validate), and render."""
    return 1 + 3 * limit + 2 * 3 + 1


def binding(message: str, mentions: list[read.Mention], farm: dict | None):
    """`(kind, applicant or None)` for an accepted message, or the reason it is refused.

    Rows of the farm binding table, first match wins (docs/design/assistant.md).
    """
    unknown = [m.text for m in mentions if not m.farms]
    if unknown:
        return f"unknown applicant {', '.join(unknown)}"
    single = {m.farms[0].farm_id for m in mentions if len(m.farms) == 1}
    if len(single) > 1:
        return "ambiguous applicant: the message names more than one applicant"
    switch = SWITCH.match(message)
    text = message.lower().replace("\u2019", "'")
    if switch and mentions and mentions[0].start == switch.end():
        text = DOUBT.sub("", text)
    if mentions and set(re.findall(r"[a-z']+", text)) & NEGATIONS:
        return "ambiguous applicant: a negation next to an applicant; name one applicant"
    for mention in mentions:
        if len(mention.farms) > 1:
            packs = [a.pack for a in mention.farms]
            if len(packs) > MAX_NAMED_PACKS:
                packs[MAX_NAMED_PACKS:] = [f"{len(packs) - MAX_NAMED_PACKS} more"]
            packs = " and ".join([", ".join(packs[:-1]), packs[-1]])
            return f"ambiguous applicant: {mention.text} is the name of {packs}"

    if switch:
        target = next((m for m in mentions if m.start == switch.end()), None)
        if target is None:
            return "unknown applicant: name one applicant after review, as in review pack-07"
        return "switch", target.farms[0]
    bound = farm["farm_id"] if farm else None
    if any(m.farms[0].farm_id != bound for m in mentions):
        return "not a switch request: to change the applicant, write review <applicant>"
    if filters.is_request(message):
        return "filter", None
    if farm is None:
        return "no applicant: start with review <applicant>"
    return "question", None
