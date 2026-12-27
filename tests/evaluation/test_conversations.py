import pytest
from generate_conversations import main

from agri_credit.evaluation.conversations import BANK_LOANS, Conversation, build
from agri_credit.evaluation.findings import evidence
from agri_credit.evaluation.report import load_truths


@pytest.fixture(scope="module")
def truths(sets):
    original, _ = sets
    return load_truths(original)


def turns(data):
    for conversation in data["conversations"]:
        for turn in conversation["turns"]:
            yield conversation, turn


def test_two_runs_write_identical_files(sets):
    original, _ = sets
    first = [path.read_bytes() for path in main(["--set", str(original)])]
    second = [path.read_bytes() for path in main(["--set", str(original)])]

    assert first == second


def test_every_expected_fact_is_copied_from_the_ground_truth_of_the_turns_farm(truths):
    by_farm = {truth["farm_id"]: truth for truth in truths.values()}
    data = build(truths)
    facts = 0
    for _, turn in turns(data):
        for fact in turn["required"] + turn["forbidden"]:
            if fact["kind"] == "skipped" or set(fact) == {"kind", "type"}:
                continue
            facts += 1
            truth = by_farm[turn["farm"]]
            if fact["kind"] == "stated":
                entry = {k: v for k, v in fact.items() if k != "kind"}
                assert entry in truth["stated"]
            elif fact not in _findings(truth):
                # only the switch turn forbids the previous applicant's finding
                assert turn["message"] == "only the hectares ones" and turn["farm"] == "F-011"
                assert fact in _findings(truths["pack-02"])
    assert facts


def test_the_set_covers_every_difficulty_loans_filters_a_switch_and_a_safe_stop(truths):
    data = build(truths)
    all_turns = [turn for _, turn in turns(data)]

    assert len(data["conversations"]) == 10
    assert {len(c["turns"]) for c in data["conversations"]} <= {3, 4}
    assert {c["difficulty"] for c in data["conversations"]} == {"easy", "medium", "hard"}
    assert any(t["message"] == BANK_LOANS for t in all_turns)
    intents = {t["intent"] for t in all_turns}
    assert {"findings", "no_findings", "values", "cannot_answer", "filtered", "no_match"} <= intents
    assert "nothing_to_filter" in intents
    assert {t["stop"] for t in all_turns} >= {"missing data", "out of scope", "unknown applicant"}
    assert any(c["blank"] for c in data["conversations"])


def test_a_blanked_input_skips_its_check_and_drops_its_finding(truths):
    conversation = Conversation(truths, blank=(("pack-10", "form.stated_hectares"),))
    conversation.review("review pack-10", "pack-10")

    (turn,) = conversation.turns
    assert turn["intent"] == "findings"
    assert {"kind": "skipped", "check": "hectares"} in turn["required"]
    assert "hectares" not in {f.get("type") for f in turn["required"]}
    assert {"kind": "finding", "type": "hectares"} in turn["forbidden"]


def test_filters_compare_the_previous_rows_strictly_and_keep_reading_them(truths):
    conversation = Conversation(truths)
    conversation.review("review pack-08", "pack-08")
    conversation.filter("only over 4", over=4)
    conversation.filter("only under 4", under=4)

    over, under = conversation.turns[1:]
    assert [f["type"] for f in over["required"]] == ["machinery", "animal_count"]
    assert [f["type"] for f in under["required"]] == ["undisclosed_loan"]


def test_a_filter_before_any_tool_has_nothing_to_filter_and_after_values_is_refused(truths):
    conversation = Conversation(truths)
    conversation.filter("only the hectares ones", type="hectares")
    assert conversation.turns[0]["intent"] == "nothing_to_filter"

    conversation.review("review pack-10", "pack-10")
    conversation.values("What are the stated hectares?", "form.stated_hectares")
    with pytest.raises(ValueError, match="no known previous result"):
        conversation.filter("only the hectares ones", type="hectares")


def _findings(truth):
    return [_finding(truth, p) for p in truth["planted"]]


def _finding(truth, plant):
    return {
        "kind": "finding",
        "type": plant["type"],
        "values": plant["values"],
        "difference": plant["difference"],
        "sources": evidence(truth, plant),
    }
