"""KYC by fixed rules against KYC by a model, on the same people (docs/design/agent-or-tool.md)."""

import random
import time
from collections.abc import Callable

from agri_credit.evaluation.kyc import OUTCOMES, score

# People per group: every kind of case, more of them than in a random sample of applicants.
SAMPLE = {"match": 8, "needs_review": 22, "namesake": 30, "unrelated": 20}

CheckPerson = Callable[[dict], dict]  # a register person -> outcome, reason and entries


def sample(truths: dict[str, dict], seed: int) -> dict[str, dict]:
    """Ground truth per pack, reduced to the sampled people; every group in full or its size."""
    groups: dict[str, list[tuple[str, str]]] = {group: [] for group in SAMPLE}
    for pack, truth in sorted(truths.items()):
        for name in truth["kyc"]["people"]:
            rows = [r for r in truth["kyc"]["sanctions_rows"] if r["matches"] == name]
            worst = max((r["expected"] for r in rows), key=OUTCOMES.index, default=None)
            group = {None: "unrelated", "no_match": "namesake"}.get(worst, worst)
            groups[group].append((pack, name))
    rng = random.Random(f"{seed}-kyc-comparison")
    chosen: dict[str, dict] = {}
    for group, size in SAMPLE.items():
        for pack, name in rng.sample(groups[group], min(size, len(groups[group]))):
            kyc = chosen.setdefault(pack, {"kyc": {"people": [], "sanctions_rows": []}})["kyc"]
            kyc["people"].append(name)
            rows = truths[pack]["kyc"]["sanctions_rows"]
            kyc["sanctions_rows"] += [r for r in rows if r["matches"] == name]
    return chosen


def measure(
    truths: dict[str, dict],
    people: dict[tuple[str, str], dict],
    check: CheckPerson,
    progress: Callable[[int], None] = lambda done: None,
) -> dict:
    """The score of `check` on the people of `truths` and the seconds per person. `people` holds
    the register person by pack and name."""
    results, seconds = [], []
    for pack, truth in truths.items():
        checked = []
        for name in truth["kyc"]["people"]:
            start = time.perf_counter()
            outcome = check(people[pack, name])
            seconds.append(time.perf_counter() - start)
            checked.append({"name": name, **outcome})
            progress(len(seconds))
        results.append({"pack": pack, "register_problem": None, "people": checked})
    return {**score(truths, results), "seconds_per_person": sum(seconds) / len(seconds)}
