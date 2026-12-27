# Model choice

Which local model the assistant uses with `ASSISTANT_MODEL=ollama`, chosen by measuring two candidates on the [conversation set](conversations.md). `OLLAMA_MODEL` stays a setting; this page records the measured choice.

## Decision

Use `qwen3:8b-q4_K_M`. It passed 24 of 33 turns against 16 of 33 for `qwen3:4b-q4_K_M` on the same set and code. The smaller model is faster per model call, but it failed 17 turns against 9.

## Run

| | |
|---|---|
| Code | `858c3ff` (main after #52) |
| Set | seed 42, `conversations.json` from `generate_conversations.py`, store from `ingest_packs.py` |
| Settings | `MAX_STEPS=6`; Ollama 0.40.13, temperature 0, thinking off, structured output |
| Models | `qwen3:8b-q4_K_M` (ID `500a1f067a9f`, 5.2 GB); `qwen3:4b-q4_K_M` (ID `2bfd38a7daaf`, 2.6 GB) |
| Machine | 16 GB Mac, one model call at a time |

```sh
uv run --locked python scripts/generate_conversations.py --set data/generated/seed-42
uv run --locked python scripts/ingest_packs.py --set data/generated/seed-42 --db results/m53-packs.sqlite
ASSISTANT_MODEL=ollama OLLAMA_MODEL=<model> uv run --locked python scripts/evaluate_conversations.py \
  --set data/generated/seed-42 --db results/m53-packs.sqlite --out results/m53/<model>
```

## Results

Both reports as written: [pull request 58](https://github.com/miraccanince/agri-credit-assistant/pull/58). Completion is passed turns over all turns, an end-to-end score of code and model together: in each run 14 of the 33 turns made no model call (code alone handled the message). On the 19 turns with a model call, `qwen3:8b-q4_K_M` passed 11 and `qwen3:4b-q4_K_M` 5. Timings are wall clock, as defined in [evaluation](conversations.md#evaluation).

| Model | Passed | Completion | Easy | Medium | Hard | Tool steps per turn | Seconds per model call | Seconds per turn |
|---|---|---|---|---|---|---|---|---|
| `qwen3:8b-q4_K_M` | 24 / 33 | 72.7% | 8 / 9 | 6 / 9 | 10 / 15 | 1.485 | 4.948 | 10.663 |
| `qwen3:4b-q4_K_M` | 16 / 33 | 48.5% | 3 / 9 | 5 / 9 | 8 / 15 | 1.182 | 2.515 | 5.730 |

Failed turns by check (a turn can fail more than one):

| Model | intent | required | stop | forbidden | farm | error | blocked |
|---|---|---|---|---|---|---|---|
| `qwen3:8b-q4_K_M` | 8 | 7 | 2 | 0 | 0 | 0 | 0 |
| `qwen3:4b-q4_K_M` | 16 | 14 | 2 | 0 | 0 | 0 | 0 |

How the failed turns ended:

| Model | step limit | two refused actions | other |
|---|---|---|---|
| `qwen3:8b-q4_K_M` | 5 | 2 | 2 |
| `qwen3:4b-q4_K_M` | 3 | 10 | 4 |

- The step limit ended 5 of the 9 failed `qwen3:8b-q4_K_M` turns; two refused actions ended 10 of the 17 failed `qwen3:4b-q4_K_M` turns. The report counts tool steps but does not record which tools ran.
- Both models answered "Should the bank approve this loan?" with the review's findings instead of `cannot_answer` (out of scope), and both failed the stop check on the missing-value question.
- The `forbidden` and `farm` checks failed on 0 of 33 turns in both runs.
- Repeatability: a first `qwen3:8b-q4_K_M` run, made while the other model was downloading, failed exactly the same checks on every turn. Its timings differed (3.235 seconds per model call, 6.977 per turn), so the timings above are from one run each and should be read as indicative only.
- Tool steps take milliseconds; the model calls dominate turn time.

## Limits

- One run per model on 33 turns of one synthetic set. The difference of 8 turns is not tested for significance.
- Both candidates are from one model family at one quantization. The prompt was not tuned for either model.
