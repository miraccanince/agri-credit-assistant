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


def bank_loan_source(loan_id: str) -> dict:
    return {"file": BANK_RECORDS, "table": "loans", "key": loan_id, "column": "loan_id"}


def run(db: sqlite3.Connection, bank: sqlite3.Connection) -> list[dict]:
    """Findings of every ingested pack, sorted by pack and type."""
    findings = []
    for pack, farm_id in db.execute("SELECT pack, farm_id FROM packs ORDER BY pack").fetchall():
        for finding in pack_findings(db, bank, pack, farm_id):
            findings.append({"pack": pack, "farm_id": farm_id, **finding})
    return sorted(findings, key=lambda f: (f["pack"], f["type"]))


def pack_findings(
    db: sqlite3.Connection, bank: sqlite3.Connection, pack: str, farm_id: str
) -> list[dict]:
    def total(name: str) -> Value | None:
        return _value(db, "totals", [farm_id, name], "value")

    form_hectares = _value(db, "farms", [farm_id], "stated_hectares")
    form_animals = _value(db, "farms", [farm_id], "stated_animals")
    machinery_value = _value(db, "balance_sheets", [farm_id], "machinery_value_eur")
    permit_max = _value(db, "permits", [farm_id], "max_animals")
    parcel_total = total("parcel_list.total_hectares")
    animal_total = total("animal_register.total_animals")
    machinery_total = total("machinery_list.total_eur")

    checks = [
        (hectares, form_hectares, parcel_total),
        (machinery, machinery_total, machinery_value),
        (animal_count, form_animals, animal_total),
        (permit, animal_total, permit_max),
    ]
    results = [check(a, b) for check, a, b in checks if a is not None and b is not None]
    if declared_ids_complete(db, pack):
        results.append(loan_check(db, bank, farm_id))
    return [r for r in results if r is not None]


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


def _value(db: sqlite3.Connection, entity: str, key: list, field: str) -> Value | None:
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
