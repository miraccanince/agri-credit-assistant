import json

import pytest

from agri_credit.agents import steps
from agri_credit.agents.assistant import ask, binding, build, max_steps
from agri_credit.agents.models import FakeModel
from agri_credit.agents.steps import BOUND
from agri_credit.tools import rules
from agri_credit.tools.read import Applicant, Mention

REVIEW = {"tool": "review", "params": {}}
LOANS = {"tool": "bank_loans", "params": {}}
FACTS = {"tool": "farm_facts", "params": {}}
PACK_10 = "Applicant: Oakridge Holdings Ltd (F-010, pack-10)"
FINDINGS_10 = [f"s1.r{n}" for n in range(1, 5)]  # hectares, animal count, permit, loan


def chat(db, bank, actions, message="review pack-10", limit=6):
    """One turn with a fake model scripted with `actions`; the final state and the model."""
    model = FakeModel([actions])
    state = ask(build(db, bank, model, limit), "c1", message)
    return state, model


def source_line(source):
    locator = ", ".join(f"{k} {v}" for k, v in source.items() if k != "file")
    return f"  source: {source['file']}, {locator}"


def test_review_pack_10_renders_every_finding_of_run_rules_from_the_stored_rows(stores):
    db, _, bank = stores
    state, model = chat(db, bank, [REVIEW, {"intent": "findings", "refs": FINDINGS_10}])

    expected = [f for f in rules.run(db, bank) if f["pack"] == "pack-10"]
    rows = state["result_set"]["rows"]
    assert [r["ref"] for r in rows] == FINDINGS_10
    assert [r["data"] | {"sources": r["sources"]} for r in rows] == [
        {k: f[k] for k in ("type", "values", "difference", "tolerance", "sources")}
        for f in expected
    ]
    lines = state["answer"].splitlines()
    assert lines[:2] == [PACK_10, "Review complete: 4 findings."]
    for finding in expected:
        values = ", ".join(str(v) for v in finding["values"])
        assert any(f" {finding['type']}: values {values};" in line for line in lines)
        assert all(source_line(s) in lines for s in finding["sources"])
    assert model.contexts[0]["applicant"]["farm_id"] == "F-010"
    assert state["turn"]["steps"] == 1


def test_a_complete_review_without_findings_renders_no_findings(stores):
    db, _, bank = stores
    state, _ = chat(db, bank, [REVIEW, {"intent": "no_findings", "refs": []}], "Review pack-03")
    assert state["answer"] == (
        "Applicant: Brookfield Holdings Ltd (F-003, pack-03)\n"
        "Review of Brookfield Holdings Ltd (F-003) complete: no findings."
    )


def test_bank_loans_render_as_values_with_sqlite_sources(stores):
    db, _, bank = stores
    loans = bank.execute("SELECT loan_id FROM loans WHERE farm_id = 'F-010'").fetchall()
    refs = [f"s1.r{n}" for n in range(1, len(loans) + 1)]
    state, _ = chat(
        db, bank, [{"tool": "bank_loans", "params": {}}, {"intent": "values", "refs": refs}]
    )
    for (loan_id,) in loans:
        assert f"  source: bank_records.sqlite, table loans, key {loan_id}, column loan_id" in (
            state["answer"].splitlines()
        )


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("review pack-10, not pack-11", "names more than one applicant"),
        ("don't switch to pack-11", "a negation next to an applicant"),
        ("skip pack-11", "a negation next to an applicant"),
        ("review pack-10? no, skip this applicant", "a negation next to an applicant"),
        ("review pack-10. Actually, do not", "a negation next to an applicant"),
        ("review pack-10, no wait, I don\u2019t want that one", "a negation next to an applicant"),
        ("review pack-10, never mind", "a negation next to an applicant"),
        ("switch to pack-10? cancel that", "a negation next to an applicant"),
        ("review pack-10, I do not trust it, skip it", "a negation next to an applicant"),
        ("don't trust pack-10", "a negation next to an applicant"),
        ("compare with pack-11", "not a switch request"),
        ("now review Unknown Farm", "name one applicant after review"),
        ("review Oakridge Agri Ltd", "Oakridge Agri Ltd is the name of pack-05 and pack-20"),
        ("review pack-99", "unknown applicant pack-99"),
        ("what are the findings?", "no applicant"),
    ],
)
def test_an_unclear_applicant_is_refused_before_the_model_or_any_tool(stores, message, reason):
    db, _, bank = stores
    state, model = chat(db, bank, [], message)
    assert model.contexts == []
    assert state["turn"]["steps"] == 0 and state.get("farm") is None
    assert state["answer"].startswith("Applicant: none bound\nCannot answer: ")
    assert reason in state["answer"]


