"""The assistant and the KYC service over real HTTP, and the assistant with a service that fails."""

import json
import socket
import threading
import time
from contextlib import contextmanager, nullcontext

import httpx
import pytest
import uvicorn

from agri_credit.agents.assistant import ask, build, shown_rows
from agri_credit.agents.models import FakeModel
from agri_credit.api.turns import answer
from agri_credit.kyc.check import COMPANY_REGISTER, SANCTIONS_LIST, check_applicant
from agri_credit.kyc.service import create_app
from agri_credit.tools.kyc import KycClient, KycUnavailable, kyc_from_env

HANA = {"name": "Hana Verlin", "birth_date": "1971-04-02", "role": "owner"}
NOOR = {"name": "Noor Tolhuis", "birth_date": "1980-01-31", "role": "director"}
LISTED = {"entry_id": "SL-0014", "name": "Hana Verllin", "birth_date": "", "country": "Aldoria"}
KYC = {"tool": "kyc_check", "params": {}}
QUESTION = "Is anyone behind this business on a sanctions list?"


@contextmanager
def served(check, observe=lambda request, traceparent: nullcontext()):
    """The service on a free port, in a thread; its URL."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    app = create_app(check, url, observe)
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the service did not start"
        time.sleep(0.01)
    try:
        yield url
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def rules_for(db, people, name=None):
    """The fixed rules with a register that holds only pack-10's applicant."""
    register_id, business = db.execute(
        "SELECT register_id, business_name FROM farms WHERE farm_id = 'F-010'"
    ).fetchone()
    record = {"register_id": register_id, "name": name or business, "people": people}
    return lambda register_id, business_name: check_applicant(
        register_id, business_name, {record["register_id"]: record}, [LISTED]
    )


def conversation(stores, kyc, turns):
    """The state after each turn about pack-10; the first one only binds it."""
    db, _, bank = stores
    declined = {"intent": "cannot_answer", "refs": []}
    model = FakeModel([[declined], *(actions for _, actions in turns)])
    graph = build(db, bank, model, 6, kyc)
    ask(graph, "c1", "review pack-10")
    return [ask(graph, "c1", message) for message, _ in turns], model


def test_the_answer_shows_each_person_with_outcome_reason_and_sources(stores):
    with served(rules_for(stores[0], [HANA, NOOR])) as url:
        kyc = {"intent": "kyc", "refs": ["s1.r1", "s1.r2"]}
        [state], model = conversation(stores, KycClient(url), [(QUESTION, [KYC, kyc])])
    lines = state["answer"].splitlines()
    register_id = stores[0].execute("SELECT register_id FROM farms WHERE farm_id='F-010'")
    (record,) = register_id.fetchone()
    assert lines[1:] == [
        "KYC check: needs_review. A person decides what it means.",
        "- s1.r1 Hana Verlin (owner, 1971-04-02): needs_review; "
        "SL-0014: similar name, no usable birth date on the list",
        f"  source: company_register.json, record {record}, field people.0",
        "  source: sanctions_list.csv, row SL-0014",
        "- s1.r2 Noor Tolhuis (director, 1980-01-31): no_match; no similar name on the list",
        f"  source: company_register.json, record {record}, field people.1",
    ]
    shown = answer(state)
    assert shown["intent"] == "kyc" and [r["kind"] for r in shown["rows"]] == ["person"] * 2
    assert "kyc_check" in model.contexts[-1]["tools"] and "kyc" in model.contexts[-1]["intents"]


def test_an_unconfirmed_applicant_is_one_row_with_the_form_as_source(stores):
    with served(rules_for(stores[0], [HANA], name="Another Farm Ltd")) as url:
        kyc = {"intent": "kyc", "refs": ["s1.r1"]}
        [state], _ = conversation(stores, KycClient(url), [(QUESTION, [KYC, kyc])])
    (row,) = shown_rows(state)
    assert (row["data"]["role"], row["data"]["outcome"]) == ("applicant", "needs_review")
    assert "Another Farm Ltd" in row["data"]["reason"] and "Hana" not in state["answer"]
    assert {source["file"] for source in row["sources"]} == {"application_form.pdf"}


