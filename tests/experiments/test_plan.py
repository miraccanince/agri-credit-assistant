import json

import pytest

from agri_credit.agents.assistant import ask, build
from agri_credit.experiments.plan import PlanModel

REVIEW = {"tool": "review", "params": {}}
FACTS = {"tool": "farm_facts", "params": {}}
LOANS = {"tool": "bank_loans", "params": {}}


class Planner:
    """Replies with one plan per call and keeps what it was sent."""

    def __init__(self, *plans):
        self.plans, self.sent = list(plans), []

    def chat(self, system, context, allowed):
        self.sent.append(context)
        return json.dumps({"steps": self.plans.pop(0)})


def turns(db, bank, planner, *messages):
    graph = build(db, bank, PlanModel(planner), 6)
    return [ask(graph, "c1", message)["turn"] for message in messages]


def test_one_call_per_question_runs_the_whole_plan_and_shows_every_row(stores):
    db, _, bank = stores
    planner = Planner([REVIEW], [FACTS, LOANS, FACTS])
    review, values = turns(db, bank, planner, "review pack-10", "What is stated and borrowed?")
    assert review["intent"] == "findings" and len(review["answer"]["refs"]) == 4
    assert values["intent"] == "values" and values["ran"] == [FACTS, LOANS]
    assert values["answer"]["refs"] == values["fresh"]
    assert len(planner.sent) == 2 and "rows" not in planner.sent[1]


@pytest.mark.parametrize(
    ("pack", "plan", "intent"),
    [("pack-03", [REVIEW], "no_findings"), ("pack-10", [], "cannot_answer")],
)
def test_the_answer_follows_from_the_plan(stores, pack, plan, intent):
    db, _, bank = stores
    [turn] = turns(db, bank, Planner(plan), f"review {pack}")
    assert turn["intent"] == intent and turn["refusals"] == []


def test_a_missing_value_is_not_answered_with_the_other_rows(stores):
    _, blanked, bank = stores
    _, turn = turns(
        blanked, bank, Planner([REVIEW], [FACTS]), "review pack-03", "How many hectares?"
    )
    assert turn["intent"] is None or turn["intent"] == "cannot_answer"
    assert turn["missing"]
