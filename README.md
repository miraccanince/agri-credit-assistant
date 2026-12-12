# agri-credit-assistant

Plan: [docs/roadmap.md](docs/roadmap.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/). uv installs the Python version pinned in `.python-version`.

```sh
uv sync --locked
```

## Tests and lint

```sh
uv run --locked pytest
uv run --locked ruff check
uv run --locked ruff format --check
```

Tests marked `ollama` need a real local model and are deselected by default. Run them with `uv run --locked pytest -m ollama`.
