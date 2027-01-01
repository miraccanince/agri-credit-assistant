"""Score the KYC results of a set against its ground truth.

Usage: evaluate_kyc.py --set DIR --results FILE --out DIR

FILE is written by check_kyc.py. Writes kyc_report.json and kyc_report.md to the --out folder.
"""

import argparse
import json
from pathlib import Path

from agri_credit.evaluation.kyc import score, write
from agri_credit.evaluation.report import load_truths


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    truths = load_truths(args.set_folder)
    if not truths:
        parser.error(f"--set {args.set_folder} has no ground truth files")
    results = json.loads(args.results.read_text(encoding="utf-8"))
    report = {"seed": next(iter(truths.values()))["seed"], **score(truths, results)}
    for path in write(report, args.out):
        print(path)
    return report


if __name__ == "__main__":
    main()
