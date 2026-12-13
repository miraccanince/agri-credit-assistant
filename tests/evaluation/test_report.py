import json

from evaluate import main as evaluate
from ingest_packs import main as ingest

from agri_credit.evaluation.report import TEMPLATE_NOTE, markdown, percent


def test_seed_42_extraction_is_scored_per_document_and_in_total(sets, tmp_path):
    original, _ = sets
    db = tmp_path / "packs.sqlite"
    ingest(["--set", str(original), "--db", str(db)])

    report = evaluate(["--set", str(original), "--db", str(db), "--out", str(tmp_path / "out")])

    total = report["extraction"]["total"]
    stated = [
        e
        for truth in original.glob("packs/*/ground_truth.json")
        for e in json.loads(truth.read_text())["stated"]
        if e["source"]["file"].endswith((".pdf", ".xlsx"))
    ]
    assert total["expected"] == total["correct"] == len(stated)
    assert (total["coverage"], total["value_accuracy"]) == (1.0, 1.0)
    assert len(report["extraction"]["documents"]) == 6
    assert report["seed"] == 42
    assert report["commands"][0] == f"scripts/generate_packs.py --seed 42 --out {original.parent}"

    text = (tmp_path / "out" / "extraction_report.md").read_text()
    assert (
        f"| Total | {len(stated)} | {len(stated)} | 0 | 0 | 0 | 0 | 0 | 100.00 % | 100.00 % |"
        in text
    )
    assert TEMPLATE_NOTE in text
    written = json.loads((tmp_path / "out" / "extraction_report.json").read_text())
    assert written == report


def test_percentages_are_truncated_and_undefined_without_data():
    assert percent(1.0) == "100.00 %"
    assert percent(0.99999) == "99.99 %"
    assert percent(None) == "undefined"


def test_markdown_lists_rejected_packs_with_their_reasons():
    empty = {
        "expected": 0,
        "correct": 0,
        "wrong_value": 0,
        "missed": 0,
        "unmatched": 0,
        "duplicate": 0,
        "rejected_records": 0,
        "coverage": None,
        "value_accuracy": None,
    }
    report = {
        "seed": 1,
        "commands": ["c"],
        "note": TEMPLATE_NOTE,
        "extraction": {
            "documents": {},
            "total": {**empty, "rejected_packs": 1},
            "issues": [],
            "rejected_records": [],
            "rejected_packs": [{"pack": "pack-01", "reason": "permit.pdf: no farm id"}],
        },
    }

    text = markdown(report)

    assert "| Total | 0 | 0 | 0 | 0 | 0 | 0 | 0 | undefined | undefined |" in text
    assert "- pack-01: permit.pdf: no farm id" in text
