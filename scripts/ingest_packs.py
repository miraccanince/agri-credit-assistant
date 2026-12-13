"""Extract, validate and store every pack of a generated set in a new SQLite file (command 1).

Usage: ingest_packs.py --set DIR --db PATH

DIR is a set folder such as data/generated/seed-42. PATH must not exist yet.
"""

import argparse
from pathlib import Path

from agri_credit.ingestion.ingest import ingest_set


def main(argv: list[str] | None = None) -> dict[str, int]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    counts = ingest_set(args.set_folder, args.db)
    print(f"{args.db}: {counts['ingested']} packs ingested, {counts['rejected']} rejected")
    return counts


if __name__ == "__main__":
    main()
