"""KYC check: the people behind an applicant against the sanctions list, with fixed rules.

Contract: docs/design/kyc.md. The outcome is `match`, `needs_review` or `no_match` with its reason,
never a decision about the loan.
"""

import csv
import json
import unicodedata
from datetime import date
from pathlib import Path

COMPANY_REGISTER = "company_register.json"
SANCTIONS_LIST = "sanctions_list.csv"
OUTCOMES = NO_MATCH, NEEDS_REVIEW, MATCH = "no_match", "needs_review", "match"  # mildest first


def load_register(folder: Path) -> dict[str, dict]:
    """The register records by register id."""
    records = json.loads((folder / COMPANY_REGISTER).read_text(encoding="utf-8"))["records"]
    return {record["register_id"]: record for record in records}


def load_sanctions(folder: Path) -> list[dict]:
    with (folder / SANCTIONS_LIST).open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def check_applicant(
    register_id: str | None,
    business_name: str | None,
    register: dict[str, dict],
    sanctions: list[dict],
) -> dict:
    """One outcome per person the register names for the applicant. The id and name are the ones
    read from the application; None when they could not be read. Nobody is checked unless both
    point to the same register record, so a hit is never attributed to another business."""
    record = register.get(register_id)
    people = []
    if register_id is None:
        problem = "the register id could not be read from the application"
    elif record is None:
        problem = f"{register_id} is not in the company register"
    elif _words(record["name"]) != _words(business_name or ""):
        problem = f"the register has {register_id} as {record['name']}"
    else:
        people = [
            {
                **person,
                "source": {
                    "file": COMPANY_REGISTER,
                    "record": register_id,
                    "field": f"people.{index}",
                },
                **check_person(person, sanctions),
            }
            for index, person in enumerate(record["people"])
        ]
        problem = None if people else f"the register names nobody for {register_id}"
    outcomes = [person["outcome"] for person in people] + [NEEDS_REVIEW] * bool(problem)
    return {
        "register_id": register_id,
        "business_name": business_name,
        "register_problem": problem,
        "outcome": max(outcomes, key=OUTCOMES.index),
        "people": people,
    }


def check_person(person: dict, sanctions: list[dict]) -> dict:
    """`outcome`, `reason` and every list entry with the same or nearly the same name. The most
    serious entry decides."""
    entries = []
    for row in sanctions:
        spelling = _compare_names(person["name"], row["name"])
        if spelling is None:
            continue
        outcome, dates = _compare_dates(person["birth_date"], row["birth_date"])
        entries.append(
            {
                **row,
                "outcome": outcome,
                "reason": f"{spelling}, {dates}",
                "source": {"file": SANCTIONS_LIST, "row": row["entry_id"]},
            }
        )
    if not entries:
        return {"outcome": NO_MATCH, "reason": "no similar name on the list", "entries": []}
    entries.sort(key=lambda entry: OUTCOMES.index(entry["outcome"]), reverse=True)
    return {
        "outcome": entries[0]["outcome"],
        "reason": f"{entries[0]['entry_id']}: {entries[0]['reason']}",
        "entries": entries,
    }


def _compare_names(name: str, listed: str) -> str | None:
    """How alike two names are, or None when they are different names."""
    words, others = _words(name), _words(listed)
    if words == others:
        return "same name"
    if len(words) == len(others) and all(
        one_slip(word, other) for word, other in zip(words, others, strict=True)
    ):
        return "similar name"
    return None


def _words(name: str) -> list[str]:
    """Lower-case words without accents or punctuation; "Verlin, Hana" gives hana, verlin."""
    if name.count(",") == 1:
        name = " ".join(reversed(name.split(",")))
    plain = unicodedata.normalize("NFKD", name).casefold()
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return "".join(c if c.isalnum() else " " for c in plain).split()


def one_slip(a: str, b: str) -> bool:
    """Equal, or one letter added, left out or changed, or two neighbours swapped."""
    if len(a) < len(b):
        a, b = b, a
    if a == b:
        return True
    at = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(b))
    if len(a) == len(b):
        swapped = b[:at] + b[at : at + 2][::-1] + b[at + 2 :]
        return a[at + 1 :] == b[at + 1 :] or a == swapped
    return a[at + 1 :] == b[at:]


def _compare_dates(birth_date: str, listed: str) -> tuple[str, str]:
    ours, theirs = _date(birth_date), _date(listed)
    if ours is None or theirs is None:
        where = "in the register" if ours is None else "on the list"
        return NEEDS_REVIEW, f"no usable birth date {where}"
    if ours == theirs:
        return MATCH, "same birth date"
    parts = [(d.year, d.month, d.day) for d in (ours, theirs)]
    differing = sum(x != y for x, y in zip(*parts, strict=True))
    swapped = (ours.year, ours.month, ours.day) == (theirs.year, theirs.day, theirs.month)
    if differing == 1 or swapped:
        return NEEDS_REVIEW, "nearly the same birth date"
    return NO_MATCH, "another birth date"


def _date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None
