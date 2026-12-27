import csv
import json
import sqlite3
from contextlib import closing
from decimal import Decimal

import pdfplumber
import pytest
from openpyxl import load_workbook

from agri_credit.synthetic.packs import GROUND_TRUTH, pack_folder, write_set
from agri_credit.synthetic.pdf import column_id
from agri_credit.synthetic.planting import FINDING, NEAR_MISS

SEED = 42


@pytest.fixture(scope="module")
def set_path(tmp_path_factory):
    return write_set(SEED, tmp_path_factory.mktemp("out"))


@pytest.fixture(scope="module")
def truths(set_path):
    return [
        json.loads((pack_folder(set_path, number) / GROUND_TRUTH).read_text())
        for number in range(1, 21)
    ]


def read_file_values(set_path, pack_path, entries):
    """The value at each entry's location, read from the file, in the stated value's form."""
    values = []
    tables = {}
    for entry in entries:
        source = entry["source"]
        file = source["file"]
        suffix = file.rsplit(".", 1)[1]
        if suffix == "pdf":
            if file not in tables:
                with pdfplumber.open(pack_path / file) as pdf:
                    order = [e["source"]["table"] for e in entries if e["source"]["file"] == file]
                    names = list(dict.fromkeys(order))
                    tables[file] = dict(zip(names, pdf.pages[0].extract_tables(), strict=True))
            table = tables[file][source["table"]]
            cell = table[source["row"]][[column_id(h) for h in table[0]].index(source["column"])]
            values.append(cell if isinstance(entry["value"], str) else int(cell))
        elif suffix == "xlsx":
            cell = load_workbook(pack_path / file)[source["sheet"]][source["cell"]].value
            hectares = entry["key"].endswith("hectares")
            values.append(f"{Decimal(str(cell)):.2f}" if hectares else cell)
        elif suffix == "sqlite":
            id_column = "loan_id" if source["table"] == "loans" else "transaction_id"
            sql = f"SELECT {source['column']} FROM {source['table']} WHERE {id_column} = ?"
            with closing(sqlite3.connect(set_path / file)) as connection:
                values.append(connection.execute(sql, (source["key"],)).fetchone()[0])
        elif suffix == "json":
            records = json.loads((set_path / file).read_text())["records"]
            value = next(r for r in records if r["register_id"] == source["record"])
            for part in source["field"].split("."):
                value = value[int(part)] if part.isdigit() else value[part]
            values.append(value)
        else:
            with (set_path / file).open(encoding="utf-8", newline="") as handle:
                row = next(r for r in csv.DictReader(handle) if r["entry_id"] == source["row"])
            values.append(row[source["column"]])
    return values


def detected(stated):
    """The five M2 checks, applied to stated values, with the boundary rule of the design."""
    found = set()
    form_ha = Decimal(stated["form.stated_hectares"])
    if abs(form_ha - Decimal(stated["parcel_list.total_hectares"])) > Decimal("0.50"):
        found.add("hectares")
    total, value = stated["machinery_list.total_eur"], stated["balance_sheet.machinery_value_eur"]
    if (value == 0 and total != 0) or 100 * abs(total - value) > value:
        found.add("machinery")
    if stated["form.stated_animals"] != stated["animal_register.total_animals"]:
        found.add("animal_count")
    if stated["animal_register.total_animals"] > stated["permit.max_animals"]:
        found.add("permit")
    bank = {v for k, v in stated.items() if k.startswith("bank.loans.") and k.endswith(".loan_id")}
    declared = {v for k, v in stated.items() if k.startswith("form.declared_loans.")}
    if bank - declared:
        found.add("undisclosed_loan")
    return found


def test_every_stated_value_is_in_its_file(set_path, truths):
    for number, truth in enumerate(truths, start=1):
        entries = truth["stated"]
        values = read_file_values(set_path, pack_folder(set_path, number), entries)
        for entry, value in zip(entries, values, strict=True):
            assert value == entry["value"], (truth["pack_id"], entry["key"])


def test_detected_findings_are_exactly_the_planted_findings(truths):
    """Clean packs show nothing; a planted type never triggers another type."""
    for truth in truths:
        stated = {entry["key"]: entry["value"] for entry in truth["stated"]}
        planted = {p["type"] for p in truth["planted"] if p["kind"] == FINDING}
        assert detected(stated) == planted, truth["pack_id"]


def test_planted_values_and_differences_match_the_files(truths):
    for truth in truths:
        stated = {entry["key"]: entry["value"] for entry in truth["stated"]}
        for record in truth["planted"]:
            assert [stated[key] for key in record["compared"]] == record["values"]
            if record["type"] == "undisclosed_loan":
                declared = {k for k in stated if k.startswith("form.declared_loans.")}
                assert f"form.declared_loans.{record['values'][0]}.id" not in declared
                assert record["difference"] == 1
                continue
            first, second = (Decimal(str(value)) for value in record["values"])
            assert abs(first - second) == Decimal(str(record["difference"])), truth["pack_id"]
            inside = Decimal(str(record["difference"])) <= Decimal(str(record["tolerance"]))
            if record["type"] == "permit":
                assert first - second == Decimal(record["difference"])  # register above max
            assert inside == (record["kind"] == NEAR_MISS), (truth["pack_id"], record["type"])
            if record["kind"] == NEAR_MISS and record["type"] != "permit":
                assert record["difference"] not in (0, "0.00")


def test_boundary_near_misses_are_in_the_set(truths):
    near = [p for t in truths for p in t["planted"] if p["kind"] == NEAR_MISS]
    assert any(p["type"] == "hectares" and p["difference"] == "0.50" for p in near)
    assert any(p["type"] == "machinery" and 100 * p["difference"] == p["values"][1] for p in near)
    assert any(p["type"] == "permit" and p["values"][0] == p["values"][1] for p in near)


def test_facts_keep_the_true_values(truths):
    for truth in truths:
        facts = truth["facts"]
        machinery_total = sum(item["value_eur"] for item in facts["machinery"])
        assert facts["balance_sheet"]["machinery_value_eur"] == machinery_total
        assert facts["permit_max_animals"] >= sum(facts["animals"].values())
        bank = {k.split(".")[2] for k in (e["key"] for e in truth["stated"]) if ".loans." in k}
        assert bank == {loan["id"] for loan in facts["loans"]}


def test_a_pack_that_cannot_be_removed_stops_the_run(tmp_path):
    old = pack_folder(tmp_path / f"seed-{SEED}", 21)
    old.mkdir(parents=True)
    (old / GROUND_TRUTH).write_text("{}")
    old.chmod(0o500)  # its files cannot be deleted
    try:
        with pytest.raises(PermissionError):
            write_set(SEED, tmp_path)
    finally:
        old.chmod(0o700)