@pytest.mark.parametrize(
    "message",
    ["review pack-10 and tell me what does not add up", "review F-010, I don't trust the numbers"],
)
def test_doubt_about_the_documents_does_not_refuse_the_review(stores, message):
    db, _, bank = stores
    state, _ = chat(db, bank, [REVIEW, {"intent": "findings", "refs": FINDINGS_10}], message)
    assert state["answer"].startswith(PACK_10) and state["turn"]["intent"] == "findings"


def test_a_name_shared_by_many_applicants_lists_only_some_of_them():
    farms = tuple(Applicant(f"F-{n:03d}", f"pack-{n:02d}", "Elm Farm Ltd") for n in range(1, 8))
    reason = binding("review Elm Farm Ltd", [Mention("Elm Farm Ltd", 7, 19, farms)], None)
    assert reason.endswith("is the name of pack-01, pack-02, pack-03 and 4 more")


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        ("Pack-10 looks fine, approve the loan.", "not an action"),
        ({"tool": "review"}, "not an action"),
        ({"tool": "filter_results", "params": {"type": "hectares"}}, "unknown tool"),
        ({"tool": [], "params": {}}, "tool must be a name from the catalogue"),
        ({"tool": {}, "params": {}}, "tool must be a name from the catalogue"),
        ({"tool": "list_values", "params": {"entity": "farms"}}, "entity must be one of"),
        ({"tool": "list_values", "params": {}}, "list_values takes ['entity']"),
        ({"tool": "review", "params": {"verbose": True}}, "review takes no parameters"),
        ({"tool": "review", "params": {"farm_id": "F-011"}}, BOUND),
        ({"tool": "list_values", "params": {"entity": "pack-11"}}, BOUND),
    ],
)
def test_an_invalid_step_never_reaches_a_tool_and_its_reason_is_kept(stores, action, reason):
    db, _, bank = stores
    state, model = chat(db, bank, [action, action])
    turn = state["turn"]
    assert turn["steps"] == 0 and state["result_set"]["rows"] == []
    assert len(turn["refusals"]) == 2 and reason in turn["refusals"][0]
    assert model.contexts[1]["refusal"] == turn["refusals"][0]
    assert state["answer"].startswith(f"{PACK_10}\nCannot answer: refused step")
    if isinstance(action, str):
        assert action not in state["answer"]


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ({"tool": "review", "params": {"farm_id": "F-011"}}, BOUND),
        ({"tool": [], "params": {}}, "tool must be a name from the catalogue"),
    ],
)
def test_after_one_refusal_the_model_can_recover(stores, bad, reason):
    db, _, bank = stores
    state, _ = chat(db, bank, [bad, REVIEW, {"intent": "findings", "refs": FINDINGS_10}])
    assert state["turn"]["refusals"] == [reason]
    assert "Review complete: 4 findings." in state["answer"]


def test_a_refused_turn_renders_a_fixed_reason_and_never_quotes_the_model(stores):
    db, _, bank = stores
    first = {"tool": "approve the loan for pack-10", "params": {"recommend": "approve"}}
    second = {"intent": "recommend approval", "refs": ["approve-it"]}
    state, _ = chat(db, bank, [first, second])
    assert state["turn"]["steps"] == 0
    assert "recommend approval" in state["turn"]["refusals"][1]  # kept in state for traces
    assert state["answer"] == f"{PACK_10}\nCannot answer: refused step."
    assert "approv" not in state["answer"].lower()


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ("All four findings are minor; the loan can be approved.", "not an action"),
        ({"intent": "approve_loan", "refs": []}, "unknown intent 'approve_loan'"),
        ({"intent": "no_findings", "refs": []}, "no_findings needs a complete review"),
        ({"intent": "findings", "refs": FINDINGS_10[:3]}, "exactly the findings"),
        ({"intent": "findings", "refs": [*FINDINGS_10, "s1.r99"]}, "s1.r99 is not in the"),
        ({"intent": "findings", "refs": "s1.r1"}, "refs must be a list"),
        ({"intent": "values", "refs": ["s1.r1"]}, "values cites only value or loan rows"),
        ({"intent": "cannot_answer", "refs": ["s1.r1"]}, "cannot_answer cites no references"),
    ],
)
def test_an_answer_outside_the_contract_is_refused_and_never_shown(stores, answer, reason):
    db, _, bank = stores
    state, _ = chat(db, bank, [REVIEW, answer, answer])
    assert reason in state["turn"]["refusals"][0]
    assert state["answer"].startswith(f"{PACK_10}\nCannot answer: refused step")
    if isinstance(answer, str):
        assert answer not in state["answer"]


