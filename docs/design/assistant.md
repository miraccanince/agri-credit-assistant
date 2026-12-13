# Assistant

Contract for the M4 assistant: a bounded LangGraph loop that reviews one applicant and answers follow-ups, every fact rendered by code with its source. Data and findings come from [extraction, ingestion and scoring](extraction.md); this document does not repeat them.

## Graph

One graph run per user turn. The checkpointer keeps the state between turns of one conversation.

```mermaid
flowchart TD
    U[user turn] --> P[propose: model returns one action]
    P --> V{validate in code}
    V -- tool step ok --> T[run tool]
    T --> P
    V -- answer ok --> R[render answer in code]
    V -- refused, first time this turn --> P
    V -- refused again, or step limit --> S[render cannot_answer]
    R --> E[end of turn]
    S --> E
```

- **propose** (model): returns one action, either a tool step or an answer. Choosing to answer is the model's "do I have enough?" decision, so propose and "enough?" are one model call.
- **validate** (code): checks the action against the rules below. A refused action never reaches a tool or the user.
- **run tool** (code): runs a read tool with the bound farm id and adds its rows to the current result set.
- **render** (code): writes the answer from fixed phrases and stored rows.
- **Step limit:** at most `MAX_STEPS` tool steps per turn (default 6). Proposing a further tool step ends the turn with `cannot_answer` (step limit).
- **Refusals:** the first refused action in a turn goes back to the model with its reason. The second ends the turn with `cannot_answer` (refused step).
- **Safe stop:** a tool that finds data missing returns an explicit result (see tools). The model can then only answer `cannot_answer` or, for a review, from the review's completeness.

## State

Set by code only, except `proposal`. The model sees the latest user message, the tool catalogue, the bound applicant and the rows of the current result set. It never writes state directly.

| Field | Contents |
|---|---|
| `messages` | user turns, as typed |
| `farm` | bound applicant: `farm_id`, `pack`, `business_name`; null until resolved |
| `result_set` | current set: `id` (`s1`, `s2`, ...), `farm_id`, `rows` by reference, `review` (completeness of the last review, or null) |
| `next_set` | counter for result set ids, never reused within a conversation |
| `turn` | this turn only: `steps` taken, `refusals` with reasons, `filtered` (refs from the filter tool, or null), `stop_reason` |
| `proposal` | the model's last action, before validation |
| `answer` | the rendered text of the turn |

A **row** is one fact with its sources:

```json
{"ref": "s1.r3", "kind": "finding",
 "data": {"type": "hectares", "values": ["60.00", "52.30"], "difference": "7.70", "tolerance": "0.50"},
 "sources": [{"file": "application_form.pdf", "page": 1, "table": "summary", "row": 2, "column": "value"},
             {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B8"}]}
```

