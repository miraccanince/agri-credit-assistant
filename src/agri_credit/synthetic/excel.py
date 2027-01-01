"""Parcel list and animal register as Excel files, with the stated value of every written cell."""

from datetime import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl import Workbook
from openpyxl.writer.excel import ExcelWriter

from agri_credit.synthetic.facts import ANIMAL_CATEGORIES, Farm
from agri_credit.synthetic.ground_truth import stated
from agri_credit.synthetic.templates import STANDARD, Template

PARCEL_LIST = "parcel_list.xlsx"
ANIMAL_REGISTER = "animal_register.xlsx"
FIXED_PROPERTIES_TIME = datetime(2026, 1, 1)
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
FIRST_DATA_ROW = 5


def write_parcel_list(farm: Farm, folder: Path, template: Template = STANDARD) -> list[dict]:
    rows = [
        {
            "Parcel id": (f"parcel_list.{parcel.id}.id", parcel.id),
            "Hectares": (f"parcel_list.{parcel.id}.hectares", parcel.hectares),
            "Crop": (f"parcel_list.{parcel.id}.crop", parcel.crop),
        }
        for parcel in farm.parcels
    ]
    total = {"Hectares": ("parcel_list.total_hectares", farm.total_hectares)}
    return _write(farm, folder / PARCEL_LIST, "Parcels", rows, total, template)


def write_animal_register(farm: Farm, folder: Path, template: Template = STANDARD) -> list[dict]:
    rows = [
        {
            "Category": (f"animal_register.{category}.category", category),
            "Count": (f"animal_register.{category}.count", farm.animals[category]),
        }
        for category in ANIMAL_CATEGORIES
    ]
    total = {"Count": ("animal_register.total_animals", farm.total_animals)}
    return _write(farm, folder / ANIMAL_REGISTER, "Animals", rows, total, template)


def _write(
    farm: Farm, path: Path, title: str, rows: list[dict], total: dict, template: Template
) -> list[dict]:
    """Each row is a column -> (stated key, value) mapping; the total's label stands in the first
    of the standard columns."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    prefix = path.name.removesuffix(".xlsx")
    applicant = [
        ("Farm id", f"{prefix}.farm_id", farm.farm_id),
        ("Business", f"{prefix}.business_name", farm.business.name),
    ]
    entries = []
    for label, key, value in template.ordered(applicant):
        sheet.append((template.text(label), value))
        entries.append(_cell(key, value, path.name, title, f"B{sheet.max_row}"))
    sheet.append(())
    names = list(rows[0])
    columns = template.ordered(names)
    sheet.append([template.text(column) for column in columns])
    last = {names[0]: (None, template.text("Total")), **total}
    for row, cells in enumerate([*template.ordered(rows), last], start=FIRST_DATA_ROW):
        for number, column in enumerate(columns, start=1):
            if column not in cells:
                continue
            key, value = cells[column]
            decimal = isinstance(value, Decimal)
            cell = sheet.cell(row, number, float(value) if decimal else value)
            if decimal:
                cell.number_format = "0.00"
            if key is not None:
                written = f"{value:.2f}" if decimal else value
                entries.append(_cell(key, written, path.name, title, cell.coordinate))
    _save(workbook, path)
    return entries


def _cell(key: str, value, file: str, sheet: str, cell: str) -> dict:
    return stated(key, value, file, sheet=sheet, cell=cell)


def _save(workbook: Workbook, path: Path) -> None:
    """Save without timestamps: fixed document properties and fixed zip entry times."""
    workbook.properties.created = FIXED_PROPERTIES_TIME
    workbook.properties.modified = FIXED_PROPERTIES_TIME
    buffer = BytesIO()
    ExcelWriter(workbook, ZipFile(buffer, "w", ZIP_DEFLATED)).save()
    with ZipFile(buffer) as source, ZipFile(path, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            entry = ZipInfo(info.filename, date_time=FIXED_ZIP_TIME)
            entry.compress_type = ZIP_DEFLATED
            target.writestr(entry, source.read(info))
