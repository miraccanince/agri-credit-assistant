"""Write the conversation set of a generated set, built from its ground truth.

Usage: generate_conversations.py --set DIR

Writes DIR/conversations.json. The same set always gives a byte-identical file.
"""

import argparse
from pathlib import Path

from agri_credit.evaluation.conversations import build, write
from agri_credit.evaluation.report import load_truths


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    args = parser.parse_args(argv)
    truths = load_truths(args.set_folder)
    if not truths:
        parser.error(f"--set {args.set_folder} has no ground truth files")
    path = write(build(truths), args.set_folder)
    print(path)
    return path


if __name__ == "__main__":
    main()
