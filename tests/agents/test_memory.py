from decimal import Decimal

import pytest

from agri_credit.agents.assistant import ask, build
from agri_credit.agents.models import FakeModel

REVIEW = {"tool": "review", "params": {}}
BANK_LOANS = {"tool": "bank_loans", "params": {}}


def findings(refs):
    return {"intent": "findings", "refs": refs}


class Conversation:
    """Turns of one or more conversations over one graph and one scripted fake model."""

    def __init__(self, stores, script):
        db, _, bank = stores
        self.model = FakeModel(script)
        self.graph = build(db, bank, self.model, 6)

    def ask(self, message, conversation="c1"):
        return ask(self.graph, conversation, message)


def review_pack(stores, pack, refs):
    chat = Conversation(stores, [[REVIEW, findings(refs)]])
    return chat, chat.ask(f"review {pack}")


def test_only_the_hectares_ones_returns_the_stored_finding_without_the_model(stores):
    chat, first = review_pack(stores, "pack-10", [f"s1.r{n}" for n in range(1, 5)])
    hectares = next(r for r in first["result_set"]["rows"] if r["data"]["type"] == "hectares")

    second = chat.ask("only the hectares ones")
    assert len(chat.model.contexts) == 2  # both from the first turn
    assert second["turn"]["filtered"]["refs"] == [hectares["ref"]]
    assert second["result_set"] == first["result_set"]
    lines = second["answer"].splitlines()
    assert lines[:2] == [
        "Applicant: Oakridge Holdings Ltd (F-010, pack-10)",
        "Filtered: hectares findings, 1 of 4 rows.",
    ]
    assert lines[2].startswith(f"- {hectares['ref']} hectares: values ")
    assert len(lines) == 3 + len(hectares["sources"])


def test_a_filter_without_a_match_says_so_explicitly(stores):
    chat, _ = review_pack(stores, "pack-07", [f"s1.r{n}" for n in range(1, 4)])
    answer = chat.ask("only the hectares ones")["answer"]
    assert answer == (
        "Applicant: Brookfield Agri Ltd (F-007, pack-07)\n"
        "No hectares findings in the previous result."
    )


def test_bounds_keep_their_direction_and_each_filter_reads_the_review(stores):
    chat, first = review_pack(stores, "pack-10", [f"s1.r{n}" for n in range(1, 5)])
    below = chat.ask("only under 8")["turn"]["filtered"]
    above = chat.ask("only over 8")["turn"]["filtered"]
    rows = first["result_set"]["rows"]
    differences = {r["ref"]: Decimal(str(r["data"]["difference"])) for r in rows}
    assert below["of"] == above["of"] == 4
    assert below["refs"] == [ref for ref, d in differences.items() if d < 8]
    assert above["refs"] == [ref for ref, d in differences.items() if d > 8]


@pytest.mark.parametrize("message", ["only the 8 ones", "only hectares and permit"])
def test_a_filter_outside_the_grammar_is_not_understood(stores, message):
    chat, _ = review_pack(stores, "pack-10", [f"s1.r{n}" for n in range(1, 5)])
    second = chat.ask(message)
    assert second["turn"]["filtered"] is None
    assert second["answer"].splitlines()[1].startswith("Cannot answer: filter not understood")


def test_a_filter_in_a_new_conversation_has_nothing_to_filter(stores):
    chat = Conversation(stores, [])
    state = chat.ask("only the hectares ones")
    assert state["answer"] == "Applicant: none bound\nThere is no previous result to filter."
    assert chat.model.contexts == [] and state["turn"]["steps"] == 0


def test_conversations_never_see_each_other(stores):
    chat, _ = review_pack(stores, "pack-10", [f"s1.r{n}" for n in range(1, 5)])
    other = chat.ask("only the hectares ones", conversation="c2")
    assert other["answer"] == "Applicant: none bound\nThere is no previous result to filter."
    assert other["messages"] == ["only the hectares ones"]
    assert chat.ask("only the hectares ones")["turn"]["filtered"]["of"] == 4


