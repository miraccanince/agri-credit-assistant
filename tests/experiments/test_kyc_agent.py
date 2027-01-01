import json

from agri_credit.experiments import kyc_agent
from agri_credit.experiments.kyc_comparison import SAMPLE, measure, sample
from agri_credit.kyc import check as rules
from agri_credit.kyc.check import load_register, load_sanctions

HANA = {"name": "Hana Verlin", "birth_date": "1971-04-02", "role": "owner"}
LIST = [
    {"entry_id": "SL-1", "name": "Hana Verllin", "birth_date": "", "country": "Aldoria"},
    {"entry_id": "SL-2", "name": "Hana Verlin", "birth_date": "1985-11-20", "country": "Aldoria"},
    {"entry_id": "SL-3", "name": "Arvid Jaskow", "birth_date": "1971-04-02", "country": "Aldoria"},
]


class Scripted:
    def __init__(self, *replies):
        self.replies, self.allowed = list(replies), []

    def chat(self, system, context, allowed):
        self.allowed.append(allowed)
        return json.dumps(self.replies.pop(0))


def test_the_model_must_judge_every_entry_found_and_the_most_serious_decides():
    model = Scripted(
        {"search": "Hana Verlin"}, {"judgements": {"SL-1": "needs_review", "SL-2": "no_match"}}
    )
    result = kyc_agent.check_person(HANA, LIST, model)
    assert result["outcome"] == "needs_review" and result["reason"].startswith("SL-1")
    assert [e["entry_id"] for e in result["entries"]] == ["SL-1", "SL-2"]
    first, second = model.allowed
    assert [list(option["properties"]) for option in first["anyOf"]] == [["search"]]
    judgements = second["anyOf"][0]["properties"]["judgements"]
    assert sorted(judgements["required"]) == ["SL-1", "SL-2"]


def test_the_searches_are_bounded():
    searches = [{"search": "Nobody Here"}] * kyc_agent.MAX_SEARCHES
    model = Scripted(*searches, {"judgements": {}})
    assert kyc_agent.check_person(HANA, LIST, model)["outcome"] == "no_match"
    assert [list(option["properties"]) for option in model.allowed[-1]["anyOf"]] == [["judgements"]]


def test_the_rules_are_scored_on_a_sample_of_every_group(sets):
    original, _ = sets
    truths = {
        path.parent.name: json.loads(path.read_text())
        for path in original.glob("packs/*/ground_truth.json")
    }
    chosen = sample(truths, 42)
    assert chosen == sample(truths, 42)
    size = sum(len(truth["kyc"]["people"]) for truth in chosen.values())
    assert 0 < size <= sum(SAMPLE.values())
    packs = {truth["farm_id"]: pack for pack, truth in truths.items()}
    people = {
        (packs[record["farm_id"]], person["name"]): person
        for record in load_register(original).values()
        for person in record["people"]
    }
    sanctions = load_sanctions(original)
    report = measure(chosen, people, lambda person: rules.check_person(person, sanctions))
    assert report["people"] == size and report["issues"]["unchecked"] == []
    assert report["issues"]["missed"] == []


def test_the_search_finds_every_entry_the_rules_find(sets):
    """So a miss of the model is its judgement or its search text, not the search itself."""
    original, _ = sets
    sanctions = load_sanctions(original)
    for record in load_register(original).values():
        for person in record["people"]:
            found = {row["entry_id"] for row in kyc_agent.search(person["name"], sanctions)}
            listed = {e["entry_id"] for e in rules.check_person(person, sanctions)["entries"]}
            assert listed <= found
