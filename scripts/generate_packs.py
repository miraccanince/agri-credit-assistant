"""Write the synthetic evaluation set: 20 packs with planted inconsistencies and ground truth.

Usage: generate_packs.py [--seed N] [--out DIR]

Writes DIR/seed-N/. The same seed always gives byte-identical files.
"""

import argparse
from pathlib import Path

from agri_credit.synthetic.packs import write_set

DEFAULT_SEED = 42
DEFAULT_OUT = Path("data/generated")


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    folder = write_set(args.seed, args.out)
    print(folder)
    return folder


if __name__ == "__main__":
    main()
