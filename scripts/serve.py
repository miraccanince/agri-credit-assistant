"""Serve the assistant and its web chat on this machine.

Usage: serve.py --set DIR --db PATH [--host HOST] [--port PORT]

Reads PATH (written by ingest_packs.py) and DIR/bank_records.sqlite. The model, MAX_STEPS,
TRACING and KYC_URL come from the environment as in chat.py. Conversations are kept in memory
until the server stops.
"""

import argparse
from pathlib import Path

import uvicorn

from agri_credit.agents.assistant import max_steps
from agri_credit.agents.models import model_from_env
from agri_credit.agents.tracing import current_traceparent, tracer_from_env
from agri_credit.api.app import create_app
from agri_credit.api.sources import Sources
from agri_credit.api.turns import Turns
from agri_credit.ingestion.store import read_only
from agri_credit.tools.kyc import kyc_from_env
from agri_credit.tools.rules import BANK_RECORDS

UI = Path(__file__).resolve().parents[1] / "ui"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    model, limit, trace = model_from_env(), max_steps(), tracer_from_env()
    kyc = kyc_from_env(traceparent=current_traceparent)

    def open_stores():
        return read_only(args.db), read_only(args.set_folder / BANK_RECORDS)

    sources = Sources(args.set_folder, args.db)
    turns = Turns(open_stores, model, limit, trace, kyc)
    uvicorn.run(create_app(turns, sources, UI), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
