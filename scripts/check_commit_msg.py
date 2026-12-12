"""Reject commit messages with attribution trailers, "Generated with" lines or denied names.

Usage: check_commit_msg.py <commit-message-file> [<deny-list-file>]

Every line is checked, comments and text below a scissors line included: the hook cannot
know the cleanup mode, and with -m or -F git keeps those lines in the commit.
"""

import re
import sys
from pathlib import Path

DEFAULT_DENY_LIST = Path(__file__).resolve().parent.parent / ".githooks" / "deny-names.local.txt"
CO_AUTHOR = re.compile(r"^\s*co-authored-by\s*:", re.IGNORECASE)
GENERATED_WITH = re.compile(r"^\W*generated with\b", re.IGNORECASE)


def read_deny_list(path: Path) -> list[str]:
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        name = line.strip()
        if name and not name.startswith("#"):
            names.append(name)
    return names


def name_pattern(name: str) -> re.Pattern[str]:
    words = (re.escape(word) for word in name.split())
    return re.compile(r"\b" + r"\s+".join(words) + r"\b", re.IGNORECASE)


def find_violations(text: str, names: list[str]) -> list[str]:
    violations = []
    patterns = [(name, name_pattern(name)) for name in names]
    for number, line in enumerate(text.splitlines(), start=1):
        if CO_AUTHOR.search(line):
            violations.append(f"line {number}: Co-Authored-By trailer (single-author repository)")
        if GENERATED_WITH.search(line):
            violations.append(f"line {number}: 'Generated with' line")
        for name, pattern in patterns:
            if pattern.search(line):
                violations.append(f"line {number}: denied name '{name}'")
    return violations


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    text = Path(argv[1]).read_text(encoding="utf-8")
    deny_list = Path(argv[2]) if len(argv) == 3 else DEFAULT_DENY_LIST

    names: list[str] = []
    if deny_list.is_file():
        names = read_deny_list(deny_list)
    else:
        print(
            f"commit-msg: warning: deny list {deny_list} not found, so names are not checked. "
            "Create it from .githooks/deny-names.example.txt.",
            file=sys.stderr,
        )

    violations = find_violations(text, names)
    for violation in violations:
        print(f"commit-msg: rejected: {violation}", file=sys.stderr)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
