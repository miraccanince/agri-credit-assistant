import json

import pytest

from agri_credit.api.sources import _sheet
from agri_credit.evaluation.extraction import score_pack
from agri_credit.extraction.excel import ANIMAL_REGISTER, extract_excel
from agri_credit.extraction.pdf import APPLICATION_FORM, extract_document, extract_pdf, locate
from agri_credit.synthetic.packs import GROUND_TRUTH, write_set
from agri_credit.synthetic.templates import RELABELLED, TEMPLATES, Template


def read(folder):
    records = [*extract_pdf(folder), *extract_excel(folder)]
    return [
        {
            "file": r["source"]["file"],
            "locator": {k: v for k, v in r["source"].items() if k != "file"},
            "value": r["value"],
        }
        for r in records
    ]


@pytest.mark.parametrize("name", TEMPLATES)
def test_every_template_states_the_same_facts_and_is_read_without_error(name, sets, tmp_path):
    original, _ = sets
    folder = write_set(42, tmp_path, template=TEMPLATES[name])
    pages = set()
    for pack in sorted((folder / "packs").iterdir()):
        truth = json.loads((pack / GROUND_TRUTH).read_text())
        standard = json.loads((original / "packs" / pack.name / GROUND_TRUTH).read_text())
        assert {e["key"]: e["value"] for e in truth["stated"]} == {
            e["key"]: e["value"] for e in standard["stated"]
        }
        files = {path.name for path in pack.iterdir()}
        expected = [e for e in truth["stated"] if e["source"]["file"] in files]
        _, issues = score_pack(expected, read(pack))
        assert issues == []
        pages |= {e["source"].get("page", 1) for e in expected}
    assert pages == ({1, 2} if name == "two-pages" else {1})


def test_the_cited_cell_is_found_in_another_layout(tmp_path):
    folder = write_set(42, tmp_path, template=TEMPLATES["reordered"]) / "packs" / "pack-10"
    form = folder / APPLICATION_FORM
    for record in extract_document(form):
        assert len(locate(form, record["source"])) == 4
    count = next(r for r in extract_excel(folder) if r["field"] == "total_animals")
    view = _sheet(folder / ANIMAL_REGISTER, count["source"]["sheet"], count["source"]["cell"])
    row, column = view["mark"]
    assert str(view["rows"][row]["cells"][column]) == str(count["value"])


def test_a_document_with_unknown_labels_is_rejected_not_guessed(tmp_path):
    unknown = Template("unknown", labels={**RELABELLED.labels, "Application": "Wishes"})
    folder = write_set(42, tmp_path, template=unknown) / "packs" / "pack-01"
    with pytest.raises(ValueError, match="missing tables"):
        extract_document(folder / APPLICATION_FORM)
