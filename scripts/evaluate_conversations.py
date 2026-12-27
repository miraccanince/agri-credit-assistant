"""Replay the conversation set through the assistant and score each turn (conversation evaluation).

Usage: evaluate_conversations.py --set DIR --db PATH --out DIR

Reads DIR/conversations.json (written by generate_conversations.py), PATH (written by
ingest_packs.py) and DIR/bank_records.sqlite. The model comes from ASSISTANT_MODEL as in chat.py;
with `fake`, FAKE_MODEL_SCRIPT holds one script per conversation id. TRACING=langfuse records each
turn. Writes conversation_report.json and conversation_report.md to the --out folder.
"""

import argparse
import os
import sys
from pathlib import Path

from agri_credit.agents.assistant import max_steps
from agri_credit.agents.models import model_from_env
from agri_credit.agents.tracing import tracer_from_env
from agri_credit.evaluation.conversation_eval import run, write
from agri_credit.tools.rules import BANK_RECORDS


def model_name(environ=os.environ) -> str:
    backend = environ.get("ASSISTANT_MODEL", "fake")
    return f"ollama {environ.get('OLLAMA_MODEL')}" if backend == "ollama" else backend


def main(argv: list[str] | None = None) -> dict:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not (args.set_folder / "conversations.json").is_file():
        parser.error(f"{args.set_folder} has no conversations.json; run generate_conversations.py")
    if not args.db.is_file():
        parser.error(f"--db {args.db} does not exist")
    model, limit, trace = model_from_env(), max_steps(), tracer_from_env()
    report = run(args.set_folder, args.db, args.set_folder / BANK_RECORDS, model, limit, trace)
    report = {"model": model_name(), **report}
    for path in write(report, args.out):
        print(path)
    return report


if __name__ == "__main__":
    main()
