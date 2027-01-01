"""The KYC check with a model in place of the fixed rules, the alternative in the experiment of
docs/design/agent-or-tool.md.

Per person the model searches the list, as often as it wants within a limit, and then judges every
entry it found. Code runs the search, makes sure no found entry is left out and takes the most
serious judgement. The register lookup stays in code.
"""

import difflib
import json

from agri_credit.agents.models import PromptModel
from agri_credit.kyc.check import NO_MATCH, OUTCOMES, SANCTIONS_LIST

MAX_SEARCHES = 3
SIMILAR = 0.7  # of difflib's ratio: wider than the rules, so the model has something to judge
MAX_HITS = 8
PROMPT = """You check whether one person is on a sanctions list. Reply with exactly one JSON object
and nothing else, either
a search: {"search": NAME} or
your judgement of every entry found: {"judgements": {ENTRY_ID: OUTCOME, ...}}.
A search returns the entries with a name that looks like NAME. Names on the list can be misspelled.
Outcomes:
- match: the same or nearly the same name, and the same birth date
- needs_review: the same or nearly the same name, and the birth date is missing on one side, or only
  the year, the month or the day differs, or day and month are swapped
- no_match: a different name, or a clearly different birth date
Nearly the same name means at most one letter added, left out or changed, or two neighbouring
letters swapped, in each word. Never answer no_match when you doubt it: then it is needs_review.
Search the name of the person first. Judge when `found` holds what you need."""


def check_person(person: dict, sanctions: list[dict], model: PromptModel) -> dict:
    """The same result as `check.check_person`, judged by the model."""
    found: dict[str, dict] = {}
    searched: list[str] = []
    while True:
        context = {
            "person": {k: person[k] for k in ("name", "birth_date")},
            "searched": searched,
            "found": list(found.values()),
        }
        reply = json.loads(model.chat(PROMPT, context, _allowed(searched, found)))
        if "judgements" in reply:
            return _result(found, reply["judgements"])
        searched.append(reply["search"])
        found |= {row["entry_id"]: row for row in search(reply["search"], sanctions)}


def search(name: str, sanctions: list[dict]) -> list[dict]:
    """The entries whose name looks like `name`, the closest first."""

    def likeness(row: dict) -> float:
        return difflib.SequenceMatcher(None, name.casefold(), row["name"].casefold()).ratio()

    hits = sorted((row for row in sanctions if likeness(row) >= SIMILAR), key=likeness)
    return hits[::-1][:MAX_HITS]


def _allowed(searched: list[str], found: dict[str, dict]) -> dict:
    """A first search, then another one or a judgement of every entry found."""
    options = []
    if searched:
        entries = {entry_id: {"enum": list(OUTCOMES)} for entry_id in found}
        options.append(_object(judgements=_object(**entries)))
    if len(searched) < MAX_SEARCHES:
        options.append(_object(search={"type": "string", "minLength": 1}))
    return {"anyOf": options}


def _object(**properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _result(found: dict[str, dict], judgements: dict[str, str]) -> dict:
    entries = [
        {
            **row,
            "outcome": judgements[entry_id],
            "reason": "judged by the model",
            "source": {"file": SANCTIONS_LIST, "row": entry_id},
        }
        for entry_id, row in found.items()
    ]
    entries.sort(key=lambda entry: OUTCOMES.index(entry["outcome"]), reverse=True)
    if not entries:
        return {"outcome": NO_MATCH, "reason": "no similar name on the list", "entries": []}
    first = entries[0]
    reason = f"{first['entry_id']}: {first['reason']}"
    return {"outcome": first["outcome"], "reason": reason, "entries": entries}
