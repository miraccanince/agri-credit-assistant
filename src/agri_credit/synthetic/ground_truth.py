"""ground_truth.json for one pack, in the schema of docs/design/synthetic-data.md."""

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from agri_credit.synthetic.facts import Farm

SCHEMA_VERSION = 1


def ground_truth(farm: Farm, seed: int, pack_number: int) -> dict:
    """Facts only; `stated`, `planted` and the sanctions rows are added by the document steps."""
    return {
        "schema_version": SCHEMA_VERSION,
        "seed": seed,
        "pack_id": f"pack-{pack_number:02d}",
        "farm_id": farm.farm_id,
        "facts": _facts(farm),
        "stated": [],
        "planted": [],
        "kyc": {"people": [person.name for person in farm.owners], "sanctions_rows": []},
    }


def stated(key: str, value, file: str, /, **location) -> dict:
    """One `stated` entry: a value as written to a source file, and where it is."""
    return {"key": key, "value": value, "source": {"file": file, **location}}


def write_ground_truth(data: dict, path: Path) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _facts(farm: Farm) -> dict:
    facts = asdict(farm)
    del facts["farm_id"]
    return _strings_for_decimals(facts)


def _strings_for_decimals(value):
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, dict):
        return {key: _strings_for_decimals(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_strings_for_decimals(item) for item in value]
    return value
