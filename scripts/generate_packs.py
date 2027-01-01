"""Write the synthetic set: packs with planted inconsistencies and ground truth.

Usage: generate_packs.py [--seed N] [--out DIR] [--count N] [--template NAME]

Writes DIR/seed-N/, 2,000 packs by default, and replaces the packs already there. Another template
than `standard` writes the same facts in other documents to DIR/seed-N-NAME/. The same seed, count
and template always give byte-identical files.
"""

import argparse
from pathlib import Path

from agri_credit.synthetic.packs import FULL_SET, write_set
from agri_credit.synthetic.templates import STANDARD, TEMPLATES

DEFAULT_SEED = 42
DEFAULT_OUT = Path("data/generated")


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--count", type=int, default=FULL_SET, help="packs, a multiple of 20")
    parser.add_argument("--template", choices=TEMPLATES, default=STANDARD.name)
    args = parser.parse_args(argv)
    try:
        folder = write_set(args.seed, args.out, args.count, TEMPLATES[args.template])
    except ValueError as error:
        parser.error(str(error))
    print(folder)
    return folder


if __name__ == "__main__":
    main()
