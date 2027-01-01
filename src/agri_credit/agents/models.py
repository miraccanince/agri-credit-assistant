"""Chat models behind the assistant: one JSON action per call (docs/design/assistant.md)."""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol


class ChatModel(Protocol):
    # one JSON action; `allowed` is the JSON schema of the actions that are valid now
    def next_action(self, context: dict, allowed: dict) -> str: ...


class PromptModel(Protocol):
    # one JSON reply to `context` that fits the schema `allowed`, under a given system prompt
    def chat(self, system: str, context: dict, allowed: dict) -> str: ...


class FakeModel:
    """Replays a script: a list per turn of actions, each a JSON object or a raw string.

    It tests the loop, validation and rendering, not answer quality. Running out of script is
    an error, so a test cannot pass on an action it did not script.
    """

    def __init__(self, script: list[list]):
        self.script = script
        self.contexts: list[dict] = []  # every context received, in order

    @classmethod
    def from_file(cls, path: Path) -> "FakeModel":
        return cls(json.loads(path.read_text()))

    def next_action(self, context: dict, allowed: dict) -> str:
        turn = context["turn"]
        used = sum(1 for c in self.contexts if c["turn"] == turn)
        actions = self.script[turn - 1] if turn <= len(self.script) else []
        if used >= len(actions):
            raise RuntimeError(f"fake model script has no action {used + 1} for turn {turn}")
        self.contexts.append(context)
        action = actions[used]
        return action if isinstance(action, str) else json.dumps(action)


SYSTEM_PROMPT = """You choose the next step of an assistant that looks up facts about one farm
loan applicant. Reply with exactly one JSON object and nothing else, either
a tool step: {"tool": NAME, "params": {...}} or
an answer: {"intent": INTENT, "refs": [REF, ...]}.
Tools run for the bound applicant only. They return:
- farm_facts {}: the stated values, which the applicants gave themselves on the application form:
  business name, company register id, requested loan amount, stated hectares (area), stated number
  of animals
- list_values {"entity": ...}: values from the other documents:
  totals: every sum: the hectares of all parcels together, the number of all animals in the
  register together, the value of all machinery together
  parcels: each single parcel with its hectares and crop
  animals: the number of animals per category in the animal register
  machinery_items: each single machine with its value
  declared_loans: the loans the applicant listed on the application form
- bank_loans {}: the applicant's loans in the bank's own records: id, principal, start date
- review {}: checks all documents against each other and returns everything that is wrong,
  inconsistent, missing or needs a question to the applicant
Intents:
- values: cite the refs of all rows that answer the message, and only those
- findings: cite every finding ref of the review
- no_findings: the review is complete without findings; refs []
- cannot_answer: refs []; the value is in `missing`, or no tool returns what the message asks: a
  loan decision, a judgement of the person, a prediction, a text to write, or a fact not listed
How to choose:
- The message only names an applicant, as in "review ..." or "switch to ...": run review.
- Nothing in `rows` yet: run the one tool that returns what the message asks. Reply cannot_answer
  only when it is in none of the lists above.
- A question about a sum or a total needs `totals`, not the single values.
- `rows` holds what the message asks: answer now.
When `refusal` is set, your previous action was refused for that reason."""

# The prompt when the KYC tool is in the catalogue: each addition stands in the list it belongs to.
# Put at the end instead, they made the model decline questions about the form.
KYC_TOOL = """- kyc_check {}: the people who own or run the business, each checked against the
  sanctions list (KYC)
"""
KYC_INTENT = """- kyc: cite every ref of kyc_check
"""
KYC_SYSTEM_PROMPT = SYSTEM_PROMPT.replace("Intents:\n", f"{KYC_TOOL}Intents:\n").replace(
    "- cannot_answer: refs []", f"{KYC_INTENT}- cannot_answer: refs []"
)


class OllamaModel:
    """A local model through Ollama's `/api/chat` with structured output, via the standard
    library."""

    def __init__(self, model: str, host: str, timeout: float = 300):
        self.model, self.host, self.timeout = model, host.rstrip("/"), timeout

    def next_action(self, context: dict, allowed: dict) -> str:
        kyc = "kyc_check" in context.get("tools", ())
        return self.chat(KYC_SYSTEM_PROMPT if kyc else SYSTEM_PROMPT, context, allowed)

    def chat(self, system: str, context: dict, allowed: dict) -> str:
        """One structured reply to `context` under another system prompt."""
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(context)},
            ],
            "format": allowed,
            "stream": False,
            "think": False,
            "options": {"temperature": 0},
        }
        request = urllib.request.Request(
            f"{self.host}/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read())["message"]["content"]
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Ollama at {self.host} is not reachable: {error}") from error


def model_from_env(environ=os.environ) -> ChatModel:
    """The model named by `ASSISTANT_MODEL` (default `fake`) and its settings."""
    backend = environ.get("ASSISTANT_MODEL", "fake")
    if backend == "fake":
        if not environ.get("FAKE_MODEL_SCRIPT"):
            raise ValueError("ASSISTANT_MODEL=fake needs FAKE_MODEL_SCRIPT, a script file path")
        return FakeModel.from_file(Path(environ["FAKE_MODEL_SCRIPT"]))
    if backend == "ollama":
        if not environ.get("OLLAMA_MODEL"):
            raise ValueError("ASSISTANT_MODEL=ollama needs OLLAMA_MODEL, an Ollama model name")
        host = environ.get("OLLAMA_HOST", "http://localhost:11434")
        return OllamaModel(environ["OLLAMA_MODEL"], host)
    raise ValueError(f"ASSISTANT_MODEL must be fake or ollama, got {backend!r}")
