import json
import shutil

import pytest
from generate_conversations import main

from agri_credit.evaluation.conversation_eval import run
from agri_credit.evaluation.conversations import build
from agri_credit.evaluation.report import load_truths
from agri_credit.evaluation.unseen import UNSEEN, build_unseen
from agri_credit.ingestion import ingest
from agri_credit.synthetic.packs import pack_folder, write_set
from agri_credit.synthetic.planting import BLOCK
from agri_credit.tools.rules import BANK_RECORDS

TOOLS = (  # start of a ground truth key -> the tool step that returns it
    ("bank.", {"tool": "bank_loans", "params": {}}),
    ("form.declared_loans.", {"tool": "list_values", "params": {"entity": "declared_loans"}}),
    ("form.", {"tool": "farm_facts", "params": {}}),
    ("parcel_list.P-", {"tool": "list_values", "params": {"entity": "parcels"}}),
    ("machinery_list.row_", {"tool": "list_values", "params": {"entity": "machinery_items"}}),
    ("animal_register.total", {"tool": "list_values", "params": {"entity": "totals"}}),
    ("animal_register.", {"tool": "list_values", "params": {"entity": "animals"}}),
    ("", {"tool": "list_values", "params": {"entity": "totals"}}),
)


class Oracle:
    """Knows the expected outcome of every turn: runs the right tool, then cites its rows."""

    def __init__(self, data):
        self.turns = {
            (turn["farm"], turn["message"]): turn
            for conversation in data["conversations"]
            for turn in conversation["turns"]
        }

    def next_action(self, context):
        turn = self.turns[context["applicant"]["farm_id"], context["message"]]
        if turn["stop"] == "out of scope":
            return json.dumps({"intent": "cannot_answer", "refs": []})
        if context["steps"] == 0:
            return json.dumps(self.tool(turn))
        refs = [row["ref"] for row in context["rows"]] if turn["required"] else []
        return json.dumps({"intent": turn["intent"], "refs": refs})

    def tool(self, turn):
        if turn["intent"] in ("findings", "no_findings"):
            return {"tool": "review", "params": {}}
        key = (turn["required"] or turn["forbidden"])[0]["key"]
        return next(step for start, step in TOOLS if key.startswith(start))


@pytest.fixture(scope="module")
def larger_set(tmp_path_factory):
    folder = write_set(42, tmp_path_factory.mktemp("unseen"), 4 * BLOCK)
    return folder, load_truths(folder)


def test_no_question_or_application_of_the_tuning_set_is_reused(larger_set):
    _, truths = larger_set
    tuning = {t["message"].lower() for c in build(truths)["conversations"] for t in c["turns"]}
    turns = [t for c in build_unseen(truths)["conversations"] for t in c["turns"]]

    assert len(turns) == 102
    assert not tuning & {t["message"].lower() for t in turns}
    assert all(int(t["farm"].removeprefix("F-")) > BLOCK for t in turns)


def test_every_unseen_turn_can_be_answered_except_after_the_known_refusal(larger_set, tmp_path):
    folder, truths = larger_set
    data = build_unseen(truths)
    (folder / UNSEEN).write_text(json.dumps(data), encoding="utf-8")
    ingest.ingest_set(folder, tmp_path / "packs.sqlite")

    bank = folder / BANK_RECORDS
    seen = []
    report = run(
        *(folder, tmp_path / "packs.sqlite", bank, Oracle(data), 6),
        conversations=UNSEEN,
        progress=lambda done, total: seen.append((done, total)),
    )

    # "review ... what does not add up" is refused by code, so the applicant is never bound.
    failed = {(t["conversation"], t["turn"]) for t in report["turns"] if t["failed"]}
    assert failed == {("unseen-easy-8", turn) for turn in (1, 2, 3)}
    assert report["conversations"] == UNSEEN
    assert seen[0] == (3, 102) and seen[-1] == (102, 102) and len(seen) == 32


def test_a_set_that_became_too_small_loses_its_unseen_questions(larger_set, tmp_path):
    folder = shutil.copytree(larger_set[0], tmp_path / "set")
    unseen = folder / UNSEEN
    main(["--set", str(folder)])
    assert unseen.is_file()

    written = unseen.read_bytes()
    for size in (3 * BLOCK, 2 * BLOCK, BLOCK):
        for number in range(size + 1, size + BLOCK + 1):
            shutil.rmtree(pack_folder(folder, number))
        unseen.write_bytes(written)  # left from the larger set
        main(["--set", str(folder)])
        assert not unseen.exists()
