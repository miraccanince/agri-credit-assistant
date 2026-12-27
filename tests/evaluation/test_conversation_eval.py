import json
from pathlib import Path

import pytest
from evaluate_conversations import main
from generate_conversations import main as generate

from agri_credit.agents.models import FakeModel
from agri_credit.evaluation.conversation_eval import (
    ingest_blanked,
    models_for,
    replay,
    score,
    summary,
)
from agri_credit.ingestion import ingest
from agri_credit.ingestion.store import read_only
from agri_credit.tools import read
from agri_credit.tools.rules import BANK_RECORDS

SCRIPT = Path(__file__).parent / "fake_conversations.json"
REVIEW = {"tool": "review", "params": {}}


@pytest.fixture(scope="module")
def evaluation_set(sets, tmp_path_factory):
    """The seed 42 set with its conversation set, and the set ingested as generated."""
    original, _ = sets
    generate(["--set", str(original)])
    db = tmp_path_factory.mktemp("eval") / "packs.sqlite"
    ingest.ingest_set(original, db)
    return original, db


def conversation(folder: Path, name: str) -> dict:
    data = json.loads((folder / "conversations.json").read_text(encoding="utf-8"))
    return next(c for c in data["conversations"] if c["id"] == name)


def test_the_fake_script_passes_every_turn_end_to_end(evaluation_set, tmp_path, monkeypatch):
    folder, db = evaluation_set
    monkeypatch.setenv("ASSISTANT_MODEL", "fake")
    monkeypatch.setenv("FAKE_MODEL_SCRIPT", str(SCRIPT))
    monkeypatch.delenv("MAX_STEPS", raising=False)

    report = main(["--set", str(folder), "--db", str(db), "--out", str(tmp_path)])

    assert report["model"] == "fake"
    assert report["summary"]["all"]["turns"] == 33
    assert [t for t in report["turns"] if t["failed"]] == []
    assert {name: group["turns"] for name, group in report["summary"].items()} == {
        "all": 33,
        "easy": 9,
        "medium": 9,
        "hard": 15,
    }
    written = json.loads((tmp_path / "conversation_report.json").read_text(encoding="utf-8"))
    assert written["summary"] == report["summary"]
    assert "| all | 33 | 33 | 100.0% |" in (tmp_path / "conversation_report.md").read_text()


def test_a_wrong_answer_fails_its_checks_and_a_script_that_runs_out_ends_the_conversation(
    evaluation_set, stores
):
    folder, db_path = evaluation_set
    _, _, bank = stores
    clean = conversation(folder, "clean-review")
    loans = {"tool": "bank_loans", "params": {}}
    wrong = [
        [REVIEW, {"intent": "no_findings", "refs": []}],
        [],
        [loans, {"intent": "values", "refs": ["s1.r1"]}],  # leaves out the second loan
    ]
    db = read_only(db_path)

    turns = replay(clean, db, bank, FakeModel(wrong), 6)
    assert [t["failed"] for t in turns] == [[], [], ["required"]]

    short = replay(clean, db, bank, FakeModel([wrong[0]]), 6)
    assert [t["failed"] for t in short] == [[], [], ["error"]]
    assert "no action 1 for turn 3" in short[-1]["error"]


EXPECTED = {
    "farm": "F-010",
    "intent": "values",
    "stop": None,
    "required": [
        {
            "kind": "stated",
            "key": "bank.loans.LN-1001.principal_eur",
            "value": 261000,
            "source": {
                "file": "bank_records.sqlite",
                "table": "loans",
                "key": "LN-1001",
                "column": "principal_eur",
            },
        }
    ],
    "forbidden": [{"kind": "finding", "type": "hectares"}],
}
LOAN_ROW = {
    "ref": "s1.r1",
    "kind": "loan",
    "data": {"loan_id": "LN-1001", "principal_eur": 261000, "start_date": "2020-08-23"},
    "sources": [
        {"file": "bank_records.sqlite", "table": "loans", "key": "LN-1001", "column": c}
        for c in ("loan_id", "principal_eur", "start_date")
    ],
}
HECTARES_ROW = {
    "ref": "s1.r2",
    "kind": "finding",
    "data": {"type": "hectares", "values": ["1.00", "2.00"], "difference": "1.00"},
    "sources": [],
}


def answer(**changes):
    return {
        "farm": "F-010",
        "intent": "values",
        "stop": None,
        "rows": [LOAN_ROW],
        "skipped": [],
        **changes,
    }


