# Chat API

Contract for the HTTP layer over the [assistant](assistant.md). The same graph answers in the terminal and here.

```mermaid
flowchart LR
    B[browser or curl] -- one message --> A[FastAPI]
    A -- queue --> T[turn thread: graph, SQLite, model]
    T -- step, step, answer --> A -- JSON lines --> B
```

## `POST /api/chat`

Request: `{"conversation": "<id, 1 to 64 characters>", "message": "<1 to 4000 characters>"}`. Anything else gets a 422. The caller picks the id; two ids share nothing: each has its own graph, trace session and copy of the model, so a fake model's script starts from the beginning in every conversation.

Response: `application/x-ndjson`, one JSON object per line. Zero or more `step` events, then exactly one `answer` or `error`.

| Event | Fields |
|---|---|
| `step`, `kind: tool` | `tool`, `params`, `rows` (number returned), sent when the tool has finished |
| `step`, `kind: filter` | `rows` matched, `of` rows in the previous result |
| `step`, `kind: refused` | none: the reason can quote the model |
| `answer` | `text` (as in the terminal), `applicant`, `intent`, `stop_reason`, `rows` (`ref`, `kind`, `data`, `sources`), `completeness` and `skipped` of a review, `missing` values, `filter` |
| `error` | `message` |

No event contains text written by the model. An error is an event, not a status code, because the response has already started; the conversation can continue with the next message.

## Sources

`POST /api/source` takes `{"pack": "pack-10", "source": <a source from an answer>}` and returns where the value is:

| `kind` | Fields | For |
|---|---|---|
| `page` | `width`, `height` and `box` (x0, top, x1, bottom), in points | PDF documents |
| `table` | `columns`, `rows` (`label`, `cells`), `mark` (row and column index) | the Excel sheets, and the cited row of the bank loans |

`GET /api/page?pack=&file=&page=` returns a PDF page as a PNG.

- The box comes from the same table reading as the [extraction](extraction.md) (`extraction.pdf.locate`), so the marked cell is the one the value was read from. A source without a row marks the whole table.
- Only the pack documents that ingestion reads can be opened, only for ingested packs, and only the pack's own bank loans. Anything else, ground truth included, is a 404.

## Decisions

- **Steps are streamed, answer text is not.** Code writes the answer at once from stored rows, so there is no text to stream.
- **One turn at a time**, on one thread that also owns the SQLite connections. A single local model gains nothing from parallel turns.
- **Conversations in memory.** They end with the server. A persistent checkpointer needs another dependency and no requirement asks for it yet.
- **No login; `127.0.0.1` by default.** The data is synthetic and the server is for one local user.

## Dependencies

- `fastapi` and `uvicorn`: request validation, streaming responses and the server.
- `httpx` (tests only): needed by the FastAPI test client.
