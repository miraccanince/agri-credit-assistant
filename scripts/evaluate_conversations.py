"""Replay the conversation set through the assistant and score each turn (conversation evaluation).

Usage: evaluate_conversations.py --set DIR --db PATH --out DIR [--questions FILE] [--flow plan]

Reads DIR/conversations.json, or the question set in DIR named by --questions (all written by
generate_conversations.py), PATH (written by ingest_packs.py) and DIR/bank_records.sqlite. The
model comes from ASSISTANT_MODEL as in chat.py; with `fake`, FAKE_MODEL_SCRIPT holds one script per
conversation id. TRACING=langfuse records each turn; KYC_URL adds the KYC tool. `--flow plan` runs
the single-plan workflow (docs/design/agent-or-tool.md). Writes conversation_report.json and
conversation_report.md to the --out folder.
"""

import argparse
import os
import sys
from pathlib import Path

from agri_credit.agents.assistant import max_steps
from agri_credit.agents.models import model_from_env
from agri_credit.agents.tracing import current_traceparent, tracer_from_env
from agri_credit.evaluation.conversation_eval import run, write
from agri_credit.evaluation.conversations import CONVERSATIONS
from agri_credit.evaluation.questions import SETS
from agri_credit.tools.kyc import kyc_from_env
from agri_credit.tools.rules import BANK_RECORDS


def model_name(environ=os.environ) -> str:
    backend = environ.get("ASSISTANT_MODEL", "fake")
    return f"ollama {environ.get('OLLAMA_MODEL')}" if backend == "ollama" else backend


def show_progress(done: int, total: int) -> None:
    print(f"{done}/{total} turns", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> dict:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--questions", choices=[CONVERSATIONS, *SETS], default=CONVERSATIONS)
    parser.add_argument("--flow", choices=["loop", "plan"], default="loop")
    args = parser.parse_args(argv)
    questions = args.questions
    if not (args.set_folder / questions).is_file():
        parser.error(f"{args.set_folder} has no {questions}; run generate_conversations.py")
    if not args.db.is_file():
        parser.error(f"--db {args.db} does not exist")
    model, limit, trace = model_from_env(), max_steps(), tracer_from_env()
    kyc = kyc_from_env(traceparent=current_traceparent)
    bank = args.set_folder / BANK_RECORDS
    report = run(
        args.set_folder,
        args.db,
        bank,
        model,
        limit,
        trace,
        questions,
        show_progress,
        kyc,
        args.flow,
    )
    report = {"model": model_name(), **report}
    for path in write(report, args.out):
        print(path)
    return report


if __name__ == "__main__":
    main()
