"""Serve the assistant and its web chat on this machine.

Usage: serve.py --set DIR --db PATH [--host HOST] [--port PORT]

Reads PATH (written by ingest_packs.py) and DIR/bank_records.sqlite. The model and MAX_STEPS come
from the environment as in chat.py. Conversations are kept in memory until the server stops.
"""

import argparse
from pathlib import Path

import uvicorn

from agri_credit.agents.assistant import build, max_steps
from agri_credit.agents.models import model_from_env
from agri_credit.api.app import create_app
from agri_credit.api.sources import Sources
from agri_credit.ingestion.store import read_only
from agri_credit.tools.rules import BANK_RECORDS

UI = Path(__file__).resolve().parents[1] / "ui"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    model, limit = model_from_env(), max_steps()

    def open_graph():
        bank = read_only(args.set_folder / BANK_RECORDS)
        return build(read_only(args.db), bank, model, limit)

    sources = Sources(args.set_folder, args.db)
    uvicorn.run(create_app(open_graph, sources, UI), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
