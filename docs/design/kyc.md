# KYC check

Contract for the KYC rules: the people behind an applicant are looked up in the company register and compared with the sanctions list. The rules give an outcome with its reason, never a decision about the loan. Code: `src/agri_credit/kyc/check.py`.

```mermaid
flowchart LR
    A[application: register id, business name] --> R{same business in the company register?}
    R -- no --> I[needs_review: nobody is checked]
    R -- yes --> P[each person: name, birth date]
    P --> N{similar name on the list?}
    N -- no --> C[no_match]
    N -- yes --> D{birth dates}
    D -- equal --> M[match]
    D -- missing or nearly equal --> H[needs_review: a person decides]
    D -- different --> C
```

## Boundary

- **Input:** the register id and the business name as extracted from the application, nothing else from it.
- **Own sources:** `company_register.json` and `sanctions_list.csv`. No other component reads them; the assistant never sees the list. The [service](#service) puts this check behind A2A.
- Ground truth is read only by the [scoring](#scoring).

## Rules

**Name.** Lower case, without accents and punctuation; "Verlin, Hana" is read as "Hana Verlin". Two names are similar when they have the same number of words and each word is equal or one slip away: one letter added, left out or changed, or two neighbours swapped. The limit is per word because first names are short: Daan and Saar are only two letters apart.

**Birth date**, for a similar name:

| Birth dates | Outcome |
|---|---|
| equal | `match` |
| one is missing or not a full date | `needs_review` |
| only the year, the month or the day differs, or day and month are swapped | `needs_review` |
| otherwise different | `no_match`, and the entry stays visible with its reason |

- A person's outcome is that of the most serious entry. All similar entries are returned with their own outcome, reason and source.
- An applicant's outcome is that of the most serious person.
- People are checked only when the register id and the business name point to the same record. A `register_problem` gives `needs_review` with an empty `people`: the id is missing or unknown, the business name is unreadable or differs from the register, or the record names nobody. On a name conflict the people behind the record may belong to another business, so they and any hits are withheld until a person resolves who the applicant is.
- The country on the list is shown but not used: the register has no nationality.

Not covered: initials, extra or missing middle names, other scripts, nicknames, and two slips in one word. Such a name gives `no_match`.

## Output

`scripts/check_kyc.py` writes one object per application: `pack`, `farm_id`, `register_id`, `business_name`, `register_problem` (text or null), `outcome` and `people`. Each person has the register fields, `source`, `outcome`, `reason` and `entries`:

```json
{"name": "Hana Verlin", "birth_date": "1971-04-02", "role": "owner",
 "source": {"file": "company_register.json", "record": "CR-0007", "field": "people.0"},
 "outcome": "needs_review", "reason": "SL-0014: similar name, no usable birth date on the list",
 "entries": [{"entry_id": "SL-0014", "name": "Hana Verllin", "birth_date": "", "country": "Aldoria",
              "outcome": "needs_review", "reason": "similar name, no usable birth date on the list",
              "source": {"file": "sanctions_list.csv", "row": "SL-0014"}}]}
```

An application that ingestion rejected is not in the database and is not checked.

## Service

```mermaid
flowchart LR
    subgraph assistant process
        Q[question about owners or sanctions] --> T[kyc_check tool]
    end
    subgraph KYC process
        S[A2A agent] --> C[check] --> D[(register, sanctions list)]
    end
    T -- register id, business name --> S
    S -- outcomes with reasons and sources --> T
```

`scripts/serve_kyc.py` runs the check as an [A2A](https://a2a-protocol.org) agent in its own process (`src/agri_credit/kyc/service.py`). Only this process opens the register and the sanctions list. The assistant's side is `src/agri_credit/tools/kyc.py`.

- **Request:** one A2A message with one data part, exactly `register_id` and `business_name`, each text or null. Anything else is refused before the check runs.
- **Answer:** one message with the result object of the check, as in [output](#output) without `pack` and `farm_id`. The assistant validates it; an answer with another shape or an unknown outcome counts as no answer.
- **What crosses the boundary:** the people of this applicant and the list entries with a similar name. The list itself never does.
- **Failure:** when the service is down, fails, answers something else or takes longer than `KYC_TIMEOUT` seconds in total, the turn ends with "the KYC service gave no result" and the reason. A failure is never shown as `no_match`. The next question works as usual.
- **Trace:** the message metadata carries the W3C `traceparent` of the assistant's span. With tracing on in both processes, the service adds its span `kyc-service` under `kyc_check`, so one trace shows both.
- No login, `127.0.0.1` by default: synthetic data and one local user.

**Dependencies:** `a2a-sdk` (protocol, server routes and client), `httpx` (its HTTP client, for the time limit) and `opentelemetry-api` (reads the current span; already installed by `langfuse`).

## Scoring

`scripts/evaluate_kyc.py` compares each person with the planted entries ([sanctions list](synthetic-data.md#sanctions-list)). The expected outcome is that of the most serious planted entry with the person's name, else `no_match`.

| Count | Meaning |
|---|---|
| missed | expected `match` or `needs_review`, found `no_match`; the serious error |
| false alarms | expected `no_match`, found something else |
| other outcome | `match` and `needs_review` confused |
| unchecked, not listed | a person without a result; a planted entry missing from a person's entries |

### Result

All 2,000 applications, seed 42 ([report](https://github.com/miraccanince/agri-credit-assistant/pull/84)): 2,990 of 2,991 people have the expected outcome.

| Expected | Found match | Found needs_review | Found no_match |
|---|---|---|---|
| match | 8 | 0 | 0 |
| needs_review | 0 | 58 | 0 |
| no_match | 0 | 1 | 2,924 |

- The false alarm is a namesake whose birth date happens to differ in one part only. The rule sends it to a person, as intended.
- 299 people (10.0%) have a name like a planted entry and 67 (2.2%) end as `match` or `needs_review`.
- The generator makes the spelling variants with one slip in the surname, which the rule covers by design. The result shows that rule and data agree, not how the check does on other variants or a real list. Only 14 people are the listed person.