@pytest.mark.parametrize(
    "observed, failed",
    [
        (answer(), []),
        (answer(farm="F-011"), ["farm"]),
        (answer(intent="cannot_answer", stop="out of scope", rows=[]), ["intent", "required"]),
        (
            answer(rows=[{**LOAN_ROW, "data": {**LOAN_ROW["data"], "principal_eur": 26100}}]),
            ["required"],
        ),
        (answer(rows=[{**LOAN_ROW, "sources": LOAN_ROW["sources"][:1]}]), ["required"]),
        (answer(rows=[LOAN_ROW, HECTARES_ROW]), ["forbidden"]),
    ],
)
def test_each_check_fails_on_its_own_defect(observed, failed):
    assert score(EXPECTED, observed) == failed


def test_the_stop_check_compares_the_start_of_the_rendered_reason():
    expected = {**EXPECTED, "intent": "cannot_answer", "stop": "unknown applicant"}
    expected["required"] = []

    reason = "unknown applicant pack-99"
    assert score(expected, answer(intent="cannot_answer", stop=reason, rows=[])) == []
    assert score(expected, answer(intent="cannot_answer", stop="out of scope", rows=[])) == ["stop"]


def test_a_blanked_value_is_rejected_at_ingestion_and_reported_missing(sets, tmp_path):
    original, _ = sets
    db_path = tmp_path / "blanked.sqlite"
    blank = [("pack-10", "form.stated_hectares"), ("pack-11", "form.stated_animals")]
    ingest_blanked(original, db_path, [{"pack": p, "key": k} for p, k in blank])
    db, bank = read_only(db_path), read_only(original / BANK_RECORDS)

    assert [m["field"] for m in read.farm_facts(db, "F-010")["missing"]] == ["stated_hectares"]
    assert [m["field"] for m in read.farm_facts(db, "F-011")["missing"]] == ["stated_animals"]
    assert read.review(db, bank, "F-010")["completeness"] == "partial"


def test_an_early_error_blocks_the_later_turns_which_still_count_in_completion(
    evaluation_set, stores
):
    folder, db_path = evaluation_set
    _, _, bank = stores
    db = read_only(db_path)

    turns = replay(conversation(folder, "clean-review"), db, bank, FakeModel([]), 6)
    assert [t["failed"] for t in turns] == [["error"], ["blocked"], ["blocked"]]
    assert [t["seconds"] is None for t in turns] == [False, True, True]

    groups = summary(turns)
    assert groups["easy"]["turns"] == 3 and groups["easy"]["completion"] == 0.0
    assert groups["easy"]["failed_checks"]["blocked"] == 2
    assert groups["easy"]["seconds_per_turn"] == turns[0]["seconds"]
    assert groups["easy"]["tool_steps_per_turn"] == 0.0
    assert groups["hard"]["completion"] is None


def test_tool_steps_that_ran_before_an_error_are_kept(evaluation_set, stores):
    folder, db_path = evaluation_set
    _, _, bank = stores
    db = read_only(db_path)

    turns = replay(conversation(folder, "clean-review"), db, bank, FakeModel([[REVIEW]]), 6)
    assert [t["failed"] for t in turns] == [["error"], ["blocked"], ["blocked"]]
    assert turns[0]["steps"] == 1 and len(turns[0]["tool_step_seconds"]) == 1

    groups = summary(turns)
    assert groups["easy"]["tool_steps"] == 1
    assert groups["easy"]["tool_steps_per_turn"] == 1.0
    assert groups["easy"]["failed_checks"]["error"] == 1
    assert groups["easy"]["failed_checks"]["blocked"] == 2


def test_only_executed_tool_steps_are_timed(evaluation_set, stores):
    folder, db_path = evaluation_set
    _, _, bank = stores
    db = read_only(db_path)
    retry = [
        [{"tool": "unknown", "params": {}}, REVIEW, {"intent": "no_findings", "refs": []}],
        [],
        [{"intent": "cannot_answer", "refs": []}],
    ]

    turns = replay(conversation(folder, "clean-review"), db, bank, FakeModel(retry), 6)
    assert [t["refusals"] for t in turns] == [1, 0, 0]
    assert [t["model_calls"] for t in turns] == [3, 0, 1]
    assert [len(t["tool_step_seconds"]) for t in turns] == [1, 0, 0]
    assert all(seconds > 0 for seconds in turns[0]["tool_step_seconds"])

    groups = summary(turns)
    assert groups["easy"]["tool_steps"] == 1
    assert groups["easy"]["seconds_per_tool_step"] == turns[0]["tool_step_seconds"][0]
    assert groups["medium"]["seconds_per_tool_step"] is None


def test_a_fake_script_must_be_one_script_per_conversation():
    with pytest.raises(ValueError, match="map each conversation id"):
        models_for(FakeModel([[]]))
    assert models_for(FakeModel({"a": [[]]}))("missing").script == []
