"""Chat models behind the assistant: one JSON action per call (docs/design/assistant.md)."""

import json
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
