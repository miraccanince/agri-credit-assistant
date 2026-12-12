"""Bank records for a whole set: loans and transactions of every farm in one SQLite file."""

import random
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from agri_credit.synthetic.facts import Farm, random_date
from agri_credit.synthetic.ground_truth import stated

BANK_RECORDS = "bank_records.sqlite"

SCHEMA = """
CREATE TABLE loans (
    loan_id TEXT PRIMARY KEY,
    farm_id TEXT NOT NULL,
    principal_eur INTEGER NOT NULL,
    start_date TEXT NOT NULL
);
CREATE TABLE transactions (
    transaction_id TEXT PRIMARY KEY,
    farm_id TEXT NOT NULL,
    date TEXT NOT NULL,
    amount_eur INTEGER NOT NULL,
    description TEXT NOT NULL
);
"""
INCOME = ("Milk payment", "Crop sale", "Subsidy payment")
COSTS = ("Feed purchase", "Fertiliser", "Veterinary costs", "Machinery service", "Energy bill")
LOAN_COLUMNS = ("loan_id", "farm_id", "principal_eur", "start_date")
TRANSACTION_COLUMNS = ("transaction_id", "farm_id", "date", "amount_eur", "description")


@dataclass(frozen=True)
class Transaction:
    transaction_id: str
    farm_id: str
    date: str
    amount_eur: int
    description: str


def transactions(seed: int, farm: Farm) -> tuple[Transaction, ...]:
    """Bank-only data: no M2 check uses it, so it is not part of the farm facts."""
    rng = random.Random(f"{seed}-{farm.farm_id}-transactions")
    rows = []
    for _ in range(rng.randint(5, 12)):
        income = rng.random() < 0.4
        description = rng.choice(INCOME if income else COSTS)
        amount = rng.randrange(500, 40_000, 50)
        rows.append(
            (
                random_date(rng, date(2025, 1, 1), date(2025, 12, 31)),
                amount if income else -amount,
                description,
            )
        )
    pack_number = int(farm.farm_id.removeprefix("F-"))
    return tuple(
        Transaction(f"TX-{pack_number:03d}{number:03d}", farm.farm_id, day, amount, description)
        for number, (day, amount, description) in enumerate(sorted(rows), start=1)
    )


def write_bank_records(seed: int, farms: list[Farm], folder: Path) -> dict[str, list[dict]]:
    """Write all farms' loans and transactions; return each farm's `stated` entries by farm id."""
    loans = sorted(
        (loan.id, farm.farm_id, loan.principal_eur, loan.start_date)
        for farm in farms
        for loan in farm.loans
    )
    moves = sorted(
        (t.transaction_id, t.farm_id, t.date, t.amount_eur, t.description)
        for farm in farms
        for t in transactions(seed, farm)
    )
    path = folder / BANK_RECORDS
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SCHEMA)
        connection.executemany("INSERT INTO loans VALUES (?, ?, ?, ?)", loans)
        connection.executemany("INSERT INTO transactions VALUES (?, ?, ?, ?, ?)", moves)
        connection.commit()

    entries: dict[str, list[dict]] = {farm.farm_id: [] for farm in farms}
    for table, columns, rows in (
        ("loans", LOAN_COLUMNS, loans),
        ("transactions", TRANSACTION_COLUMNS, moves),
    ):
        for row in rows:
            key, farm_id = row[0], row[1]
            entries[farm_id] += [
                stated(
                    f"bank.{table}.{key}.{column}",
                    value,
                    BANK_RECORDS,
                    table=table,
                    key=key,
                    column=column,
                )
                for column, value in zip(columns, row, strict=True)
            ]
    return entries
