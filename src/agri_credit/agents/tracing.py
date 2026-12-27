"""Optional traces of the assistant in a self-hosted Langfuse: one trace per user turn.

Contract: docs/design/assistant.md (traces). Off by default; the Langfuse SDK is imported only
when tracing is on.
"""

import os
from collections.abc import Callable, Sequence

DEFAULT_BASE_URL = "http://localhost:3000"
EXPORT_TIMEOUT = 60  # seconds; the SDK default of 5 lost spans while a local model was loading

# (graph, conversation id, tags) -> the graph to run
Tracer = Callable[..., object]


def untraced(graph, conversation: str, tags: Sequence[str] = ()):
    """Tracing off: the same graph."""
    return graph


def tracer_from_env(environ=os.environ) -> Tracer:
    """The tracer named by `TRACING`: `off` (default) or `langfuse` and its settings."""
    backend = environ.get("TRACING", "off")
    if backend == "off":
        return untraced
    if backend != "langfuse":
        raise ValueError(f"TRACING must be off or langfuse, got {backend!r}")
    keys = [environ.get(name) for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")]
    if not all(keys):
        raise ValueError("TRACING=langfuse needs LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY")

    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    # The base URL is always passed: the SDK's own default is the hosted service. The SDK sends
    # what is left when the process exits.
    base_url = environ.get("LANGFUSE_BASE_URL", DEFAULT_BASE_URL)
    Langfuse(public_key=keys[0], secret_key=keys[1], base_url=base_url, timeout=EXPORT_TIMEOUT)
    return langfuse_tracer(CallbackHandler(public_key=keys[0]))


def langfuse_tracer(handler) -> Tracer:
    """Attaches `handler` to a graph: the turns of one conversation share a session."""

    def trace(graph, conversation: str, tags: Sequence[str] = ()):
        return graph.with_config(
            run_name="question",
            callbacks=[handler],
            metadata={"langfuse_session_id": conversation, "langfuse_tags": list(tags)},
        )

    return trace
