"""Compare KYC by fixed rules with KYC by a model on a sample of people.

Usage: compare_kyc.py --set DIR --out DIR

Reads the company register, the sanctions list and the ground truth of DIR. The model is
OLLAMA_MODEL at OLLAMA_HOST. The seed of the set picks the sample. Writes kyc_comparison.json and
kyc_comparison.md to the --out folder.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from agri_credit.agents.models import OllamaModel, model_from_env
from agri_credit.evaluation.kyc import OUTCOMES
from agri_credit.evaluation.report import load_truths
from agri_credit.experiments import kyc_agent
from agri_credit.experiments.kyc_comparison import measure, sample
from agri_credit.kyc import check as rules
from agri_credit.kyc.check import load_register, load_sanctions


class CountedModel:
    def __init__(self, model: OllamaModel):
        self.model, self.calls = model, 0

    def chat(self, system: str, context: dict, allowed: dict) -> str:
        self.calls += 1
        return self.model.chat(system, context, allowed)


def markdown(report: dict) -> str:
    lines = [
        "# KYC: rules against a model",
        "",
        f"Seed {report['seed']}, model {report['model']}, {report['rules']['people']} people.",
        "",
        "| | Correct | Missed | False alarms | Match and needs_review confused "
        "| Planted entries not shown | Model calls per person | Seconds per person |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in ("rules", "model_check"):
        part, issues = report[name], report[name]["issues"]
        counts = [issues[k] for k in ("missed", "false_alarms", "other_outcome", "not_listed")]
        lines.append(
            f"| {name} | {part['correct']} of {part['people']} | "
            + " | ".join(str(len(c)) for c in counts)
            + f" | {part['model_calls'] / part['people']:.2f} | {part['seconds_per_person']:.4f} |"
        )
    for name in ("rules", "model_check"):
        lines += ["", f"## {name}", "", "| Expected | " + " | ".join(OUTCOMES) + " |"]
        lines.append("|---|" + "---|" * len(OUTCOMES))
        for want in OUTCOMES:
            row = report[name]["outcomes"][want]
            lines.append(f"| {want} | " + " | ".join(str(row[got]) for got in OUTCOMES) + " |")
        for kind in ("missed", "false_alarms", "other_outcome"):
            lines += [
                f"- {kind}: {i['pack']}, {i['name']}: expected {i['expected']}, "
                f"found {i['found']} ({i['reason']})"
                for i in report[name]["issues"][kind]
            ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, required=True, dest="set_folder")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    model = CountedModel(model_from_env({**os.environ, "ASSISTANT_MODEL": "ollama"}))
    truths = load_truths(args.set_folder)
    seed = next(iter(truths.values()))["seed"]
    register, sanctions = load_register(args.set_folder), load_sanctions(args.set_folder)
    packs = {truth["farm_id"]: pack for pack, truth in truths.items()}
    people = {
        (packs[record["farm_id"]], person["name"]): person
        for record in register.values()
        for person in record["people"]
    }
    chosen = sample(truths, seed)
    start = time.perf_counter()

    def show(done: int) -> None:
        print(f"{done} people, {time.perf_counter() - start:.0f} s", file=sys.stderr, flush=True)

    by_rules = measure(chosen, people, lambda p: rules.check_person(p, sanctions))
    by_model = measure(chosen, people, lambda p: kyc_agent.check_person(p, sanctions, model), show)
    report = {
        "seed": seed,
        "model": os.environ["OLLAMA_MODEL"],
        "rules": {**by_rules, "model_calls": 0},
        "model_check": {**by_model, "model_calls": model.calls},
    }
    args.out.mkdir(parents=True, exist_ok=True)
    data, text = args.out / "kyc_comparison.json", args.out / "kyc_comparison.md"
    data.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    text.write_text(markdown(report), encoding="utf-8")
    print(text.read_text(encoding="utf-8"))
    return report


if __name__ == "__main__":
    main()
