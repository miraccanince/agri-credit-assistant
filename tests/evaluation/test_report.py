import json
import shlex
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from evaluate import main as evaluate
from ingest_packs import main as ingest
from run_rules import main as run_rules

from agri_credit.evaluation.report import (
    TEMPLATE_NOTE,
    evaluation_report,
    extraction_markdown,
    percent,
)
from agri_credit.extraction.pdf import APPLICATION_FORM
from agri_credit.ingestion import ingest as ingestion

ROOT = Path(__file__).resolve().parents[2]
UV_RUN = ["uv", "run", "--locked", "python"]


def run_all(set_folder, root):
    """Commands 1 to 3 on one set; the report of command 3."""
    db, findings = root / "packs.sqlite", root / "findings.json"
    ingest(["--set", str(set_folder), "--db", str(db)])
    run_rules(["--set", str(set_folder), "--db", str(db), "--out", str(findings)])
    return evaluate(
        ["--set", str(set_folder), "--db", str(db), "--findings", str(findings),
         "--out", str(root / "out")]
    )  # fmt: skip


def test_seed_42_extraction_is_scored_per_document_and_in_total(sets, tmp_path):
    original, _ = sets
    report = run_all(original, tmp_path)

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
    assert report["commands"][0] == shlex.join(
        [
            *(*UV_RUN, "scripts/generate_packs.py", "--seed", "42"),
            *("--out", str(original.parent), "--count", "20"),
        ]
    )

    text = (tmp_path / "out" / "extraction_report.md").read_text()
    assert (
        f"| Total | {len(stated)} | {len(stated)} | 0 | 0 | 0 | 0 | 0 | 100.00 % | 100.00 % |"
        in text
    )
    assert TEMPLATE_NOTE in text
    written = json.loads((tmp_path / "out" / "extraction_report.json").read_text())
    assert written == {k: v for k, v in report.items() if k != "findings"}


def test_seed_42_findings_are_scored_against_the_planted_inconsistencies(sets, tmp_path):
    original, _ = sets
    report = run_all(original, tmp_path)

    planted = [
        p
        for truth in original.glob("packs/*/ground_truth.json")
        for p in json.loads(truth.read_text())["planted"]
        if p["kind"] == "finding"
    ]
    findings = report["findings"]
    assert sum(r["planted"] for r in findings["recall"].values()) == len(planted)
    assert all(r["recall"] == 1.0 for r in findings["recall"].values())
    assert findings["false_alarms"]["total"] == {"false_alarms": 0, "near_miss": 0}
    assert len(findings["false_alarms"]["per_pack"]) == 20
    assert (findings["duplicates"], findings["value_mismatches"]) == (0, 0)
    assert findings["source_correctness"] == 1.0
    assert len(report["commands"]) == 4

    written = json.loads((tmp_path / "out" / "findings_report.json").read_text())
    assert written == {k: v for k, v in report.items() if k != "extraction"}
    text = (tmp_path / "out" / "findings_report.md").read_text()
    assert f"Source correctness: 100.00 % ({len(planted)} of {len(planted)})" in text


def test_rule_findings_are_identical_without_ground_truth(sets, tmp_path):
    original, blind = sets
    outputs = []
    for name, set_folder in (("original", original), ("blind", blind)):
        db, out = tmp_path / f"{name}.sqlite", tmp_path / f"{name}.json"
        ingest(["--set", str(set_folder), "--db", str(db)])
        findings = run_rules(["--set", str(set_folder), "--db", str(db), "--out", str(out)])
        outputs.append(out.read_bytes())
        assert findings
        assert all(f["sources"] and f["values"] for f in findings)

    assert outputs[0] == outputs[1]


def test_a_rejected_declared_loan_id_skips_the_loan_check_instead_of_a_false_alarm(
    sets, tmp_path, monkeypatch
):
    _, blind = sets
    extract_form = ingestion.EXTRACTORS[APPLICATION_FORM]

    def blank_first_loan_id_of_pack_03(path):
        records = extract_form(path)
        if path.parent.name == "pack-03":
            first = next(r for r in records if r["field"] == "loan.id")
            first["value"] = ""
        return records

    outputs = []
    for name in ("unchanged", "blanked"):
        if name == "blanked":
            monkeypatch.setitem(
                ingestion.EXTRACTORS, APPLICATION_FORM, blank_first_loan_id_of_pack_03
            )
        db = tmp_path / f"{name}.sqlite"
        ingest(["--set", str(blind), "--db", str(db)])
        outputs.append(
            run_rules(
                ["--set", str(blind), "--db", str(db), "--out", str(tmp_path / f"{name}.json")]
            )
        )

    rejected = sqlite3.connect(tmp_path / "blanked.sqlite").execute(
        "SELECT count(*) FROM rejections WHERE pack = 'pack-03'"
    )
    assert rejected.fetchone()[0] > 0
    assert any(f["type"] == "undisclosed_loan" for f in outputs[0])  # valid declarations checked
    assert outputs[1] == outputs[0]


def test_the_reported_commands_reproduce_the_report_from_a_path_with_special_characters(
    sets, tmp_path
):
    root = tmp_path / "a b#c"
    first = evaluate_from_scratch(sets[0], root)
    first_files = {p.name: p.read_text() for p in (root / "out").glob("*.json")}
    shutil.rmtree(root)

    for command in first["commands"]:
        argv = shlex.split(command)
        assert argv[:4] == UV_RUN
        subprocess.run([sys.executable, *argv[4:]], cwd=ROOT, check=True, capture_output=True)

    for section in ("extraction", "findings"):
        name = f"{section}_report.json"
        assert (root / "out" / name).read_text() == first_files[name]


def evaluate_from_scratch(original, root):
    set_folder = root / "data" / "seed-42"
    shutil.copytree(original, set_folder)
    db = root / "results" / "packs#review.sqlite"
    findings = root / "results" / "findings#review.json"
    ingest(["--set", str(set_folder), "--db", str(db)])
    run_rules(["--set", str(set_folder), "--db", str(db), "--out", str(findings)])
    return evaluate(
        ["--set", str(set_folder), "--db", str(db), "--findings", str(findings),
         "--out", str(root / "out")]
    )  # fmt: skip


def test_a_database_path_with_a_hash_opens_read_only_without_new_files(sets, tmp_path):
    original, _ = sets
    db = tmp_path / "packs#review.sqlite"
    ingest(["--set", str(original), "--db", str(db)])
    before = sorted(tmp_path.iterdir())

    report = evaluation_report(original, db, [])

    assert sorted(tmp_path.iterdir()) == before
    assert report["extraction"]["total"]["correct"] > 0


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [
        (29, 100, "29.00 %"),
        (1, 1, "100.00 %"),
        (99_999, 100_000, "99.99 %"),
        (2, 3, "66.66 %"),
        (0, 5, "0.00 %"),
        (0, 0, "undefined"),
    ],
)
def test_percentages_are_exact_truncated_and_undefined_without_data(
    numerator, denominator, expected
):
    assert percent(numerator, denominator) == expected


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

    text = extraction_markdown(report)

    assert "| Total | 0 | 0 | 0 | 0 | 0 | 0 | 0 | undefined | undefined |" in text
    assert "- pack-01: permit.pdf: no farm id" in text
