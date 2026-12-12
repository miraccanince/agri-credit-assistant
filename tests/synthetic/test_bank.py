import sqlite3
from contextlib import closing

import pytest

from agri_credit.synthetic.bank import BANK_RECORDS, transactions, write_bank_records
from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.pdf import application_form


@pytest.fixture
def farms():
    return [generate_farm(42, number) for number in range(1, 21)]


def query(folder, sql, *params):
    with closing(sqlite3.connect(folder / BANK_RECORDS)) as connection:
        return connection.execute(sql, params).fetchall()


def test_query_returns_exactly_the_stated_values(tmp_path, farms):
    entries = write_bank_records(42, farms, tmp_path)

    for farm in farms:
        for entry in entries[farm.farm_id]:
            source = entry["source"]
            id_column = "loan_id" if source["table"] == "loans" else "transaction_id"
            sql = f"SELECT {source['column']} FROM {source['table']} WHERE {id_column} = ?"
            assert query(tmp_path, sql, source["key"]) == [(entry["value"],)], entry["key"]
    stated_rows = sum(len(e) for e in entries.values())
    db_cells = 4 * query(tmp_path, "SELECT COUNT(*) FROM loans")[0][0]
    db_cells += 5 * query(tmp_path, "SELECT COUNT(*) FROM transactions")[0][0]
    assert stated_rows == db_cells


def test_bank_loans_are_the_farm_loans(tmp_path, farms):
    write_bank_records(42, farms, tmp_path)
    for farm in farms:
        rows = query(
            tmp_path,
            "SELECT loan_id, principal_eur, start_date FROM loans WHERE farm_id = ? ORDER BY 1",
            farm.farm_id,
        )
        assert rows == [(loan.id, loan.principal_eur, loan.start_date) for loan in farm.loans]


def test_two_farm_isolation(tmp_path):
    first, second = generate_farm(42, 1), generate_farm(42, 2)
    write_bank_records(42, [first, second], tmp_path)

    for farm, other in ((first, second), (second, first)):
        loans = {
            row[0]
            for row in query(tmp_path, "SELECT loan_id FROM loans WHERE farm_id = ?", farm.farm_id)
        }
        moves = query(tmp_path, "SELECT farm_id FROM transactions WHERE farm_id = ?", farm.farm_id)
        assert loans == {loan.id for loan in farm.loans}
        assert loans.isdisjoint(loan.id for loan in other.loans)
        assert len(moves) == len(transactions(42, farm))
        declared = {loan.id for loan in application_form(farm).declared_loans}
        assert loans - declared == set(), "no loan is undisclosed for a consistent form"


def test_same_seed_writes_identical_bytes(tmp_path, farms):
    for name in ("first", "second"):
        (tmp_path / name).mkdir()
        write_bank_records(42, farms, tmp_path / name)
    assert (tmp_path / "first" / BANK_RECORDS).read_bytes() == (
        tmp_path / "second" / BANK_RECORDS
    ).read_bytes()
