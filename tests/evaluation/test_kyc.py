import json

import check_kyc
import evaluate_kyc
import pytest

from agri_credit.evaluation.kyc import score
from agri_credit.ingestion import ingest


def truth(expected, same_person=False):
    row = {"entry_id": "SL-0001", "matches": "Hana Verlin", "expected": expected}
    rows = [{**row, "same_person": same_person}] if expected else []
    return {"pack-01": {"kyc": {"people": ["Hana Verlin"], "sanctions_rows": rows}}}


def results(outcome, *entry_ids):
    person = {"name": "Hana Verlin", "outcome": outcome, "reason": "because"}
    person["entries"] = [{"entry_id": entry_id} for entry_id in entry_ids]
    return [{"pack": "pack-01", "register_problem": None, "people": [person]}]


@pytest.mark.parametrize(
    ("expected", "found", "issue"),
    [
        ("match", "match", None),
        (None, "no_match", None),
        ("match", "no_match", "missed"),
        ("needs_review", "no_match", "missed"),
        ("match", "needs_review", "other_outcome"),
        ("needs_review", "match", "other_outcome"),
        ("no_match", "needs_review", "false_alarms"),
        (None, "match", "false_alarms"),
    ],
)
def test_each_wrong_outcome_is_counted_once(expected, found, issue):
    report = score(truth(expected), results(found, "SL-0001"))
    assert report["correct"] == (issue is None)
    assert {kind for kind, items in report["issues"].items() if items} == ({issue} - {None})
    assert report["outcomes"][expected or "no_match"][found] == 1


def test_a_person_without_a_result_and_an_entry_not_shown_are_issues():
    report = score(truth("no_match"), [])
    assert report["correct"] == 0
    assert report["issues"]["unchecked"][0]["name"] == "Hana Verlin"
    report = score(truth("no_match"), results("no_match"))
    assert report["issues"]["not_listed"][0]["entries"] == ["SL-0001"]


def test_the_generated_set_is_checked_without_ground_truth_and_scored(sets, tmp_path):
    original, blind = sets
    ingest.ingest_set(blind, tmp_path / "packs.sqlite")
    out = tmp_path / "kyc.json"
    check_kyc.main(["--set", str(blind), "--db", str(tmp_path / "packs.sqlite"), "--out", str(out)])
    report = evaluate_kyc.main(
        ["--set", str(original), "--results", str(out), "--out", str(tmp_path / "report")]
    )

    assert report["correct"] == report["people"] == 29
    assert all(report["outcomes"][outcome][outcome] for outcome in report["outcomes"])
    assert report["register_problems"] == 0
    assert json.loads((tmp_path / "report" / "kyc_report.json").read_text()) == report
    assert "Missed (a match or a doubtful case found as no_match): 0." in (
        (tmp_path / "report" / "kyc_report.md").read_text()
    )
