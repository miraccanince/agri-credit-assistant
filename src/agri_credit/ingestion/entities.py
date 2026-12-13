"""Curated rows of one pack: validated records mapped to entity tables, each value with its record.

Every row carries the pack's `farm_id`. Values that share a table row in a document (a parcel, a
loan, a machinery item, an animal category) form one entity row.
"""

import re
from dataclasses import dataclass, field

from agri_credit.extraction.excel import ANIMAL_REGISTER, PARCEL_LIST
from agri_credit.extraction.pdf import APPLICATION_FORM, BALANCE_SHEET, MACHINERY_LIST, PERMIT

KEYS = {
    "farms": ("farm_id",),
    "documents": ("farm_id", "file"),
    "parcels": ("parcel_id",),
    "animals": ("farm_id", "category"),
    "permits": ("farm_id",),
    "machinery_items": ("farm_id", "row"),
    "balance_sheets": ("farm_id",),
    "declared_loans": ("loan_id",),
    "totals": ("farm_id", "name"),
}
DOCUMENT_COLUMNS = {"farm_id": "stated_farm_id", "business_name": "business_name"}
FARM_COLUMNS = {
    "farm_id": "farm_id",
    "register_id": "register_id",
    "business_name": "business_name",
    "requested_amount_eur": "requested_amount_eur",
    "stated_hectares": "stated_hectares",
    "stated_animals": "stated_animals",
}
SINGLE_COLUMNS = {
    (PERMIT, "max_animals"): ("permits", "max_animals"),
    (BALANCE_SHEET, "machinery_value_eur"): ("balance_sheets", "machinery_value_eur"),
}
TOTAL_NAMES = {
    (MACHINERY_LIST, "total_eur"): "machinery_list.total_eur",
    (PARCEL_LIST, "total_hectares"): "parcel_list.total_hectares",
    (ANIMAL_REGISTER, "total_animals"): "animal_register.total_animals",
}
ROW_COLUMNS = {
    "parcel.id": ("parcels", "parcel_id"),
    "parcel.hectares": ("parcels", "hectares"),
    "parcel.crop": ("parcels", "crop"),
    "animal.category": ("animals", "category"),
    "animal.count": ("animals", "count"),
    "machinery.item": ("machinery_items", "item"),
    "machinery.value_eur": ("machinery_items", "value_eur"),
    "loan.id": ("declared_loans", "loan_id"),
    "loan.principal_eur": ("declared_loans", "principal_eur"),
}


@dataclass
class Row:
    table: str
    values: dict[str, object]
    sources: dict[str, int] = field(default_factory=dict)  # column -> seq of its record

    def key(self) -> tuple:
        return tuple(self.values.get(column) for column in KEYS[self.table])


def entity_rows(farm_id: str, records: list[tuple[int, dict]]) -> tuple[list[Row], list]:
    """Rows for validated `(seq, record)` pairs, and `(seq, reason)` for records left out."""
    rows: dict[tuple, Row] = {}
    rejected = []

    def row(row_id: tuple, table: str, **preset) -> Row:
        return rows.setdefault(row_id, Row(table, {"farm_id": farm_id, **preset}))

    def put(target: Row, column: str, seq: int, value) -> None:
        if column in target.sources:
            rejected.append((seq, f"second value for {target.table}.{column}"))
            return
        target.values[column] = value
        target.sources[column] = seq

    for seq, rec in records:
        file, name, value = rec["source"]["file"], rec["field"], rec["value"]
        if name in DOCUMENT_COLUMNS:
            put(
                row(("documents", file), "documents", file=file), DOCUMENT_COLUMNS[name], seq, value
            )
        if file == APPLICATION_FORM and name in FARM_COLUMNS:
            put(row(("farms",), "farms"), FARM_COLUMNS[name], seq, value)
        if (file, name) in SINGLE_COLUMNS:
            table, column = SINGLE_COLUMNS[file, name]
            put(row((table,), table), column, seq, value)
        elif (file, name) in TOTAL_NAMES:
            total = TOTAL_NAMES[file, name]
            put(row(("totals", total), "totals", name=total), "value", seq, value)
        elif name in ROW_COLUMNS:
            table, column = ROW_COLUMNS[name]
            number = _row_number(rec["source"])
            preset = {"row": number} if table == "machinery_items" else {}
            put(row((table, file, number), table, **preset), column, seq, value)

    complete = []
    for candidate in rows.values():
        missing = [c for c in KEYS[candidate.table] if candidate.values.get(c) is None]
        if missing:
            reason = f"{candidate.table} row has no valid {', '.join(missing)}"
            rejected += [(seq, reason) for seq in candidate.sources.values()]
        else:
            complete.append(candidate)
    complete.sort(key=lambda r: r.table != "farms")  # the farm before rows that reference it
    return complete, sorted(rejected)


def _row_number(source: dict) -> int:
    """The table row of a PDF value, or the sheet row of an Excel cell."""
    if "cell" in source:
        return int(re.sub(r"\D", "", source["cell"]))
    return source["row"]
