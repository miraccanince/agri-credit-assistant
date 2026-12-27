# Roadmap

Milestones in order, each with its goal, exit criteria and release tag. Titles match the [GitHub milestones](https://github.com/miraccanince/agri-credit-assistant/milestones). Status is tracked there and in the issues, not in this file.

```mermaid
flowchart LR
    M1[M1 Skeleton] --> M2[M2 Data] --> M3[M3 Extraction] --> M4[M4 Assistant] --> M5[M5 KYC] --> M7[M7 README]
    M7 -.future work.-> M6[M6 Scans]
```

## Release rule

Every finished milestone gets a git tag and a GitHub Release with that tag. The release notes list what was done and link the measured results. Nothing is deployed.

## M1 Repository skeleton

Tag: `v0.1-skeleton`

Goal: a working, protected repository with CI, tests and guard rails, ready for feature work.

Exit criteria:

- `uv sync --locked`, tests and lint pass on a fresh clone, and the smoke test runs.
- Tests that need a real local model are excluded by default, locally and in CI.
- CI runs lint and tests on every pull request and on every push to `main`; a stale lock fails it.
- `main` only changes through a pull request with passing CI.
- A `commit-msg` hook rejects attribution trailers and names from a local deny list, with tests.
- Issue and pull request templates are in place.

## M2 Synthetic data

Tag: `v0.2-data`

Goal: scripts generate 20 application packs (digital PDFs, Excel, company register, sanctions list) with a ground-truth file each.

Exit criteria:

- One command generates all packs; the same seed gives the same output.
- 5 packs are clean; 15 contain 1 to 4 planted inconsistencies from a fixed catalogue, plus near-misses inside tolerance.
- Each pack has a ground-truth file listing every value and every planted inconsistency.

## M3 Extraction and baseline

Tag: `v0.3-extraction`

Goal: packs are extracted and ingested into SQLite with sources and relationships; extraction accuracy is reported; a rule script gives the review baseline.

Exit criteria:

- Every extracted value keeps its source (document, page, row or cell).
- Relationships are stored: farm → parcel → crop, farm → permit, farm → animal category, farm → machinery item, farm → declared loan.
- An extraction accuracy report against ground truth.
- The rule script reports recall per inconsistency type and false alarms per pack.

## M4 Chat assistant

Tag: `v0.4-assistant`

Goal: a bounded agent loop with step validation, tools and memory answers sourced questions in a UI; the first fake-model CI test; traces in self-hosted Langfuse; first conversation dataset run.

Exit criteria:

- Every step the model proposes is validated in code before a tool runs; the loop has a step limit.
- Follow-up questions filter the previous result in code.
- CI runs the agent loop against a fake model.
- Langfuse runs locally with Docker Compose and records one trace per question.
- The UI shows findings with their sources.
- The model is chosen by measurement of two candidates on the conversation set; the run is linked.

## M5 KYC agent and evaluation

Tag: `v0.5-kyc`

Goal: KYC runs as a separate A2A service; full evaluation including the agent-or-tool experiments.

Exit criteria:

- The assistant calls the KYC service over A2A and never reads the sanctions list itself.
- Single-plan workflow against the agent loop, and KYC as a tool against KYC as an agent, measured on the same data; results linked.

## M6 Scans and barn plans (future work)

Tag: `v0.6-scans`. Not planned: M7 follows M5.

Goal: OCR for the scanned permit and barn plan extraction at three levels, compared against ground truth.

Exit criteria:

- Extraction accuracy for the scanned permit against ground truth.
- Barn plan extraction measured at three levels: layered vector PDF, vector PDF without layers, image only.
- Barn relationships are stored: farm → barn → pen → animal place.

## M7 README and results

Tag: `v0.7-readme`

Goal: the README presents the problem, architecture, agent-or-tool reasoning and measured results, each linked to its run.

Exit criteria:

- Every result in the README links to the run that produced it.
- No claim without a measurement.
