"""Command 3: the extraction and finding reports, each as JSON and a Markdown summary.

Reads `packs.sqlite` (extracted records and rejections only), the findings of command 2 and each
pack's `ground_truth.json`.
"""

import json
from collections import Counter
from pathlib import Path

from agri_credit.evaluation.extraction import score_pack, summary
from agri_credit.evaluation.findings import score
from agri_credit.ingestion.store import read_only

GROUND_TRUTH = "ground_truth.json"
SCORED_SUFFIXES = (".pdf", ".xlsx")
TEMPLATE_NOTE = (
    "The documents come from one template per type. "
    "A high extraction score says nothing about other layouts."
)
SECTIONS = ("extraction", "findings")


def load_truths(set_folder: Path) -> dict[str, dict]:
    """Each pack's ground truth, by pack label."""
    return {
        p.parent.name: json.loads(p.read_text()) for p in set_folder.glob(f"packs/*/{GROUND_TRUTH}")
    }


def evaluation_report(set_folder: Path, db_path: Path, findings: list[dict]) -> dict:
    db = read_only(db_path)
    truths = load_truths(set_folder)
    stored = [row[0] for row in db.execute("SELECT DISTINCT pack FROM extracted_records")]

    counts: dict[str, Counter] = {}
    issues = []
    for pack in sorted(set(truths) | set(stored)):
        expected = [
            entry
            for entry in truths.get(pack, {}).get("stated", [])
            if entry["source"]["file"].endswith(SCORED_SUFFIXES)
        ]
        extracted = [
            {"file": file, "locator": json.loads(locator), "value": json.loads(raw)}
            for file, locator, raw in db.execute(
                "SELECT file, locator, raw_value FROM extracted_records "
                "WHERE pack = ? ORDER BY seq",
                (pack,),
            )
        ]
        pack_counts, pack_issues = score_pack(expected, extracted)
        for file, file_counts in pack_counts.items():
            counts.setdefault(file, Counter()).update(file_counts)
        issues += [{"pack": pack, **issue} for issue in pack_issues]

    rejected_records = [
        {"pack": pack, "seq": seq, "file": file, "locator": json.loads(locator), "reason": reason}
        for pack, seq, file, locator, reason in db.execute(
            "SELECT r.pack, r.seq, e.file, e.locator, r.reason FROM rejections r "
            "JOIN extracted_records e USING (pack, seq) ORDER BY r.pack, r.seq, r.rowid"
        )
    ]
    rejected_packs = [
        {"pack": pack, "reason": reason}
        for pack, reason in db.execute(
            "SELECT pack, reason FROM rejections WHERE seq IS NULL ORDER BY pack, rowid"
        )
    ]
    db.close()

    rejected_per_file = Counter(r["file"] for r in rejected_records)
    seeds = sorted({truth["seed"] for truth in truths.values()})
    return {
        "seed": seeds[0] if len(seeds) == 1 else seeds,
        "note": TEMPLATE_NOTE,
        "extraction": {
            "documents": {
                file: summary(counts[file], rejected_per_file[file])
                for file in sorted(set(counts) | set(rejected_per_file))
                if file in counts or rejected_per_file[file]
            },
            "total": {
                **summary(sum(counts.values(), Counter()), len(rejected_records)),
                "rejected_packs": len(rejected_packs),
            },
            "issues": issues,
            "rejected_records": rejected_records,
            "rejected_packs": rejected_packs,
        },
        "findings": score(truths, findings),
    }


