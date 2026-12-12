from dataclasses import replace
from decimal import Decimal

import pdfplumber
import pytest

from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.pdf import (
    application_form,
    column_id,
    write_application_form,
    write_balance_sheet,
    write_machinery_list,
    write_permit,
)

WRITERS = {
    "application_form": lambda farm, folder: write_application_form(
        farm, application_form(farm), folder
    ),
    "permit": write_permit,
    "machinery_list": write_machinery_list,
    "balance_sheet": write_balance_sheet,
}


def extracted_tables(path):
    with pdfplumber.open(path) as pdf:
        assert len(pdf.pages) == 1
        return pdf.pages[0].extract_tables()


def read_back(folder, entries):
    """Check every stated value at its page, table, row and column; tables appear in entry order."""
    file = entries[0]["source"]["file"]
    tables = extracted_tables(folder / file)
    order = list(dict.fromkeys(entry["source"]["table"] for entry in entries))
    assert len(tables) == len(order)
    for entry in entries:
        source = entry["source"]
        assert source["page"] == 1
        table = tables[order.index(source["table"])]
        columns = [column_id(header) for header in table[0]]
        cell = table[source["row"]][columns.index(source["column"])]
        assert cell == str(entry["value"]), entry["key"]


def test_machinery_table_round_trips_cell_for_cell(tmp_path):
    farm = generate_farm(42, 7)
    write_machinery_list(farm, tmp_path)

    machinery = extracted_tables(tmp_path / "machinery_list.pdf")[1]

    expected = [["Item", "Value (EUR)"]]
    expected += [[item.item, str(item.value_eur)] for item in farm.machinery]
    expected += [["Total", str(farm.machinery_total_eur)]]
    assert machinery == expected


@pytest.mark.parametrize("document", WRITERS)
@pytest.mark.parametrize("seed", [42, 7])
def test_read_back_matches_stated_values(tmp_path, document, seed):
    read_back(tmp_path, WRITERS[document](generate_farm(seed, 7), tmp_path))


def test_form_is_written_from_the_stated_values_not_the_facts(tmp_path):
    farm = generate_farm(42, 7)
    form = replace(
        application_form(farm), stated_hectares=Decimal("999.50"), declared_loans=farm.loans[:1]
    )

    entries = write_application_form(farm, form, tmp_path)

    read_back(tmp_path, entries)
    values = {entry["key"]: entry["value"] for entry in entries}
    assert values["form.stated_hectares"] == "999.50"
    assert [key for key in values if key.endswith(".id") and "declared_loans" in key] == [
        f"form.declared_loans.{farm.loans[0].id}.id"
    ]


def test_clean_form_states_the_facts():
    farm = generate_farm(42, 7)
    form = application_form(farm)
    assert form.stated_hectares == farm.total_hectares
    assert form.stated_animals == farm.total_animals
    assert form.declared_loans == farm.loans


def test_hectares_are_stated_with_two_decimals(tmp_path):
    entries = WRITERS["application_form"](generate_farm(7, 7), tmp_path)
    hectares = next(e["value"] for e in entries if e["key"] == "form.stated_hectares")
    assert isinstance(hectares, str) and len(hectares.split(".")[1]) == 2


@pytest.mark.parametrize("document", WRITERS)
def test_same_seed_writes_identical_bytes(tmp_path, document):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    name = WRITERS[document](generate_farm(42, 7), first)[0]["source"]["file"]
    WRITERS[document](generate_farm(42, 7), second)
    assert (first / name).read_bytes() == (second / name).read_bytes()


@pytest.mark.parametrize("document", WRITERS)
def test_files_carry_no_wall_clock_time(tmp_path, document):
    name = WRITERS[document](generate_farm(42, 7), tmp_path)[0]["source"]["file"]
    with pdfplumber.open(tmp_path / name) as pdf:
        assert pdf.metadata["CreationDate"].startswith("D:20000101000000")
        assert pdf.metadata["ModDate"].startswith("D:20000101000000")
