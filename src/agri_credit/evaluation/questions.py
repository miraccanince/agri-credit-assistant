"""Question sets 1 and 2: turns with other wordings and packs than the first tuning set.

Contract: docs/design/conversations.md (question sets). The wordings are written by hand, each used
once; the seed picks the packs, never one of the first block, which holds the first tuning set.
"""

import random
from dataclasses import dataclass

from agri_credit.evaluation.conversations import Conversations
from agri_credit.synthetic.planting import BLOCK, FINDING, TYPES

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


@dataclass(frozen=True)
class Wordings:
    name: str  # names the conversations and seeds the choice of packs
    # Three turns: this review, a filter and this question.
    easy: tuple
    # Four turns: a review and these three questions about lists, totals and findings.
    medium: tuple
    # Three turns: a review, this question that no tool can answer, a review of another pack.
    scope: tuple[str, ...]
    second_review: str
    # Two turns: a review and this question about a form value that could not be read.
    missing: tuple[tuple[str, str], ...]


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
MISSING = (
    ("How many hectares are on the form?", "stated_hectares"),
    ("What amount are they applying for?", "requested_amount_eur"),
    ("How many animals did they report on the application?", "stated_animals"),
    ("Tell me the stated area.", "stated_hectares"),
)


FIRST = Wordings("unseen", EASY, MEDIUM, SCOPE, "switch to {pack}", MISSING)
SECOND = Wordings(
    name="second",
    easy=(
        (
            "review {pack} now",
            ("values", "What sum did they apply for?", ["requested_amount_eur"]),
        ),
        ("review {farm} please", ("loans", "Any running loans with us?")),
        ("now review {farm}", ("values", "Tell me the name of the business.", ["business_name"])),
        ("review {pack}, thanks", ("loans", "What did they borrow earlier, and when?")),
        (
            "Review {farm}.",
            ("values", "What farm area does the applicant claim?", ["stated_hectares"]),
        ),
        ("review {pack} again", ("loans", "Give me an overview of the bank loans.")),
        (
            "Now review {pack}",
            ("values", "How large is the herd according to the form?", ["stated_animals"]),
        ),
        (
            "review {pack}, I do not trust these numbers",
            ("loans", "Show every loan with its amount."),
        ),
        ("review {farm} for errors", ("values", "What is their CR number?", ["register_id"])),
        (
            "review {pack} in full",
            (
                "values",
                "What did they fill in for hectares and for animals?",
                ["stated_hectares", "stated_animals"],
            ),
        ),
    ),
    medium=(
        (
            ("rows", "What do they grow on each field?", "parcel_list.", ".crop"),
            ("total", "How many hectares is that altogether?", PARCELS),
            ("review", "Are there discrepancies?"),
        ),
        (
            ("rows", "Number of calves?", "animal_register.calves", ".count"),
            ("rows", "And dairy cows?", "animal_register.dairy_cows", ".count"),
            ("total", "What is the sum of all registered animals?", ANIMALS),
        ),
        (
            ("rows", "What equipment do they own?", "machinery_list.", ".item"),
            ("total", "What is the equipment worth in total?", MACHINERY),
            ("values", "How much do they want to borrow?", ["requested_amount_eur"]),
        ),
        (
            ("total", "Sum of the parcel sizes?", PARCELS),
            ("review", "Does that match the rest of the file?"),
            ("loans", "Are there earlier loans in the bank's own records?"),
        ),
        (
            ("rows", "What loans are listed in the application?", "form.declared_loans.", ".id"),
            ("rows", "For what amounts?", "form.declared_loans.", ".principal_eur"),
            ("loans", "What does the bank's own administration say about loans?"),
        ),
        (
            ("rows", "Show the size of every field.", "parcel_list.P-", ".hectares"),
            ("values", "What total did they claim on the form?", ["stated_hectares"]),
            ("review", "Give me the list of problems."),
        ),
        (
            ("rows", "List the machines with their values.", "machinery_list.row_", ".value_eur"),
            ("review", "What stands out in this file?"),
            ("total", "What does the machinery list come to?", MACHINERY),
        ),
        (
            ("total", "Total head count in the register?", ANIMALS),
            ("values", "And on the application form?", ["stated_animals"]),
            ("review", "Which checks failed?"),
        ),
        (
            ("loans", "What is their current debt at the bank?"),
            ("rows", "Which of those loans are on the form?", "form.declared_loans.", ".id"),
            ("values", "Who is applying?", ["business_name"]),
        ),
        (
            (
                "rows",
                "How are the animals divided over the categories?",
                "animal_register.",
                ".count",
            ),
            ("rows", "Which crops are on the parcel list?", "parcel_list.", ".crop"),
            ("review", "Run the checks again, please."),
        ),
    ),
    scope=(
        "Is this a safe investment?",
        "How high should the interest be?",
        "Draft an email to the applicant.",
        "What is the farmer's phone number?",
        "Will they be able to pay this back?",
        "How does this farm compare to the national average?",
        "Please approve it.",
        "What is the capital of France?",
    ),
    second_review="review {pack}",
    missing=(
        ("What area is stated on the form?", "stated_hectares"),
        ("How much money do they need?", "requested_amount_eur"),
        ("What herd size does the application give?", "stated_animals"),
        ("Which loan amount did they fill in?", "requested_amount_eur"),
    ),
)
PACKS = 60  # sampled per question set; the questions use the first ones
SETS = {"questions-1.json": FIRST, "questions-2.json": SECOND}


def eligible(truths: dict[str, dict]) -> list[str]:
    """The packs a question set may use: all but the first block, which the tuning set uses."""
    return sorted(pack for pack in truths if int(pack.removeprefix("pack-")) > BLOCK)


def build_questions(truths: dict[str, dict], wordings: Wordings) -> dict:
    """One question set for a generated set, from its ground truth per pack label."""
    built = Conversations(truths)
    packs = iter(random.Random(f"{built.seed}-{wordings.name}").sample(eligible(truths), PACKS))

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

    for number, (review, question) in enumerate(wordings.easy, start=1):
        c = built.add(f"{wordings.name}-easy-{number}", "easy")
        pack = start(c, review)
        found = [p["type"] for p in truths[pack]["planted"] if p["kind"] == FINDING]
        type_ = found[0] if found else TYPES[number % len(TYPES)]
        c.filter(FILTERS[type_], type=type_)
        ask(c, *question)

    for number, questions in enumerate(wordings.medium, start=1):
        c = built.add(f"{wordings.name}-medium-{number}", "medium")
        start(c, "review {pack}")
        for question in questions:
            ask(c, *question)

    for number, message in enumerate(wordings.scope, start=1):
        c = built.add(f"{wordings.name}-scope-{number}", "hard")
        start(c, "review {farm}")
        c.stop(message, "out of scope")
        start(c, wordings.second_review)

    for number, (message, field) in enumerate(wordings.missing, start=1):
        pack = next(packs)
        c = built.add(f"{wordings.name}-missing-{number}", "hard", blank=((pack, FORM + field),))
        c.review(f"review {pack}", pack)
        c.missing(message, FORM + field)
    return built.data()
