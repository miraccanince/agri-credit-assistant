"""Extraction scoring: each expected locator gets one outcome; other output is counted apart.

An extracted record matches an expected entry when file and locator are equal. Only the first
record per locator, in output order, is scored; later ones are duplicates.
"""

import json
from collections import Counter, defaultdict

OUTCOMES = ("correct", "wrong_value", "missed")
EXTRA = ("unmatched", "duplicate")


def score_pack(expected: list[dict], extracted: list[dict]) -> tuple[dict[str, Counter], list]:
    """Counts per file, and one issue per outcome other than `correct`.

    `expected`: ground-truth `stated` entries (`value`, `source` with `file`).
    `extracted`: records in output order (`file`, `locator` without the file, decoded `value`).
    """
    counts: dict[str, Counter] = defaultdict(Counter)
    issues = []

    def note(outcome, file, locator, expected_value=None, extracted_value=None):
        counts[file][outcome] += 1
        if outcome != "correct":
            issue = {"outcome": outcome, "file": file, "locator": locator}
            if outcome in ("wrong_value", "missed"):
                issue["expected"] = expected_value
            if outcome != "missed":
                issue["extracted"] = extracted_value
            issues.append(issue)

    first = {}
    for rec in extracted:
        key = _key(rec["file"], rec["locator"])
        if key in first:
            note("duplicate", rec["file"], rec["locator"], extracted_value=rec["value"])
        else:
            first[key] = rec

    wanted = set()
    for entry in expected:
        locator = {k: v for k, v in entry["source"].items() if k != "file"}
        file = entry["source"]["file"]
        key = _key(file, locator)
        wanted.add(key)
        rec = first.get(key)
        if rec is None:
            note("missed", file, locator, entry["value"])
        else:
            outcome = "correct" if _same(rec["value"], entry["value"]) else "wrong_value"
            note(outcome, file, locator, entry["value"], rec["value"])

    for key, rec in first.items():
        if key not in wanted:
            note("unmatched", rec["file"], rec["locator"], extracted_value=rec["value"])
    return counts, issues


def summary(counts: Counter, rejected_records: int) -> dict:
    """The five counts, rejected records, coverage and value accuracy; ratios null without data."""
    expected = sum(counts[o] for o in OUTCOMES)
    found = counts["correct"] + counts["wrong_value"]
    return {
        "expected": expected,
        **{name: counts[name] for name in OUTCOMES + EXTRA},
        "rejected_records": rejected_records,
        "coverage": found / expected if expected else None,
        "value_accuracy": counts["correct"] / expected if expected else None,
    }


def _key(file: str, locator: dict) -> str:
    return json.dumps([file, locator], sort_keys=True)


def _same(a, b) -> bool:
    """Equal values of the same JSON type: 1, 1.0, True and "1" all differ."""
    return type(a) is type(b) and a == b
