"""Follow-up filters: a fixed grammar parsed and applied by code (docs/design/assistant.md).

A filter request starts with `only`, `just` or `filter`. The rest must consist of filler words
and at most one term of each kind: a finding type, a source file and a bound. Anything else is
not understood, so nothing is filtered or guessed.
"""

import operator
import re
from decimal import Decimal, InvalidOperation

from agri_credit.extraction.excel import ANIMAL_REGISTER, PARCEL_LIST
from agri_credit.extraction.pdf import APPLICATION_FORM, BALANCE_SHEET, MACHINERY_LIST, PERMIT
from agri_credit.tools.rules import BANK_RECORDS

REQUEST = re.compile(r"\s*(?:only|just|filter)(?![\w-])", re.IGNORECASE)
FILLER = {
    "the", "ones", "findings", "rows", "with", "from", "in", "a", "difference", "value", "and"
}  # fmt: skip
TYPE_ALIASES = {
    "hectares": ("hectares", "hectare", "area"),
    "machinery": ("machinery",),
    "animal_count": ("animal_count", "animal", "animals"),
    "permit": ("permit", "permits"),
    "undisclosed_loan": ("undisclosed_loan", "loan", "loans"),
}
FILES = (
    APPLICATION_FORM,
    PARCEL_LIST,
    ANIMAL_REGISTER,
    MACHINERY_LIST,
    PERMIT,
    BALANCE_SHEET,
    BANK_RECORDS,
)
BOUNDS = {  # words -> comparison
    ("over",): ">",
    ("above",): ">",
    ("more", "than"): ">",
    ("at", "least"): ">=",
    ("under",): "<",
    ("below",): "<",
    ("less", "than"): "<",
    ("at", "most"): "<=",
}
COMPARE = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}
NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")  # signed decimal


def is_request(message: str) -> bool:
    return REQUEST.match(message) is not None


def parse(message: str) -> dict | None:
    """The predicate `{type, file, op, number}` (unused terms None), or None when the request
    is not understood."""
    rest = message[REQUEST.match(message).end() :].lower().replace("\u2212", "-")
    words = [w.rstrip(".") for w in re.findall(r"[a-z0-9_.'+-]+", rest)]
    words = [w for w in words if w]
    predicate = {"type": None, "file": None, "op": None, "number": None}
    i = 0
    while i < len(words):
        word = words[i]
        bound = next((b for b in BOUNDS if tuple(words[i : i + len(b)]) == b), None)
        if bound:
            following = words[i + len(bound)] if i + len(bound) < len(words) else ""
            if predicate["op"] or not NUMBER.fullmatch(following):
                return None
            predicate["op"], predicate["number"] = BOUNDS[bound], following
            i += len(bound) + 1
            continue
        kind, value = _term(word)
        if kind is None and word not in FILLER:
            return None
        if kind is not None:
            if predicate[kind] is not None:
                return None
            predicate[kind] = value
        i += 1
    return predicate if any(predicate.values()) else None


def matches(row: dict, predicate: dict) -> bool:
    data = row["data"]
    if predicate["type"] and (row["kind"] != "finding" or data["type"] != predicate["type"]):
        return False
    if predicate["file"] and all(s["file"] != predicate["file"] for s in row["sources"]):
        return False
    if predicate["op"]:
        value = _number(row)
        if value is None or not COMPARE[predicate["op"]](value, Decimal(predicate["number"])):
            return False
    return True


def describe(predicate: dict) -> str:
    text = f"{predicate['type']} findings" if predicate["type"] else "rows"
    if predicate["file"]:
        text += f" from {predicate['file']}"
    if predicate["op"]:
        text += f" with value {predicate['op']} {predicate['number']}"
    return text


def _term(word: str) -> tuple[str | None, str | None]:
    for type_, aliases in TYPE_ALIASES.items():
        if word in aliases:
            return "type", type_
    for file in FILES:
        if word in (file, file.rsplit(".", 1)[0]):
            return "file", file
    return None, None


def _number(row: dict) -> Decimal | None:
    """The compared number: a finding's difference, a loan's principal, a value row's value."""
    data = row["data"]
    if row["kind"] == "finding":
        value = data["difference"]
    elif row["kind"] == "loan":
        value = data["principal_eur"]
    else:
        value = data.get("value")  # a person has none
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None
