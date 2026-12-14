"""Rule checks: the inconsistency catalogue applied to curated values (command 2).

Tolerances and the boundary rule: docs/design/synthetic-data.md (inconsistency catalogue).
Inputs and output: docs/design/extraction.md (data boundary, findings). A difference equal to the
tolerance is inside it. A check whose values were not stored is not run, and the loan check is not
run when a declared loan id was rejected, as the stored declarations are then incomplete.
"""

import json
import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from agri_credit.extraction.pdf import APPLICATION_FORM
from agri_credit.ingestion.entities import KEYS

HECTARES_TOLERANCE = Decimal("0.50")
BANK_RECORDS = "bank_records.sqlite"
DECLARED_LOANS = {"file": APPLICATION_FORM, "page": 1, "table": "declared_loans"}


@dataclass(frozen=True)
class Value:
    value: object
    source: dict  # file and locator


def hectares(stated: Value, total: Value) -> dict | None:
    difference = abs(Decimal(stated.value) - Decimal(total.value))
    if difference <= HECTARES_TOLERANCE:
        return None
    return _finding("hectares", [stated, total], f"{difference:.2f}", f"{HECTARES_TOLERANCE:.2f}")


def machinery(listed: Value, balance: Value) -> dict | None:
    """Within tolerance when 100 × |L − B| ≤ B, in integer euros."""
    difference = abs(listed.value - balance.value)
    if 100 * difference <= balance.value:
        return None
    return _finding(
        "machinery", [listed, balance], difference, f"{Decimal(balance.value) / 100:.2f}"
    )


def animal_count(stated: Value, total: Value) -> dict | None:
    difference = abs(stated.value - total.value)
    if difference == 0:
        return None
    return _finding("animal_count", [stated, total], difference, 0)


def permit(total: Value, maximum: Value) -> dict | None:
    difference = total.value - maximum.value
    if difference <= 0:
        return None
    return _finding("permit", [total, maximum], difference, 0)


def undisclosed_loan(bank_ids: list[str], declared_ids: set[str]) -> dict | None:
    missing = sorted(set(bank_ids) - declared_ids)
    if not missing:
        return None
    return {
        "type": "undisclosed_loan",
        "values": missing,
        "difference": len(missing),
        "tolerance": 0,
        "sources": [*(bank_loan_source(loan_id) for loan_id in missing), DECLARED_LOANS],
    }


def bank_loan_source(loan_id: str, column: str = "loan_id") -> dict:
    return {"file": BANK_RECORDS, "table": "loans", "key": loan_id, "column": column}


# Stored inputs of the value checks: name -> (entity, key after the farm id, field).
INPUTS = {
    "farms.stated_hectares": ("farms", [], "stated_hectares"),
    "farms.stated_animals": ("farms", [], "stated_animals"),
    "balance_sheets.machinery_value_eur": ("balance_sheets", [], "machinery_value_eur"),
    "permits.max_animals": ("permits", [], "max_animals"),
    **{
        name: ("totals", [name], "value")
        for name in (
            "parcel_list.total_hectares",
            "animal_register.total_animals",
            "machinery_list.total_eur",
        )
    },
}
VALUE_CHECKS = [
    (hectares, "farms.stated_hectares", "parcel_list.total_hectares"),
    (machinery, "machinery_list.total_eur", "balance_sheets.machinery_value_eur"),
    (animal_count, "farms.stated_animals", "animal_register.total_animals"),
    (permit, "animal_register.total_animals", "permits.max_animals"),
]


def run(db: sqlite3.Connection, bank: sqlite3.Connection) -> list[dict]:
    """Findings of every ingested pack, sorted by pack and type."""
    findings = []
    for pack, farm_id in db.execute("SELECT pack, farm_id FROM packs ORDER BY pack").fetchall():
        for finding in pack_review(db, bank, pack, farm_id)["findings"]:
            findings.append({"pack": pack, "farm_id": farm_id, **finding})
    return sorted(findings, key=lambda f: (f["pack"], f["type"]))


def pack_review(db: sqlite3.Connection, bank: sqlite3.Connection, pack: str, farm_id: str) -> dict:
    """Findings of one pack, sorted by type, and each check that did not run with its reason."""
    values = {
        name: stored_value(db, entity, [farm_id, *key], field)
        for name, (entity, key, field) in INPUTS.items()
    }
    findings, skipped = [], []
    for check, *names in VALUE_CHECKS:
        absent = [name for name in names if values[name] is None]
        if absent:
            skipped.append({"check": check.__name__, "reason": f"not stored: {', '.join(absent)}"})
        else:
            findings.append(check(*(values[name] for name in names)))
    if declared_ids_complete(db, pack):
        findings.append(loan_check(db, bank, farm_id))
    else:
        skipped.append({"check": "undisclosed_loan", "reason": "a declared loan id was rejected"})
    found = sorted((f for f in findings if f is not None), key=lambda f: f["type"])
    return {"findings": found, "skipped": skipped}


def declared_ids_complete(db: sqlite3.Connection, pack: str) -> bool:
    """False when any declared loan id of the pack's form was rejected by validation."""
    rejected = db.execute(
        "SELECT 1 FROM rejections r JOIN extracted_records e USING (pack, seq) "
        "WHERE r.pack = ? AND e.file = ? AND e.field = 'loan.id'",
        (pack, APPLICATION_FORM),
    ).fetchone()
    return rejected is None


def loan_check(db: sqlite3.Connection, bank: sqlite3.Connection, farm_id: str) -> dict | None:
    bank_ids = [
        row[0]
        for row in bank.execute(
            "SELECT loan_id FROM loans WHERE farm_id = ? ORDER BY loan_id", (farm_id,)
        )
    ]
    declared = {
        row[0]
        for row in db.execute("SELECT loan_id FROM declared_loans WHERE farm_id = ?", (farm_id,))
    }
    return undisclosed_loan(bank_ids, declared)


def stored_value(db: sqlite3.Connection, entity: str, key: list, field: str) -> Value | None:
    """A curated value with its source, or None when it was not stored."""
    where = " AND ".join(f"{column} = ?" for column in KEYS[entity])
    row = db.execute(f"SELECT {field} FROM {entity} WHERE {where}", key).fetchone()
    source = db.execute(
        "SELECT file, locator FROM value_sources WHERE entity = ? AND entity_key = ? AND field = ?",
        (entity, json.dumps(key), field),
    ).fetchone()
    if row is None or row[0] is None or source is None:
        return None
    return Value(row[0], {"file": source[0], **json.loads(source[1])})


def _finding(type_: str, compared: list[Value], difference, tolerance) -> dict:
    return {
        "type": type_,
        "values": [v.value for v in compared],
        "difference": difference,
        "tolerance": tolerance,
        "sources": [v.source for v in compared],
    }
