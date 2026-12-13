"""Finding scoring: rule findings against the planted findings and near-misses.

Contract: docs/design/extraction.md (scoring: findings). A finding is a true positive when its
`(pack, type)` equals a planted finding; only the first per `(pack, type)` is scored, later ones
are duplicates; every other finding is a false alarm.
"""

import json
from collections import Counter

from agri_credit.synthetic.planting import TYPES

# Taken from the design, not from the rules module, so the scorer does not inherit its mistakes.
DECLARED_LOANS = {"file": "application_form.pdf", "page": 1, "table": "declared_loans"}


def score(truths: dict[str, dict], findings: list[dict]) -> dict:
    """`truths`: ground truth per pack label. `findings`: the contents of `findings.json`."""
    planted = {
        (pack, p["type"]): (truth, p)
        for pack, truth in truths.items()
        for p in truth["planted"]
        if p["kind"] == "finding"
    }
    near_misses = {
        (pack, p["type"])
        for pack, truth in truths.items()
        for p in truth["planted"]
        if p["kind"] == "near_miss"
    }

    scored, duplicates, false_alarms, source_errors, value_mismatches = {}, [], [], [], []
    for finding in findings:
        key = (finding["pack"], finding["type"])
        if key in scored:
            duplicates.append(finding)
        elif key in planted:
            scored[key] = finding
            truth, plant = planted[key]
            expected = evidence(truth, plant)
            if _source_set(finding["sources"]) != _source_set(expected):
                source_errors.append(
                    {**_label(finding), "expected": expected, "found": finding["sources"]}
                )
            if not _same(
                [finding["values"], finding["difference"]], [plant["values"], plant["difference"]]
            ):
                value_mismatches.append(
                    {**_label(finding), "expected": _values(plant), "found": _values(finding)}
                )
        else:
            scored[key] = finding
            false_alarms.append({**_label(finding), "near_miss": key in near_misses})

    found = Counter(t for (pack, t) in planted if (pack, t) in scored)
    total_planted = Counter(t for (_, t) in planted)
    true_positives = sum(found.values())
    findings_packs = {pack for pack, _ in planted}
    packs = sorted(set(truths) | {f["pack"] for f in findings})
    return {
        "recall": {
            t: {
                "planted": total_planted[t],
                "found": found[t],
                "recall": found[t] / total_planted[t] if total_planted[t] else None,
            }
            for t in TYPES
        },
        "false_alarms": {
            "per_pack": {
                pack: {
                    "clean": pack not in findings_packs,
                    **_alarm_counts([a for a in false_alarms if a["pack"] == pack]),
                }
                for pack in packs
            },
            "clean_packs": _alarm_counts(
                [a for a in false_alarms if a["pack"] not in findings_packs]
            ),
            "packs_with_findings": _alarm_counts(
                [a for a in false_alarms if a["pack"] in findings_packs]
            ),
            "total": _alarm_counts(false_alarms),
        },
        "true_positives": true_positives,
        "duplicates": len(duplicates),
        "source_correctness": (
            (true_positives - len(source_errors)) / true_positives if true_positives else None
        ),
        "value_mismatches": len(value_mismatches),
        "issues": {
            "missed": [
                {"pack": p, "type": t} for (p, t) in sorted(planted) if (p, t) not in scored
            ],
            "false_alarms": false_alarms,
            "duplicates": [_label(d) for d in duplicates],
            "source_errors": source_errors,
            "value_mismatches": value_mismatches,
        },
    }


def evidence(truth: dict, plant: dict) -> list[dict]:
    """The sources a true positive must give: the compared stated values' locators, and for an
    undisclosed loan also the form's declared-loans table."""
    sources = {entry["key"]: entry["source"] for entry in truth["stated"]}
    expected = [sources[key] for key in plant["compared"]]
    if plant["type"] == "undisclosed_loan":
        expected.append(DECLARED_LOANS)
    return expected


def _alarm_counts(alarms: list[dict]) -> dict:
    return {"false_alarms": len(alarms), "near_miss": sum(a["near_miss"] for a in alarms)}


def _label(finding: dict) -> dict:
    return {"pack": finding["pack"], "type": finding["type"]}


def _values(item: dict) -> dict:
    return {"values": item["values"], "difference": item["difference"]}


def _source_set(sources: list[dict]) -> set[str]:
    return {json.dumps(s, sort_keys=True) for s in sources}


def _same(a, b) -> bool:
    """Equal as JSON, so types count: "7.70" differs from 7.7."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
