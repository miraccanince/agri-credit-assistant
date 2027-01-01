"""Validation of model actions: tool steps and answers (docs/design/assistant.md).

Every function returns the reason an action is refused, or None when it is valid.
"""

import json

from agri_credit.tools.read import ENTITIES, ID_PATTERN

# Model tools and their closed parameter schemas: name -> allowed values.
CATALOGUE = {
    "farm_facts": {},
    "list_values": {"entity": ENTITIES},
    "bank_loans": {},
    "review": {},
}
KYC_CATALOGUE = {**CATALOGUE, "kyc_check": {}}  # when a KYC service is configured
MODEL_INTENTS = ("findings", "no_findings", "values", "cannot_answer")
KYC_INTENTS = (*MODEL_INTENTS, "kyc")
BOUND = "the applicant is bound by the conversation"
BINDING_PARAMS = {"farm_id", "farm", "pack", "applicant", "business_name"}


def allowed_actions(turn: dict, catalogue: dict = CATALOGUE) -> dict:
    """The JSON schema for the next action of a model with structured output, so that it can only
    propose a known tool or cite rows it has. `step_refusal` and `answer_refusal` still decide.

    A tool that already ran stays in the schema: a model that wants to repeat it has what it
    needs, and without the choice it calls every other tool instead. The refusal of the repeat
    then leaves only answers."""
    review, missing, refs = turn["review"], turn["missing"], turn["fresh"]
    if review is not None:
        intent = "findings" if review["refs"] or review["completeness"] != "complete" else None
        return _any_of(
            _answer(intent or "no_findings", {"const": review["refs"]}), _answer("cannot_answer")
        )
    if turn["kyc"] is not None:
        return _any_of(_answer("kyc", {"const": turn["kyc"]["refs"]}), _answer("cannot_answer"))
    actions = []
    if not (turn["ran"] and turn["refusals"]):
        actions = tool_steps(catalogue)
    if refs and not missing:
        some = {"type": "array", "items": {"enum": refs}, "minItems": 1}
        actions.insert(0, _answer("values", some))
    return _any_of(*actions, _answer("cannot_answer"))


def tool_steps(catalogue: dict) -> list[dict]:
    """The JSON schema of every tool step of the catalogue, one per parameter value."""
    return [
        _object(tool={"const": tool}, params=_object(**params))
        for tool, schema in catalogue.items()
        for params in _params(schema)
    ]


def _params(schema: dict) -> list[dict]:
    """Every combination of the closed parameters of a tool; at most one parameter exists."""
    return [{name: {"const": v}} for name, values in schema.items() for v in values] or [{}]


def _answer(intent: str, refs: dict | None = None) -> dict:
    return _object(intent={"const": intent}, refs=refs or {"const": []})


def _object(**properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _any_of(*schemas: dict) -> dict:
    return {"anyOf": list(schemas)}


def parse(proposal: str) -> tuple[str, dict] | None:
    """`("tool", action)` or `("answer", action)`, or None when it is neither."""
    try:
        action = json.loads(proposal)
    except (TypeError, ValueError):
        return None
    if not isinstance(action, dict):
        return None
    if set(action) == {"tool", "params"} and isinstance(action["params"], dict):
        return "tool", action
    if set(action) == {"intent", "refs"}:
        return "answer", action
    return None


def step_refusal(
    step: dict, bound: bool, ran: list[dict], catalogue: dict = CATALOGUE
) -> str | None:
    """`ran` are the tool steps that already ran this turn."""
    tool, params = step["tool"], step["params"]
    if not isinstance(tool, str):
        return "tool must be a name from the catalogue"
    if tool not in catalogue:
        return f"unknown tool {tool!r}"
    if BINDING_PARAMS & set(params) or any(
        isinstance(v, str) and ID_PATTERN.search(v) for v in params.values()
    ):
        return BOUND
    schema = catalogue[tool]
    if set(params) != set(schema):
        return f"{tool} takes {sorted(schema) or 'no parameters'}, got {sorted(params)}"
    for name, allowed in schema.items():
        if params[name] not in allowed:
            return f"{name} must be one of {', '.join(allowed)}"
    if not bound:
        return "no applicant is bound"
    if step in ran:
        return (
            f"{tool} already ran this turn and its rows are in `rows`: do not call it again; "
            "reply with an answer, an object with intent and refs"
        )
    return None


def answer_refusal(answer: dict, turn: dict, rows: dict[str, dict]) -> str | None:
    """`rows` are the current result set's rows by ref."""
    intent, refs = answer["intent"], answer["refs"]
    if intent not in KYC_INTENTS:
        return f"unknown intent {intent!r}"
    if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
        return "refs must be a list of reference ids"
    if len(set(refs)) != len(refs):
        return "refs must not repeat"
    for ref in refs:
        if ref not in rows:
            return f"reference {ref} is not in the current result set"
        if ref not in turn["fresh"]:
            return f"reference {ref} was not returned by a tool this turn"

    review = turn["review"]
    if intent == "findings":
        if review is None:
            return "findings needs a review this turn"
        if set(refs) != set(review["refs"]):
            return "findings must cite exactly the findings of this turn's review"
        if not refs and review["completeness"] == "complete":
            return "the review is complete without findings"
    elif intent == "no_findings":
        if review is None or review["refs"] or review["completeness"] != "complete":
            return "no_findings needs a complete review without findings this turn"
        if refs:
            return "no_findings cites no references"
    elif intent == "kyc":
        if turn["kyc"] is None:
            return "kyc needs a kyc_check this turn"
        if set(refs) != set(turn["kyc"]["refs"]):
            return "kyc must cite exactly the rows of this turn's kyc_check"
    elif intent == "values":
        if not refs:
            return "values needs references"
        if any(rows[ref]["kind"] not in ("value", "loan") for ref in refs):
            return "values cites only value or loan rows"
        if turn["missing"]:
            return "data is missing this turn; only cannot_answer is possible"
    elif refs:  # cannot_answer
        return "cannot_answer cites no references"
    return None
