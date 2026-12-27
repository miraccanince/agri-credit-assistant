"""Write the two conversation sets of a generated set, built from its ground truth.

Usage: generate_conversations.py --set DIR

Writes DIR/conversations.json, the set used to tune the assistant, and
DIR/unseen_conversations.json. The same generated set always gives byte-identical files. The unseen
set needs 60 packs besides the first 20; in a smaller set it is not written, and one left from a
larger set is deleted.
"""

import argparse
from pathlib import Path

from agri_credit.evaluation.conversations import CONVERSATIONS, build, write
from agri_credit.evaluation.report import load_truths
from agri_credit.evaluation.unseen import PACKS, UNSEEN, build_unseen, eligible


def main(argv: list[str] | None = None) -> list[Path]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    args = parser.parse_args(argv)
    truths = load_truths(args.set_folder)
    if not truths:
        parser.error(f"--set {args.set_folder} has no ground truth files")
    paths = [write(build(truths), args.set_folder / CONVERSATIONS)]
    if len(eligible(truths)) < PACKS:
        (args.set_folder / UNSEEN).unlink(missing_ok=True)  # it would ask about packs that are gone
    else:
        paths.append(write(build_unseen(truths), args.set_folder / UNSEEN))
    for path in paths:
        print(path)
    return paths


if __name__ == "__main__":
    main()
