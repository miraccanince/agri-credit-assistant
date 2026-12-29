import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from agri_credit.agents.assistant import ask, build
from agri_credit.agents.models import FakeModel, OllamaModel, model_from_env
from agri_credit.agents.render import source_text
from agri_credit.ingestion.ingest import ingest_set
from agri_credit.ingestion.store import read_only
from agri_credit.tools import rules

ROOT = Path(__file__).resolve().parents[1]
REVIEW = {"tool": "review", "params": {}}


@contextmanager
def connections(blind, db):
    con, bank = read_only(db), read_only(blind / rules.BANK_RECORDS)
    try:
        yield con, bank
    finally:
        con.close()
        bank.close()


@pytest.fixture(scope="module")
def ingested(sets, tmp_path_factory):
    _, blind = sets
    db = tmp_path_factory.mktemp("chat") / "packs.sqlite"
    ingest_set(blind, db)
    return blind, db


def test_the_command_reviews_and_filters_with_the_fake_backend(ingested, tmp_path):
    blind, db = ingested
    script = tmp_path / "script.json"
    script.write_text(
        json.dumps([[REVIEW, {"intent": "findings", "refs": [f"s1.r{n}" for n in range(1, 5)]}]])
    )
    env = {**os.environ, "ASSISTANT_MODEL": "fake", "FAKE_MODEL_SCRIPT": str(script)}
    env.pop("MAX_STEPS", None)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "chat.py"), "--set", str(blind), "--db", str(db)],
        input="review pack-10\n\nonly the hectares ones\n",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    review, filtered = result.stdout.strip().split("\n\n")
    with connections(blind, db) as (con, bank):
        expected = [f for f in rules.run(con, bank) if f["pack"] == "pack-10"]
    assert review.splitlines()[1] == "Review complete: 4 findings."
    for finding in expected:
        assert all(f"  source: {source_text(s)}" in review for s in finding["sources"])
    hectares = next(f for f in expected if f["type"] == "hectares")
    assert filtered.splitlines()[1] == "Filtered: hectares findings, 1 of 4 rows."
    assert all(f"  source: {source_text(s)}" in filtered for s in hectares["sources"])
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("environ", "error"),
    [
        ({}, "needs FAKE_MODEL_SCRIPT"),
        ({"ASSISTANT_MODEL": "ollama"}, "needs OLLAMA_MODEL"),
        ({"ASSISTANT_MODEL": "openai"}, "must be fake or ollama"),
    ],
)
def test_the_model_settings_fail_with_the_missing_setting(environ, error):
    with pytest.raises(ValueError, match=error):
        model_from_env(environ)


def test_the_model_settings_choose_the_backend(tmp_path):
    script = tmp_path / "script.json"
    script.write_text("[]")
    assert isinstance(model_from_env({"FAKE_MODEL_SCRIPT": str(script)}), FakeModel)
    ollama = model_from_env({"ASSISTANT_MODEL": "ollama", "OLLAMA_MODEL": "m"})
    assert (ollama.model, ollama.host) == ("m", "http://localhost:11434")


def test_the_ollama_model_posts_one_structured_chat_request():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            received.append((self.path, json.loads(self.rfile.read(length))))
            body = json.dumps({"message": {"content": '{"tool": "review", "params": {}}'}})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    model = OllamaModel("local-model", f"http://127.0.0.1:{server.server_port}/")
    assert model.next_action({"turn": 1}, {"type": "object"}) == '{"tool": "review", "params": {}}'
    server.server_close()

    path, body = received[0]
    assert path == "/api/chat"
    assert body["model"] == "local-model" and body["format"] == {"type": "object"}
    assert body["stream"] is False
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert json.loads(body["messages"][1]["content"]) == {"turn": 1}


def test_an_unreachable_ollama_is_a_clear_error():
    with pytest.raises(RuntimeError, match="not reachable"):
        OllamaModel("m", "http://127.0.0.1:9", timeout=2).next_action({"turn": 1}, {})


def real_model(environ) -> OllamaModel:
    """The Ollama model of the environment, whatever ASSISTANT_MODEL says."""
    model = model_from_env({**environ, "ASSISTANT_MODEL": "ollama"})
    assert isinstance(model, OllamaModel)
    return model


def test_the_real_model_test_cannot_run_on_the_fake_backend(tmp_path):
    script = tmp_path / "script.json"
    script.write_text("[]")
    with pytest.raises(ValueError, match="needs OLLAMA_MODEL"):
        real_model({"ASSISTANT_MODEL": "fake", "FAKE_MODEL_SCRIPT": str(script)})
    fake_too = {"ASSISTANT_MODEL": "fake", "FAKE_MODEL_SCRIPT": str(script), "OLLAMA_MODEL": "m"}
    assert isinstance(real_model(fake_too), OllamaModel)


@pytest.mark.ollama
def test_a_real_model_reviews_pack_10_with_findings_and_sources_checked_in_code(ingested):
    blind, db = ingested
    with connections(blind, db) as (con, bank):
        graph = build(con, bank, real_model(os.environ), 6)
        state = ask(graph, "ollama", "review pack-10")
        expected = [f for f in rules.run(con, bank) if f["pack"] == "pack-10"]
    assert state["turn"]["intent"] == "findings", state["answer"]
    cited = {r["ref"]: r for r in state["result_set"]["rows"]}
    rows = [cited[ref] for ref in state["turn"]["answer"]["refs"]]
    by_type = sorted(rows, key=lambda r: r["data"]["type"])
    assert [(r["data"]["type"], r["sources"]) for r in by_type] == [
        (f["type"], f["sources"]) for f in expected
    ]
    for finding in expected:
        assert all(f"  source: {source_text(s)}" in state["answer"] for s in finding["sources"])
