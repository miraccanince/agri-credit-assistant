# Conversation set

Contract for the conversation set: scripted user turns with the outcome and facts each answer must have, built by code from the [ground truth](synthetic-data.md). The [evaluation](#evaluation) replays it through the assistant and scores each turn. Answers follow the [assistant contract](assistant.md).

```mermaid
flowchart LR
    G[ground_truth.json per pack] --> B[generate_conversations.py]
    B --> C[conversations.json]
    C --> E[evaluate_conversations.py: replay and score each turn]
    E --> R[conversation_report.json and .md]
```

## Command

```sh
uv run --locked python scripts/generate_conversations.py --set data/generated/seed-42
```

Writes `conversations.json` (the tuning set) and `unseen_conversations.json` into the set folder, next to `packs/`. It reads only the ground truth files. The same set always gives a byte-identical file. Code: `src/agri_credit/evaluation/conversations.py`.

## Format

```json
{"schema_version": 1, "seed": 42, "conversations": [
  {"id": "missing-value", "difficulty": "hard",
   "blank": [{"pack": "pack-10", "key": "form.stated_hectares"}],
   "turns": [
     {"message": "review pack-10", "farm": "F-010", "intent": "findings", "stop": null,
      "required": [{"kind": "finding", "type": "permit", "values": [229, 221], "difference": 8,
                    "sources": [...]},
                   {"kind": "skipped", "check": "hectares"}],
      "forbidden": [{"kind": "finding", "type": "hectares"}]}]}]}
```

| Field | Meaning |
|---|---|
| `difficulty` | `easy`, `medium` or `hard` |
| `blank` | stated values to blank at ingestion before this conversation, by pack and ground truth key; empty for the generated set as is |
| `message` | the user turn, as typed |
| `farm` | the bound farm id after the turn, or null |
| `intent` | the expected answer intent ([answers](assistant.md#answers)) |
| `stop` | for `cannot_answer`: the start of the expected stop reason, such as `missing data`, `out of scope`, `unknown applicant`, `ambiguous applicant`, `not a switch request`, `filter not understood`; else null |
| `required` | facts the answer must contain |
| `forbidden` | facts the answer must not contain |

A fact is one of:

| `kind` | Fields | Copied from |
|---|---|---|
| `finding` | `type`, `values`, `difference`, `sources` | a planted finding; sources as the [finding scorer](extraction.md#scoring-findings) expects them |
| `finding` (forbidden only) | `type` | any finding of that type |
| `stated` | `key`, `value`, `source` | a `stated` entry: form values, totals, bank loan columns |
| `skipped` | `check` | a check whose input is in `blank` |

## Expected outcomes

The builder tracks the bound pack and the previous result as the assistant contract defines them; it does not call the assistant's code.

- **Review:** the planted findings of the pack, without the checks whose inputs are blanked. Intent `findings` when any finding or skipped check remains, else `no_findings`. Every other finding type, near-misses included, is forbidden.
- **Bank loans:** every loan of the farm in the bank records, with `loan_id`, `principal_eur` and `start_date`.
- **Values:** the named stated values. The tool also returns other rows the builder does not model, so a filter right after a values question is not defined and the builder refuses it.
- **Filter:** applied to the previous result: type equal, `over` and `under` strict, compared with a finding's difference or a loan's principal. Kept rows are required, dropped rows forbidden. Before any tool ran: `nothing_to_filter`.
- **Missing value:** a question about a blanked value expects `cannot_answer` with `missing data`, and the value is forbidden.

## Coverage

10 conversations of 3 or 4 turns over 10 packs: 3 easy (review, type filters, a total, a clean pack), 3 medium (bank loans with a principal filter, a repeated review, form values and an out-of-scope question), 4 hard (applicant switch and a refused ambiguous switch, unknown applicant and a mention outside a switch, a blanked value, numeric filter bounds and a filter that is not understood). The list is in `build()`.

The assistant was changed after looking at failures on this set, so it is the **tuning set**. Its result does not estimate accuracy on new questions.

## Unseen questions

`unseen_conversations.json`: 102 turns in 32 conversations, at most 92 of them for the model. Code: `src/agri_credit/evaluation/unseen.py`. Same format, builder and checks.

- Every wording is written by hand and used once per set; none is in the tuning set. The seed picks the packs, never one of the first 20, so the set needs at least 80 packs. For a smaller set the file is not written, and one left from a larger set is deleted.
- 10 easy conversations (review, filter, a question about the form or the bank), 10 medium (three questions about lists, totals or findings), 12 hard (a question out of scope with an applicant switch, or a value that could not be read).
- **The questions were committed before a model saw them, and the assistant is not changed in response to the result.** Once it is, this set becomes a tuning set too and a new one is needed.
- A model that knows the expected outcomes passes 99 of the 102 turns, so those can be answered with the tools. The other three are one conversation that starts with "review ... and tell me what does not add up": code reads "not" as a negation and refuses to choose an applicant. It is a fault of the assistant found while writing the set, so the turns stay in and count as failed.

Limits: the same person wrote the questions and the assistant; switch and filter messages follow the documented grammar; permit maximum and balance sheet value are not asked, because no tool returns them outside a review. An answer that cites more rows than asked still passes, as in the tuning set.

### Result

`qwen3:8b-q4_K_M`, code `1705a2b`, one run, 24 minutes ([report](https://github.com/miraccanince/agri-credit-assistant/pull/81)): **71 of 102** turns passed (69.6%), against 30 of 33 on the tuning set. Of the 90 turns that called the model, 62 passed.

| Question | Passed | What goes wrong |
|---|---|---|
| Review, also as a free question | 40 / 46 | two reviews with an unreadable value end as refused steps; "switch to" twice lists values instead of a review; one is refused by code (above); "What should I ask the applicant about?" ends as a refused step |
| Filter | 9 / 10 | follows from the refused review |
| Value, list, total or loan | 19 / 34 | two refused actions in a row (7), other rows than the ones asked for, such as single machines without their total (6), review findings (1), no applicant after the refused review (1) |
| Out of scope | 2 / 8 | answers with the review findings instead of saying it cannot answer |
| Value that could not be read | 1 / 4 | ends as a refused step, or cites other rows, instead of saying the value is missing |

- "switch to <applicant>" was expected to give a review. That is debatable: the message does not ask for one. The two turns count as failed because the expectation was fixed before the run.
- 102 questions in one run: a difference of a few turns between two versions is not meaningful.

## Evaluation

```sh
uv run --locked python scripts/evaluate_conversations.py --set data/generated/seed-42 --db results/packs.sqlite --out results/seed-42
```

`--unseen` runs the unseen questions instead. Each conversation runs as its own conversation id through the assistant graph, with the model from `ASSISTANT_MODEL` and `MAX_STEPS` as in the terminal chat. Code: `src/agri_credit/evaluation/conversation_eval.py`.

- **Blanked values:** a conversation with `blank` runs on a fresh ingest of its blanked packs in a temporary folder, where each blanked value is extracted as an empty string. Validation rejects it as it would an unreadable value. The other conversations use `--db`.
- **Fake model:** `FAKE_MODEL_SCRIPT` holds an object with one script per conversation id, each a list of actions per turn. `tests/evaluation/fake_conversations.json` passes every turn; CI runs it. It shows that the set, the loop and the checks agree, not answer quality.
- **Errors:** a model error (a fake script that runs out, Ollama unreachable) fails the turn with check `error`; the tool steps that ran before it keep their count and timings. The conversation's state is then unknown, so its later turns are not run: each fails with check `blocked`, counts in completion and has no timings.

A turn passes when every check passes:

| Check | Fails when |
|---|---|
| `farm` | the bound farm after the turn differs from `farm` |
| `intent` | the rendered intent differs from `intent`; a turn that ends without an accepted intent counts as `cannot_answer` |
| `stop` | `stop` is set and the rendered stop reason does not start with it |
| `required` | a required fact is not among the answered rows (the cited refs, or a filter's matching refs) or, for `skipped`, not among the skipped checks of a `findings` answer |
| `forbidden` | a forbidden fact is among the answered rows |
| `error` | the model call raised an error |
| `blocked` | an earlier turn of the conversation failed with `error` |

A finding fact matches a finding row with the same type, values, difference (equal as JSON) and the same set of sources. A stated fact matches a row that has its source and the same value. The model writes no answer text, so there is no wording check.

Timings, wall clock (`time.perf_counter`):

| Measure | From | To |
|---|---|---|
| tool step | the graph update of the validate node that accepted the step | the update of the run_tool node: the read tool plus the graph's bookkeeping for that step |
| model call | the call to the model | its reply; refused actions and final answers included |
| turn | the user message | the end of the graph run |

Report, overall and per difficulty: turns, passed turns, completion (passed / turns, blocked turns included), failed turns per check, tool steps per turn (turns that ran), tool steps, mean and maximum seconds per tool step, model calls, seconds per model call and seconds per turn (measured turns only). A ratio with no data is undefined. Each turn's record keeps the observed farm, intent, stop reason, cited refs, steps, refusals and timings, with one duration per executed tool step.
