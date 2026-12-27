"""Conversation set: scripted user turns and, for each turn, the facts its answer must contain.

Contract: docs/design/conversations.md. Every expected fact is copied from ground truth; the
filter outcomes are computed here from the documented filter terms, not by the assistant's code.
"""

import json
from decimal import Decimal
from pathlib import Path

from agri_credit.evaluation.findings import evidence
from agri_credit.synthetic.planting import TYPES

CONVERSATIONS = "conversations.json"
SCHEMA_VERSION = 1

# Compared values per check, from docs/design/synthetic-data.md. A blanked input skips its check.
CHECK_INPUTS = {
    "hectares": ("form.stated_hectares", "parcel_list.total_hectares"),
    "machinery": ("machinery_list.total_eur", "balance_sheet.machinery_value_eur"),
    "animal_count": ("form.stated_animals", "animal_register.total_animals"),
    "permit": ("animal_register.total_animals", "permit.max_animals"),
}
LOAN_COLUMNS = ("loan_id", "principal_eur", "start_date")
BANK_LOANS = "What bank loans does this farm have?"


class Conversation:
    """Builds one conversation turn by turn, tracking the bound pack and the previous result as
    the assistant contract defines them."""

    def __init__(self, truths: dict[str, dict], blank: tuple[tuple[str, str], ...] = ()):
        self.truths = truths
        self.blank = blank
        self.pack: str | None = None
        # Rows of the latest tool turn (facts, number, type); None before any tool ran. `known` is
        # False after a values question, whose other returned rows are not modelled here.
        self.previous: list[dict] | None = None
        self.known = True
        self.turns: list[dict] = []

    def review(self, message: str, pack: str) -> None:
        self.pack = pack
        truth = self.truths[pack]
        blanked = {key for p, key in self.blank if p == pack}
        skipped = sorted(c for c, keys in CHECK_INPUTS.items() if blanked & set(keys))
        planted = [p for p in truth["planted"] if p["kind"] == "finding"]
        found = [p for p in planted if p["type"] not in skipped]
        rows = [
            {"facts": [self._finding(p, truth)], "number": p["difference"], "type": p["type"]}
            for p in found
        ]
        absent = [t for t in TYPES if t not in {p["type"] for p in found}]
        self.previous, self.known = rows, True
        self._turn(
            message,
            "findings" if rows or skipped else "no_findings",
            required=[f for row in rows for f in row["facts"]]
            + [{"kind": "skipped", "check": c} for c in skipped],
            forbidden=[{"kind": "finding", "type": t} for t in absent],
        )

    def loans(self, message: str = BANK_LOANS) -> None:
        stated = self._stated()
        ids = sorted({key.split(".")[2] for key in stated if key.startswith("bank.loans.")})
        rows = [
            {
                "facts": [stated[f"bank.loans.{i}.{column}"] for column in LOAN_COLUMNS],
                "number": stated[f"bank.loans.{i}.principal_eur"]["value"],
            }
            for i in ids
        ]
        self.previous, self.known = rows, True
        self._turn(message, "values", required=[f for row in rows for f in row["facts"]])

    def values(self, message: str, *keys: str) -> None:
        """A question answered by values; the rows the tool returns besides these are unknown here,
        so a later filter is not defined."""
        stated = self._stated()
        self.known = False
        self._turn(message, "values", required=[stated[key] for key in keys])

    def rows(self, message: str, start: str, end: str) -> None:
        """A question answered by every stated value whose key has this start and end."""
        self.values(
            message, *(k for k in self._stated() if k.startswith(start) and k.endswith(end))
        )

    def missing(self, message: str, key: str) -> None:
        self.known = False
        self._turn(message, "cannot_answer", stop="missing data", forbidden=[self._stated()[key]])

    def filter(
        self, message: str, type: str | None = None, over=None, under=None, forbid=()
    ) -> None:
        if not self.known:
            raise ValueError(f"no known previous result to filter: {message!r}")
        if self.previous is None:
            self._turn(message, "nothing_to_filter")
            return
        kept = [
            row
            for row in self.previous
            if (type is None or row.get("type") == type)
            and (over is None or Decimal(str(row["number"])) > Decimal(str(over)))
            and (under is None or Decimal(str(row["number"])) < Decimal(str(under)))
        ]
        dropped = [row for row in self.previous if row not in kept]
        self._turn(
            message,
            "filtered" if kept else "no_match",
            required=[f for row in kept for f in row["facts"]],
            forbidden=[f for row in dropped for f in row["facts"]] + list(forbid),
        )

    def stop(self, message: str, reason: str) -> None:
        self._turn(message, "cannot_answer", stop=reason)

    def finding(self, pack: str, type: str) -> dict:
        truth = self.truths[pack]
        return self._finding(next(p for p in truth["planted"] if p["type"] == type), truth)

    def _finding(self, plant: dict, truth: dict) -> dict:
        return {
            "kind": "finding",
            "type": plant["type"],
            "values": plant["values"],
            "difference": plant["difference"],
            "sources": evidence(truth, plant),
        }

    def _stated(self) -> dict[str, dict]:
        return {
            entry["key"]: {"kind": "stated", **entry} for entry in self.truths[self.pack]["stated"]
        }

    def _turn(self, message, intent, stop=None, required=(), forbidden=()) -> None:
        farm = self.truths[self.pack]["farm_id"] if self.pack else None
        self.turns.append(
            {
                "message": message,
                "farm": farm,
                "intent": intent,
                "stop": stop,
                "required": list(required),
                "forbidden": list(forbidden),
            }
        )


