import json
import shutil
from dataclasses import replace

import pdfplumber
import pytest

from agri_credit.extraction.pdf import extract_document, extract_pdf
from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.packs import GROUND_TRUTH, pack_folder, write_set
from agri_credit.synthetic.pdf import (
    application_form,
    write_application_form,
    write_machinery_list,
)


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


def test_every_pdf_locator_is_extracted_with_its_value_without_ground_truth(sets):
    original, blind = sets
    for number in range(1, 21):
        truth = json.loads((pack_folder(original, number) / GROUND_TRUTH).read_text())
        expected = [e for e in truth["stated"] if e["source"]["file"].endswith(".pdf")]

        records = extract_pdf(pack_folder(blind, number))

        assert len(records) == len(by_locator(records)), "no duplicate locators"
        assert by_locator(records) == by_locator(expected), truth["pack_id"]


@pytest.mark.parametrize("count", [0, 1, 3, 6])
def test_declared_loans_are_extracted_for_any_row_count(tmp_path, count):
    farm = generate_farm(42, 1)
    loans = tuple(replace(farm.loans[0], id=f"LN-9{n:03d}") for n in range(count))
    form = replace(application_form(farm), declared_loans=loans)
    expected = write_application_form(farm, form, tmp_path)

    records = extract_document(tmp_path / "application_form.pdf")

    assert by_locator(records) == by_locator(expected)
    assert sum(r["field"] == "loan.id" for r in records) == count


def test_declared_loans_continue_across_pages_with_their_physical_page(tmp_path):
    farm = generate_farm(42, 1)
    loans = tuple(replace(farm.loans[0], id=f"LN-9{n:03d}") for n in range(60))
    write_application_form(farm, replace(application_form(farm), declared_loans=loans), tmp_path)
    path = tmp_path / "application_form.pdf"

    records = extract_document(path)

    ids = [r for r in records if r["field"] == "loan.id"]
    assert [r["value"] for r in ids] == [loan.id for loan in loans]
    assert [r["source"]["row"] for r in ids] == list(range(1, 61))
    with pdfplumber.open(path) as pdf:
        assert len(pdf.pages) > 1
        last = ids[-1]["source"]
        assert last["page"] == len(pdf.pages)
        assert last["column"] == "loan_id"
        assert "LN-9059" in pdf.pages[last["page"] - 1].extract_text()
        assert "LN-9059" not in pdf.pages[0].extract_text()


def test_amounts_are_integers_only_when_written_as_digits(tmp_path):
    farm = generate_farm(42, 1)
    form = replace(application_form(farm), requested_amount_eur="12,000", stated_animals=-5)
    write_application_form(farm, form, tmp_path)

    records = extract_document(tmp_path / "application_form.pdf")

    values = {r["field"]: r["value"] for r in records}
    assert values["requested_amount_eur"] == "12,000"  # kept, so validation can reject it
    assert values["stated_animals"] == -5


def test_a_missing_table_is_an_error(tmp_path):
    farm = generate_farm(42, 1)
    write_machinery_list(farm, tmp_path)
    (tmp_path / "machinery_list.pdf").rename(tmp_path / "permit.pdf")
    with pytest.raises(ValueError, match="missing tables"):
        extract_document(tmp_path / "permit.pdf")
