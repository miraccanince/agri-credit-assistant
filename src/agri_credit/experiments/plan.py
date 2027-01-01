"""The single-plan workflow, the alternative to the assistant's loop in the experiment of
docs/design/agent-or-tool.md.

The model is called once per question and names every tool step up front. Code runs the steps and
shows everything they returned, so the model never sees a row. It stands in for the chat model of
the same graph: binding, validation, tools, filters and rendering are those of the loop.
"""

import json

from agri_credit.agents.models import SYSTEM_PROMPT, PromptModel
from agri_credit.agents.steps import tool_steps

MAX_PLAN = 3
_TOOLS = SYSTEM_PROMPT[SYSTEM_PROMPT.index("Tools run for") : SYSTEM_PROMPT.index("Intents:")]
PLAN_PROMPT = f"""You plan how an assistant looks up facts about one farm loan applicant. Reply with
exactly one JSON object and nothing else: {{"steps": [{{"tool": NAME, "params": {{...}}}}, ...]}}.
The steps run in order and the user sees every row they return, so name only what the message asks.
{_TOOLS}How to choose:
- The message only names an applicant, as in "review ..." or "switch to ...": run review.
- A question about a sum or a total needs `totals`, not the single values.
- No tool returns what the message asks (a loan decision, a judgement of the person, a prediction, a
  text to write, or a fact not listed): reply with no steps."""


class PlanModel:
    def __init__(self, model: PromptModel):
        self._model = model
        self._steps: list[dict] = []

    def next_action(self, context: dict, allowed: dict) -> str:
        first = context["steps"] == 0 and context["refusal"] is None
        if first:
            self._steps = self._plan(context)
        if self._steps and context["refusal"] is None:
            return json.dumps(self._steps.pop(0))
        return json.dumps(_answer(context))

    def _plan(self, context: dict) -> list[dict]:
        asked = {k: context[k] for k in ("message", "tools", "applicant")}
        items = {"anyOf": tool_steps(context["tools"])}
        schema = {
            "type": "object",
            "properties": {"steps": {"type": "array", "items": items, "maxItems": MAX_PLAN}},
            "required": ["steps"],
            "additionalProperties": False,
        }
        steps = json.loads(self._model.chat(PLAN_PROMPT, asked, schema))["steps"]
        return [step for i, step in enumerate(steps) if step not in steps[:i]]


def _answer(context: dict) -> dict:
    """The answer that shows everything the plan returned."""
    review, refs = context["review"], [row["ref"] for row in context["rows"]]
    if review is not None:
        clean = not review["refs"] and review["completeness"] == "complete"
        return {"intent": "no_findings" if clean else "findings", "refs": review["refs"]}
    if refs and not context["missing"]:
        return {"intent": "values", "refs": refs}
    return {"intent": "cannot_answer", "refs": []}