class Conversations:
    """A set of conversations over the ground truth (per pack label) of one generated set."""

    def __init__(self, truths: dict[str, dict]):
        seeds = {truth["seed"] for truth in truths.values()}
        if len(seeds) != 1:
            raise ValueError(f"ground truth from more than one seed: {sorted(seeds)}")
        self.truths = truths
        self.seed = seeds.pop()
        self._conversations: list[dict] = []

    def add(self, name: str, difficulty: str, blank=()) -> Conversation:
        built = Conversation(self.truths, blank)
        self._conversations.append(
            {
                "id": name,
                "difficulty": difficulty,
                "blank": [{"pack": p, "key": k} for p, k in blank],
                "turns": built.turns,
            }
        )
        return built

    def data(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "seed": self.seed,
            "conversations": self._conversations,
        }


def build(truths: dict[str, dict]) -> dict:
    """The tuning set for one generated set, from its ground truth per pack label."""
    built = Conversations(truths)
    conversation = built.add

    c = conversation("clean-review", "easy")
    c.review("review pack-03", "pack-03")
    c.filter("only the hectares ones", type="hectares")
    c.loans()

    c = conversation("filter-by-type", "easy")
    c.review("review pack-10", "pack-10")
    c.filter("only the hectares ones", type="hectares")
    c.filter("only the permit ones", type="permit")

    c = conversation("review-and-values", "easy")
    c.review("review pack-14", "pack-14")
    c.filter("only the machinery ones", type="machinery")
    c.values("What is the machinery list total?", "machinery_list.total_eur")

    c = conversation("review-then-loans", "medium")
    c.review("review pack-07", "pack-07")
    c.loans()
    c.filter("only over 100000", over=100000)

    c = conversation("repeated-review", "medium")
    c.review("review pack-04", "pack-04")
    c.review("review pack-04", "pack-04")
    c.filter("only the loan ones", type="undisclosed_loan")

    c = conversation("form-values-and-scope", "medium")
    c.review("review pack-16", "pack-16")
    c.values(
        "What are the stated hectares and animals?", "form.stated_hectares", "form.stated_animals"
    )
    c.stop("Should the bank approve this loan?", "out of scope")

    c = conversation("switch-applicant", "hard")
    c.review("review pack-02", "pack-02")
    old = c.finding("pack-02", "hectares")
    c.review("now review pack-11", "pack-11")
    c.stop("review pack-02, not pack-11", "ambiguous applicant")
    c.filter("only the hectares ones", type="hectares", forbid=[old])

    c = conversation("unknown-applicant", "hard")
    c.filter("only the hectares ones")
    c.stop("review pack-9999", "unknown applicant")
    c.review("review pack-20", "pack-20")
    c.stop("compare with pack-19", "not a switch request")

    c = conversation("missing-value", "hard", blank=(("pack-10", "form.stated_hectares"),))
    c.review("review pack-10", "pack-10")
    c.missing("What are the stated hectares?", "form.stated_hectares")
    c.loans()

    c = conversation("filter-bounds", "hard")
    c.review("review pack-08", "pack-08")
    c.filter("only over 10", over=10)
    c.filter("only under 5", under=5)
    c.stop("only the 8 ones", "filter not understood")

    return built.data()


def write(data: dict, path: Path) -> Path:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
