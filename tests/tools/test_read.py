import sqlite3

import pytest

from agri_credit.extraction.pdf import APPLICATION_FORM, MACHINERY_LIST
from agri_credit.ingestion import ingest as ingestion
from agri_credit.ingestion.store import SCHEMA, read_only
from agri_credit.tools import rules
from agri_credit.tools.read import (
    ENTITIES,
    FACT_FIELDS,
    bank_loans,
    farm_facts,
    list_values,
    resolve_applicant,
    review,
)

BLANKED = ("loan.id", "stated_hectares")  # first record of each, in pack-03's form
TOTAL = "total_eur"  # machinery list total: blanked in pack-03, not extracted in pack-10


@pytest.fixture(scope="module")
def stores(sets, tmp_path_factory):
    """The seed 42 blind set ingested as generated, and with BLANKED values and TOTAL changed."""
    _, blind = sets
    root = tmp_path_factory.mktemp("read")
    extract_form = ingestion.EXTRACTORS[APPLICATION_FORM]
    extract_machinery = ingestion.EXTRACTORS[MACHINERY_LIST]

    def blank_pack_03(path):
        records = extract_form(path)
        if path.parent.name == "pack-03":
            for field in BLANKED:
                next(r for r in records if r["field"] == field)["value"] = ""
        return records

    def change_machinery_total(path):
        records = extract_machinery(path)
        total = next(r for r in records if r["field"] == TOTAL)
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
    bank = read_only(blind / rules.BANK_RECORDS)
    yield read_only(root / "packs.sqlite"), read_only(root / "blanked.sqlite"), bank


def is_source(source):
    locators = ({"page", "table", "row", "column"}, {"sheet", "cell"}, {"table", "key", "column"})
    return isinstance(source.get("file"), str) and set(source) - {"file"} in locators


def farms(mentions):
    return [[a.farm_id for a in m.farms] for m in mentions]


def test_pack_labels_and_farm_ids_resolve_case_insensitively_in_reading_order(stores):
    db, _, _ = stores
    mentions = resolve_applicant(db, "Review PACK-10, then f-011 and pack-12.")
    assert [m.text for m in mentions] == ["PACK-10", "f-011", "pack-12"]
    assert farms(mentions) == [["F-010"], ["F-011"], ["F-012"]]
    assert mentions[0].farms[0].pack == "pack-10"
    assert mentions[0].farms[0].business_name == "Oakridge Holdings Ltd"


def test_unknown_and_shared_applicants_are_explicit_and_other_words_are_not_mentions(stores):
    db, _, _ = stores
    unknown, shared, single = resolve_applicant(
        db, "pack-99, oakridge agri ltd and Oakridge Holdings Ltd, not Unknown Farm Ltd or pack-1"
    )[:3]
    assert unknown.farms == ()
    assert farms([shared, single]) == [["F-005", "F-020"], ["F-010"]]
    assert resolve_applicant(db, "packs F-01x pre-pack-10 Unknown Farm Ltd") == []
    assert farms(resolve_applicant(db, "pack-1")) == [[]]  # a label must match as stored


def test_a_business_name_inside_a_longer_one_is_not_counted_twice():
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA)
    for n, name in ((1, "Elm Ltd"), (2, "Big Elm Ltd")):
        db.execute("INSERT INTO farms (farm_id, business_name) VALUES (?, ?)", (f"F-00{n}", name))
        db.execute("INSERT INTO packs VALUES (?, ?)", (f"pack-0{n}", f"F-00{n}"))
    mentions = resolve_applicant(db, "Big Elm Ltd, not Elm Ltd")
    assert [(m.text, m.start) for m in mentions] == [("Big Elm Ltd", 0), ("Elm Ltd", 17)]
    assert farms(mentions) == [["F-002"], ["F-001"]]


def test_farm_facts_give_every_form_value_with_its_source(stores):
    db, _, _ = stores
    result = farm_facts(db, "F-010")
    assert result["missing"] == []
    assert [r["data"]["field"] for r in result["rows"]] == list(FACT_FIELDS)
    stored = db.execute(
        f"SELECT {', '.join(FACT_FIELDS)} FROM farms WHERE farm_id = 'F-010'"
    ).fetchone()
    assert [r["data"]["value"] for r in result["rows"]] == list(stored)
    for row in result["rows"]:
        assert row["kind"] == "value"
        assert [s["file"] for s in row["sources"]] == [APPLICATION_FORM]
        assert all(is_source(s) for s in row["sources"])