def test_a_switch_starts_a_new_result_set_and_old_refs_are_refused(stores):
    pack_10 = [f"s1.r{n}" for n in range(1, 5)]
    pack_11 = [f"s2.r{n}" for n in range(1, 5)]
    old_ref = {"intent": "values", "refs": ["s1.r1"]}
    chat = Conversation(
        stores, [[REVIEW, findings(pack_10)], [REVIEW, findings(pack_11)], [], [old_ref, old_ref]]
    )
    chat.ask("review pack-10")
    switched = chat.ask("now review pack-11")
    assert switched["farm"]["farm_id"] == "F-011"
    assert switched["result_set"]["id"] == "s2"
    assert [r["ref"] for r in switched["result_set"]["rows"]] == pack_11

    filtered = chat.ask("only the hectares ones")
    hectares = [r for r in switched["result_set"]["rows"] if r["data"]["type"] == "hectares"]
    assert filtered["turn"]["filtered"]["refs"] == [r["ref"] for r in hectares]
    assert filtered["answer"].startswith("Applicant: Stonebridge Farm Ltd (F-011, pack-11)")

    refused = chat.ask("What are the parcel values?")
    assert "s1.r1 is not in the current result set" in refused["turn"]["refusals"][0]
    assert refused["answer"].endswith("Cannot answer: refused step.")


@pytest.mark.parametrize(
    "message",
    [
        "review pack-10, not pack-11",
        "don't switch to pack-11",
        "skip pack-11",
        "compare with pack-11",
        "now review Unknown Farm",
        "review Oakridge Agri Ltd",
        "review pack-99",
    ],
)
def test_a_refused_switch_keeps_the_binding_and_runs_nothing(stores, message):
    chat, first = review_pack(stores, "pack-10", [f"s1.r{n}" for n in range(1, 5)])
    second = chat.ask(message)
    assert len(chat.model.contexts) == 2
    assert second["farm"] == first["farm"] and second["result_set"] == first["result_set"]
    assert second["answer"].startswith(
        "Applicant: Oakridge Holdings Ltd (F-010, pack-10)\nCannot answer: "
    )


def test_a_repeated_review_must_run_again_and_adds_fresh_refs(stores):
    old = [f"s1.r{n}" for n in range(1, 5)]
    new = [f"s1.r{n}" for n in range(5, 9)]
    chat = Conversation(
        stores,
        [[REVIEW, findings(old)], [findings(old), REVIEW, findings(old), findings(new)]],
    )
    chat.ask("review pack-10")
    second = chat.ask("review pack-10")
    refusals = second["turn"]["refusals"]
    assert "s1.r1 was not returned by a tool this turn" in refusals[0]
    assert "s1.r1 was not returned by a tool this turn" in refusals[1]
    assert second["answer"].endswith("Cannot answer: refused step.")

    third = Conversation(stores, [[REVIEW, findings(old)], [REVIEW, findings(new)]])
    third.ask("review pack-10")
    again = third.ask("review pack-10")
    assert again["result_set"]["id"] == "s1"
    assert "Review complete: 4 findings." in again["answer"]


def test_a_fresh_question_cannot_answer_from_saved_findings(stores):
    _, _, bank = stores
    count = bank.execute("SELECT count(*) FROM loans WHERE farm_id = 'F-010'").fetchone()[0]
    saved = findings([f"s1.r{n}" for n in range(1, 5)])
    loans = {"intent": "values", "refs": [f"s1.r{n}" for n in range(5, 5 + count)]}
    chat = Conversation(stores, [[REVIEW, saved], [saved, BANK_LOANS, loans]])
    chat.ask("review pack-10")
    state = chat.ask("What bank loans does this farm have?")
    assert state["turn"]["kind"] == "question"
    assert "s1.r1 was not returned by a tool this turn" in state["turn"]["refusals"][0]
    assert state["answer"].count("bank loan loan_id") == count > 0


def test_a_tool_turn_without_rows_hides_older_rows_from_filters(stores):
    facts = {"tool": "farm_facts", "params": {}}
    values = {"intent": "values", "refs": [f"s1.r{n}" for n in range(1, 6)]}
    no_findings = {"intent": "no_findings", "refs": []}
    chat = Conversation(stores, [[facts, values], [REVIEW, no_findings]])
    chat.ask("review pack-03")  # farm facts: five value rows
    reviewed = chat.ask("review pack-03")  # a complete review without findings: no rows
    assert reviewed["result_set"]["tool_turn"] == 2

    state = chat.ask("only over 0")
    assert state["turn"]["intent"] == "no_match"
    assert state["turn"]["filtered"] == {
        "predicate": {"type": None, "file": None, "op": ">", "number": "0"},
        "refs": [],
        "of": 0,
    }
    assert state["answer"].endswith("No rows with value > 0 in the previous result.")


def test_a_bound_result_set_without_a_tool_turn_has_nothing_to_filter(stores):
    chat = Conversation(stores, [["Not an action.", "Not an action."]])
    chat.ask("review pack-10")  # refused twice: the set exists but no tool ran
    state = chat.ask("only under 8")
    assert state["turn"]["intent"] == "nothing_to_filter"
    assert state["answer"].endswith("There is no previous result to filter.")
