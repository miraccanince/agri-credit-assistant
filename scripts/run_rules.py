"""Run the rule checks on an ingested set; write findings with values and sources (command 2).

Usage: run_rules.py --set DIR --db PATH --out FILE

Reads PATH (written by ingest_packs.py) and the bank loans in DIR/bank_records.sqlite of each
ingested farm id only. Never reads ground truth.
"""

import argparse
import json
from pathlib import Path

from agri_credit.ingestion.store import read_only
from agri_credit.tools.rules import BANK_RECORDS, run


def main(argv: list[str] | None = None) -> list[dict]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    db, bank = read_only(args.db), read_only(args.set_folder / BANK_RECORDS)
    try:
        findings = run(db, bank)
    finally:
        db.close()
        bank.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(findings, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{args.out}: {len(findings)} findings")
    return findings


if __name__ == "__main__":
    main()