def test_leaving_out_a_person_is_refused(stores):
    with served(rules_for(stores[0], [HANA, NOOR])) as url:
        part = {"intent": "kyc", "refs": ["s1.r2"]}
        [state], _ = conversation(stores, KycClient(url), [(QUESTION, [KYC, part, part])])
    assert state["turn"]["stop_reason"] == "refused step"
    assert "exactly the rows" in state["turn"]["refusals"][0]


def slow(register_id, business_name):
    time.sleep(0.5)


def broken(register_id, business_name):
    raise RuntimeError("internal detail")


@pytest.mark.parametrize(
    ("check", "timeout", "reason"),
    [
        (None, 5, "it could not be reached or failed"),
        (broken, 5, "it could not be reached or failed"),
        (slow, 0.2, "no answer within 0.2 seconds"),
        (lambda *_, **__: {"outcome": "clear", "people": []}, 5, "its answer could not be read"),
    ],
)
def test_without_an_answer_the_user_is_told_and_other_questions_work(
    stores, check, timeout, reason
):
    loans = [{"tool": "bank_loans", "params": {}}, {"intent": "values", "refs": ["s1.r1"]}]
    turns = [(QUESTION, [KYC]), ("What bank loans does this farm have?", loans)]
    with served(check) if check else nullcontext("http://127.0.0.1:9/") as url:
        (failed, other), _ = conversation(stores, KycClient(url, timeout), turns)
    assert failed["answer"].splitlines()[1:] == [
        f"Cannot answer: the KYC service gave no result: {reason}."
    ]
    assert other["turn"]["intent"] == "values" and "bank loan" in other["answer"]


def test_the_service_gets_only_the_two_fields_and_the_trace(stores):
    seen = []

    def observe(request, traceparent):
        seen.append((request, traceparent))
        return nullcontext()

    parent = f"00-{'a' * 32}-{'b' * 16}-01"
    with served(rules_for(stores[0], [HANA]), observe) as url:
        KycClient(url, traceparent=lambda: parent).check("CR-1", None)
        KycClient(url).check(None, None)
    assert seen == [
        ({"register_id": "CR-1", "business_name": None}, parent),
        ({"register_id": None, "business_name": None}, None),
    ]


def test_a_request_with_other_fields_is_refused_and_the_card_names_the_service():
    with served(lambda **_: pytest.fail("the check must not run")) as url:
        card = httpx.get(f"{url}.well-known/agent-card.json").json()
        message = {"messageId": "1", "role": "ROLE_USER", "parts": [{"data": {"farm_id": "F-1"}}]}
        body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": message}}
        reply = httpx.post(url, json=body, headers={"A2A-Version": "1.0"}).json()
    assert card["supportedInterfaces"][0]["url"] == url
    assert "register_id" in reply["error"]["message"]


def test_without_a_service_the_model_has_no_kyc_tool(stores):
    [state], model = conversation(stores, None, [(QUESTION, [KYC, KYC])])
    assert state["turn"]["refusals"][0] == "unknown tool 'kyc_check'"
    assert "kyc" not in json.dumps(model.contexts[0]["tools"]) + str(model.contexts[0]["intents"])


def test_the_settings():
    assert kyc_from_env({}) is None and kyc_from_env({"KYC_URL": ""}) is None
    with pytest.raises(ValueError, match="KYC_TIMEOUT"):
        kyc_from_env({"KYC_URL": "http://x", "KYC_TIMEOUT": "0"})
    with pytest.raises(KycUnavailable):
        kyc_from_env({"KYC_URL": "http://127.0.0.1:9", "KYC_TIMEOUT": "2"}).check(None, None)


def test_the_assistant_side_never_names_the_private_files():
    from pathlib import Path

    import agri_credit

    root = Path(agri_credit.__file__).parent
    for folder in ("agents", "api", "tools"):
        for path in (root / folder).glob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert COMPANY_REGISTER not in text and SANCTIONS_LIST not in text, path
            assert "kyc.check" not in text, path
