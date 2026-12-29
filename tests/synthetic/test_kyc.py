import csv
import json
from collections import Counter

import pytest

from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.kyc import (
    COMPANY_REGISTER,
    SANCTIONS_COLUMNS,
    SANCTIONS_LIST,
    write_company_register,
    write_sanctions_list,
)


@pytest.fixture
def farms():
    return [generate_farm(42, number) for number in range(1, 21)]


def edit_distance(a, b):
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b))
            )
        previous = current
    return previous[-1]


def test_register_matches_the_facts_and_the_stated_values(tmp_path, farms):
    entries = write_company_register(farms, tmp_path)
    records = {
        r["register_id"]: r
        for r in json.loads((tmp_path / COMPANY_REGISTER).read_text())["records"]
    }

    for farm in farms:
        record = records[farm.business.register_id]
        assert record["farm_id"] == farm.farm_id
        keys = {entry["key"]: entry["value"] for entry in entries[farm.farm_id]}
        assert keys["register.register_id"] == farm.business.register_id
        assert record["people"] == [
            {"name": p.name, "birth_date": p.birth_date, "role": p.role} for p in farm.owners
        ]
        for entry in entries[farm.farm_id]:
            value = records[entry["source"]["record"]]
            for part in entry["source"]["field"].split("."):
                value = value[int(part)] if part.isdigit() else value[part]
            assert value == entry["value"], entry["key"]


@pytest.mark.parametrize("seed", [42, 7, 0])
def test_sanctions_rows_are_in_the_file_and_resemble_an_owner(tmp_path, seed):
    farms = [generate_farm(seed, number) for number in range(1, 21)]
    entries, sanctions = write_sanctions_list(seed, farms, tmp_path)
    with (tmp_path / SANCTIONS_LIST).open(encoding="utf-8", newline="") as file:
        rows = {row["entry_id"]: row for row in csv.DictReader(file)}

    listed = [(farm, row) for farm in farms for row in sanctions[farm.farm_id]]
    for farm, row in listed:
        in_file = rows[row["entry_id"]]
        assert (in_file["name"], in_file["birth_date"] or None) == (row["name"], row["birth_date"])
        assert row["matches"] in {person.name for person in farm.owners}
        assert edit_distance(row["name"], row["matches"]) <= 2
    planted = Counter((row["same_person"], row["expected"]) for _, row in listed)
    assert planted[True, "match"] == planted[True, "needs_review"] == 2
    assert planted[False, "no_match"] >= 2

    for farm in farms:
        linked = {row["entry_id"] for row in sanctions[farm.farm_id]}
        expected = {(entry_id, column) for entry_id in linked for column in SANCTIONS_COLUMNS}
        got = {(e["source"]["row"], e["source"]["column"]) for e in entries[farm.farm_id]}
        assert got == expected, "every written value of linked rows, and nothing else"
        for entry in entries[farm.farm_id]:
            assert entry["source"]["file"] == SANCTIONS_LIST
            assert rows[entry["source"]["row"]][entry["source"]["column"]] == entry["value"]


def test_every_planted_entry_is_listed_for_every_farm_with_that_person(tmp_path, farms):
    _, sanctions = write_sanctions_list(42, farms, tmp_path)
    listed = {(row["entry_id"], farm_id) for farm_id, rows in sanctions.items() for row in rows}
    for rows in sanctions.values():
        for row in rows:
            for farm in farms:
                if row["matches"] in {person.name for person in farm.owners}:
                    assert (row["entry_id"], farm.farm_id) in listed


def test_background_entries_never_carry_an_owner_name(tmp_path, farms):
    _, sanctions = write_sanctions_list(42, farms, tmp_path)
    near_matches = {row["entry_id"] for rows in sanctions.values() for row in rows}
    owners = {person.name for farm in farms for person in farm.owners}
    with (tmp_path / SANCTIONS_LIST).open(encoding="utf-8", newline="") as file:
        background = [row for row in csv.DictReader(file) if row["entry_id"] not in near_matches]
    assert all(min(edit_distance(row["name"], owner) for owner in owners) > 2 for row in background)


@pytest.mark.parametrize("name", [COMPANY_REGISTER, SANCTIONS_LIST])
def test_same_seed_writes_identical_bytes(tmp_path, farms, name):
    for folder in ("first", "second"):
        (tmp_path / folder).mkdir()
        write_company_register(farms, tmp_path / folder)
        write_sanctions_list(42, farms, tmp_path / folder)
    assert (tmp_path / "first" / name).read_bytes() == (tmp_path / "second" / name).read_bytes()


def test_the_expected_outcome_follows_the_birth_dates(tmp_path):
    farms = [generate_farm(42, number) for number in range(1, 1001)]
    _, sanctions = write_sanctions_list(42, farms, tmp_path)
    births = {(f.farm_id, p.name): p.birth_date for f in farms for p in f.owners}
    listed = [(births[farm, row["matches"]], row) for farm in sanctions for row in sanctions[farm]]

    assert len({row["entry_id"] for _, row in listed}) == 10, "one per 100 farms"
    assert any(not row["same_person"] and row["expected"] == "needs_review" for _, row in listed)
    for birth_date, row in listed:
        same_parts = sum(
            a == b
            for a, b in zip(
                birth_date.split("-"), (row["birth_date"] or "--").split("-"), strict=True
            )
        )
        if row["birth_date"] is None:
            assert row["expected"] == "needs_review"
        elif row["same_person"]:
            assert row["expected"] == ("match" if same_parts == 3 else "needs_review")
            swapped = sorted(birth_date.split("-")) == sorted(row["birth_date"].split("-"))
            assert same_parts >= 2 or swapped
        else:
            assert row["expected"] == "no_match" and same_parts < 3
