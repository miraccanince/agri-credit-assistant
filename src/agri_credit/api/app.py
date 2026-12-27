"""The FastAPI application: one chat endpoint that streams a turn as JSON lines."""

import json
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


def create_app(turns: Turns) -> FastAPI:
    app = FastAPI(title="Agri credit assistant")

    @app.post("/api/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        events = turns.run(request.conversation, request.message)
        lines = (json.dumps(event) + "\n" for event in events)
        return StreamingResponse(lines, media_type="application/x-ndjson")

    return app
