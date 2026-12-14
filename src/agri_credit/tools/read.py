"""Read tools of the assistant: applicants, stored values, bank loans and the review, with sources.

Contract: docs/design/assistant.md (tools, farm binding). Every tool except `resolve_applicant`
takes the farm id as its own argument, filled by the caller from the bound applicant. A tool
returns `rows`, each with its sources, and reports a value that is not stored under `missing`
(the review under `skipped`), never as an empty success.
"""

import json
import re
import sqlite3
from dataclasses import dataclass

from agri_credit.extraction.pdf import APPLICATION_FORM
from agri_credit.ingestion.entities import FARM_COLUMNS, ROW_COLUMNS, TOTAL_NAMES
from agri_credit.tools.rules import bank_loan_source, pack_review, stored_value

FACT_FIELDS = (
    "business_name",
    "register_id",
    "requested_amount_eur",
    "stated_hectares",
    "stated_animals",
)
ENTITIES = ("parcels", "animals", "machinery_items", "declared_loans", "totals")
ID_PATTERN = re.compile(r"(?<![\w-])(?:pack|F)-\d+(?![\w-])", re.IGNORECASE)
BANK_COLUMNS = ("loan_id", "principal_eur", "start_date")

# Extracted fields whose rejection leaves a value of an entity missing: (file or None, field).
_EXTRACTED = {
    "farms": {(APPLICATION_FORM, name) for name in FARM_COLUMNS},
    "totals": set(TOTAL_NAMES),
    **{
        entity: {(None, name) for name, (table, _) in ROW_COLUMNS.items() if table == entity}
        for entity in ENTITIES
        if entity != "totals"
    },
}


@dataclass(frozen=True)
class Applicant:
    farm_id: str
    pack: str
    business_name: str | None


@dataclass(frozen=True)
class Mention:
    """Applicant words in a message: no farm is unknown, several are a shared business name."""

    text: str
    start: int
    end: int
    farms: tuple[Applicant, ...]


def resolve_applicant(db: sqlite3.Connection, message: str) -> list[Mention]:
    """The applicant mentions of a message in reading order, each with the farms it names.

    A mention is a pack label or farm id pattern, or a full stored business name, matched
    case-insensitively as whole words; longer names first, so a name inside another is not
    counted twice.
    """
    applicants = [
        Applicant(*row)
        for row in db.execute(
            "SELECT p.farm_id, p.pack, f.business_name FROM packs p "
            "LEFT JOIN farms f USING (farm_id) ORDER BY p.pack"
        )
    ]
    by_name: dict[str, list[Applicant]] = {}
    for applicant in applicants:
        if applicant.business_name:
            by_name.setdefault(applicant.business_name.lower(), []).append(applicant)

    mentions, text = [], message
    for name in sorted(by_name, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(text):
            mentions.append(Mention(match.group(), *match.span(), tuple(by_name[name])))
        text = pattern.sub(lambda m: " " * len(m.group()), text)  # keeps positions
    for match in ID_PATTERN.finditer(text):
        word = match.group().lower()
        farms = tuple(a for a in applicants if word in (a.pack.lower(), a.farm_id.lower()))
        mentions.append(Mention(match.group(), *match.span(), farms))
    return sorted(mentions, key=lambda m: m.start)


def farm_facts(db: sqlite3.Connection, farm_id: str) -> dict:
    """The application form values of the farm."""
    rows, absent = [], []
    for field in FACT_FIELDS:
        value = stored_value(db, "farms", [farm_id], field)
        if value is None:
            absent.append(field)
        else:
            rows.append(_value_row("farms", [farm_id], field, value))
    expected = [(APPLICATION_FORM, name) for name, c in FARM_COLUMNS.items() if c in absent]
    return {"rows": rows, "missing": _missing(db, farm_id, "farms", expected)}


def list_values(db: sqlite3.Connection, farm_id: str, entity: str) -> dict:
    """One row per stored value of an entity of the farm, its rejected values and, for
    totals, each expected total that was not extracted."""
    if entity not in ENTITIES:
        raise ValueError(f"unknown entity {entity!r}; expected one of {', '.join(ENTITIES)}")
    rows = []
    for key, field in db.execute(
        "SELECT entity_key, field FROM value_sources WHERE entity = ? AND farm_id = ? "
        "ORDER BY rowid",
        (entity, farm_id),
    ).fetchall():
        key = json.loads(key)
        rows.append(_value_row(entity, key, field, stored_value(db, entity, key, field)))
    absent = []
    if entity == "totals":
        stored = {row["data"]["key"][1] for row in rows}
        absent = [extracted for extracted, name in TOTAL_NAMES.items() if name not in stored]
    return {"rows": rows, "missing": _missing(db, farm_id, entity, absent)}


def bank_loans(bank: sqlite3.Connection, farm_id: str) -> dict:
    """The bank loans of the farm, one row per loan with a source per column."""
    rows = []
    for values in bank.execute(
        f"SELECT {', '.join(BANK_COLUMNS)} FROM loans WHERE farm_id = ? ORDER BY loan_id",
        (farm_id,),
    ).fetchall():
        loan = dict(zip(BANK_COLUMNS, values, strict=True))
        sources = [bank_loan_source(loan["loan_id"], column) for column in BANK_COLUMNS]
        rows.append({"kind": "loan", "data": loan, "sources": sources})
    return {"rows": rows, "missing": []}


def review(db: sqlite3.Connection, bank: sqlite3.Connection, farm_id: str) -> dict:
    """The rule findings of the farm, as `run_rules.py` gives them, and the completeness."""
    result = pack_review(db, bank, _pack(db, farm_id), farm_id)
    rows = [
        {
            "kind": "finding",
            "data": {k: f[k] for k in ("type", "values", "difference", "tolerance")},
            "sources": f["sources"],
        }
        for f in result["findings"]
    ]
    completeness = "partial" if result["skipped"] else "complete"
    return {"rows": rows, "completeness": completeness, "skipped": result["skipped"]}


def _value_row(entity: str, key: list, field: str, value) -> dict:
    data = {"entity": entity, "key": key, "field": field, "value": value.value}
    return {"kind": "value", "data": data, "sources": [value.source]}


def _missing(
    db: sqlite3.Connection, farm_id: str, entity: str, absent: list[tuple[str, str]]
) -> list[dict]:
    """Rejected values of the entity with their reason and source, then each `absent`
    `(file, field)` that was not rejected, as not extracted."""
    extracted = _EXTRACTED[entity]
    missing, rejected = [], set()
    for field, file, locator, reason in db.execute(
        "SELECT e.field, e.file, e.locator, r.reason FROM rejections r "
        "JOIN extracted_records e USING (pack, seq) WHERE r.pack = ? ORDER BY e.seq",
        (_pack(db, farm_id),),
    ):
        if (file, field) in extracted or (None, field) in extracted:
            source = {"file": file, **json.loads(locator)}
            missing.append({"field": field, "reason": reason, "source": source})
            rejected.add((file, field))
    missing += [
        {"field": field, "reason": "not extracted", "file": file}
        for file, field in absent
        if (file, field) not in rejected
    ]
    return missing


def _pack(db: sqlite3.Connection, farm_id: str) -> str:
    row = db.execute("SELECT pack FROM packs WHERE farm_id = ?", (farm_id,)).fetchone()
    if row is None:  # the caller binds only resolved farms
        raise LookupError(f"farm id {farm_id} is not ingested")
    return row[0]
