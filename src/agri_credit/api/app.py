"""The FastAPI application: one chat endpoint that streams a turn as JSON lines."""

import json
from collections.abc import Callable
from typing import Annotated

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from agri_credit.api.turns import Turns

MAX_MESSAGE = 4000  # characters; the chat component has the same limit


class ChatRequest(BaseModel):
    conversation: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE)
    ]


def create_app(open_graph: Callable[[], object]) -> FastAPI:
    """`open_graph` builds the assistant graph; it runs on the thread that runs the turns."""
    app = FastAPI(title="Agri credit assistant")
    turns = Turns(open_graph)

    @app.post("/api/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        events = turns.run(request.conversation, request.message)
        lines = (json.dumps(event) + "\n" for event in events)
        return StreamingResponse(lines, media_type="application/x-ndjson")

    return app
