import shutil

import pytest

from agri_credit.extraction.pdf import APPLICATION_FORM, MACHINERY_LIST
from agri_credit.ingestion import ingest as ingestion
from agri_credit.ingestion.store import read_only
from agri_credit.synthetic.packs import GROUND_TRUTH, write_set
from agri_credit.tools.rules import BANK_RECORDS


@pytest.fixture(scope="session")
def sets(tmp_path_factory):
    """The seed 42 set, and a copy of it without any ground truth file."""
    original = write_set(42, tmp_path_factory.mktemp("out"))
    blind = tmp_path_factory.mktemp("blind") / "set"
    shutil.copytree(original, blind)
    for truth in blind.rglob(GROUND_TRUTH):
        truth.unlink()
    return original, blind


@pytest.fixture(scope="session")
def stores(sets, tmp_path_factory):
    """Read-only connections: the blind set ingested as generated; ingested with pack-03's
    first loan id, stated hectares and machinery total blanked and pack-10's machinery total
    not extracted; and the set's bank records."""
    _, blind = sets
    root = tmp_path_factory.mktemp("stores")
    extract_form = ingestion.EXTRACTORS[APPLICATION_FORM]
    extract_machinery = ingestion.EXTRACTORS[MACHINERY_LIST]

    def blank_pack_03(path):
        records = extract_form(path)
        if path.parent.name == "pack-03":
            for field in ("loan.id", "stated_hectares"):
                next(r for r in records if r["field"] == field)["value"] = ""
        return records

    def change_machinery_total(path):
        records = extract_machinery(path)
        total = next(r for r in records if r["field"] == "total_eur")
        if path.parent.name == "pack-03":
            total["value"] = ""
        elif path.parent.name == "pack-10":
            records.remove(total)
        return records

    ingestion.ingest_set(blind, root / "packs.sqlite")
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(ingestion.EXTRACTORS, APPLICATION_FORM, blank_pack_03)
        patch.setitem(ingestion.EXTRACTORS, MACHINERY_LIST, change_machinery_total)
        ingestion.ingest_set(blind, root / "blanked.sqlite")
    return (
        read_only(root / "packs.sqlite"),
        read_only(root / "blanked.sqlite"),
        read_only(blind / BANK_RECORDS),
    )
