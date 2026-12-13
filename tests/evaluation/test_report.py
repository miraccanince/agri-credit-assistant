import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from evaluate import main as evaluate
from ingest_packs import main as ingest

from agri_credit.evaluation.report import TEMPLATE_NOTE, extraction_report, markdown, percent

ROOT = Path(__file__).resolve().parents[2]
UV_RUN = ["uv", "run", "--locked", "python"]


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
    assert report["commands"][0] == shlex.join(
        [*UV_RUN, "scripts/generate_packs.py", "--seed", "42", "--out", str(original.parent)]
    )

    text = (tmp_path / "out" / "extraction_report.md").read_text()
    assert (
        f"| Total | {len(stated)} | {len(stated)} | 0 | 0 | 0 | 0 | 0 | 100.00 % | 100.00 % |"
        in text
    )
    assert TEMPLATE_NOTE in text
    written = json.loads((tmp_path / "out" / "extraction_report.json").read_text())
    assert written == report


def test_the_reported_commands_reproduce_the_report_from_a_path_with_special_characters(
    sets, tmp_path
):
    root = tmp_path / "a b#c"
    first = evaluate_from_scratch(sets[0], root)
    shutil.rmtree(root)

    for command in first["commands"]:
        argv = shlex.split(command)
        assert argv[:4] == UV_RUN
        subprocess.run([sys.executable, *argv[4:]], cwd=ROOT, check=True, capture_output=True)

    replayed = json.loads((root / "out" / "extraction_report.json").read_text())
    assert replayed == first


def evaluate_from_scratch(original, root):
    set_folder = root / "data" / "seed-42"
    shutil.copytree(original, set_folder)
    db = root / "results" / "packs#review.sqlite"
    ingest(["--set", str(set_folder), "--db", str(db)])
    return evaluate(["--set", str(set_folder), "--db", str(db), "--out", str(root / "out")])


def test_a_database_path_with_a_hash_opens_read_only_without_new_files(sets, tmp_path):
    original, _ = sets
    db = tmp_path / "packs#review.sqlite"
    ingest(["--set", str(original), "--db", str(db)])
    before = sorted(tmp_path.iterdir())

    report = extraction_report(original, db)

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

    text = markdown(report)

    assert "| Total | 0 | 0 | 0 | 0 | 0 | 0 | 0 | undefined | undefined |" in text
    assert "- pack-01: permit.pdf: no farm id" in text
