"""Chat models behind the assistant: one JSON action per call (docs/design/assistant.md)."""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol


class ChatModel(Protocol):
    def next_action(self, context: dict) -> str: ...  # one JSON action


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

    def next_action(self, context: dict) -> str:
        turn = context["turn"]
        used = sum(1 for c in self.contexts if c["turn"] == turn)
        actions = self.script[turn - 1] if turn <= len(self.script) else []
        if used >= len(actions):
            raise RuntimeError(f"fake model script has no action {used + 1} for turn {turn}")
        self.contexts.append(context)
        action = actions[used]
        return action if isinstance(action, str) else json.dumps(action)


SYSTEM_PROMPT = """You choose the next step of an assistant that reviews one farm loan applicant.
Reply with exactly one JSON object and nothing else, either
a tool step: {"tool": NAME, "params": {...}} or
an answer: {"intent": INTENT, "refs": [REF, ...]}.
Tools run for the bound applicant only; never pass a farm id, pack or name.
Tools (`tools` in the context lists each parameter and its allowed values):
- farm_facts {}: application form values
- list_values {"entity": ...}: stored values of one entity
- bank_loans {}: the applicant's bank loans
- review {}: the rule findings and whether the review is complete
Intents:
- findings: cite exactly every finding ref of the review run this turn
- no_findings: the review run this turn is complete without findings; refs []
- values: cite the value or loan refs returned this turn
- cannot_answer: refs []; when the question is out of scope or data is missing
Cite only refs listed in `rows`. `steps` counts the tools run this turn; when it is 0, run a
tool first. A tool can return no rows: `review` is this turn's review (null until one runs),
with its completeness and finding refs. After a review, answer from it: findings when it has
refs or is partial, no_findings when it is complete with no refs. After any other tool, as soon
as `rows` holds what the message asks, answer with values and the refs of those rows. Do not
repeat a tool.
When `refusal` is set, your previous action was refused for that reason."""

# Structured output: one of the two action shapes, nothing else.
ACTION_SCHEMA = {
    "anyOf": [
        {
            "type": "object",
            "properties": {"tool": {"type": "string"}, "params": {"type": "object"}},
            "required": ["tool", "params"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "intent": {"type": "string"},
                "refs": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["intent", "refs"],
            "additionalProperties": False,
        },
    ]
}


class OllamaModel:
    """A local model through Ollama's `/api/chat` with structured output, via the standard
    library."""

    def __init__(self, model: str, host: str, timeout: float = 300):
        self.model, self.host, self.timeout = model, host.rstrip("/"), timeout

    def next_action(self, context: dict) -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(context)},
            ],
            "format": ACTION_SCHEMA,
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
