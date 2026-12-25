from pathlib import Path

import pdfplumber
import pytest
from fastapi.testclient import TestClient

from agri_credit.api.app import create_app
from agri_credit.api.sources import Sources
from agri_credit.ingestion import ingest
from agri_credit.ingestion.store import read_only
from agri_credit.tools import rules

FORM = "application_form.pdf"
CELL = {"file": FORM, "page": 1, "table": "summary", "row": 2, "column": "value"}
SHEET = {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B11"}


@pytest.fixture(scope="module")
def opened(sets, tmp_path_factory):
    """The original set, ground truth files included, and a client over it."""
    folder, _ = sets
    db = tmp_path_factory.mktemp("sources") / "packs.sqlite"
    ingest.ingest_set(folder, db)
    ui = Path(__file__).resolve().parents[2] / "ui"
    return folder, db, TestClient(create_app(lambda: None, Sources(folder, db), ui))


def view(client, pack, source):
    return client.post("/api/source", json={"pack": pack, "source": source})


def marked_text(folder, pack, source, shown):
    """The text at the marked place, read from the document and not from the extraction."""
    if shown["kind"] == "table":
        row, column = shown["mark"]
        return shown["rows"][row]["cells"][column]
    with pdfplumber.open(folder / "packs" / pack / source["file"]) as pdf:
        return pdf.pages[source["page"] - 1].crop(shown["box"]).extract_text()


def test_the_marked_text_is_the_value_for_every_finding_of_the_set(opened):
    folder, db, client = opened
    packs, bank = read_only(db), read_only(folder / rules.BANK_RECORDS)
    findings = rules.run(packs, bank)
    packs.close()
    bank.close()
    files = set()
    for finding in findings:
        for value, source in zip(finding["values"], finding["sources"], strict=False):
            response = view(client, finding["pack"], source)
            assert response.status_code == 200, source
            text = marked_text(folder, finding["pack"], source, response.json())
            if isinstance(value, str) and "." in value:  # hectares: a sheet drops the last zero
                assert float(text) == float(value), source
            else:
                assert text == str(value), source
            files.add(source["file"])
    assert files == {
        *(FORM, "permit.pdf", "machinery_list.pdf", "balance_sheet.pdf"),
        *("parcel_list.xlsx", "animal_register.xlsx", rules.BANK_RECORDS),
    }


def test_a_source_without_a_row_marks_the_whole_table(opened):
    folder, _, client = opened
    shown = view(client, "pack-10", rules.DECLARED_LOANS).json()
    text = marked_text(folder, "pack-10", rules.DECLARED_LOANS, shown)
    assert text.startswith("Loan id") and "LN-1002" in text


def test_a_page_is_an_image(opened):
    _, _, client = opened
    page = client.get("/api/page", params={"pack": "pack-10", "file": FORM, "page": 1})
    assert page.headers["content-type"] == "image/png"
    assert page.content.startswith(b"\x89PNG")


@pytest.mark.parametrize(
    ("pack", "source"),
    [
        ("pack-10", {"file": "ground_truth.json"}),
        ("pack-10", {**CELL, "file": "../pack-11/application_form.pdf"}),
        ("../packs/pack-10", CELL),
        ("pack-99", CELL),
        ("pack-10", {**CELL, "table": "unknown"}),
        ("pack-10", {**CELL, "row": 99}),
        ("pack-10", {**CELL, "row": 0, "page": 2}),
        ("pack-10", {**CELL, "column": "item"}),
        ("pack-10", {"file": FORM}),
        ("pack-10", {**SHEET, "cell": "Z99"}),
        ("pack-10", {**SHEET, "sheet": "Other"}),
        ("pack-10", {**SHEET, "cell": 5}),
        ("pack-11", {"file": rules.BANK_RECORDS, "key": "LN-1001", "column": "loan_id"}),
        ("pack-10", {"file": rules.BANK_RECORDS, "key": "LN-1001", "column": "farm_id"}),
    ],
)
def test_anything_but_a_stored_source_of_the_pack_is_not_found(opened, pack, source):
    assert view(opened[2], pack, source).status_code == 404


@pytest.mark.parametrize(
    "params",
    [
        {"pack": "pack-10", "file": "ground_truth.json", "page": 1},
        {"pack": "pack-10", "file": "../../bank_records.sqlite", "page": 1},
        {"pack": "pack-10", "file": "parcel_list.xlsx", "page": 1},
        {"pack": "..", "file": FORM, "page": 1},
        {"pack": "pack-10", "file": FORM, "page": 0},
        {"pack": "pack-10", "file": FORM, "page": 9},
    ],
)
def test_only_pages_of_pack_documents_are_shown(opened, params):
    assert opened[2].get("/api/page", params=params).status_code == 404
