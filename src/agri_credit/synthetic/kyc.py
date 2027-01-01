"""KYC sources for a whole set: the company register (JSON) and the sanctions list (CSV)."""

import csv
import json
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from agri_credit.synthetic import names
from agri_credit.synthetic.facts import Farm, Person, random_date
from agri_credit.synthetic.ground_truth import stated

COMPANY_REGISTER = "company_register.json"
SANCTIONS_LIST = "sanctions_list.csv"
SANCTIONS_COLUMNS = ("entry_id", "name", "birth_date", "country")
BACKGROUND_ENTRIES = 500
FARMS_PER_PLANTED_ENTRY = 100


def write_company_register(farms: list[Farm], folder: Path) -> dict[str, list[dict]]:
    """Write one record per business; return each farm's `stated` entries by farm id."""
    records = sorted(
        (
            {
                "register_id": farm.business.register_id,
                "farm_id": farm.farm_id,
                "name": farm.business.name,
                "people": [
                    {"name": p.name, "birth_date": p.birth_date, "role": p.role}
                    for p in farm.owners
                ],
            }
            for farm in farms
        ),
        key=lambda record: record["register_id"],
    )
    text = json.dumps({"records": records}, indent=2, sort_keys=True) + "\n"
    (folder / COMPANY_REGISTER).write_text(text, encoding="utf-8")

    entries: dict[str, list[dict]] = {}
    for record in records:
        fields = [(field, record[field]) for field in ("register_id", "farm_id", "name")]
        for index, person in enumerate(record["people"]):
            fields += [(f"people.{index}.{field}", value) for field, value in person.items()]
        entries[record["farm_id"]] = [
            stated(
                f"register.{field}",
                value,
                COMPANY_REGISTER,
                record=record["register_id"],
                field=field,
            )
            for field, value in fields
        ]
    return entries


def write_sanctions_list(
    seed: int, farms: list[Farm], folder: Path
) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """Write unrelated entries plus planted entries that resemble an applicant's person.

    Returns two dicts by farm id: the `stated` entries of the planted rows that resemble one of the
    farm's people (every written value, as written) and the rows themselves for
    `kyc.sanctions_rows`, with the outcome a check should give. People of other farms can have the
    same name; the row is listed for them too, as another person.
    """
    rng = random.Random(f"{seed}-sanctions")
    rows = [
        (
            f"{rng.choice(names.SANCTIONS_FIRST_NAMES)} {rng.choice(names.SANCTIONS_SURNAMES)}",
            "" if rng.random() < 0.25 else random_date(rng, date(1940, 1, 1), date(1995, 12, 31)),
            rng.choice(names.COUNTRIES),
            None,
        )
        for _ in range(BACKGROUND_ENTRIES)
    ]
    targets = rng.sample(farms, max(len(CASES), len(farms) // FARMS_PER_PLANTED_ENTRY))
    for number, farm in enumerate(targets):
        case = CASES[number % len(CASES)]
        person = rng.choice(farm.owners)
        rows.append(
            (
                near_match(person.name, rng) if case.misspelled else person.name,
                case.birth_date(rng, person),
                rng.choice(names.COUNTRIES),
                (person, case),
            )
        )
    rng.shuffle(rows)

    people: dict[str, list[tuple[str, Person]]] = {}
    for farm in farms:
        for person in farm.owners:
            people.setdefault(person.name, []).append((farm.farm_id, person))
    entries: dict[str, list[dict]] = {farm.farm_id: [] for farm in farms}
    sanctions: dict[str, list[dict]] = {farm.farm_id: [] for farm in farms}
    path = folder / SANCTIONS_LIST
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(SANCTIONS_COLUMNS)
        for number, (name, birth_date, country, planted) in enumerate(rows, start=1):
            entry_id = f"SL-{number:04d}"
            written = (entry_id, name, birth_date, country)
            writer.writerow(written)
            if planted is None:
                continue
            target, case = planted
            for farm_id, person in people[target.name]:
                entries[farm_id] += [
                    stated(
                        f"sanctions.{entry_id}.{column}",
                        value,
                        SANCTIONS_LIST,
                        row=entry_id,
                        column=column,
                    )
                    for column, value in zip(SANCTIONS_COLUMNS, written, strict=True)
                ]
                namesake = "no_match" if birth_date else "needs_review"
                sanctions[farm_id].append(
                    {
                        "entry_id": entry_id,
                        "name": name,
                        "birth_date": birth_date or None,
                        "matches": target.name,
                        "same_person": person is target and case.same_person,
                        "expected": case.expected if person is target else namesake,
                    }
                )
    return entries, sanctions


def near_match(name: str, rng: random.Random) -> str:
    """A spelling variant of the surname: one letter doubled or two neighbours swapped."""
    first, surname = name.split(" ", 1)
    position = rng.randrange(1, len(surname) - 1)
    swapped = (
        surname[:position] + surname[position + 1] + surname[position] + surname[position + 2 :]
    )
    if rng.random() < 0.5 and swapped != surname:
        return f"{first} {swapped}"
    return f"{first} {surname[: position + 1]}{surname[position:]}"


def _same_date(rng: random.Random, person: Person) -> str:
    return person.birth_date


def _no_date(rng: random.Random, person: Person) -> str:
    return ""


def _slipped_date(rng: random.Random, person: Person) -> str:
    """Day and month swapped, or another year when that gives no other date."""
    year, month, day = person.birth_date.split("-")
    if day <= "12" and day != month:
        return f"{year}-{day}-{month}"
    return f"{int(year) - 4}-{month}-{day}"  # four years, so 29 February exists


def _other_date(rng: random.Random, person: Person) -> str:
    """A date with another year, month and day."""
    parts = person.birth_date.split("-")
    while True:
        other = random_date(rng, date(1940, 1, 1), date(1995, 12, 31))
        if all(a != b for a, b in zip(parts, other.split("-"), strict=True)):
            return other


@dataclass(frozen=True)
class Case:
    """One kind of planted list entry about, or resembling, an applicant's person."""

    misspelled: bool
    birth_date: Callable[[random.Random, Person], str]
    same_person: bool
    expected: str


CASES = (
    Case(False, _same_date, True, "match"),
    Case(True, _same_date, True, "match"),
    Case(True, _no_date, True, "needs_review"),
    Case(True, _slipped_date, True, "needs_review"),
    Case(False, _other_date, False, "no_match"),
    Case(True, _other_date, False, "no_match"),
)
