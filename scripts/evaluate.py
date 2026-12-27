"""Score the extraction output and rule findings of a set against its ground truth (command 3).

Usage: evaluate.py --set DIR --db PATH --findings FILE --out DIR

Writes extraction_report.json, extraction_report.md, findings_report.json and findings_report.md
to DIR.
"""

import argparse
import json
import shlex
import sys
from pathlib import Path

from agri_credit.evaluation.report import evaluation_report, write


def commands(args, argv: list[str], seed) -> list[str]:
    """The four shell commands, in order, that produce this report from its seed."""
    run = ["uv", "run", "--locked", "python"]
    out = str(args.set_folder.parent)
    count = str(sum(1 for pack in (args.set_folder / "packs").iterdir() if pack.is_dir()))
    generate = ["--seed", str(seed), "--out", out, "--count", count]
    return [
        shlex.join([*run, "scripts/generate_packs.py", *generate]),
        shlex.join(
            [*run, "scripts/ingest_packs.py", "--set", str(args.set_folder), "--db", str(args.db)]
        ),
        shlex.join(
            [
                *run,
                "scripts/run_rules.py",
                *("--set", str(args.set_folder), "--db", str(args.db), "--out", str(args.findings)),
            ]
        ),
        shlex.join([*run, "scripts/evaluate.py", *argv]),
    ]


def main(argv: list[str] | None = None) -> dict:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--findings", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"--db {args.db} does not exist")
    findings = json.loads(args.findings.read_text(encoding="utf-8"))
    report = evaluation_report(args.set_folder, args.db, findings)
    report["commands"] = commands(args, argv, report["seed"])
    for path in write(report, args.out):
        print(path)
    return report


if __name__ == "__main__":
    main()
