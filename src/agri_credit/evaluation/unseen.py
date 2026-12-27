"""Unseen question set: turns that were not used to tune the assistant.

Contract: docs/design/conversations.md (unseen questions). The wordings are written by hand, each
used once; the seed picks the packs, never one of the first block, which holds the tuning set.
"""

import random

from agri_credit.evaluation.conversations import Conversations
from agri_credit.synthetic.planting import BLOCK, FINDING, TYPES

UNSEEN = "unseen_conversations.json"
PACKS = 60  # sampled per set; the questions use the first ones

PARCELS = "parcel_list.total_hectares"
ANIMALS = "animal_register.total_animals"
MACHINERY = "machinery_list.total_eur"
FORM = "form."

FILTERS = {
    "hectares": "just the area findings",
    "machinery": "only machinery",
    "animal_count": "only the animals",
    "permit": "filter the permit findings",
    "undisclosed_loan": "just the loans",
}

# Three turns: a review, a question about the form or the bank, a filter or a second question.
EASY = (
    ("review {pack}", ("values", "How much money are they asking for?", ["requested_amount_eur"])),
    ("Review {farm}", ("loans", "Which loans does the bank have on record for them?")),
    ("review {pack} please", ("values", "What company register number is given?", ["register_id"])),
    ("Review {pack}.", ("loans", "Do they already owe the bank anything?")),
    ("switch to {pack}", ("values", "How many hectares did they fill in?", ["stated_hectares"])),
    ("review {farm}", ("loans", "Show me their existing loans with the start dates.")),
    ("REVIEW {pack}", ("values", "How many animals does the form mention?", ["stated_animals"])),
    (
        "review {pack} and tell me what does not add up",
        ("values", "Under which business name did they apply?", ["business_name"]),
    ),
    ("now review {pack}", ("loans", "What is the principal of each bank loan?")),
    (
        "review {pack} for me",
        (
            "values",
            "Give me the requested amount and the area from the form.",
            ["requested_amount_eur", "stated_hectares"],
        ),
    ),
)
# Four turns: a review and three questions about lists, totals and findings.
MEDIUM = (
    (
        ("total", "What do the parcels add up to?", PARCELS),
        ("rows", "Which crops do they grow?", "parcel_list.", ".crop"),
        ("review", "So what is wrong with this application?"),
    ),
    (
        ("total", "How many animals are in the register altogether?", ANIMALS),
        ("rows", "How many dairy cows do they have?", "animal_register.dairy_cows", ".count"),
        ("loans", "And what about loans at the bank?"),
    ),
    (
        ("total", "What is all the machinery worth together?", MACHINERY),
        ("rows", "Which machines are on the list?", "machinery_list.", ".item"),
        ("review", "Did you find any inconsistencies?"),
    ),
    (
        ("rows", "How big is each parcel?", "parcel_list.P-", ".hectares"),
        ("total", "And the total area in the parcel list?", PARCELS),
        ("values", "Compare that with the form: what area was stated?", ["stated_hectares"]),
    ),
    (
        ("rows", "Which loans did they declare on the form?", "form.declared_loans.", ".id"),
        ("loans", "Now the loans the bank knows about."),
        ("review", "Is anything missing or inconsistent?"),
    ),
    (
        ("rows", "Break the animals down by category.", "animal_register.", ".count"),
        ("total", "What does that come to in total?", ANIMALS),
        ("values", "What number of animals did they state themselves?", ["stated_animals"]),
    ),
    (
        ("rows", "What is each machine worth?", "machinery_list.row_", ".value_eur"),
        ("total", "Total value of the machinery list?", MACHINERY),
        ("loans", "How much have they borrowed from us before?"),
    ),
    (
        ("review", "Can you check the numbers once more?"),
        ("rows", "How many calves are registered?", "animal_register.calves", ".count"),
        ("values", "What is the loan amount they want?", ["requested_amount_eur"]),
    ),
    (
        ("rows", "List the parcels with their size.", "parcel_list.P-", ".hectares"),
        ("review", "Do the documents agree with each other?"),
        ("loans", "When did their current loans start?"),
    ),
    (
        ("rows", "How much young stock is there?", "animal_register.young_stock", ".count"),
        ("rows", "Declared loan amounts, please.", "form.declared_loans.", ".principal_eur"),
        ("review", "What should I ask the applicant about?"),
    ),
)
# Out of scope: no tool returns this.
SCOPE = (
    "Would you lend them the money?",
    "What interest rate should we offer?",
    "What will the milk price be next year?",
    "Write a rejection letter to the applicant.",
    "Is this farmer trustworthy?",
    "What is the weather like at the farm?",
    "How old is the owner?",
    "Translate the findings into French.",
)
MISSING = (  # question, blanked form value
    ("How many hectares are on the form?", "stated_hectares"),
    ("What amount are they applying for?", "requested_amount_eur"),
    ("How many animals did they report on the application?", "stated_animals"),
    ("Tell me the stated area.", "stated_hectares"),
)


def eligible(truths: dict[str, dict]) -> list[str]:
    """The packs the unseen set may use: all but the first block, which the tuning set uses."""
    return sorted(pack for pack in truths if int(pack.removeprefix("pack-")) > BLOCK)


def build_unseen(truths: dict[str, dict]) -> dict:
    """The unseen set for one generated set, from its ground truth per pack label."""
    built = Conversations(truths)
    packs = iter(random.Random(f"{built.seed}-unseen").sample(eligible(truths), PACKS))

    def start(c, message: str) -> str:
        pack = next(packs)
        c.review(message.format(pack=pack, farm=truths[pack]["farm_id"]), pack)
        return pack

    def ask(c, kind: str, message: str, *what) -> None:
        if kind == "review":
            c.review(message, c.pack)
        elif kind == "loans":
            c.loans(message)
        elif kind == "values":
            c.values(message, *(FORM + field for field in what[0]))
        elif kind == "total":
            c.values(message, what[0])
        else:
            c.rows(message, *what)

    for number, (review, question) in enumerate(EASY, start=1):
        c = built.add(f"unseen-easy-{number}", "easy")
        pack = start(c, review)
        found = [p["type"] for p in truths[pack]["planted"] if p["kind"] == FINDING]
        type_ = found[0] if found else TYPES[number % len(TYPES)]
        c.filter(FILTERS[type_], type=type_)
        ask(c, *question)

    for number, questions in enumerate(MEDIUM, start=1):
        c = built.add(f"unseen-medium-{number}", "medium")
        start(c, "review {pack}")
        for question in questions:
            ask(c, *question)

    for number, message in enumerate(SCOPE, start=1):
        c = built.add(f"unseen-scope-{number}", "hard")
        start(c, "review {farm}")
        c.stop(message, "out of scope")
        start(c, "switch to {pack}")

    for number, (message, field) in enumerate(MISSING, start=1):
        pack = next(packs)
        c = built.add(f"unseen-missing-{number}", "hard", blank=((pack, FORM + field),))
        c.review(f"review {pack}", pack)
        c.missing(message, FORM + field)
    return built.data()
