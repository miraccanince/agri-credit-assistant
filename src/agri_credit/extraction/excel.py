"""Parcel list and animal register: records with sheet and cell, found by layout.

The header row is found by its labels, in any order and also by other words for them
(`labels.py`). Data rows are read until the Total row, and totals are taken as written. Unknown
columns are ignored.
"""

from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from agri_credit.extraction import record
from agri_credit.extraction.labels import standard

PARCEL_LIST = "parcel_list.xlsx"
ANIMAL_REGISTER = "animal_register.xlsx"
APPLICANT_LABELS = {"Farm id": "farm_id", "Business": "business_name"}
PARCEL_COLUMNS = {"Parcel id": "parcel.id", "Hectares": "parcel.hectares", "Crop": "parcel.crop"}
ANIMAL_COLUMNS = {"Category": "animal.category", "Count": "animal.count"}
TOTAL_LABEL = "Total"


def extract_excel(folder: Path) -> list[dict]:
    """Both Excel documents of one pack, in file order."""
    return extract_parcel_list(folder / PARCEL_LIST) + extract_animal_register(
        folder / ANIMAL_REGISTER
    )


def extract_parcel_list(path: Path) -> list[dict]:
    return _extract(path, PARCEL_COLUMNS, total_field="total_hectares", total_column="Hectares")


def extract_animal_register(path: Path) -> list[dict]:
    return _extract(path, ANIMAL_COLUMNS, total_field="total_animals", total_column="Count")


def _extract(path: Path, columns: dict[str, str], total_field: str, total_column: str) -> list:
    try:
        sheet = load_workbook(path).active
    except (BadZipFile, InvalidFileException) as error:
        raise ValueError(f"{path.name}: not a readable workbook ({error})") from error
    records = []

    def add(field, cell):
        records.append(
            record(
                field, _value(field, cell.value), path.name, sheet=sheet.title, cell=cell.coordinate
            )
        )

    first = next(iter(columns))  # the column that also holds the Total label
    column_of = None
    for row in sheet.iter_rows():
        if column_of is None:
            label, texts = standard(row[0].value), [standard(cell.value) for cell in row]
            if label in APPLICANT_LABELS and len(row) > 1:
                add(APPLICANT_LABELS[label], row[1])
            elif first in texts:
                column_of = {text: i for i, text in enumerate(texts) if text in columns}
                missing = set(columns) - set(column_of)
                if missing:
                    raise ValueError(f"{path.name}: missing columns {sorted(missing)}")
            continue
        if standard(row[column_of[first]].value) == TOTAL_LABEL:
            add(total_field, row[column_of[total_column]])
            return records
        if all(cell.value is None for cell in row):
            continue
        for header, field in columns.items():
            add(field, row[column_of[header]])
    raise ValueError(f"{path.name}: no header row or no {TOTAL_LABEL} row")


def _value(field: str, value):
    """A JSON-compatible value as written; validation, not extraction, rejects wrong types.

    Numeric hectares become two-decimal strings; a value with more decimals is kept as written.
    Cell types without a JSON form (dates, times) become ISO text.
    """
    numeric = isinstance(value, int | float) and not isinstance(value, bool)
    if field.endswith("hectares") and numeric:
        return _hectares(value)
    if value is None or isinstance(value, str | int | float):
        return value
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _hectares(value: int | float) -> str:
    """Pad to two decimals only when that keeps the value exact; never round."""
    exact = Decimal(str(value))
    if exact.is_finite() and exact.as_tuple().exponent >= -2:
        return f"{exact:.2f}"
    return str(exact)
