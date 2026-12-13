"""packs.sqlite: raw extraction output, rejections and curated rows with their sources."""

import json
import sqlite3
from pathlib import Path

from agri_credit.ingestion.entities import Row

SCHEMA = """
CREATE TABLE extracted_records (
    pack TEXT NOT NULL, seq INTEGER NOT NULL, file TEXT NOT NULL, locator TEXT NOT NULL,
    field TEXT NOT NULL, raw_value TEXT NOT NULL, PRIMARY KEY (pack, seq));
CREATE TABLE rejections (pack TEXT NOT NULL, seq INTEGER, reason TEXT NOT NULL);
CREATE TABLE packs (pack TEXT PRIMARY KEY, farm_id TEXT NOT NULL UNIQUE);
CREATE TABLE farms (
    farm_id TEXT PRIMARY KEY, register_id TEXT, business_name TEXT,
    requested_amount_eur INTEGER, stated_hectares TEXT, stated_animals INTEGER);
CREATE TABLE documents (
    farm_id TEXT NOT NULL REFERENCES farms, file TEXT NOT NULL, stated_farm_id TEXT,
    business_name TEXT, PRIMARY KEY (farm_id, file));
CREATE TABLE parcels (
    parcel_id TEXT PRIMARY KEY, farm_id TEXT NOT NULL REFERENCES farms, hectares TEXT,
    crop TEXT);
CREATE TABLE animals (
    farm_id TEXT NOT NULL REFERENCES farms, category TEXT NOT NULL, count INTEGER,
    PRIMARY KEY (farm_id, category));
CREATE TABLE permits (farm_id TEXT PRIMARY KEY REFERENCES farms, max_animals INTEGER);
CREATE TABLE machinery_items (
    farm_id TEXT NOT NULL REFERENCES farms, row INTEGER NOT NULL, item TEXT, value_eur INTEGER,
    PRIMARY KEY (farm_id, row));
CREATE TABLE balance_sheets (
    farm_id TEXT PRIMARY KEY REFERENCES farms, machinery_value_eur INTEGER);
CREATE TABLE declared_loans (
    loan_id TEXT PRIMARY KEY, farm_id TEXT NOT NULL REFERENCES farms, principal_eur INTEGER);
CREATE TABLE totals (
    farm_id TEXT NOT NULL REFERENCES farms, name TEXT NOT NULL, value,
    PRIMARY KEY (farm_id, name));
CREATE TABLE value_sources (
    entity TEXT NOT NULL, entity_key TEXT NOT NULL, field TEXT NOT NULL,
    farm_id TEXT NOT NULL REFERENCES farms, file TEXT NOT NULL, locator TEXT NOT NULL,
    PRIMARY KEY (entity, entity_key, field));
"""


def create(path: Path) -> sqlite3.Connection:
    """A new database file; an existing file is never added to."""
    if path.exists():
        raise FileExistsError(f"{path} exists; ingestion writes a fresh file")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, isolation_level=None)  # transactions are explicit
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)
    connection.execute("BEGIN")
    return connection


def read_only(path: Path) -> sqlite3.Connection:
    """Open an existing SQLite file read-only; the encoded URI keeps any path literal."""
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def locator(source: dict) -> str:
    """The source without its file, as JSON with sorted keys."""
    return json.dumps({k: v for k, v in source.items() if k != "file"}, sort_keys=True)


def add_records(db: sqlite3.Connection, pack: str, records: list[tuple[int, dict]]) -> None:
    db.executemany(
        "INSERT INTO extracted_records VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                pack,
                seq,
                r["source"]["file"],
                locator(r["source"]),
                r["field"],
                json.dumps(r["value"]),
            )
            for seq, r in records
        ],
    )


def reject(db: sqlite3.Connection, pack: str, seq: int | None, reason: str) -> None:
    db.execute("INSERT INTO rejections VALUES (?, ?, ?)", (pack, seq, reason))


def add_pack(db: sqlite3.Connection, pack: str, farm_id: str) -> str | None:
    """None when stored; the reason when the farm id belongs to an earlier pack."""
    earlier = db.execute("SELECT pack FROM packs WHERE farm_id = ?", (farm_id,)).fetchone()
    if earlier:
        return f"farm id {farm_id} already ingested from {earlier[0]}"
    db.execute("INSERT INTO packs VALUES (?, ?)", (pack, farm_id))
    return None


def add_row(db: sqlite3.Connection, row: Row, records: dict[int, dict]) -> str | None:
    """Insert one entity row and a source per value; None when stored, else the reason."""
    columns = list(row.values)
    key = json.dumps(list(row.key()))
    db.execute("SAVEPOINT entity_row")  # a refused row leaves nothing behind
    try:
        db.execute(
            f"INSERT INTO {row.table} ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            [row.values[c] for c in columns],
        )
        db.executemany(
            "INSERT INTO value_sources VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    row.table,
                    key,
                    column,
                    row.values["farm_id"],
                    records[seq]["source"]["file"],
                    locator(records[seq]["source"]),
                )
                for column, seq in row.sources.items()
            ],
        )
    except sqlite3.IntegrityError as error:
        db.execute("ROLLBACK TO entity_row")
        return f"{row.table} key {key} not stored: {error}"
    finally:
        db.execute("RELEASE entity_row")
    return None
