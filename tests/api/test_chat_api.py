import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agri_credit.agents.assistant import ask, build
from agri_credit.agents.models import FakeModel
from agri_credit.agents.tracing import untraced
from agri_credit.api.app import MAX_MESSAGE, create_app
from agri_credit.api.sources import Sources
from agri_credit.api.turns import Turns
from agri_credit.ingestion import ingest
from agri_credit.ingestion.store import read_only
from agri_credit.tools.rules import BANK_RECORDS

UI = Path(__file__).resolve().parents[2] / "ui"
REVIEW = {"tool": "review", "params": {}}
FINDINGS = {"intent": "findings", "refs": [f"s1.r{n}" for n in range(1, 5)]}


@pytest.fixture(scope="module")
def files(sets, tmp_path_factory):
    _, blind = sets
    db = tmp_path_factory.mktemp("api") / "packs.sqlite"
    ingest.ingest_set(blind, db)
    return db, blind / BANK_RECORDS


class Client:
    def __init__(self, files, script):
        self.traced = []  # the id of every conversation that reached the assistant

        def trace(graph, conversation):
            self.traced.append(conversation)
            return untraced(graph, conversation)

        turns = Turns(lambda: tuple(map(read_only, files)), FakeModel(script), 6, trace)
        db, bank = files
        self.http = TestClient(create_app(turns, Sources(bank.parent, db), UI))

    def send(self, message, conversation="c1"):
        body = {"conversation": conversation, "message": message}
        response = self.http.post("/api/chat", json=body)
        assert response.status_code == 200
        return [json.loads(line) for line in response.text.splitlines()]


def test_a_review_and_a_filter_stream_steps_then_the_terminal_answer(files, stores):
    client = Client(files, [[REVIEW, FINDINGS]])
    db, _, bank = stores
    terminal = build(db, bank, FakeModel([[REVIEW, FINDINGS]]), 6)

    step, review = client.send("review pack-10")
    expected = ask(terminal, "t", "review pack-10")
    assert step == {"event": "step", "kind": "tool", "tool": "review", "params": {}, "rows": 4}
    assert review["event"] == "answer"
    assert review["text"] == expected["answer"]
    assert review["applicant"]["pack"] == "pack-10"
    assert (review["intent"], review["completeness"]) == ("findings", "complete")
    stored = expected["result_set"]["rows"]
    assert review["rows"] == [
        {k: row[k] for k in ("ref", "kind", "data", "sources")} for row in stored
    ]

    step, filtered = client.send("only the hectares ones")
    assert step == {"event": "step", "kind": "filter", "rows": 1, "of": 4}
    assert filtered["text"] == ask(terminal, "t", "only the hectares ones")["answer"]
    assert [row["data"]["type"] for row in filtered["rows"]] == ["hectares"]
    assert filtered["filter"]["of"] == 4


def test_model_text_is_never_sent(files):
    client = Client(files, [["SECRET one", {"tool": "SECRET two", "params": {}}]])
    events = client.send("review pack-10")
    assert [e.get("kind") for e in events] == ["refused", "refused", None]
    assert (events[-1]["intent"], events[-1]["stop_reason"]) == ("cannot_answer", "refused step")
    assert "SECRET" not in json.dumps(events)


def test_conversations_share_nothing(files):
    client = Client(files, [[REVIEW, FINDINGS]])
    client.send("review pack-10", "c1")
    [answer] = client.send("only the hectares ones", "c2")
    assert (answer["intent"], answer["applicant"]) == ("nothing_to_filter", None)


def test_each_conversation_starts_the_script_and_its_trace_session_once(files):
    client = Client(files, [[REVIEW, FINDINGS]])
    first, second = client.send("review pack-10", "c1"), client.send("review pack-10", "c2")
    assert first == second
    assert first[-1]["intent"] == "findings"
    client.send("only the hectares ones", "c1")
    assert client.traced == ["c1", "c2"]


def test_a_model_failure_is_an_error_event_and_the_server_keeps_answering(files):
    client = Client(files, [[], [REVIEW, FINDINGS]])
    [error] = client.send("review pack-10")
    assert error["event"] == "error"
    assert "no action 1 for turn 1" in error["message"]
    assert client.send("review pack-10")[-1]["intent"] == "findings"


@pytest.mark.parametrize(
    "body",
    [
        {"conversation": "c1", "message": "  "},
        {"conversation": "c1", "message": "x" * (MAX_MESSAGE + 1)},
        {"conversation": "", "message": "review pack-10"},
        {"message": "review pack-10"},
    ],
)
def test_invalid_requests_are_refused_without_a_turn(files, body):
    client = Client(files, [])
    assert client.http.post("/api/chat", json=body).status_code == 422
    assert client.traced == []


def test_the_web_chat_and_every_file_it_loads_are_served(files):
    http = Client(files, []).http
    page = http.get("/")
    assert page.headers["content-type"].startswith("text/html")
    loaded = re.findall(r'(?:src|href)="([^"]+)"', page.text)
    assert "cards.js" in loaded
    for path in [*loaded, "chat/chat.css"]:
        assert http.get(f"/{path}").status_code == 200, path
