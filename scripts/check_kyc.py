"""Check the people behind every ingested applicant against the sanctions list.

Usage: check_kyc.py --set DIR --db PATH --out FILE

Reads the register id and business name of each application in PATH (written by ingest_packs.py),
and DIR/company_register.json and DIR/sanctions_list.csv. Never reads ground truth.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from agri_credit.ingestion.store import read_only
from agri_credit.kyc.check import OUTCOMES, check_applicant, load_register, load_sanctions


def main(argv: list[str] | None = None) -> list[dict]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    register, sanctions = load_register(args.set_folder), load_sanctions(args.set_folder)
    db = read_only(args.db)
    try:
        farms = db.execute(
            "SELECT p.pack, f.farm_id, f.register_id, f.business_name "
            "FROM packs p JOIN farms f USING (farm_id) ORDER BY p.pack"
        ).fetchall()
    finally:
        db.close()
    results = [
        {"pack": pack, "farm_id": farm_id, **check_applicant(*applicant, register, sanctions)}
        for pack, farm_id, *applicant in farms
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    counts = Counter(person["outcome"] for result in results for person in result["people"])
    summary = ", ".join(f"{counts[outcome]} {outcome}" for outcome in reversed(OUTCOMES))
    print(f"{args.out}: {counts.total()} people, {summary}")
    return results


if __name__ == "__main__":
    main()
