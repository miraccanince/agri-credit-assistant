# Agri credit assistant: working agreement

Portfolio project. Read [docs/brief.md](docs/brief.md) before any work: it holds the problem, decisions, architecture and milestones. On a new session also check `git status --short`.

## TEMPORARY: first task after cloning on the personal laptop

These files were pushed to `main` only to move them to Mirac's personal laptop. Right after cloning there, before any other work:

1. Restore the `CLAUDE.md` and `docs/brief.md` lines in `.gitignore` and remove the TEMPORARY comment there.
2. Untrack the private files without deleting them: `git rm --cached CLAUDE.md docs/brief.md portable-chat.zip`. Move `portable-chat.zip` outside the repository until the milestone 4 UI issue.
3. Delete this TEMPORARY section from CLAUDE.md.
4. Commit and push (`.gitignore` and the three removals), then continue from section 9 (Handover) of the brief.

## Project rules

- Local only: Ollama for models, SQLite for data, self-hosted Langfuse for traces and evaluation, Docker Compose to start services. No cloud accounts or paid APIs.
- Synthetic data only. Generate every document and record with a script, so the correct answers are known. No real customer, bank or employer data.
- No code, prompts, documents, names or diagrams from any employer. Patterns are general; the implementation is new.
- Facts come from code, not from the model. The model understands the question, plans and words the answer; code validates the plan, retrieves, calculates and keeps the source of every fact.
- Tools by default. Make something an agent only with a stated reason (own reasoning loop, own owner or permissions, own context or model, reuse). Record the reason in the brief.
- Traditional extraction first (text, coordinates, tables, Excel cells); AI only where it adds something. Keep extraction separate from ingestion.
- Claim only what is measured. Every result in the README links to the run that produced it.

## Engineering principles

- **Smallest coherent change.** One milestone or slice at a time, sliced by observable behaviour. Reuse existing code; no speculative frameworks. Plan before structural changes.
- **Single ownership.** Every topic has one owner file; others link to it instead of copying. `docs/brief.md` owns decisions; `docs/roadmap.md` owns milestone goals (see Planning and tracking); `docs/design/<component>.md` owns a component's contract once it exists; `README.md` owns setup and results for readers. Code has one home per responsibility: keep policy, domain logic and execution (I/O, models, storage) apart.
- **Replace and retire.** When a change replaces code, tests, docs or data, remove what became obsolete in the same change. Check direct and dynamic consumers (imports, configs, scripts, docs links) first. No deferred clean-ups; tests alone never justify keeping legacy code.
- **Configuration, not hardcoding.** Variation goes into config with safe defaults; document each setting in the README and `.env.example`. Secrets never go into Git, logs or screenshots.
- **Review before handing over.** Check hardcoding, duplication, ownership, defaults, side effects, validation, dead paths and new dependencies. Inspect the diff before every commit.
- **Proportionate tests.** Extend existing tests rather than adding parallel ones. Focused tests while working; the full suite before a commit. CI uses a fake model; real model runs are local.

## Planning and tracking

Each kind of information has one home; the others link to it.

| What | Owner | Public |
|---|---|---|
| Decisions and their reasons | `docs/brief.md` | No |
| Milestone order, goals and exit criteria | `docs/roadmap.md`, mirrored as GitHub Milestones | Yes |
| Sprint goal and scope | One GitHub issue per sprint, "Sprint N: <goal>", labelled `sprint` | Yes |
| Work items and their status | GitHub Issues | Yes |
| Code changes | Pull requests | Yes |

- **Roadmap.** `docs/roadmap.md` lists the milestones from the brief with a goal and exit criteria each; status lives in GitHub, not in the file. Update it when the brief's milestones change.
- **Sprints.** One week each. At the start, propose the sprint goal and the issues it includes; wait for the user's approval, then open the sprint issue. At the end, add a short review comment to it (done, not done, what changes next) and close it.
- **Issues.** One issue per slice of observable behaviour, small enough for one pull request. Each has: goal, scope, acceptance criteria as a checklist, and how it will be tested. Assign it to its milestone and add labels (`feature`, `bug`, `chore`, `docs`, `experiment`). Create issues only after the user approves the sprint plan.
- **Pull requests.** One PR per issue, from that issue's branch (see Git), with `Closes #<n>` in the description. Merge only when the acceptance criteria are met and the checks pass; the user merges.
- Issue and PR text follows the public repository rules below.
- Tools: the GitHub CLI (`gh`). If it is not installed or signed in, say so and give the user the text to paste instead.

## Dependencies and environment

- uv manages Python and packages. `pyproject.toml` owns the dependencies; `uv.lock` pins every version and hash; `.python-version` pins Python. All three are committed.
- Install with `uv sync --locked`; CI does the same, so a stale lock fails the build. Run code with `uv run`, never with system Python.
- Add a dependency only when it does real work, with `uv add` (or `uv add --dev` for test tools); say why in the commit message. Remove unused ones in the same change (replace and retire).
- Upgrades are their own change: `uv lock --upgrade-package <name>`, review the lock diff, run the full suite.

## Folder layout

Inspect the layout before adding a file; put it where its owner lives.

| Path | Holds |
|---|---|
| `src/<component>/` | Reusable code, one folder per component (extraction, ingestion, graph, tools, agents) |
| `tests/` | Tests, mirroring `src/` |
| `scripts/` | Entry points: data generation, runs, evaluation |
| `data/` | Generated synthetic packs and ground truth (reproducible; regenerate rather than edit) |
| `results/` | Raw run outputs and evaluation reports (git-ignored; README links only to summaries) |
| `docs/` | Brief and design notes |

Move a file together with its consumers and links.

## Git

- **Branches.** `main` is always working and protected on GitHub (pull request required, checks must pass, no force-push, no deletion). Every issue gets its own short-lived branch from the latest `main`: `<type>/<issue-number>-<short-name>`, with type `feature`, `fix`, `chore`, `docs` or `experiment` (for example `feature/12-parcel-extraction`). No long-lived milestone or develop branches.
- Keep a branch up to date by merging `main` into it, never by rewriting pushed history. Delete the branch after its pull request is merged.
- Never commit directly to `main`, never force-push.
- Commit coherent, tested changes only, and only when asked. Stage exact files; never commit secrets, `.env`, results or caches.
- Commit messages say what changed and why, in one plain sentence.
- Pull request description: What / Why / How / Changes / Testing / Notes for reviewers.
- The user is the only author. Never add Co-Authored-By, "Generated with" or any AI attribution to commits, PRs or code.

## Public repository

- No coding-assistant names or attribution anywhere public: code, comments, docs, README, commit messages, branch names, PR titles and descriptions, issues, release notes, file names and metadata. This covers every assistant and tool of that kind, not only one.
- This file, `AGENTS.md`, assistant folders (`.claude/` and similar) and `docs/brief.md` stay git-ignored. Never force-add them and never remove them from `.gitignore`. Public decisions and results go into `README.md` or `docs/design/`.
- Before every commit and push, search the staged changes and the commit message for assistant names; stop and report if one is found.
- Milestone 1 adds a `commit-msg` hook that rejects AI attribution lines and assistant names in commit messages.

## Style

Plain style in code, docs and answers; no em dashes. English for code and docs. Short, diagram-first docs: when a doc grows long, move detail into the owner file and link it.
