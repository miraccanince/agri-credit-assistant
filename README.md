# agri-credit-assistant

Plan: [docs/roadmap.md](docs/roadmap.md).
Design: [synthetic data](docs/design/synthetic-data.md), [extraction, ingestion and scoring](docs/design/extraction.md), [assistant](docs/design/assistant.md), [conversation set](docs/design/conversations.md), [API](docs/design/api.md), [web chat](docs/design/web-chat.md), [KYC check](docs/design/kyc.md), [model choice](docs/design/model-choice.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/). uv installs the Python version pinned in `.python-version`.

```sh
uv sync --locked
```

## Synthetic data

```sh
uv run --locked python scripts/generate_packs.py
```

Writes 2,000 loan applications (packs) to `data/generated/seed-42/` (git-ignored; about 130 MB). `--seed` defaults to 42, `--out` to `data/generated` and `--count` to 2000; for a quick try, `--count 20` writes only the first 20 of them. A run replaces the packs already in the folder. `--template` writes the same facts with other labels, in another order or over two pages ([templates](docs/design/synthetic-data.md#templates)). The same seed, count and template always give byte-identical files. Contents and ground truth: [synthetic data design](docs/design/synthetic-data.md).

## Ingestion (step 1)

```sh
uv run --locked python scripts/ingest_packs.py --set data/generated/seed-42 --db results/packs.sqlite
```

Extracts the PDF and Excel documents of every pack, validates the values and writes them with their sources to a new SQLite file. `--db` must not exist yet. Rejected values and packs are stored in the `rejections` table, not dropped. Ground truth and shared files are not read. Tables: [extraction, ingestion and scoring](docs/design/extraction.md#sqlite-schema).

## Rule checks (step 2)

```sh
uv run --locked python scripts/run_rules.py --set data/generated/seed-42 --db results/packs.sqlite --out results/findings.json
```

Runs the five inconsistency checks (`hectares`, `machinery`, `animal_count`, `permit`, `undisclosed_loan`) on the ingested values in `--db` and writes the findings to `--out` as a JSON list, sorted by pack and type. Each finding gives the compared values, the difference, the tolerance and the source of every value. Bank loans are read from the set's `bank_records.sqlite` for each ingested farm id only; ground truth is not read. Tolerances and output: [findings](docs/design/extraction.md#findings).

## Evaluation (step 3)

```sh
uv run --locked python scripts/evaluate.py --set data/generated/seed-42 --db results/packs.sqlite --findings results/findings.json --out results/seed-42
```

Scores the extracted records in `--db` and the findings in `--findings` against each pack's ground truth. Writes to `--out`:

- `extraction_report.json` and `.md`: per document type and in total, correct, wrong value, missed, unmatched and duplicate counts, rejected records and packs, coverage and value accuracy. Rules: [extraction scoring](docs/design/extraction.md#scoring-extraction).
- `findings_report.json` and `.md`: recall per type, false alarms per pack with the near-miss subset (clean packs and packs with findings apart), duplicates, source correctness and value mismatches. Rules: [finding scoring](docs/design/extraction.md#scoring-findings).

Measured on all 2,000 packs ([reports](https://github.com/miraccanince/agri-credit-assistant/pull/76)): 108,180 of 108,180 values extracted correctly, 3,600 of 3,600 planted findings found with the right values and sources, and no false alarm among 1,628 near-misses. The documents of a type all come from one template and are generated, so this shows that extraction and rules are consistent with the generator, not that they work on real documents. Three other layouts of 200 packs are also read without an error, two of them only after the extraction was extended ([layouts](docs/design/extraction.md#other-document-layouts)).

A ratio with no data is reported as undefined. Each report lists the seed and the commands that produced it.

## KYC check

```sh
uv run --locked python scripts/check_kyc.py --set data/generated/seed-42 --db results/packs.sqlite --out results/kyc.json
uv run --locked python scripts/evaluate_kyc.py --set data/generated/seed-42 --results results/kyc.json --out results/seed-42
```

The first command looks up the people behind each ingested application in the company register and compares them with the sanctions list. Fixed rules give each person `match`, `needs_review` or `no_match`, with the reason and the source of every entry; doubtful cases go to a person, and nothing is decided about the loan. Rules: [KYC check](docs/design/kyc.md). The second command scores the result against the ground truth.

Measured on all 2,000 applications ([report](https://github.com/miraccanince/agri-credit-assistant/pull/84)): 2,990 of 2,991 people have the expected outcome, nobody who should be noticed is missed, and there is one false alarm. The generator makes the spelling variants, so this does not show how the rules do on a real list.

To let the assistant use the check, run it as a separate service and give the assistant its address:

```sh
uv run --locked python scripts/serve_kyc.py --set data/generated/seed-42
```

Then add `KYC_URL=http://127.0.0.1:8001` to a chat, server or conversation evaluation command and ask, for example, "Is anyone behind this farm on a sanctions list?". The two processes talk over [A2A](https://a2a-protocol.org); the assistant never opens the register or the sanctions list. If the service is down, the assistant says so and still answers other questions ([service](docs/design/kyc.md#service)).

## Conversation set

```sh
uv run --locked python scripts/generate_conversations.py --set data/generated/seed-42
```

Writes three files to the set folder. `conversations.json`, the set used for tuning, has 10 scripted conversations of 3 or 4 turns, each turn with the expected answer intent and the facts it must and must not contain, copied from the ground truth. Format: [conversation set design](docs/design/conversations.md).

```sh
ASSISTANT_MODEL=fake FAKE_MODEL_SCRIPT=tests/evaluation/fake_conversations.json \
  uv run --locked python scripts/evaluate_conversations.py --set data/generated/seed-42 --db results/packs.sqlite --out results/seed-42
```

`questions-1.json` and `questions-2.json` each have 102 other questions about other packs ([question sets](docs/design/conversations.md#question-sets)); `--questions questions-2.json` runs one of them.

Replays every conversation through the assistant and scores each turn by script checks (farm, intent, stop reason, required and forbidden facts). Writes `conversation_report.json` and `.md` to `--out`: completion, failed checks, tool steps and latency, overall and per difficulty. The model settings are those of the [assistant](#assistant-chat); with `fake`, the script file holds one script per conversation id. Checks: [evaluation](docs/design/conversations.md#evaluation).

## Assistant (chat)

```sh
ASSISTANT_MODEL=fake FAKE_MODEL_SCRIPT=path/to/script.json \
  uv run --locked python scripts/chat.py --set data/generated/seed-42 --db results/packs.sqlite
```

Chats about one applicant at a time in the terminal, one conversation per run: each input line is a turn; `exit` or end of input ends it. Start with `review <pack, farm id or business name>`; follow up with a filter such as `only the hectares ones`. The model only proposes the next action; code resolves the applicant, validates every action, runs the read tools and writes the answer, every fact with its source. Contract: [assistant design](docs/design/assistant.md).

The fake model replays a JSON script: a list per turn of actions, as in `tests/test_chat.py`. With a local [Ollama](https://ollama.com) server, set `ASSISTANT_MODEL=ollama` and `OLLAMA_MODEL` to an installed model instead.

**Measured:** `qwen3:8b-q4_K_M` answered 90 of 102 questions correctly that were not used to tune the assistant, in one run ([report](https://github.com/miraccanince/agri-credit-assistant/pull/83)); the version before passed 71 of 102 on another set of the same shape. It declined all 8 questions it should not answer. It is weakest at single values and totals (26 of 34), and it declined 6 questions that it could have answered ([details](docs/design/conversations.md#result-of-set-2-unseen)). Every value it shows is a stored value with its source; the failures are wrong or missing rows, or a refusal to answer.

On the questions used for tuning it passes 33 of 33 and 95 of 102 ([what changed](docs/design/assistant.md#weak-questions)). `qwen3:4b-q4_K_M` passed 16 of the 33 with an early version, against 24 for the 8B model ([both models](https://github.com/miraccanince/agri-credit-assistant/pull/58), [model choice](docs/design/model-choice.md)).

Settings are read from the environment; `.env.example` lists them with their defaults.

| Setting | Default | Meaning |
|---|---|---|
| `ASSISTANT_MODEL` | `fake` | `fake` or `ollama` |
| `FAKE_MODEL_SCRIPT` | none | path of the fake model's script; required with `fake` |
| `OLLAMA_MODEL` | none | Ollama model name; required with `ollama`. Measured choice: `qwen3:8b-q4_K_M` ([model choice](docs/design/model-choice.md)) |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server |
| `MAX_STEPS` | `6` | tool steps per user turn, a positive integer; a further step ends the turn with "cannot answer" |
| `KYC_URL` | none | address of the [KYC service](#kyc-check); without it the assistant has no KYC tool |
| `KYC_TIMEOUT` | `30` | seconds to wait for the KYC service, a positive number |
| `TRACING` | `off` | `off` or `langfuse` ([traces](#traces)) |
| `LANGFUSE_BASE_URL` | `http://localhost:3000` | Langfuse server |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | none | project keys; required with `langfuse` |

## Traces

Optional. With Docker running, a self-hosted [Langfuse](https://langfuse.com/self-hosting/deployment/docker-compose) records one trace per question, with a span per graph step and tool call. Nothing leaves the machine.

1. Create `.env` with random secrets and project keys (git-ignored; skip if you already have one):

   ```sh
   [ -f .env ] || (umask 077; cat > .env <<EOF
   LANGFUSE_SERVICES_PASSWORD=$(openssl rand -hex 16)
   LANGFUSE_SALT=$(openssl rand -hex 16)
   LANGFUSE_ENCRYPTION_KEY=$(openssl rand -hex 32)
   LANGFUSE_NEXTAUTH_SECRET=$(openssl rand -hex 32)
   LANGFUSE_UI_PASSWORD=$(openssl rand -hex 8)
   LANGFUSE_PUBLIC_KEY=pk-lf-$(openssl rand -hex 16)
   LANGFUSE_SECRET_KEY=sk-lf-$(openssl rand -hex 16)
   EOF
   )
   ```

2. Start the services with `docker compose up -d`, then wait until `curl http://localhost:3000/api/public/health` answers.
3. Add `TRACING=langfuse` and `--env-file .env` to a chat, server, KYC service or evaluation command:

   ```sh
   TRACING=langfuse ASSISTANT_MODEL=ollama OLLAMA_MODEL=qwen3:8b-q4_K_M \
     uv run --locked --env-file .env python scripts/chat.py --set data/generated/seed-42 --db results/packs.sqlite
   ```

4. Open http://localhost:3000 and sign in as `admin@example.com` with `LANGFUSE_UI_PASSWORD` from `.env`.

`docker compose down` stops the services and keeps the traces; `docker compose down -v` also deletes them. The containers are capped at 5.25 GiB together. On a 16 GB machine an 8B model next to them causes heavy swapping, so start Langfuse only when you need traces. What is recorded: [assistant design](docs/design/assistant.md#traces).

## Web chat

![Findings of one application, each value with its source](docs/images/review.png)

```sh
ASSISTANT_MODEL=ollama OLLAMA_MODEL=qwen3:8b-q4_K_M \
  uv run --locked python scripts/serve.py --set data/generated/seed-42 --db results/packs.sqlite
```

Open http://127.0.0.1:8000 and pick a suggested review. It is the same assistant as in the terminal, with the same [settings](#assistant-chat), traces included; `--host` and `--port` change the address. Design: [web chat](docs/design/web-chat.md).

Click a source to see the document with the value marked:

![The application form with the stated animals marked](docs/images/source.png)

The page uses `POST /api/chat`, which takes one message and streams the turn as JSON lines, the steps first and then the answer with its sources:

```sh
curl -N http://127.0.0.1:8000/api/chat -H 'Content-Type: application/json' \
  -d '{"conversation": "c1", "message": "review pack-10"}'
```

Conversations are kept in memory until the server stops. There is no login: keep it on this machine. Contract: [API design](docs/design/api.md).

## Tests and lint

```sh
uv run --locked pytest
uv run --locked ruff check
uv run --locked ruff format --check
```

Tests marked `ollama` need a real local model and are deselected by default. Run them with `ASSISTANT_MODEL=ollama OLLAMA_MODEL=<model> uv run --locked pytest -m ollama`.

## Commit message hook

The `commit-msg` hook rejects `Co-Authored-By` trailers (the repository has a single author), lines starting with "Generated with", and names from a local deny list.

```sh
git config core.hooksPath .githooks
cp .githooks/deny-names.example.txt .githooks/deny-names.local.txt
```

Edit `.githooks/deny-names.local.txt`: one name per line, case-insensitive. The file is git-ignored. Without it the hook prints a warning and checks only trailers and "Generated with" lines.

The hook checks every line of the message file, comments included, because git keeps them when the message comes from `-m` or `-F`. With `git commit -v` the diff below the scissors line is checked too.

## Contributing

- `main` is protected: changes go through a pull request, the `lint-and-test` CI job must pass on a branch that is up to date with `main`, and the rules apply to admins too. Force-pushes and deletion are blocked.
- One branch per issue, from the latest `main`: `<type>/<issue-number>-<short-name>`, with type `feature`, `fix`, `chore`, `docs` or `experiment`.
- Install the [commit message hook](#commit-message-hook) before the first commit.