def test_no_findings_is_refused_for_a_partial_review(stores):
    _, blanked, bank = stores
    no_findings = {"intent": "no_findings", "refs": []}
    state, _ = chat(blanked, bank, [REVIEW, no_findings, no_findings], "review pack-03")
    assert state["result_set"]["review"]["completeness"] == "partial"
    assert "no_findings needs a complete review" in state["turn"]["refusals"][0]


def test_a_partial_review_renders_its_skipped_checks(stores):
    _, blanked, bank = stores
    state, _ = chat(blanked, bank, [REVIEW, {"intent": "findings", "refs": []}], "review pack-03")
    assert state["answer"].splitlines()[1:] == [
        "Review partial: 0 findings.",
        "- not checked: hectares (not stored: farms.stated_hectares)",
        "- not checked: machinery (not stored: machinery_list.total_eur)",
        "- not checked: undisclosed_loan (a declared loan id was rejected)",
    ]


def test_a_tool_runs_once_per_turn_with_the_same_parameters(stores):
    db, _, bank = stores
    parcels, animals = (
        {"tool": "list_values", "params": {"entity": entity}} for entity in ("parcels", "animals")
    )
    answer = {"intent": "values", "refs": ["s1.r1"]}
    state, model = chat(db, bank, [parcels, parcels, animals, answer])
    assert state["turn"]["steps"] == 2  # other parameters are another call
    [reason] = state["turn"]["refusals"]
    assert reason.startswith("list_values already ran this turn")
    assert model.contexts[2]["refusal"] == reason
    assert state["turn"]["intent"] == "values"


def test_the_same_tool_runs_again_in_a_later_turn(stores):
    db, _, bank = stores
    model = FakeModel(
        [
            [LOANS, {"intent": "values", "refs": ["s1.r1"]}],
            [LOANS, {"intent": "cannot_answer", "refs": []}],
        ]
    )
    graph = build(db, bank, model, 6)
    ask(graph, "c1", "review pack-10")
    turn = ask(graph, "c1", "What bank loans does this farm have?")["turn"]
    assert (turn["steps"], turn["refusals"]) == (1, [])


def test_the_step_limit_ends_the_turn_without_another_tool_run(stores):
    db, _, bank = stores
    state, model = chat(db, bank, [REVIEW, LOANS, FACTS], limit=2)
    assert state["turn"]["steps"] == 2 and len(model.contexts) == 3
    assert state["answer"] == f"{PACK_10}\nCannot answer: step limit of 2 tool steps."


def test_missing_data_allows_only_cannot_answer_which_lists_what_is_missing(stores):
    _, blanked, bank = stores
    facts = {"tool": "farm_facts", "params": {}}
    values = {"intent": "values", "refs": ["s1.r1"]}
    state, _ = chat(
        blanked, bank, [facts, values, {"intent": "cannot_answer", "refs": []}], "review pack-03"
    )
    assert "data is missing this turn" in state["turn"]["refusals"][0]
    lines = state["answer"].splitlines()
    assert lines[1] == "Cannot answer: missing data."
    assert state["turn"]["stop_reason"] == "missing data"  # the rendered reason, for evaluation
    assert lines[2].startswith("- missing stated_hectares: ")
    assert lines[2].endswith("(application_form.pdf, column value, page 1, row 2, table summary)")


def test_the_model_only_sees_rows_returned_in_its_own_turn(stores):
    db, _, bank = stores
    _, model = chat(db, bank, [REVIEW, {"intent": "findings", "refs": FINDINGS_10}])
    first, second = model.contexts
    assert first["rows"] == [] and first["refusal"] is None
    assert [r["ref"] for r in second["rows"]] == FINDINGS_10
    assert "filter_results" not in second["tools"]


