"""Score the ingested extraction output of a generated set against its ground truth (command 3).

Usage: evaluate.py --set DIR --db PATH --out DIR

Writes DIR/extraction_report.json and DIR/extraction_report.md.
"""

import argparse
import shlex
import sys
from pathlib import Path

from agri_credit.evaluation.report import extraction_report, write


def commands(args, argv: list[str], seed) -> list[str]:
    """The three shell commands, in order, that produce this report from its seed."""
    run = ["uv", "run", "--locked", "python"]
    out = str(args.set_folder.parent)
    return [
        shlex.join([*run, "scripts/generate_packs.py", "--seed", str(seed), "--out", out]),
        shlex.join(
            [*run, "scripts/ingest_packs.py", "--set", str(args.set_folder), "--db", str(args.db)]
        ),
        shlex.join([*run, "scripts/evaluate.py", *argv]),
    ]


def main(argv: list[str] | None = None) -> dict:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"--db {args.db} does not exist")
    report = extraction_report(args.set_folder, args.db)
    report["commands"] = commands(args, argv, report["seed"])
    for path in write(report, args.out):
        print(path)
    return report


if __name__ == "__main__":
    main()
