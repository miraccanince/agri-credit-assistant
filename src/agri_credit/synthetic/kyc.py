"""KYC sources for a whole set: the company register (JSON) and the sanctions list (CSV)."""

import csv
import json
import random
from datetime import date
from pathlib import Path

from agri_credit.synthetic import names
from agri_credit.synthetic.facts import Farm, Person, random_date
from agri_credit.synthetic.ground_truth import stated

COMPANY_REGISTER = "company_register.json"
SANCTIONS_LIST = "sanctions_list.csv"
SANCTIONS_COLUMNS = ("entry_id", "name", "birth_date", "country")
BACKGROUND_ENTRIES = 30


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
    """Write fictional entries plus near-matches of some applicants' people.

    Returns two dicts by farm id: the `stated` entries of the farm's near-match rows (every written
    value, as written) and the rows themselves for `kyc.sanctions_rows`. A row belongs to every
    farm with a person of the matched name, since names can repeat across farms. At least one
    near-match has no birth date.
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
    targets = rng.sample(farms, max(1, len(farms) // 4))
    for number, farm in enumerate(targets):
        person = rng.choice(farm.owners)
        birth_date = (
            "" if number == 0 else rng.choice((person.birth_date, "", _other_date(rng, person)))
        )
        rows.append(
            (near_match(person.name, rng), birth_date, rng.choice(names.COUNTRIES), person.name)
        )
    rng.shuffle(rows)

    farms_by_person: dict[str, list[str]] = {}
    for farm in farms:
        for person in farm.owners:
            farms_by_person.setdefault(person.name, []).append(farm.farm_id)
    entries: dict[str, list[dict]] = {farm.farm_id: [] for farm in farms}
    sanctions: dict[str, list[dict]] = {farm.farm_id: [] for farm in farms}
    path = folder / SANCTIONS_LIST
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(SANCTIONS_COLUMNS)
        for number, (name, birth_date, country, matches) in enumerate(rows, start=1):
            entry_id = f"SL-{number:04d}"
            written = (entry_id, name, birth_date, country)
            writer.writerow(written)
            for farm_id in farms_by_person.get(matches, []):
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
                sanctions[farm_id].append(
                    {
                        "entry_id": entry_id,
                        "name": name,
                        "birth_date": birth_date or None,
                        "matches": matches,
                        "reason": "near_match",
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


def _other_date(rng: random.Random, person: Person) -> str:
    while (other := random_date(rng, date(1940, 1, 1), date(1995, 12, 31))) == person.birth_date:
        pass
    return other
