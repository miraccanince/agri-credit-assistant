"""Write the conversation and question sets of a generated set, built from its ground truth.

Usage: generate_conversations.py --set DIR

Writes DIR/conversations.json, DIR/questions-1.json and DIR/questions-2.json. The same generated
set always gives byte-identical files. The question sets need more than the first 20 packs; without
them they are not written.
"""

import argparse
from pathlib import Path

from agri_credit.evaluation.conversations import CONVERSATIONS, build, write
from agri_credit.evaluation.questions import SETS, build_questions
from agri_credit.evaluation.report import load_truths
from agri_credit.synthetic.planting import BLOCK


def main(argv: list[str] | None = None) -> list[Path]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    args = parser.parse_args(argv)
    truths = load_truths(args.set_folder)
    if not truths:
        parser.error(f"--set {args.set_folder} has no ground truth files")
    paths = [write(build(truths), args.set_folder / CONVERSATIONS)]
    if len(truths) > BLOCK:
        for name, wordings in SETS.items():
            paths.append(write(build_questions(truths, wordings), args.set_folder / name))
    for path in paths:
        print(path)
    return paths


if __name__ == "__main__":
    main()
