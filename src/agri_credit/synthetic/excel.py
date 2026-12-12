"""Parcel list and animal register as Excel files, with the stated value of every written cell."""

from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl import Workbook
from openpyxl.writer.excel import ExcelWriter

from agri_credit.synthetic.facts import ANIMAL_CATEGORIES, Farm
from agri_credit.synthetic.ground_truth import stated

PARCEL_LIST = "parcel_list.xlsx"
ANIMAL_REGISTER = "animal_register.xlsx"
FIXED_PROPERTIES_TIME = datetime(2026, 1, 1)
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
FIRST_DATA_ROW = 5


def write_parcel_list(farm: Farm, folder: Path) -> list[dict]:
    sheet, entries = _new_sheet(farm, "Parcels", PARCEL_LIST, ("Parcel id", "Hectares", "Crop"))
    for row, parcel in enumerate(farm.parcels, start=FIRST_DATA_ROW):
        sheet.append((parcel.id, float(parcel.hectares), parcel.crop))
        sheet.cell(row, 2).number_format = "0.00"
        for column, field, value in (
            ("A", "id", parcel.id),
            ("B", "hectares", f"{parcel.hectares:.2f}"),
            ("C", "crop", parcel.crop),
        ):
            entries.append(
                _cell(
                    f"parcel_list.{parcel.id}.{field}",
                    value,
                    PARCEL_LIST,
                    "Parcels",
                    f"{column}{row}",
                )
            )
    total_row = FIRST_DATA_ROW + len(farm.parcels)
    sheet.append(("Total", float(farm.total_hectares)))
    sheet.cell(total_row, 2).number_format = "0.00"
    entries.append(
        _cell(
            "parcel_list.total_hectares",
            f"{farm.total_hectares:.2f}",
            PARCEL_LIST,
            "Parcels",
            f"B{total_row}",
        )
    )
    _save(sheet.parent, folder / PARCEL_LIST)
    return entries


def write_animal_register(farm: Farm, folder: Path) -> list[dict]:
    sheet, entries = _new_sheet(farm, "Animals", ANIMAL_REGISTER, ("Category", "Count"))
    for row, category in enumerate(ANIMAL_CATEGORIES, start=FIRST_DATA_ROW):
        sheet.append((category, farm.animals[category]))
        for column, field, value in (
            ("A", "category", category),
            ("B", "count", farm.animals[category]),
        ):
            entries.append(
                _cell(
                    f"animal_register.{category}.{field}",
                    value,
                    ANIMAL_REGISTER,
                    "Animals",
                    f"{column}{row}",
                )
            )
    total_row = FIRST_DATA_ROW + len(ANIMAL_CATEGORIES)
    sheet.append(("Total", farm.total_animals))
    entries.append(
        _cell(
            "animal_register.total_animals",
            farm.total_animals,
            ANIMAL_REGISTER,
            "Animals",
            f"B{total_row}",
        )
    )
    _save(sheet.parent, folder / ANIMAL_REGISTER)
    return entries


def _new_sheet(farm: Farm, title: str, file: str, headers: tuple[str, ...]):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    sheet.append(("Farm id", farm.farm_id))
    sheet.append(("Business", farm.business.name))
    sheet.append(())
    sheet.append(headers)
    prefix = file.removesuffix(".xlsx")
    entries = [
        _cell(f"{prefix}.farm_id", farm.farm_id, file, title, "B1"),
        _cell(f"{prefix}.business_name", farm.business.name, file, title, "B2"),
    ]
    return sheet, entries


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
