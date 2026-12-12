from decimal import Decimal
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from agri_credit.synthetic.excel import write_animal_register, write_parcel_list
from agri_credit.synthetic.facts import generate_farm

WRITERS = (write_parcel_list, write_animal_register)


LABEL_CELLS = {
    "parcel_list.xlsx": lambda farm: {"A1", "A2", "A4", "B4", "C4", f"A{5 + len(farm.parcels)}"},
    "animal_register.xlsx": lambda farm: {"A1", "A2", "A4", "B4", "A8"},
}


def as_stated(key, cell_value):
    """Hectares are numbers in Excel (openpyxl returns 30 for 30.00) and strings in ground truth."""
    if key.endswith("hectares"):
        return f"{Decimal(str(cell_value)):.2f}"
    return cell_value


def read_back(tmp_path, writer, farm):
    entries = writer(farm, tmp_path)
    for entry in entries:
        source = entry["source"]
        sheet = load_workbook(tmp_path / source["file"])[source["sheet"]]
        assert as_stated(entry["key"], sheet[source["cell"]].value) == entry["value"], entry["key"]
    return entries


@pytest.mark.parametrize("writer", WRITERS)
@pytest.mark.parametrize("seed", [42, 7])
def test_read_back_matches_stated_values(tmp_path, writer, seed):
    read_back(tmp_path, writer, generate_farm(seed, 7))


def test_whole_hectares_read_back_as_two_decimal_strings(tmp_path):
    farm = generate_farm(7, 7)
    assert any(parcel.hectares == parcel.hectares.to_integral_value() for parcel in farm.parcels)
    entries = read_back(tmp_path, write_parcel_list, farm)
    assert all(len(e["value"].split(".")[1]) == 2 for e in entries if e["key"].endswith("hectares"))


@pytest.mark.parametrize("writer", WRITERS)
def test_every_non_label_cell_has_a_stated_entry(tmp_path, writer):
    farm = generate_farm(42, 7)
    entries = writer(farm, tmp_path)
    name = entries[0]["source"]["file"]
    sheet = load_workbook(tmp_path / name).active
    written = {
        cell.coordinate for row in sheet.iter_rows() for cell in row if cell.value is not None
    }
    assert sorted(written - LABEL_CELLS[name](farm)) == sorted(e["source"]["cell"] for e in entries)


def test_totals_match_the_facts(tmp_path):
    farm = generate_farm(42, 7)
    parcels = {e["key"]: e["value"] for e in write_parcel_list(farm, tmp_path)}
    animals = {e["key"]: e["value"] for e in write_animal_register(farm, tmp_path)}
    assert parcels["parcel_list.total_hectares"] == f"{farm.total_hectares:.2f}"
    assert animals["animal_register.total_animals"] == farm.total_animals
    assert animals["animal_register.calves.category"] == "calves"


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
