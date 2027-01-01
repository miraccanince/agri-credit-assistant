"""Optional traces of the assistant in a self-hosted Langfuse: one trace per user turn.

Contract: docs/design/assistant.md (traces). Off by default; the Langfuse SDK is imported only
when tracing is on.
"""

import os
from collections.abc import Callable, Sequence

from opentelemetry import propagate

DEFAULT_BASE_URL = "http://localhost:3000"
EXPORT_TIMEOUT = 60  # seconds; the SDK default of 5 lost spans while a local model was loading

# (graph, conversation id, tags) -> the graph to run
Tracer = Callable[..., object]


def untraced(graph, conversation: str, tags: Sequence[str] = ()):
    """Tracing off: the same graph."""
    return graph


def tracer_from_env(environ=os.environ) -> Tracer:
    """The tracer named by `TRACING`: `off` (default) or `langfuse` and its settings."""
    public_key = _start_langfuse(environ)
    if public_key is None:
        return untraced

    from langfuse.langchain import CallbackHandler

    return langfuse_tracer(CallbackHandler(public_key=public_key))


def current_traceparent() -> str | None:
    """The running span as a W3C `traceparent`, for a service that continues the trace."""
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier.get("traceparent")


def kyc_observer_from_env(environ=os.environ):
    """`observe` of the KYC service: a span inside the caller's trace, or nothing."""
    from agri_credit.kyc import service

    public_key = _start_langfuse(environ)
    if public_key is None:
        return service.untraced

    from langfuse import get_client

    client = get_client(public_key=public_key)

    def observe(request: dict, traceparent: str | None):
        parent = None
        if traceparent and traceparent.count("-") == 3:
            _, trace_id, span_id, _ = traceparent.split("-")
            parent = {"trace_id": trace_id, "parent_span_id": span_id}
        return client.start_as_current_observation(
            trace_context=parent, name="kyc-service", as_type="agent", input=request
        )

    return observe


def _start_langfuse(environ) -> str | None:
    """Starts the SDK and returns its public key, or None when tracing is off."""
    backend = environ.get("TRACING", "off")
    if backend == "off":
        return None
    if backend != "langfuse":
        raise ValueError(f"TRACING must be off or langfuse, got {backend!r}")
    keys = [environ.get(name) for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")]
    if not all(keys):
        raise ValueError("TRACING=langfuse needs LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY")

    from langfuse import Langfuse

    # The base URL is always passed: the SDK's own default is the hosted service. The SDK sends
    # what is left when the process exits.
    base_url = environ.get("LANGFUSE_BASE_URL", DEFAULT_BASE_URL)
    Langfuse(public_key=keys[0], secret_key=keys[1], base_url=base_url, timeout=EXPORT_TIMEOUT)
    return keys[0]


def langfuse_tracer(handler) -> Tracer:
    """Attaches `handler` to a graph: the turns of one conversation share a session."""

    def trace(graph, conversation: str, tags: Sequence[str] = ()):
        return graph.with_config(
            run_name="question",
            callbacks=[handler],
            metadata={"langfuse_session_id": conversation, "langfuse_tags": list(tags)},
        )

    return trace
