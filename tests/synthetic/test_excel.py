from decimal import Decimal
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from agri_credit.synthetic.excel import write_animal_register, write_parcel_list
from agri_credit.synthetic.facts import generate_farm

WRITERS = (write_parcel_list, write_animal_register)


def as_stated(cell_value, stated_value):
    """Excel stores hectares as numbers; ground truth keeps them as two-decimal strings."""
    if isinstance(cell_value, float):
        return f"{Decimal(str(cell_value)):.2f}"
    return cell_value


@pytest.mark.parametrize("writer", WRITERS)
def test_read_back_matches_stated_values(tmp_path, writer):
    entries = writer(generate_farm(42, 7), tmp_path)

    for entry in entries:
        source = entry["source"]
        sheet = load_workbook(tmp_path / source["file"])[source["sheet"]]
        assert as_stated(sheet[source["cell"]].value, entry["value"]) == entry["value"], entry[
            "key"
        ]


def test_parcel_list_totals_and_coverage(tmp_path):
    farm = generate_farm(42, 7)
    entries = {entry["key"]: entry["value"] for entry in write_parcel_list(farm, tmp_path)}

    assert entries["parcel_list.total_hectares"] == f"{farm.total_hectares:.2f}"
    assert len([key for key in entries if key.endswith(".hectares")]) == len(farm.parcels)
    sheet = load_workbook(tmp_path / "parcel_list.xlsx")["Parcels"]
    written = [
        cell.coordinate for row in sheet.iter_rows() for cell in row if cell.value is not None
    ]
    labels = {"A1", "A2", "A4", "B4", "C4", f"A{5 + len(farm.parcels)}"}
    assert sorted(set(written) - labels) == sorted(
        e["source"]["cell"] for e in write_parcel_list(farm, tmp_path)
    )


def test_animal_register_total(tmp_path):
    farm = generate_farm(42, 7)
    entries = {entry["key"]: entry["value"] for entry in write_animal_register(farm, tmp_path)}
    assert entries["animal_register.total_animals"] == farm.total_animals


@pytest.mark.parametrize("writer", WRITERS)
def test_same_seed_writes_identical_bytes(tmp_path, writer):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    entries = writer(generate_farm(42, 7), first)
    writer(generate_farm(42, 7), second)
    name = entries[0]["source"]["file"]
    assert (first / name).read_bytes() == (second / name).read_bytes()


@pytest.mark.parametrize("writer", WRITERS)
def test_files_carry_no_wall_clock_time(tmp_path, writer):
    name = writer(generate_farm(42, 7), tmp_path)[0]["source"]["file"]
    with ZipFile(tmp_path / name) as archive:
        assert {info.date_time for info in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}
        core = archive.read("docProps/core.xml").decode()
    assert core.count("2026-01-01T00:00:00Z") == 2
