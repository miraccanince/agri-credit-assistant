"""KYC scoring: the outcome per person against the planted sanctions list entries.

Contract: docs/design/kyc.md. The expected outcome of a person is that of the most serious planted
entry with their name, or `no_match` without one.
"""

import json
from collections import Counter
from pathlib import Path

OUTCOMES = ("no_match", "needs_review", "match")  # mildest first; from the design, not the check


def score(truths: dict[str, dict], results: list[dict]) -> dict:
    """`truths`: ground truth per pack label. `results`: the output of `check_kyc.py`."""
    found = {
        (result["pack"], person["name"]): person
        for result in results
        for person in result["people"]
    }
    expected = {
        (pack, name): [row for row in truth["kyc"]["sanctions_rows"] if row["matches"] == name]
        for pack, truth in truths.items()
        for name in truth["kyc"]["people"]
    }
    table: Counter = Counter()
    issues = {"unchecked": [], "missed": [], "false_alarms": [], "other_outcome": []}
    issues["not_listed"] = []
    for (pack, name), rows in sorted(expected.items()):
        want = max((row["expected"] for row in rows), key=OUTCOMES.index, default="no_match")
        person = found.get((pack, name))
        if person is None:
            issues["unchecked"].append({"pack": pack, "name": name, "expected": want})
            continue
        got = person["outcome"]
        table[want, got] += 1
        label = {"pack": pack, "name": name, "expected": want, "found": got}
        if want != got:
            kind = "missed" if got == "no_match" else "other_outcome"
            kind = "false_alarms" if want == "no_match" else kind
            issues[kind].append({**label, "reason": person["reason"]})
        listed = {entry["entry_id"] for entry in person["entries"]}
        absent = sorted({row["entry_id"] for row in rows} - listed)
        if absent:
            issues["not_listed"].append({**label, "entries": absent})
    return {
        "people": len(expected),
        "similar_name": sum(bool(rows) for rows in expected.values()),
        "on_the_list": sum(any(r["same_person"] for r in rows) for rows in expected.values()),
        "outcomes": {w: {g: table[w, g] for g in OUTCOMES} for w in OUTCOMES},
        "correct": sum(table[outcome, outcome] for outcome in OUTCOMES),
        "register_problems": sum(bool(result["register_problem"]) for result in results),
        "issues": issues,
    }


def write(report: dict, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / "kyc_report.json", out / "kyc_report.md"]
    paths[0].write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    paths[1].write_text(markdown(report), encoding="utf-8")
    return paths


def markdown(report: dict) -> str:
    issues = report["issues"]
    lines = [
        "# KYC evaluation",
        "",
        f"Seed {report['seed']}. {report['people']} people: {report['similar_name']} have a name "
        f"like a planted entry, {report['on_the_list']} of them are the listed person.",
        "",
        "| Expected | " + " | ".join(f"Found {o}" for o in reversed(OUTCOMES)) + " |",
        "|---|" + "---|" * len(OUTCOMES),
        *(
            f"| {want} | "
            + " | ".join(str(report["outcomes"][want][got]) for got in reversed(OUTCOMES))
            + " |"
            for want in reversed(OUTCOMES)
        ),
        "",
        f"- Correct outcome: {report['correct']} of {report['people']}.",
        f"- Missed (a match or a doubtful case found as no_match): {len(issues['missed'])}.",
        f"- False alarms (no_match expected, something else found): {len(issues['false_alarms'])}.",
        f"- Match and needs_review confused: {len(issues['other_outcome'])}.",
        f"- People not checked: {len(issues['unchecked'])}. "
        f"Planted entries not shown: {len(issues['not_listed'])}.",
        f"- Applications with a register problem: {report['register_problems']}.",
        "",
        "The spelling variants are made by the generator, so this says nothing about other kinds "
        "of variants.",
    ]
    lines += [
        f"\n{kind}: {i['pack']}, {i['name']}: expected {i['expected']}, found {i['found']} "
        f"({i['reason']})"
        for kind in ("missed", "false_alarms", "other_outcome")
        for i in issues[kind]
    ]
    return "\n".join(lines) + "\n"