`kind` is `applicant`, `value`, `loan` or `finding`. Sources use the [extraction locator format](extraction.md#extracted-record), and the SQLite locator for bank rows.

## Tools

Read-only, deterministic, over `packs.sqlite` and the set's `bank_records.sqlite`. Parameter schemas are closed: unknown parameters are refused. Every tool except `resolve_applicant` receives the bound farm id from state as a separate argument, never from the model.

| Tool | Parameters | Returns |
|---|---|---|
| `resolve_applicant` | `query`: pack label, farm id or business name | the applicant row; or `unknown`; or `ambiguous` with the candidates |
| `farm_facts` | none | form values: business name, register id, requested amount, stated hectares, stated animals |
| `list_values` | `entity`: `parcels`, `animals`, `machinery_items`, `declared_loans` or `totals` | one row per stored value |
| `bank_loans` | none | the bank loans of the bound farm id only |
| `review` | none | the rule findings for the farm, as `run_rules.py` gives them, and the completeness |
| `filter_results` | `type`, `file`, `min`, `max`, all optional | refs of current result set rows that match; adds no rows |

- **Review completeness:** `complete` when all five checks ran. `partial` otherwise, with each skipped check and its reason: a value not stored (rejected or not extracted) or incomplete loan declarations ([findings](extraction.md#findings)). A complete review with no findings and a partial review with no findings are different results.
- **Missing data:** a value that is not stored is reported as missing with the field name, never as an empty success.
- **Filter:** `type` matches a finding type, `file` a source file, `min` and `max` a number (inclusive, compared as decimals): the stored value of a value or loan row, the difference of a finding. It works on the current result set only. A filter that matches nothing returns an empty match, which the answer must report as `no_match`.

## Validation

A tool step is refused, with the reason, when:

1. the tool is not in the catalogue;
2. a parameter is unknown, missing or of the wrong type, or a value is outside its enumeration;
3. it carries a farm id or pack parameter (reason: "the applicant is bound by the conversation");
4. it is not `resolve_applicant` and no applicant is bound;
5. it is `resolve_applicant` and `query` does not appear in the latest user message (case-insensitive): the applicant changes only when the user names one;
6. it would exceed `MAX_STEPS`.

An action that is neither a valid tool step nor an answer is refused (reason: "not an action"). This includes invalid JSON.

## Farm binding

- `resolve_applicant` with a unique match binds `farm` and starts a new result set with a new id. Rows of earlier sets stay in the checkpoint but can no longer be cited.
- Every other tool runs for `farm.farm_id`. A call for another farm cannot be expressed, and rule 3 refuses one that tries.
- Bank rows are read for the bound farm id only, as in [the data boundary](extraction.md#data-boundary).

## Answers

The model answers with `{"intent": ..., "refs": [...]}` and no text. Code checks the intent's condition and renders the answer from fixed phrases, with each row's values and sources taken from the stored row. The user reads no model-written text, so a value cannot be swapped, take another row's source, or be claimed without a result.

| Intent | Valid only when | Renders |
|---|---|---|
| `findings` | the current set has a review, refs are exactly its findings (none left out, none added), and the review has findings or is `partial` | each finding with values, difference, tolerance and sources; for a partial review, each skipped check and reason |
| `no_findings` | the current set has a `complete` review with no findings | "Review of <business> (<farm id>) complete: no findings." |
| `values` | refs are rows of the current set | each row with its value and sources |
| `filtered` | refs are exactly the rows `filter_results` returned this turn, and there is at least one | each row, as for `values` or `findings` |
| `no_match` | `filter_results` ran this turn and returned no row | "No <filter> in the previous result." |
| `nothing_to_filter` | the conversation has no current result set | "There is no previous result to filter." |
| `cannot_answer` | always | the stop reason from state: missing data, step limit, refused step, unknown or ambiguous applicant, out of scope |

- An intent not in this list, a recommendation or decision of any kind, free text, or a ref that is not in the current result set is refused.
- Reference ids carry their result set (`s2.r4`). A ref from an earlier set is refused, even if it was valid earlier in the conversation.
- Phrases and number formats are fixed in code: values as stored (hectares two-decimal, money and counts as integers).

Free model wording is deferred to after the conversation dataset has a wording check (next sprint or later).

## Memory

- LangGraph checkpointer keyed by conversation id (`thread_id`). It stores the state above after every node.
- `InMemorySaver` for this sprint: the terminal command runs one conversation per process, and tests need no files. A persistent saver comes with the API.
- A follow-up refers to the current result set. "Only the hectares ones" becomes `filter_results(type="hectares")`, and the answer cites the filtered refs, so the model never recounts or retypes rows.
- Two conversation ids share nothing.

## Model interface

```python
class ChatModel(Protocol):
    def next_action(self, context: dict) -> str: ...  # one JSON action
```

- `context` holds the latest user message, the tool catalogue, the bound applicant, the current rows and the last refusal reason. The model returns one JSON action; code parses and validates it.
- **Fake model:** replays a script file of actions, a list per turn (`FAKE_MODEL_SCRIPT`). Running out of script is an error. It tests the loop, validation and rendering, not answer quality.
- **Ollama:** one `POST /api/chat` per action with `format` set to the action JSON schema (structured output), `stream` off. Model and host from config. Called through the standard library (`urllib`), so no client dependency.

| Setting | Default | Meaning |
|---|---|---|
| `ASSISTANT_MODEL` | `fake` | `fake` or `ollama` |
| `FAKE_MODEL_SCRIPT` | none | path of the fake model's script; required with `fake` |
| `OLLAMA_MODEL` | none | Ollama model name; required with `ollama`, never hardcoded |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server |
| `MAX_STEPS` | `6` | tool steps per turn |

## Dependencies

- `langgraph`: the state graph, conditional edges and checkpointer. A plain loop could run these nodes, but the checkpointer per conversation, and later the approval interrupt and per-node tracing, would have to be built by hand. Whether the loop beats a single-plan workflow is measured on the conversation set (M4 and M5), not assumed.
- No Ollama client: the standard library covers one JSON POST.

## Changes for this slice

- Answers are rendered by code from intents and references; the model writes no answer text (approved for Sprint 4).
- "propose" and "enough?" are one model call: the model either proposes a step or answers.
- In-memory checkpointer until the API needs persistence.
- Bank loans are read in-process; the MCP server comes later, around the same function.
- Structured JSON output instead of native tool calls: one parsing and validation path for the fake and the real model.
