"""Command 1: extract every pack of a set, validate, and store raw and curated rows.

Reads only the pack documents; never `ground_truth.json` or the shared files.
"""

import sqlite3
from pathlib import Path

from agri_credit.extraction import excel, pdf
from agri_credit.ingestion import store
from agri_credit.ingestion.entities import entity_rows
from agri_credit.ingestion.validation import rejection

EXTRACTORS = {
    **{name: pdf.extract_document for name in pdf.TABLES_OF},
    excel.PARCEL_LIST: excel.extract_parcel_list,
    excel.ANIMAL_REGISTER: excel.extract_animal_register,
}


def ingest_set(
    folder: Path,
    db_path: Path,
    extractors: dict = EXTRACTORS,
    packs: set[str] | None = None,
) -> dict[str, int]:
    """All packs of `folder`, or only the named ones, into a new database; counts of ingested
    and rejected packs.
    `extractors` maps each document name to its extractor; evaluation passes altered ones."""
    db = store.create(db_path)
    counts = {"ingested": 0, "rejected": 0}
    for pack_folder in sorted((folder / "packs").iterdir()):
        if pack_folder.is_dir() and (packs is None or pack_folder.name in packs):
            ingested = ingest_pack(db, pack_folder, extractors)
            counts["ingested" if ingested else "rejected"] += 1
    db.execute("COMMIT")
    db.close()
    return counts


def ingest_pack(db: sqlite3.Connection, folder: Path, extractors: dict = EXTRACTORS) -> bool:
    """One pack; False when it is rejected. Its extracted records are stored either way."""
    pack = folder.name
    extracted, errors = [], []
    for name, extract in extractors.items():
        try:
            extracted += extract(folder / name)
        except OSError as error:
            errors.append(f"{name}: {error.strerror}")
        except ValueError as error:  # an extractor names its file in the message
            errors.append(str(error))
    records = list(enumerate(extracted, start=1))
    store.add_records(db, pack, records)

    valid = []
    for seq, rec in records:
        reason = rejection(rec["field"], rec["value"])
        if reason:
            store.reject(db, pack, seq, reason)
        else:
            valid.append((seq, rec))

    farm_id, identity_errors = _identity(valid)
    errors += identity_errors
    if not errors:
        errors += filter(None, [store.add_pack(db, pack, farm_id)])
    if errors:
        store.reject(db, pack, None, "; ".join(errors))
        return False

    rows, left_out = entity_rows(farm_id, valid)
    for seq, reason in left_out:
        store.reject(db, pack, seq, reason)
    by_seq = dict(records)
    for row in rows:
        reason = store.add_row(db, row, by_seq)
        for seq in row.sources.values() if reason else ():
            store.reject(db, pack, seq, reason)
    return True


def _identity(valid: list[tuple[int, dict]]) -> tuple[str | None, list[str]]:
    """The application form's farm id, and a reason for each document that names another."""
    stated = {}
    for _, rec in valid:
        if rec["field"] == "farm_id":
            stated.setdefault(rec["source"]["file"], set()).add(rec["value"])
    form = stated.get(pdf.APPLICATION_FORM, set())
    if len(form) != 1:
        return None, [f"{pdf.APPLICATION_FORM}: expected one valid farm id, found {sorted(form)}"]
    (farm_id,) = form
    errors = [
        f"{name}: farm id {sorted(stated.get(name, set()))} does not match {farm_id}"
        for name in EXTRACTORS
        if stated.get(name) != {farm_id}
    ]
    return farm_id, errors
