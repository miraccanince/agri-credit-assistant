"""Write the two conversation sets of a generated set, built from its ground truth.

Usage: generate_conversations.py --set DIR

Writes DIR/conversations.json, the set used to tune the assistant, and
DIR/unseen_conversations.json. The same generated set always gives byte-identical files. The unseen
set needs more than the first 20 packs; without them it is not written.
"""

import argparse
from pathlib import Path

from agri_credit.evaluation.conversations import CONVERSATIONS, build, write
from agri_credit.evaluation.report import load_truths
from agri_credit.evaluation.unseen import UNSEEN, build_unseen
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
        paths.append(write(build_unseen(truths), args.set_folder / UNSEEN))
    for path in paths:
        print(path)
    return paths


if __name__ == "__main__":
    main()
