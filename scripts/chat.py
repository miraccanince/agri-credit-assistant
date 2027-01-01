"""Chat with the assistant in the terminal: one conversation per run.

Usage: chat.py --set DIR --db PATH

Reads PATH (written by ingest_packs.py) and DIR/bank_records.sqlite. The model comes from
ASSISTANT_MODEL (`fake` with FAKE_MODEL_SCRIPT, or `ollama` with OLLAMA_MODEL and OLLAMA_HOST);
MAX_STEPS bounds the tool steps per turn; TRACING=langfuse records each turn; KYC_URL adds the KYC
service (serve_kyc.py). Each input line is
one turn; empty lines are skipped; `exit` or end of input ends the conversation.
"""

import argparse
import sys
import uuid
from pathlib import Path

from agri_credit.agents.assistant import ask, build, max_steps
from agri_credit.agents.models import model_from_env
from agri_credit.agents.tracing import current_traceparent, tracer_from_env
from agri_credit.ingestion.store import read_only
from agri_credit.tools.kyc import kyc_from_env
from agri_credit.tools.rules import BANK_RECORDS


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    model, limit, trace = model_from_env(), max_steps(), tracer_from_env()
    kyc = kyc_from_env(traceparent=current_traceparent)
    db, bank = read_only(args.db), read_only(args.set_folder / BANK_RECORDS)
    conversation = uuid.uuid4().hex
    graph = trace(build(db, bank, model, limit, kyc), conversation)
    try:
        while True:
            if sys.stdin.isatty():
                print("> ", end="", flush=True)
            line = sys.stdin.readline()
            message = line.strip()
            if not line or message == "exit":
                break
            if not message:
                continue
            print(ask(graph, conversation, message)["answer"] + "\n", flush=True)
    finally:
        db.close()
        bank.close()


if __name__ == "__main__":
    main()
