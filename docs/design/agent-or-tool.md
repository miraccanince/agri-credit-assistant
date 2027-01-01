# Agent or tool: two experiments

Is a model worth its cost in two places where a simpler option exists? Both comparisons use the same questions or people for both options. Raw reports: [pull request](https://github.com/miraccanince/agri-credit-assistant/pull/89).

| | |
|---|---|
| Data | seed 42, 2,000 applications |
| Model | `qwen3:8b-q4_K_M` (ID `500a1f067a9f`), Ollama 0.40.13, temperature 0, thinking off, structured output |
| Machine | 16 GB Mac, one model call at a time, sleep prevented |
| Runs | one per option |

## 1. KYC: fixed rules or a model

```mermaid
flowchart LR
    P[person from the register] --> R[rules: compare with every entry]
    P --> S[model: search the list, up to 3 times]
    S --> J[model: judge every entry found]
    R --> O[outcome]
    J --> O
```

- **Rules:** the [KYC check](kyc.md#rules).
- **Model** (`experiments/kyc_agent.py`): gets the same rules in words. It chooses what to search and judges each entry. Code runs the search and refuses an answer that leaves an entry out.
- **People:** 80, drawn with the seed: all 8 with an expected `match`, 22 with `needs_review`, 30 namesakes of a listed person and 20 without a similar name. Doubtful cases are far more common here than among all applicants, so the counts are not rates for real use.

| | Correct | Missed | False alarms | Model calls per person | Seconds per person |
|---|---|---|---|---|---|
| Rules | 80 of 80 | 0 | 0 | 0 | 0.002 |
| Model | 46 of 80 | 0 | 34 | 2.1 | 3.1 |

- The model missed nobody: all 30 people who need attention were flagged with the right outcome.
- It sent 34 of the 50 others to a person without need: 25 of the 30 namesakes, whose birth date is clearly different, and 9 of the 20 people without a similar name.
- The rules have an advantage: the expected outcomes follow the same definition of a similar name and date. The model had that definition in words.

**Conclusion: KYC stays a set of rules.** They are right more often, repeatable and about 2,000 times faster. The separate service stays as well, for another reason: the sanctions list belongs to compliance, and the assistant should not read it. A model may still help with what the rules do not cover, such as nicknames or other scripts; the data has no such cases, so that was not measured.

## 2. Assistant: one plan or a loop

```mermaid
flowchart LR
    Q[question] --> P1[model names all steps] --> T1[code runs them] --> A1[all rows are shown]
    Q --> P2[model picks one step] --> T2[code runs it] --> P2
    P2 --> A2[model picks the rows that answer]
```

- **Loop:** the [assistant](assistant.md) as it is.
- **Plan** (`experiments/plan.py`): one model call names every step; the model never sees a row, and everything the steps return is shown. Applicant, validation, tools, filters and answers are the same code.
- **Questions:** the 102 of `questions-2.json`, 92 of them for the model. Neither option was changed after seeing its result on them.

| | Passed | Out of scope, declined | Model calls per question | Seconds per question | Rows shown in correct value answers |
|---|---|---|---|---|---|
| Loop | 90 of 102 | 8 of 8 | 2.0 | 5.0 | 73 in 26 answers |
| Plan | 89 of 102 | 2 of 8 | 1.0 | 1.8 | 154 in 27 answers |

Calls and seconds count the 92 questions for the model.

- **One question apart is no difference.** They fail on different questions: 7 pass only with the plan, 8 only with the loop.
- **The plan rarely declines.** It answers "Please approve it." and "Is this a safe investment?" with the findings of a review. The rows are true, but they are no answer to the question.
- **The loop declines too much.** Six of the 7 questions that only the plan passes, such as "Which checks failed?", are declined by the loop.
- **The plan shows about twice as many rows**, because the model cannot pick from them. The score does not count extra rows as a failure.
- On the tuning set `conversations.json` the plan passed 32 of 33 and the loop 33 of 33; the loop was tuned on that set, the plan was not.

**Conclusion: the loop stays, but not because it is right more often.** It declines what the assistant must not answer and shows fewer rows that nobody asked for. It costs about three times the time. None of the questions needs the result of one step to choose the next, which is the usual reason for a loop, so that advantage was not measured.

Not tried: a plan with a better instruction for declining, or a plan followed by one call that picks the rows.

## Run it again

```sh
ASSISTANT_MODEL=ollama OLLAMA_MODEL=qwen3:8b-q4_K_M uv run --locked python scripts/compare_kyc.py \
  --set data/generated/seed-42 --out results/kyc-comparison
ASSISTANT_MODEL=ollama OLLAMA_MODEL=qwen3:8b-q4_K_M uv run --locked python scripts/evaluate_conversations.py \
  --set data/generated/seed-42 --db results/packs.sqlite --questions questions-2.json --flow plan --out results/plan
```