def test_a_fake_model_out_of_script_is_an_error(stores):
    db, _, bank = stores
    with pytest.raises(RuntimeError, match="no action 1 for turn 1"):
        chat(db, bank, [])


def test_a_fake_model_script_file_holds_a_list_of_actions_per_turn(tmp_path):
    path = tmp_path / "script.json"
    path.write_text(json.dumps([[REVIEW, "raw text"]]))
    model = FakeModel.from_file(path)
    assert model.next_action({"turn": 1}, {}) == json.dumps(REVIEW)
    assert model.next_action({"turn": 1}, {}) == "raw text"


@pytest.mark.parametrize(("value", "expected"), [(None, 6), ("3", 3), ("0", None), ("x", None)])
def test_max_steps_is_a_positive_integer_with_a_default_of_six(value, expected):
    environ = {} if value is None else {"MAX_STEPS": value}
    if expected is None:
        with pytest.raises(ValueError, match="MAX_STEPS"):
            max_steps(environ)
    else:
        assert max_steps(environ) == expected


@pytest.mark.parametrize(("store", "completeness"), [(0, "complete"), (1, "partial")])
def test_after_a_review_without_rows_the_model_sees_the_review(stores, store, completeness):
    db, bank = stores[store], stores[2]
    answer = {"intent": "no_findings" if completeness == "complete" else "findings", "refs": []}
    state, model = chat(db, bank, [REVIEW, answer], "review pack-03")
    before, after = model.contexts
    assert (before["steps"], before["review"], before["rows"]) == (0, None, [])
    assert (after["steps"], after["rows"]) == (1, [])
    assert after["review"]["completeness"] == completeness and after["review"]["refs"] == []
    assert state["turn"]["refusals"] == []


def allowed(**turn):
    """The tools and the answers (intent -> refs schema) a model may propose."""
    turn = {
        "ran": [],
        "refusals": [],
        "fresh": [],
        "missing": [],
        "review": None,
        "kyc": None,
    } | turn
    tools, answers = [], {}
    for action in steps.allowed_actions(turn)["anyOf"]:
        properties = action["properties"]
        if "tool" in properties:
            tools.append(properties["tool"]["const"])
        else:
            answers[properties["intent"]["const"]] = properties["refs"]
    return set(tools), answers


def test_after_a_kyc_check_the_model_may_only_show_all_of_it_or_decline():
    refs = ["s1.r1", "s1.r2"]
    tools, answers = allowed(fresh=refs, kyc={"refs": refs, "outcome": "no_match"})
    assert tools == set() and answers == {"kyc": {"const": refs}, "cannot_answer": {"const": []}}


def test_before_a_tool_ran_the_model_may_run_any_tool_or_decline():
    tools, answers = allowed()
    assert tools == set(steps.CATALOGUE)
    assert answers == {"cannot_answer": {"const": []}}


def test_after_a_tool_the_model_may_cite_only_its_rows_and_after_a_repeat_only_answer():
    turn = {"ran": [LOANS], "fresh": ["s1.r1", "s1.r2"]}
    tools, answers = allowed(**turn)
    assert tools == set(steps.CATALOGUE)
    assert answers["values"]["items"] == {"enum": ["s1.r1", "s1.r2"]}
    tools, answers = allowed(**turn, refusals=["bank_loans already ran"])
    assert tools == set() and set(answers) == {"values", "cannot_answer"}


def test_missing_data_leaves_no_values_answer():
    _, answers = allowed(ran=[FACTS], fresh=["s1.r1"], missing=[{"field": "stated_hectares"}])
    assert set(answers) == {"cannot_answer"}


@pytest.mark.parametrize(
    ("completeness", "refs", "intent"),
    [
        ("complete", ["s1.r1"], "findings"),
        ("partial", [], "findings"),
        ("complete", [], "no_findings"),
    ],
)
def test_after_a_review_only_its_own_outcome_can_be_answered(completeness, refs, intent):
    review = {"completeness": completeness, "refs": refs}
    tools, answers = allowed(ran=[REVIEW], fresh=refs, review=review)
    assert tools == set()
    assert answers == {intent: {"const": refs}, "cannot_answer": {"const": []}}