@pytest.mark.parametrize("entity", ENTITIES)
def test_list_values_gives_one_row_per_stored_value_of_the_farm_only(stores, entity):
    db, _, _ = stores
    result = list_values(db, "F-010", entity)
    expected = db.execute(
        "SELECT count(*) FROM value_sources WHERE entity = ? AND farm_id = 'F-010'", (entity,)
    ).fetchone()[0]
    assert len(result["rows"]) == expected > 0
    assert result["missing"] == []
    for row in result["rows"]:
        assert row["data"]["entity"] == entity and row["data"]["value"] is not None
        assert len(row["sources"]) == 1 and is_source(row["sources"][0])


def test_list_values_refuses_an_entity_outside_the_catalogue(stores):
    db, _, _ = stores
    with pytest.raises(ValueError, match="unknown entity 'farms'"):
        list_values(db, "F-010", "farms")


def test_bank_loans_are_read_for_the_given_farm_only_with_sqlite_sources(stores):
    _, _, bank = stores
    result = bank_loans(bank, "F-010")
    expected = bank.execute(
        "SELECT loan_id, principal_eur, start_date FROM loans WHERE farm_id = 'F-010' "
        "ORDER BY loan_id"
    ).fetchall()
    assert [tuple(r["data"].values()) for r in result["rows"]] == expected != []
    for row in result["rows"]:
        assert row["kind"] == "loan"
        assert [s["key"] for s in row["sources"]] == [row["data"]["loan_id"]] * 3
        assert all(is_source(s) and s["file"] == rules.BANK_RECORDS for s in row["sources"])
    assert bank_loans(bank, "F-999") == {"rows": [], "missing": []}


def test_review_matches_run_rules_for_every_pack_and_is_complete(stores):
    db, _, bank = stores
    findings = rules.run(db, bank)
    assert findings
    for pack, farm_id in db.execute("SELECT pack, farm_id FROM packs ORDER BY pack"):
        result = review(db, bank, farm_id)
        expected = [
            {"kind": "finding", "data": {k: f[k] for k in ("type", "values", "difference",
             "tolerance")}, "sources": f["sources"]}
            for f in findings
            if f["pack"] == pack
        ]  # fmt: skip
        assert result == {"rows": expected, "completeness": "complete", "skipped": []}


def test_rejected_values_are_missing_with_reason_and_make_the_review_partial(stores):
    _, db, bank = stores
    farm_id = "F-003"

    facts = farm_facts(db, farm_id)
    assert "stated_hectares" not in [r["data"]["field"] for r in facts["rows"]]
    assert [(m["field"], m["source"]["file"]) for m in facts["missing"]] == [
        ("stated_hectares", APPLICATION_FORM)
    ]
    loans = list_values(db, farm_id, "declared_loans")["missing"]
    assert [m["field"] for m in loans] == ["loan.id", "loan.principal_eur"]  # row has no key
    assert loans[1]["reason"] == "declared_loans row has no valid loan_id"
    assert all(m["reason"] and is_source(m["source"]) for m in facts["missing"] + loans)

    totals = list_values(db, farm_id, "totals")["missing"]
    assert [(m["field"], m["source"]["file"]) for m in totals] == [(TOTAL, MACHINERY_LIST)]
    assert totals[0]["reason"] and "file" not in totals[0]  # rejected: reported once, with source

    result = review(db, bank, farm_id)
    assert result["completeness"] == "partial"
    assert result["skipped"] == [
        {"check": "hectares", "reason": "not stored: farms.stated_hectares"},
        {"check": "machinery", "reason": "not stored: machinery_list.total_eur"},
        {"check": "undisclosed_loan", "reason": "a declared loan id was rejected"},
    ]
    assert {r["data"]["type"] for r in result["rows"]}.isdisjoint({"hectares", "undisclosed_loan"})


def test_a_tool_called_for_a_farm_that_is_not_ingested_raises(stores):
    db, _, bank = stores
    with pytest.raises(LookupError, match="F-999"):
        review(db, bank, "F-999")


def test_a_total_that_was_never_extracted_is_missing_and_skips_its_check(stores):
    _, db, bank = stores
    totals = list_values(db, "F-010", "totals")
    assert [r["data"]["key"][1] for r in totals["rows"]] == [
        "parcel_list.total_hectares",
        "animal_register.total_animals",
    ]
    not_extracted = {"field": TOTAL, "reason": "not extracted", "file": MACHINERY_LIST}
    assert totals["missing"] == [not_extracted]
    result = review(db, bank, "F-010")
    assert result["completeness"] == "partial"
    assert result["skipped"] == [
        {"check": "machinery", "reason": "not stored: machinery_list.total_eur"}
    ]
