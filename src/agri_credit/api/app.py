"""The FastAPI application: one chat endpoint that streams a turn as JSON lines, and the web
chat."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from agri_credit.api.sources import Sources
from agri_credit.api.turns import Turns

MAX_MESSAGE = 4000  # characters; the chat component has the same limit


class ChatRequest(BaseModel):
    conversation: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE)
    ]


class SourceRequest(BaseModel):
    pack: str
    source: dict  # as in an answer's rows


def create_app(open_graph: Callable[[], object], sources: Sources, ui: Path) -> FastAPI:
    """`open_graph` builds the assistant graph; it runs on the thread that runs the turns.
    `ui` is the folder of the web chat, served at the root."""
    app = FastAPI(title="Agri credit assistant")
    turns = Turns(open_graph)

    @app.post("/api/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        events = turns.run(request.conversation, request.message)
        lines = (json.dumps(event) + "\n" for event in events)
        return StreamingResponse(lines, media_type="application/x-ndjson")

    @app.post("/api/source")
    def source(request: SourceRequest) -> dict:
        try:
            return sources.view(request.pack, request.source)
        except LookupError as error:
            raise HTTPException(404, "no such source") from error

    @app.get("/api/page")
    def page(pack: str, file: str, page: int) -> Response:
        try:
            return Response(sources.page_image(pack, file, page), media_type="image/png")
        except LookupError as error:
            raise HTTPException(404, "no such page") from error

    app.mount("/", StaticFiles(directory=ui, html=True))  # last: it matches every other path
    return app
