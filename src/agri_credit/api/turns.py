"""One user turn as events: every step as it finishes, then the answer or an error.

Contract: docs/design/api.md. Events carry only what code validated or stored, never text the
model wrote.
"""

import copy
import logging
import queue
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

from agri_credit.agents.assistant import build, shown_rows
from agri_credit.agents.filters import describe
from agri_credit.agents.models import ChatModel
from agri_credit.agents.tracing import Tracer
from agri_credit.tools.kyc import KycClient

# opens the packs and the bank records
OpenStores = Callable[[], tuple[sqlite3.Connection, sqlite3.Connection]]


class Turns:
    """Runs turns one at a time on a single thread, which also opens the stores: SQLite
    connections stay on the thread that made them, and one local model serves one turn.

    Each conversation has its own graph and its own copy of the model, so a fake model's script
    starts at the beginning for every conversation."""

    def __init__(
        self,
        open_stores: OpenStores,
        model: ChatModel,
        limit: int,
        trace: Tracer,
        kyc: KycClient | None = None,
    ):
        self._thread = ThreadPoolExecutor(max_workers=1)
        self._stores = self._thread.submit(open_stores).result()
        self._model, self._limit, self._trace, self._kyc = model, limit, trace, kyc
        self._graphs: dict[str, object] = {}

    def _graph(self, conversation: str):
        if conversation not in self._graphs:
            graph = build(*self._stores, copy.deepcopy(self._model), self._limit, self._kyc)
            self._graphs[conversation] = self._trace(graph, conversation)
        return self._graphs[conversation]

    def run(self, conversation: str, message: str) -> Iterator[dict]:
        events = queue.SimpleQueue()

        def work():
            try:
                for event in turn_events(self._graph(conversation), conversation, message):
                    events.put(event)
            except RuntimeError as error:  # Ollama unreachable, or a fake script that ran out
                events.put({"event": "error", "message": str(error)})
            except Exception:
                logging.exception("turn failed")
                events.put({"event": "error", "message": "internal error, see the server log"})
            finally:
                events.put(None)

        self._thread.submit(work)
        yield from iter(events.get, None)


def turn_events(graph, conversation: str, message: str) -> Iterator[dict]:
    config = {"configurable": {"thread_id": conversation}}
    step, rows, refusals = None, 0, 0
    for update in graph.stream({"messages": [message]}, config, stream_mode="updates"):
        [(node, change)] = update.items()
        turn = change.get("turn", {})
        if node == "validate":
            step = turn.get("step")
            if len(turn["refusals"]) > refusals:
                refusals = len(turn["refusals"])
                yield {"event": "step", "kind": "refused"}  # the reason quotes the model
        elif node == "run_tool":
            found, rows = len(turn["fresh"]) - rows, len(turn["fresh"])
            yield {"event": "step", "kind": "tool", **step, "rows": found}
        elif node == "filter" and turn["filtered"]:
            found, of = len(turn["filtered"]["refs"]), turn["filtered"]["of"]
            yield {"event": "step", "kind": "filter", "rows": found, "of": of}
    yield {"event": "answer", **answer(graph.get_state(config).values)}


def answer(state: dict) -> dict:
    """What the user is shown: the rendered text and the data behind it."""
    turn = state["turn"]
    intent = turn["intent"] or "cannot_answer"
    review = turn["review"] if intent == "findings" else None
    filtered = turn["filtered"]
    return {
        "text": state["answer"],
        "applicant": state.get("farm"),
        "intent": intent,
        "stop_reason": turn["stop_reason"],
        "rows": [
            {k: row[k] for k in ("ref", "kind", "data", "sources")} for row in shown_rows(state)
        ],
        "completeness": review["completeness"] if review else None,
        "skipped": review["skipped"] if review else [],
        "missing": turn["missing"] if intent == "cannot_answer" else [],
        "filter": {"text": describe(filtered["predicate"]), "of": filtered["of"]}
        if filtered
        else None,
    }
