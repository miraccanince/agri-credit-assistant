"""The KYC check as an A2A agent with its own process and data (docs/design/kyc.md).

One message in, `{"register_id", "business_name"}` as a data part; one message out, the result of
the check. Nothing is kept between requests.
"""

import asyncio
from collections.abc import Callable
from contextlib import nullcontext

from a2a.helpers import get_data_parts, new_data_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from a2a.utils.errors import InvalidParamsError, UnsupportedOperationError
from starlette.applications import Starlette

FIELDS = {"register_id", "business_name"}

Check = Callable[[str | None, str | None], dict]  # register id, business name -> result


def untraced(request: dict, traceparent: str | None):
    return nullcontext()


def agent_card(url: str) -> AgentCard:
    return AgentCard(
        name="KYC check",
        description="Checks the people behind a loan applicant against the sanctions list.",
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[
            AgentSkill(
                id="check_applicant",
                name="Check an applicant",
                description="Takes register_id and business_name; returns match, needs_review or "
                "no_match per person, with the reason and sources. Never a loan decision.",
                tags=["kyc", "sanctions"],
            )
        ],
    )


class KycExecutor(AgentExecutor):
    def __init__(self, check: Check, observe=untraced):
        self._check, self._observe = check, observe

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        request = _request(get_data_parts(context.message.parts))
        traceparent = dict(context.message.metadata).get("traceparent")
        with self._observe(request, traceparent) as span:
            # A thread of its own, so a slow check does not block other requests.
            result = await asyncio.to_thread(self._check, **request)
            if span is not None:
                span.update(output=result)
        await event_queue.enqueue_event(new_data_message(result, context_id=context.context_id))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError


def _request(parts: list) -> dict:
    """The one data part, exactly the two fields, each text or null."""
    if (
        len(parts) != 1
        or not isinstance(parts[0], dict)
        or set(parts[0]) != FIELDS
        or not all(value is None or isinstance(value, str) for value in parts[0].values())
    ):
        raise InvalidParamsError(f"expected one data part with {', '.join(sorted(FIELDS))}")
    return parts[0]


def create_app(check: Check, url: str, observe=untraced) -> Starlette:
    """`url` is where the service can be reached; the agent card names it."""
    card = agent_card(url)
    handler = DefaultRequestHandler(KycExecutor(check, observe), InMemoryTaskStore(), card)
    return Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])
