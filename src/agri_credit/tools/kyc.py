"""The assistant's side of the KYC check: one A2A request to the KYC service.

Contract: docs/design/kyc.md (service). The assistant sends the register id and the business name
read from the application and gets outcomes with sources. It never opens the company register or
the sanctions list.
"""

import asyncio
import os
import sqlite3
from collections.abc import Callable
from typing import Literal

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_data_parts, new_data_message
from a2a.types import Role, SendMessageRequest
from a2a.utils.errors import A2AError
from pydantic import BaseModel, ValidationError

from agri_credit.tools.rules import stored_value

DEFAULT_TIMEOUT = 30.0  # seconds for the whole request
Outcome = Literal["match", "needs_review", "no_match"]


# Typed, because A2A data does not keep the order of keys and the sources are shown as text.
class EntrySource(BaseModel):
    file: str
    row: str


class PersonSource(BaseModel):
    file: str
    record: str
    field: str


class Entry(BaseModel):
    entry_id: str
    name: str
    birth_date: str
    outcome: Outcome
    reason: str
    source: EntrySource


class Person(BaseModel):
    name: str
    birth_date: str | None
    role: str
    outcome: Outcome
    reason: str
    source: PersonSource
    entries: list[Entry]


class Result(BaseModel):
    """What the service must answer; anything else counts as no answer."""

    register_problem: str | None
    outcome: Outcome
    people: list[Person]


class KycUnavailable(Exception):
    """The service gave no usable answer; the message is shown to the user."""


class KycClient:
    def __init__(
        self,
        url: str,
        timeout: float = DEFAULT_TIMEOUT,
        traceparent: Callable[[], str | None] = lambda: None,
    ):
        self._url, self._timeout, self._traceparent = url, timeout, traceparent

    def check(self, register_id: str | None, business_name: str | None) -> Result:
        message = new_data_message(
            {"register_id": register_id, "business_name": business_name}, role=Role.ROLE_USER
        )
        if traceparent := self._traceparent():
            message.metadata["traceparent"] = traceparent
        try:
            return Result.model_validate(asyncio.run(self._send(message)))
        except (TimeoutError, httpx.TimeoutException) as error:
            raise KycUnavailable(f"no answer within {self._timeout:g} seconds") from error
        except ValidationError as error:
            raise KycUnavailable("its answer could not be read") from error
        except (A2AError, httpx.HTTPError) as error:
            raise KycUnavailable("it could not be reached or failed") from error

    async def _send(self, message) -> dict | None:
        async with asyncio.timeout(self._timeout), httpx.AsyncClient(timeout=None) as http:
            client = await create_client(
                self._url, ClientConfig(streaming=False, httpx_client=http)
            )
            async for event in client.send_message(SendMessageRequest(message=message)):
                if event.HasField("message"):
                    return next(iter(get_data_parts(event.message.parts)), None)
        return None


def kyc_from_env(
    environ=os.environ, traceparent: Callable[[], str | None] = lambda: None
) -> KycClient | None:
    """The client for `KYC_URL`, or None when it is not set: the assistant then has no KYC tool."""
    url = environ.get("KYC_URL")
    if not url:
        return None
    value = environ.get("KYC_TIMEOUT") or str(DEFAULT_TIMEOUT)
    try:
        timeout = float(value)
    except ValueError:
        timeout = 0
    if not 0 < timeout < float("inf"):
        raise ValueError(f"KYC_TIMEOUT must be a positive number of seconds, got {value!r}")
    return KycClient(url, timeout, traceparent)


def kyc_check(db: sqlite3.Connection, client: KycClient, farm_id: str) -> dict:
    """One row per person, or one row for the applicant when the register does not confirm it.
    `unavailable` gives the reason when the service did not answer."""
    stored = {f: stored_value(db, "farms", [farm_id], f) for f in ("register_id", "business_name")}
    sent = {field: value.value if value else None for field, value in stored.items()}
    try:
        result = client.check(**sent)
    except KycUnavailable as error:
        return {"rows": [], "unavailable": str(error)}
    rows = [
        {
            "kind": "person",
            "data": {
                **person.model_dump(include={"name", "birth_date", "role", "outcome", "reason"}),
                "entries": [entry.model_dump(exclude={"source"}) for entry in person.entries],
            },
            "sources": [
                s.model_dump() for s in (person.source, *(e.source for e in person.entries))
            ],
        }
        for person in result.people
    ]
    if result.register_problem:
        data = {
            "name": sent["business_name"],
            "birth_date": None,
            "role": "applicant",
            "outcome": result.outcome,
            "reason": result.register_problem,
            "entries": [],
        }
        sources = [value.source for value in stored.values() if value]
        rows.insert(0, {"kind": "person", "data": data, "sources": sources})
    return {"rows": rows, "outcome": result.outcome}
