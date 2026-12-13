import json
import shutil
import sqlite3
from dataclasses import replace

import pytest
from ingest_packs import main
from openpyxl import load_workbook

from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.packs import GROUND_TRUTH, pack_folder
from agri_credit.synthetic.pdf import application_form, write_application_form

TABLES = (
    "extracted_records",
    "rejections",
    "packs",
    "farms",
    "documents",
    "parcels",
    "animals",
    "permits",
    "machinery_items",
    "balance_sheets",
    "declared_loans",
    "totals",
    "value_sources",
)
# Columns that come from the pack or the layout, not from an extracted value.
NO_SOURCE = {"farm_id", "file", "row", "name"}


@pytest.fixture(scope="module")
def db(sets, tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "results" / "packs.sqlite"  # folder is created
    main(["--set", str(sets[1]), "--db", str(path)])
    return sqlite3.connect(path)


def dump(connection):
    return {t: connection.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall() for t in TABLES}


def count(db, sql, *args):
    return db.execute(sql, args).fetchone()[0]


def test_seed_42_gives_one_farm_per_pack_with_its_relationships(sets, db):
    original, _ = sets
    assert count(db, "SELECT COUNT(*) FROM rejections") == 0
    for number in range(1, 21):
        truth = json.loads((pack_folder(original, number) / GROUND_TRUTH).read_text())
        keys = [entry["key"] for entry in truth["stated"]]
        farm_id = truth["farm_id"]

        assert db.execute(
            "SELECT farm_id FROM packs WHERE pack = ?", (truth["pack_id"],)
        ).fetchone()
        assert count(db, "SELECT COUNT(*) FROM packs WHERE farm_id = ?", farm_id) == 1
        expected = {
            "farms": 1,
            "documents": 6,
            "permits": 1,
            "balance_sheets": 1,
            "totals": 3,
            "parcels": sum(k.startswith("parcel_list.P-") and k.endswith(".id") for k in keys),
            "animals": len(truth["facts"]["animals"]),
            "machinery_items": sum(k.endswith(".item") for k in keys),
            "declared_loans": sum(k.startswith("form.declared_loans.") for k in keys) // 2,
        }
        for table, rows in expected.items():
            sql = f"SELECT COUNT(*) FROM {table} WHERE farm_id = ?"
            assert count(db, sql, farm_id) == rows, (farm_id, table)


def test_every_stored_value_has_a_complete_source(db):
    sources = db.execute("SELECT * FROM value_sources").fetchall()
    assert sources and all(all(v not in (None, "") for v in row) for row in sources)
    for *_, locator in sources:
        assert set(json.loads(locator)) in ({"page", "table", "row", "column"}, {"sheet", "cell"})

    sourced = {(entity, key, field) for entity, key, field, *_ in sources}
    for table, keys in [
        ("farms", ("farm_id",)),
        ("documents", ("farm_id", "file")),
        ("parcels", ("parcel_id",)),
        ("animals", ("farm_id", "category")),
        ("permits", ("farm_id",)),
        ("machinery_items", ("farm_id", "row")),
        ("balance_sheets", ("farm_id",)),
        ("declared_loans", ("loan_id",)),
        ("totals", ("farm_id", "name")),
    ]:
        cursor = db.execute(f"SELECT * FROM {table}")
        columns = [d[0] for d in cursor.description]
        for values in cursor:
            row = dict(zip(columns, values, strict=True))
            key = json.dumps([row[k] for k in keys])
            for column, value in row.items():
                if value is not None and (column not in NO_SOURCE or table == "farms"):
                    assert (table, key, column) in sourced, (table, key, column)


def test_a_rerun_into_a_fresh_file_gives_identical_rows(sets, db, tmp_path):
    again = tmp_path / "again.sqlite"
    main(["--set", str(sets[1]), "--db", str(again)])
    assert dump(sqlite3.connect(again)) == dump(db)


def test_an_existing_database_is_never_added_to(sets, tmp_path):
    path = tmp_path / "packs.sqlite"
    path.write_bytes(b"")
    with pytest.raises(FileExistsError):
        main(["--set", str(sets[1]), "--db", str(path)])


@pytest.fixture
def one_pack(sets, tmp_path):
    """A set with only pack-07, to change one document."""
    folder = tmp_path / "set"
    shutil.copytree(pack_folder(sets[1], 7), folder / "packs" / "pack-07")
    return folder


def edit_parcel_list(folder, cell, value):
    path = folder / "packs" / "pack-07" / "parcel_list.xlsx"
    workbook = load_workbook(path)
    workbook.active[cell] = value
    workbook.save(path)


def ingest(folder, tmp_path):
    path = tmp_path / "packs.sqlite"
    main(["--set", str(folder), "--db", str(path)])
    return sqlite3.connect(path)


def test_an_invalid_value_is_rejected_with_its_record_and_kept_out(one_pack, tmp_path):
    edit_parcel_list(one_pack, "B5", 12.125)

    db = ingest(one_pack, tmp_path)

    seq, reason = db.execute("SELECT seq, reason FROM rejections").fetchone()
    assert "two decimals" in reason and "'12.125'" in reason
    record = db.execute("SELECT locator FROM extracted_records WHERE seq = ?", (seq,)).fetchone()
    assert json.loads(record[0]) == {"sheet": "Parcels", "cell": "B5"}
    parcel = db.execute("SELECT parcel_id, hectares FROM parcels ORDER BY parcel_id").fetchone()
    assert parcel[1] is None
    sourced = "SELECT COUNT(*) FROM value_sources WHERE entity = 'parcels' AND field = 'hectares'"
    assert count(db, sourced) == count(db, "SELECT COUNT(*) FROM parcels") - 1


def test_a_farm_id_mismatch_rejects_the_pack_but_keeps_its_records(one_pack, tmp_path):
    edit_parcel_list(one_pack, "B1", "F-999")

    db = ingest(one_pack, tmp_path)

    rejections = db.execute("SELECT pack, seq, reason FROM rejections").fetchall()
    assert len(rejections) == 1
    pack, seq, reason = rejections[0]
    assert (pack, seq) == ("pack-07", None)
    assert "parcel_list.xlsx: farm id ['F-999'] does not match F-007" in reason
    assert count(db, "SELECT COUNT(*) FROM packs") == 0
    assert count(db, "SELECT COUNT(*) FROM farms") == 0
    assert count(db, "SELECT COUNT(*) FROM extracted_records") > 0


@pytest.fixture
def two_packs(sets, tmp_path):
    """A set with pack-01 and pack-02, to break pack-01 and check pack-02 still goes in."""
    folder = tmp_path / "set"
    for number in (1, 2):
        shutil.copytree(pack_folder(sets[1], number), pack_folder(folder, number))
    return folder


def test_an_unreadable_document_rejects_its_pack_and_the_batch_goes_on(two_packs, tmp_path):
    (pack_folder(two_packs, 1) / "animal_register.xlsx").write_bytes(b"not a workbook")

    db = ingest(two_packs, tmp_path)

    rejections = db.execute("SELECT pack, seq, reason FROM rejections").fetchall()
    assert len(rejections) == 1
    pack, seq, reason = rejections[0]
    assert (pack, seq) == ("pack-01", None)
    assert reason.startswith("animal_register.xlsx: not a readable workbook")
    files = "SELECT DISTINCT file FROM extracted_records WHERE pack = 'pack-01'"
    assert {f for (f,) in db.execute(files)} == {
        "application_form.pdf",
        "permit.pdf",
        "machinery_list.pdf",
        "balance_sheet.pdf",
        "parcel_list.xlsx",
    }
    assert db.execute("SELECT pack FROM packs").fetchall() == [("pack-02",)]


def test_an_integer_too_large_for_sqlite_is_rejected_and_the_batch_goes_on(two_packs, tmp_path):
    farm = generate_farm(42, 1)
    form = replace(application_form(farm), stated_animals=10**19)
    write_application_form(farm, form, pack_folder(two_packs, 1))

    db = ingest(two_packs, tmp_path)

    seq, reason = db.execute("SELECT seq, reason FROM rejections").fetchone()
    assert reason.startswith("stated_animals: expected a non-negative integer up to")
    raw = "SELECT locator, raw_value FROM extracted_records WHERE pack = 'pack-01' AND seq = ?"
    locator, raw_value = db.execute(raw, (seq,)).fetchone()
    assert json.loads(raw_value) == 10**19
    assert json.loads(locator) == {"page": 1, "table": "summary", "row": 3, "column": "value"}
    assert db.execute("SELECT stated_animals FROM farms WHERE farm_id = 'F-001'").fetchone() == (
        None,
    )
    assert count(db, "SELECT COUNT(*) FROM packs") == 2