def write(report: dict, out: Path) -> list[Path]:
    """`<section>_report.json` (the report without the other section) and `.md`, per section."""
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for section, render in (("extraction", extraction_markdown), ("findings", findings_markdown)):
        part = {k: v for k, v in report.items() if k == section or k not in SECTIONS}
        json_path, md_path = out / f"{section}_report.json", out / f"{section}_report.md"
        json_path.write_text(json.dumps(part, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        md_path.write_text(render(report), encoding="utf-8")
        paths += [json_path, md_path]
    return paths


def header(title: str, report: dict) -> list[str]:
    return [
        f"# {title}",
        "",
        f"Seed: {report['seed']}",
        "",
        "Produced by (ingestion writes a fresh database: `--db` must not exist yet):",
        "",
        *[f"- `{command}`" for command in report["commands"]],
        "",
        report["note"],
        "",
    ]


def extraction_markdown(report: dict) -> str:
    extraction = report["extraction"]
    lines = [
        *header("Extraction report", report),
        "| Document | Expected | Correct | Wrong value | Missed | Unmatched | Duplicate "
        "| Rejected records | Coverage | Value accuracy |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    rows = [*extraction["documents"].items(), ("Total", extraction["total"])]
    for name, s in rows:
        cells = [
            s["expected"],
            s["correct"],
            s["wrong_value"],
            s["missed"],
            s["unmatched"],
            s["duplicate"],
            s["rejected_records"],
            percent(s["correct"] + s["wrong_value"], s["expected"]),
            percent(s["correct"], s["expected"]),
        ]
        lines.append(f"| {name} | " + " | ".join(str(c) for c in cells) + " |")
    lines += [
        "",
        "Coverage = (correct + wrong value) / expected. "
        "Value accuracy = correct / expected. Percentages are truncated, not rounded.",
        "",
        f"Rejected packs: {extraction['total']['rejected_packs']}",
    ]
    lines += [f"- {r['pack']}: {r['reason']}" for r in extraction["rejected_packs"]]
    if extraction["rejected_records"]:
        lines += ["", "Rejected records:"]
        lines += [
            f"- {r['pack']} seq {r['seq']} ({r['file']}): {r['reason']}"
            for r in extraction["rejected_records"]
        ]
    lines += ["", f"Issues (details in the JSON report): {len(extraction['issues'])}", ""]
    return "\n".join(lines)


def percent(numerator: int, denominator: int) -> str:
    """Exact from the counts, truncated to two decimals: just below 100 % never shows as 100 %."""
    if denominator == 0:
        return "undefined"
    hundredths = numerator * 10_000 // denominator
    return f"{hundredths // 100}.{hundredths % 100:02d} %"


def findings_markdown(report: dict) -> str:
    findings = report["findings"]
    lines = [
        *header("Findings report", report),
        "| Type | Planted | Found | Recall |",
        "|---|---|---|---|",
    ]
    for name, r in findings["recall"].items():
        lines.append(
            f"| {name} | {r['planted']} | {r['found']} | {percent(r['found'], r['planted'])} |"
        )
    alarms = findings["false_alarms"]
    lines += [
        "",
        "False alarms (the near-miss subset is part of the count; only packs with one are listed):",
        "",
        "| Pack | Clean | False alarms | Of which near-miss |",
        "|---|---|---|---|",
    ]
    for pack, a in alarms["per_pack"].items():
        if not a["false_alarms"]:
            continue
        clean = "yes" if a["clean"] else "no"
        lines.append(f"| {pack} | {clean} | {a['false_alarms']} | {a['near_miss']} |")
    for label, key in (
        ("Clean packs", "clean_packs"),
        ("Packs with findings", "packs_with_findings"),
        ("Total", "total"),
    ):
        lines.append(f"| {label} | | {alarms[key]['false_alarms']} | {alarms[key]['near_miss']} |")
    true_positives = findings["true_positives"]
    correct_sources = true_positives - len(findings["issues"]["source_errors"])
    lines += [
        "",
        f"True positives: {true_positives}",
        f"Duplicates: {findings['duplicates']}",
        f"Source correctness: {percent(correct_sources, true_positives)} "
        f"({correct_sources} of {true_positives})",
        f"Value mismatches: {findings['value_mismatches']}",
        "",
        "Percentages are truncated, not rounded. Details in the JSON report.",
        "",
    ]
    return "\n".join(lines)
