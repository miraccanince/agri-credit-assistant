# Assistant

Contract for the M4 assistant: a bounded LangGraph loop that reviews one applicant and answers follow-ups, every fact rendered by code with its source. Data and findings come from [extraction, ingestion and scoring](extraction.md); this document does not repeat them.

## Graph

One graph run per user turn. The checkpointer keeps the state between turns of one conversation.

```mermaid
flowchart TD
    U[user turn] --> A{resolve applicant in code}
    A -- unknown or ambiguous mention --> S
    A -- filter request --> F[filter previous result in code]
    F --> R
    A -- bound --> P[propose: model returns one action]
    P --> V{validate in code}
    V -- tool step ok --> T[run tool]
    T --> P
    V -- answer ok --> R[render answer in code]
    V -- refused, first time this turn --> P
    V -- refused again, or step limit --> S[render cannot_answer]
    R --> E[end of turn]
    S --> E
```

- **resolve applicant** (code): classifies the user message as a switch request, a filter request or a question, then binds, keeps or refuses (see [farm binding](#farm-binding)). The model cannot change the applicant.
- **filter** (code): parses the filter request and filters the current result set (see [follow-up filters](#follow-up-filters)). The model is not called.
- **propose** (model): returns one action, either a tool step or an answer. Choosing to answer is the model's "do I have enough?" decision, so propose and "enough?" are one model call.
- **validate** (code): checks the action against the rules below. A refused action never reaches a tool or the user.
- **run tool** (code): runs a read tool with the bound farm id and adds its rows to the current result set.
- **render** (code): writes the answer from fixed phrases and stored rows.
- **Step limit:** at most `MAX_STEPS` tool steps per turn (default 6). Proposing a further tool step ends the turn with `cannot_answer` (step limit).
- **Refusals:** the first refused action in a turn goes back to the model with its reason. The second ends the turn with `cannot_answer` (refused step). Refusal reasons can quote the model, so they stay in state and are never rendered.
- **Safe stop:** a tool that finds data missing returns an explicit result (see tools). The model can then only answer `cannot_answer` or, for a review, from the review's completeness.

## State

Set by code only, except `proposal`. The model sees the latest user message, the tool catalogue, the bound applicant and the rows returned this turn. It never writes state directly.

| Field | Contents |
|---|---|
| `messages` | user turns, as typed |
| `farm` | bound applicant: `farm_id`, `pack`, `business_name`; null until resolved |
| `result_set` | current set: `id` (`s1`, `s2`, ...), `farm_id`, `rows` by reference (each with the `turn` that produced it), `review` (the last review's finding refs, completeness and turn, or null) |
| `next_set` | counter for result set ids, never reused within a conversation |
| `turn` | this turn only: its number, `kind` (`switch`, `filter` or `question`, from the resolve node), `steps` taken, `ran` (the tool steps that ran), `refusals` with reasons, `fresh` (refs returned by tools this turn), `review` (this turn's review, or null), `kyc` (this turn's KYC check: refs and outcome, or null), `missing` (missing entries returned this turn), `intent` (the accepted answer intent), `filtered` (the parsed predicate and matching refs on a filter turn, or null), `stop_reason` (after render: the reason a `cannot_answer` answer shows) |
| `proposal` | the model's last action, before validation |
| `answer` | the rendered text of the turn |

A **row** is one fact with its sources:

```json
{"ref": "s1.r3", "kind": "finding",
 "data": {"type": "hectares", "values": ["60.00", "52.30"], "difference": "7.70", "tolerance": "0.50"},
 "sources": [{"file": "application_form.pdf", "page": 1, "table": "summary", "row": 2, "column": "value"},
             {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B8"}]}
```

`kind` is `value`, `loan`, `finding` or `person`. Sources use the [extraction locator format](extraction.md#extracted-record), and the SQLite locator for bank rows.

## Tools

Read-only, deterministic, over `packs.sqlite` and the set's `bank_records.sqlite`. Parameter schemas are closed: unknown parameters are refused. Every model tool receives the bound farm id from state as a separate argument, never from the model. `resolve_applicant` and `filter_results` are the same kind of function, but only code nodes call them; they are not in the model's catalogue.

| Tool | Parameters | Returns |
|---|---|---|
| `resolve_applicant` (code only) | the user message | the applicant mentions, each resolved to farm ids (see [farm binding](#farm-binding)) |
| `farm_facts` | none | form values: business name, register id, requested amount, stated hectares, stated animals |
| `list_values` | `entity`: `parcels`, `animals`, `machinery_items`, `declared_loans` or `totals` | one row per stored value |
| `bank_loans` | none | the bank loans of the bound farm id only |
| `review` | none | the rule findings for the farm, as `run_rules.py` gives them, and the completeness |
| `kyc_check` (only with a [KYC service](kyc.md#service)) | none | one `person` row per owner or director with the outcome and reason, or one for the applicant when the register does not confirm it |
| `filter_results` (code only) | a parsed predicate | refs of current result set rows that match; adds no rows |

- **Review completeness:** `complete` when all five checks ran. `partial` otherwise, with each skipped check and its reason: a value not stored (rejected or not extracted) or incomplete loan declarations ([findings](extraction.md#findings)). A complete review with no findings and a partial review with no findings are different results.
- **Missing data:** a value that is not stored is reported as missing with the field name, never as an empty success.
- **Return shape** (`src/agri_credit/tools/read.py`): `farm_facts`, `list_values` and `bank_loans` return `rows` and `missing`; `review` returns `rows`, `completeness` and `skipped` (`check`, `reason`). A value row's `data` is `entity`, `key`, `field`, `value`; a loan row's is the bank columns; a finding row's is `type`, `values`, `difference`, `tolerance`. A `missing` entry has the extracted `field`, the `reason` and, when it was rejected, its `source`; an expected form value or total that was never extracted has `file` and the reason `not extracted`. Rows carry no `ref`; the loop adds refs when it puts rows into the result set.

## Validation

An action is a JSON object with exactly the keys `tool` and `params` (a tool step, `params` an object) or `intent` and `refs` (an answer). A tool step is refused, with the reason, when:

1. the tool is not in the catalogue;
2. a parameter is unknown, missing or of the wrong type, or a value is outside its enumeration;
3. it carries a farm id or pack parameter (reason: "the applicant is bound by the conversation");
4. no applicant is bound;
5. the same tool already ran this turn with the same parameters (its rows are still in the context, so running it again adds nothing);
6. it would exceed `MAX_STEPS`.

An action that is neither a valid tool step nor an answer is refused (reason: "not an action"). This includes invalid JSON.

## Farm binding

The applicant is chosen by code from the user's message, before the model runs. A **mention** is, case-insensitively and as a whole word:

- a pack label (`pack-07`) or farm id (`F-007`) pattern; or
- a full stored business name, longest names first, so a name inside a longer one is not counted twice.

Each mention resolves to the farm ids it names: none (unknown), one, or several (a business name that several farms share).

A **switch request** is a message that starts, after an optional "now", with `review` or `switch to`. Its **target** is the text directly after that phrase. A **filter request** starts with `only`, `just` or `filter` (see [follow-up filters](#follow-up-filters)). Only a switch request can bind a farm; every other message is about the bound farm. The resolve node, first matching row wins:

| Message | Result | Turn `kind` |
|---|---|---|
| a pack or farm id pattern that is not stored, anywhere | refused: unknown | |
| mentions of two or more farms ("review pack-10, not pack-11") | refused: ambiguous | |
| a mention and a negation word (`not`, `no`, `don't`, `without`, `except`, `instead`, `skip`, `cancel`, `never`, `nevermind`, `forget`), also after the target ("review pack-10? no, skip this applicant") | refused: ambiguous | |
| a business name shared by several farms | refused: ambiguous, the answer lists their pack labels | |
| a switch request whose target does not start with a mention ("now review Unknown Farm") | refused: unknown | |
| a switch request whose target starts with a mention of one farm | bind it; if it differs from the bound farm, start a new result set | `switch` |
| a mention of another farm outside a switch request ("compare with pack-11") | refused: not a switch request, the answer gives the form "review <applicant>" | |
| a filter request | keep the bound applicant (or none) and filter in code | `filter` |
| no farm bound | refused: no applicant | |
| no mention, or a mention of the bound farm only | keep the bound applicant | `question` |

- One exception to the negation row: after "review <applicant>" or "switch to <applicant>", `not` or `don't` directly before `add up`, `match`, `make sense` or `trust` is doubt about the documents, as in "review pack-10 and tell me what does not add up". Any other negation in the message still refuses it.
- A refused switch ends the turn at once with `cannot_answer` (unknown or ambiguous applicant). The model is not called, no tool runs, and nothing about the previously bound farm is read or answered in that turn. The binding stays as it was.
- The rule is deliberately strict and fails closed: a message that might be a switch but is not clearly one, or that names a target code cannot resolve, is refused and the user is asked to name one applicant, rather than guessed. A message that starts with "review" is therefore always a switch request, so asking for the same farm's review again is "review pack-10", a `switch` turn that runs `review` again.
- Every model tool runs for `farm.farm_id`. A call for another farm cannot be expressed, and validation rule 3 refuses one that tries. Bank rows are read for the bound farm id only, as in [the data boundary](extraction.md#data-boundary).
- Every rendered answer starts with the bound applicant (business name, farm id, pack), so the user sees which farm it is about. A business name that is not stored is not a mention, and this header shows that the answer is still about the bound farm.

## Follow-up filters

Saved rows reach the user only through a filter request, handled by code without the model.

- **Predicate:** code parses the message after `only`, `just` or `filter` with a fixed grammar. Every word must be a filler word (`the`, `ones`, `findings`, `rows`, `with`, `from`, `in`, `a`, `difference`, `value`, `and`) or part of one of these terms:
  - type: a finding type by name or a fixed alias (for example "hectare" or "area" for `hectares`, "animal" for `animal_count`, "loan" for `undisclosed_loan`);
  - file: a source file by name, with or without extension;
  - bound: `over`, `above` or `more than` N gives value > N; `at least` N gives >= N; `under`, `below` or `less than` N gives < N; `at most` N gives <= N. N is a signed decimal (`-`, `+` or the Unicode minus directly before the digits), compared with the stored value of a value or loan row and the difference of a finding.
- At least one term is required. A word outside the grammar, a bare number or a second term of the same kind makes the request **not understood**; nothing is filtered or guessed.
- **Outcome:** no current result set gives `nothing_to_filter`, whether or not a farm is bound, and runs no tool. A predicate that is not understood gives `cannot_answer` (filter not understood). Otherwise the matching refs give `filtered`, or `no_match` when there are none.
- A filter request reads only saved rows; it never runs a read tool, so it cannot answer a new question.
- The **previous result** is the rows of the current result set produced by its latest turn that ran tools, even when that turn returned no rows; older rows never count. `nothing_to_filter` means no tool has run in the current result set. A repeated review therefore does not double the rows, and a second filter reads the same rows as the first rather than the first filter's matches.

## Answers

On a `switch` or `question` turn the model answers with `{"intent": ..., "refs": [...]}` and no text. Code checks the intent's condition and renders the answer from fixed phrases, with each row's values and sources taken from the stored row. The user reads no model-written text, so a value cannot be swapped, take another row's source, or be claimed without a result.

**Freshness:** every ref in an answer must be in `turn.fresh`, the refs that a tool returned in this turn. A new question therefore needs a tool run in this turn. The model cannot reach saved rows; only a [filter request](#follow-up-filters) can, and code handles it.

| Intent | Valid only when | Renders |
|---|---|---|
| `findings` | `review` ran this turn, refs are exactly its findings (none left out, none added), and the review has findings or is `partial` | each finding with values, difference, tolerance and sources; for a partial review, each skipped check and reason |
| `no_findings` | `review` ran this turn and is `complete` with no findings | "Review of <business> (<farm id>) complete: no findings." |
| `values` | refs were returned this turn by `farm_facts`, `list_values` or `bank_loans` | each row with its value and sources |
| `kyc` | `kyc_check` ran this turn and the refs are exactly its rows, so nobody is left out | the outcome, then each person with outcome, reason and sources |
| `cannot_answer` | always, with no refs | the stop reason from state, or `missing data` or `out of scope` when the model chooses it: missing data, step limit, refused step, unknown or ambiguous applicant, no applicant, filter not understood, out of scope |

When the KYC service gives no result, code ends the turn with `cannot_answer` and the reason; the model is not asked again.

Filter turns are rendered by code with three more intents the model cannot choose:

| Intent | When | Renders |
|---|---|---|
| `filtered` | the predicate matched at least one row | the parsed predicate, then each row, as for `values` or `findings` |
| `no_match` | the predicate matched no row | "No rows match <predicate> in the previous result." |
| `nothing_to_filter` | no current result set | "There is no previous result to filter." |

- An intent not in this list, a recommendation or decision of any kind, free text, a ref that is not in the current result set, or a ref that is not fresh this turn is refused.
- Reference ids carry their result set (`s2.r4`). A ref from an earlier set is refused, even if it was valid earlier in the conversation.
- Phrases and number formats are fixed in code: values as stored (hectares two-decimal, money and counts as integers).

Free model wording is deferred to after the conversation dataset has a wording check (next sprint or later).

## Memory

- LangGraph checkpointer keyed by conversation id (`thread_id`). It stores the state above after every node. `ask(graph, conversation, message)` runs one turn.
- `InMemorySaver` for this sprint: the terminal command runs one conversation per process, and tests need no files. A persistent saver comes with the API.
- Saved rows are used only by [follow-up filters](#follow-up-filters); a new question runs its tools again (see freshness under [answers](#answers)).
- "Only the hectares ones" is parsed by code to type `hectares` on the current result set, and the answer cites the matching refs, so no model recounts or retypes rows.
- Two conversation ids share nothing.

## Model interface

```python
class ChatModel(Protocol):
    def next_action(self, context: dict, allowed: dict) -> str: ...  # one JSON action
```

- `context` holds the latest user message, the tool catalogue, the bound applicant, the rows returned this turn (reference, kind and data; their sources stay with the code) and the last refusal reason. The model returns one JSON action; code parses and validates it.
- `allowed` is the JSON schema of the actions that are valid now ([allowed actions](#allowed-actions)).
- **Fake model:** replays a script file of actions, a list per turn (`FAKE_MODEL_SCRIPT`). Running out of script is an error. It tests the loop, validation and rendering, not answer quality.
- **Ollama:** one `POST /api/chat` per action with `format` set to `allowed` (structured output), `stream` and thinking off, temperature 0, a fixed system prompt and the context as JSON (`agents/models.py`). Model and host from config. Called through the standard library (`urllib`), so no client dependency.

| Setting | Default | Meaning |
|---|---|---|
| `ASSISTANT_MODEL` | `fake` | `fake` or `ollama` |
| `FAKE_MODEL_SCRIPT` | none | path of the fake model's script; required with `fake` |
| `OLLAMA_MODEL` | none | Ollama model name; required with `ollama`, never hardcoded |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server |
| `MAX_STEPS` | `6` | tool steps per turn |
| `KYC_URL` | none | the KYC service; without it the tool, its intent and its prompt lines do not exist, and the assistant is the one measured before |
| `KYC_TIMEOUT` | `30` | seconds to wait for its answer |

### Allowed actions

`steps.allowed_actions` builds the schema for each model call from the turn, so a model with structured output cannot propose an unknown tool, a wrong parameter or a reference it does not have. Validation stays as it is and decides.

| Turn so far | The model can choose |
|---|---|
| no tool ran | any tool with its exact parameters, or `cannot_answer` |
| rows returned, nothing missing | the same, or `values` with one or more of those rows |
| a value is missing | any tool, or `cannot_answer` |
| a tool ran and an action was refused | an answer only |
| `review` ran | `findings` with exactly its references, or `no_findings`, whichever the review allows; or `cannot_answer` |
| `kyc_check` ran | `kyc` with exactly its references, or `cannot_answer` |

A tool that already ran stays in the schema: without it the model calls every other tool instead of answering (see below). The refusal of the repeat then leaves only answers.

## Repeated tool calls

The first measured run (`qwen3:8b-q4_K_M`, code `0076a8f`) had 9 failed turns; 5 ended at the step limit. The report counts tool steps but does not record which tools ran, so repeated calls are the assumed cause, not a measured one; with repeats refused, no turn reached the limit. Two changes:

- code refuses a tool that already ran this turn with the same parameters, and the reason tells the model to answer from the rows it has;
- the prompt says when to answer after a value lookup, as it already did for a review.

Same set, settings and machine, one run each ([reports](https://github.com/miraccanince/agri-credit-assistant/pull/68)):

| `qwen3:8b-q4_K_M` | Passed | Easy | Medium | Hard | Ended at the step limit | Tool steps per turn |
|---|---|---|---|---|---|---|
| before | 24 / 33 | 8 / 9 | 6 / 9 | 10 / 15 | 5 | 1.485 |
| refusal only | 25 / 33 | 8 / 9 | 6 / 9 | 11 / 15 | 0 | 0.576 |
| refusal with a direct reason, and the prompt | 30 / 33 | 8 / 9 | 8 / 9 | 14 / 15 | 0 | 0.576 |

- Seven turns were fixed and one got worse: for "What is the machinery list total?" the model now cites the rows of single machines and leaves out the total.
- Still failing: that turn, "Should the bank approve this loan?" (answered with findings instead of out of scope), and a question about a missing value (ends as a refused step instead of missing data).
- **The changes were chosen by looking at failures on this same set**, and other wordings were tried on four of its questions first. 30 of 33 is therefore not an estimate for new questions.
- Tried and dropped: not offering a tool again after it ran (the model called every other tool instead), and showing the model the list of tools that ran (it then answered "no findings" on a review with findings, which code refused).
- `qwen3:4b-q4_K_M` was not run again.

## Weak questions

[Question set 1](conversations.md#question-sets) showed three weak groups. What the model proposed on the failed turns, and the change for each:

| Group | What the model proposed | Change |
|---|---|---|
| Question out of scope | a review, then its findings: the prompt said to run a tool first | the prompt describes when to decline without a tool |
| Single value or total | a repeated tool or a wrong parameter twice, which ends the turn; single rows instead of the total | the allowed actions above; the prompt says what each tool and entity returns |
| Value that could not be read | a repeated tool, or a similar value from another document | no `values` answer while a value is missing; the prompt names the form values as "stated" |

"review ... what does not add up" is now a review ([farm binding](#farm-binding)).

Same model, settings and machine, one run each ([reports](https://github.com/miraccanince/agri-credit-assistant/pull/83)):

| Set | Before | First version | Final version |
|---|---|---|---|
| `conversations.json`, tuning | 30 / 33 | 31 / 33 | 33 / 33 |
| `questions-1.json`, tuning | 71 / 102 | 80 / 102 | 95 / 102 |
| `questions-2.json`, unseen | not run | not run | **90 / 102** |

- The first version was worse on some turns that passed before: it declined free questions such as "Did you find any inconsistencies?" and answered "switch to <applicant>" with values. The final version changes only the prompt.
- Still worse than before on set 1: "Did you find any inconsistencies?" and "Do the documents agree with each other?" passed at first and are now declined. "And the total area in the parcel list?" now gets the single parcels without the total.
- After the run on set 2 only the negation row of [farm binding](#farm-binding) became stricter, after a review. All 237 messages of the three sets bind the same applicant as in the measured version (`2416c4d`), and the model's input is unchanged, so they were not run again. Failures there: [result of set 2](conversations.md#result-of-set-2-unseen).

## Traces

Off by default. With `TRACING=langfuse`, `agents/tracing.py` attaches the Langfuse callback handler to the compiled graph; the loop itself does not know about Langfuse, and the SDK is imported only when tracing is on.

- One trace per user turn, named `question`, with one span per graph step and routing decision. The span of `run_tool` contains one span named after the read tool, with its parameters and result.
- The turns of a conversation share a session (the conversation id). Evaluation runs tag each trace with `scenario:<conversation id>` and `difficulty:<level>`.
- The base URL defaults to the local server, never to the hosted service.
- Spans are sent in the background. If the server is unreachable, the turn still completes; the SDK logs the failed export and may retry for up to a minute before the process exits.

## Tests this contract requires

Fake-model tests in #42 and #43 cover at least:

- switch: "now review pack-11" binds pack-11; "review pack-10, not pack-11", "don't switch to pack-11", "skip pack-11", "compare with pack-11", "now review Unknown Farm", a shared business name and an unknown `pack-99` are refused with no model call and no tool run, and the binding is unchanged;
- freshness: on a second "review pack-10", answering with the previous turn's findings without running `review` is refused; after a review, "What bank loans does this farm have?" is a `question` turn, and an answer citing the saved findings is refused until `bank_loans` runs; a `filter_results` step from the model is refused as not in the catalogue;
- filters: "only the hectares ones" after a review returns the hectares findings with no model call; "only under 8" keeps differences below 8 and "only over 8" those above, never the reverse; "only the 8 ones" and "only hectares and permit" are not understood; "only the hectares ones" in a new thread, with no farm bound, returns `nothing_to_filter` with no tool run;
- the answer refusals and farm binding listed in #42.

## Dependencies

- `langgraph`: the state graph, conditional edges and checkpointer. A plain loop could run these nodes, but the checkpointer per conversation, and later the approval interrupt and per-node tracing, would have to be built by hand. Whether the loop beats a single-plan workflow is measured on the conversation set (M4 and M5), not assumed.
- `langchain-core`: `RunnableLambda` gives each read tool its own span. Already installed by `langgraph`; declared because the code imports it.
- `langfuse`: the callback handler that turns graph steps into spans. Imported only when tracing is on.
- No Ollama client: the standard library covers one JSON POST.

## Changes for this slice

- Answers are rendered by code from intents and references; the model writes no answer text (approved for Sprint 4).
- "propose" and "enough?" are one model call: the model either proposes a step or answers.
- The applicant is resolved by code from the user's message, not by a model tool call; only a switch request ("review ...", "switch to ...") can change it.
- Follow-up filters are parsed and run by code with a fixed grammar; the model has no access to saved rows. Free-form follow-ups beyond the grammar are refused until the conversation set shows which ones are needed.
- In-memory checkpointer until the API needs persistence.
- Bank loans are read in-process; the MCP server comes later, around the same function.
- Structured JSON output instead of native tool calls: one parsing and validation path for the fake and the real model.
