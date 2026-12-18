# Conversation set

Contract for the conversation set: scripted user turns with the outcome and facts each answer must have, built by code from the [ground truth](synthetic-data.md). The evaluation that replays and scores it is a separate step. Answers follow the [assistant contract](assistant.md).

```mermaid
flowchart LR
    G[ground_truth.json per pack] --> B[generate_conversations.py]
    B --> C[conversations.json]
    C --> E[evaluation: replay and score each turn]
```

## Command

```sh
uv run --locked python scripts/generate_conversations.py --set data/generated/seed-42
```

Writes `conversations.json` into the set folder, next to `packs/`. It reads only the ground truth files. The same set always gives a byte-identical file. Code: `src/agri_credit/evaluation/conversations.py`.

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
