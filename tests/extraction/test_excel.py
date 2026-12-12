import json
import shutil
from datetime import datetime, time

import pytest
from openpyxl import load_workbook

from agri_credit.extraction.excel import extract_excel, extract_parcel_list
from agri_credit.synthetic.excel import write_parcel_list
from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.packs import GROUND_TRUTH, pack_folder, write_set


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    """The seed 42 set, and a copy of it without any ground truth file."""
    original = write_set(42, tmp_path_factory.mktemp("out"))
    blind = tmp_path_factory.mktemp("blind") / "set"
    shutil.copytree(original, blind)
    for truth in blind.rglob(GROUND_TRUTH):
        truth.unlink()
    return original, blind


def by_locator(entries):
    return {json.dumps(e["source"], sort_keys=True): e["value"] for e in entries}


def test_every_excel_locator_is_extracted_with_its_value_without_ground_truth(sets):
    original, blind = sets
    for number in range(1, 21):
        truth = json.loads((pack_folder(original, number) / GROUND_TRUTH).read_text())
        expected = [e for e in truth["stated"] if e["source"]["file"].endswith(".xlsx")]

        records = extract_excel(pack_folder(blind, number))

        assert len(records) == len(by_locator(records)), "no duplicate locators"
        assert by_locator(records) == by_locator(expected), truth["pack_id"]


def test_rows_are_followed_for_any_parcel_count(tmp_path):
    farms = [generate_farm(42, number) for number in range(1, 60)]
    counts = {len(farm.parcels): farm for farm in farms}
    for count in (min(counts), max(counts)):
        folder = tmp_path / str(count)
        folder.mkdir()
        expected = write_parcel_list(counts[count], folder)
        records = extract_parcel_list(folder / "parcel_list.xlsx")
        assert by_locator(records) == by_locator(expected)
        assert sum(r["field"] == "parcel.id" for r in records) == count


def test_totals_and_hectares_are_taken_as_written(tmp_path):
    farm = generate_farm(42, 7)
    write_parcel_list(farm, tmp_path)
    path = tmp_path / "parcel_list.xlsx"
    workbook = load_workbook(path)
    sheet = workbook.active
    total_row = 5 + len(farm.parcels)
    sheet["B5"] = 30
    sheet["B6"] = 12.125
    sheet[f"B{total_row}"] = 999.5
    workbook.save(path)

    values = {r["source"]["cell"]: r["value"] for r in extract_parcel_list(path)}

    assert values["B5"] == "30.00"
    assert values["B6"] == "12.125"  # kept as written, so validation can reject it
    assert values[f"B{total_row}"] == "999.50"  # not the sum of the rows


def test_a_missing_column_is_an_error(tmp_path):
    write_parcel_list(generate_farm(42, 7), tmp_path)
    path = tmp_path / "parcel_list.xlsx"
    workbook = load_workbook(path)
    workbook.active["C4"] = "Use"
    workbook.save(path)
    with pytest.raises(ValueError, match="missing columns"):
        extract_parcel_list(path)


def test_cells_without_a_json_form_are_kept_as_iso_text(tmp_path):
    write_parcel_list(generate_farm(42, 7), tmp_path)
    path = tmp_path / "parcel_list.xlsx"
    workbook = load_workbook(path)
    workbook.active["B5"] = datetime(2026, 3, 1)
    workbook.active["C5"] = time(6, 30)
    workbook.save(path)

    records = extract_parcel_list(path)

    values = {r["source"]["cell"]: r["value"] for r in json.loads(json.dumps(records))}
    assert values["B5"] == "2026-03-01T00:00:00"
    assert values["C5"] == "06:30:00"


def test_unusual_hectare_cells_keep_their_value_and_cell(tmp_path):
    write_parcel_list(generate_farm(42, 7), tmp_path)
    path = tmp_path / "parcel_list.xlsx"
    workbook = load_workbook(path)
    workbook.active["B5"] = True
    workbook.active["B6"] = 1e30
    workbook.active["B7"] = 1e-30
    workbook.save(path)

    records = extract_parcel_list(path)

    values = {r["source"]["cell"]: r["value"] for r in json.loads(json.dumps(records))}
    assert values["B5"] is True
    assert values["B6"] == "1000000000000000000000000000000.00"
    assert values["B7"] == "1E-30"
