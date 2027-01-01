import subprocess
import sys

import langfuse
import langfuse.langchain
import pytest
from langchain_core.callbacks import BaseCallbackHandler

from agri_credit.agents.assistant import ask, build
from agri_credit.agents.models import FakeModel
from agri_credit.agents.tracing import langfuse_tracer, tracer_from_env, untraced

KEYS = {"LANGFUSE_PUBLIC_KEY": "pk-lf-test", "LANGFUSE_SECRET_KEY": "sk-lf-test"}


class Recorder(BaseCallbackHandler):
    """Keeps every started run as (name, parent's name, metadata)."""

    def __init__(self):
        self.names, self.runs = {}, []

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, **kwargs):
        self.names[run_id] = kwargs.get("name")
        self.runs.append((self.names[run_id], self.names.get(parent_run_id), kwargs["metadata"]))


def test_tracing_is_off_by_default_and_never_imports_the_sdk():
    graph = object()
    assert tracer_from_env({}) is untraced
    assert untraced(graph, "c1", ["tag"]) is graph
    code = (
        "import sys; from agri_credit.agents.tracing import tracer_from_env; tracer_from_env({}); "
        "import agri_credit.agents.assistant; assert 'langfuse' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


@pytest.mark.parametrize(
    "environ",
    [
        {"TRACING": "on"},
        {"TRACING": "langfuse"},
        {"TRACING": "langfuse", **KEYS, **{"LANGFUSE_SECRET_KEY": ""}},
    ],
)
def test_wrong_settings_are_refused(environ):
    with pytest.raises(ValueError, match="TRACING"):
        tracer_from_env(environ)


def test_the_default_server_is_local(monkeypatch):
    clients = []
    monkeypatch.setattr(langfuse, "Langfuse", lambda **kwargs: clients.append(kwargs))
    monkeypatch.setattr(langfuse.langchain, "CallbackHandler", lambda **kwargs: Recorder())
    tracer_from_env({"TRACING": "langfuse", **KEYS})
    tracer_from_env({"TRACING": "langfuse", **KEYS, "LANGFUSE_BASE_URL": "http://other:3000"})
    assert [c["base_url"] for c in clients] == ["http://localhost:3000", "http://other:3000"]


def test_a_turn_is_one_trace_with_a_span_per_step_and_tool_call(stores):
    db, _, bank = stores
    recorder = Recorder()
    review = {"tool": "review", "params": {}}
    answer = {"intent": "findings", "refs": [f"s1.r{n}" for n in range(1, 5)]}
    graph = build(db, bank, FakeModel([[review, answer]]), 6)
    graph = langfuse_tracer(recorder)(graph, "c1", ["scenario:x", "difficulty:easy"])

    ask(graph, "c1", "review pack-10")
    ask(graph, "c1", "only the hectares ones")

    roots = [(name, meta) for name, parent, meta in recorder.runs if parent is None]
    assert [name for name, _ in roots] == ["question", "question"]
    for _, meta in roots:
        assert meta["langfuse_session_id"] == "c1"
        assert meta["langfuse_tags"] == ["scenario:x", "difficulty:easy"]
    steps = [name for name, parent, _ in recorder.runs if parent == "question"]
    assert steps == [
        *["resolve", "propose", "validate", "run_tool", "propose", "validate", "render"],
        *["resolve", "filter", "render"],
    ]
    assert [name for name, parent, _ in recorder.runs if parent == "run_tool"] == [
        *["review", "after_tool"]
    ]
