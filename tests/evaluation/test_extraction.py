from collections import Counter

from agri_credit.evaluation.extraction import score_pack, summary

FORM = "application_form.pdf"
SHEET = "parcel_list.xlsx"


def entry(value, file=FORM, row=1):
    return {"value": value, "source": {"file": file, "page": 1, "table": "t", "row": row}}


def extracted(value, file=FORM, row=1):
    return {"file": file, "locator": {"page": 1, "table": "t", "row": row}, "value": value}


def test_each_expected_entry_gets_one_outcome_and_other_output_is_counted_apart():
    expected = [entry("a", row=1), entry(5, row=2), entry("c", row=3)]
    output = [
        extracted("a", row=1),  # correct
        extracted(6, row=2),  # wrong value
        extracted("x", row=9),  # unmatched
        extracted("a", row=1),  # duplicate of row 1
        extracted("other", row=2),  # duplicate of row 2: the first record was scored
    ]  # row 3 missed

    counts, issues = score_pack(expected, output)

    assert counts[FORM] == Counter(correct=1, wrong_value=1, missed=1, unmatched=1, duplicate=2)
    assert {i["outcome"] for i in issues} == {"wrong_value", "missed", "unmatched", "duplicate"}
    wrong = next(i for i in issues if i["outcome"] == "wrong_value")
    assert (wrong["expected"], wrong["extracted"]) == (5, 6)


def test_values_must_have_the_same_type():
    expected = [entry(1, row=1), entry("1.50", row=2), entry(1, row=3)]
    output = [extracted(True, row=1), extracted(1.5, row=2), extracted("1", row=3)]

    counts, _ = score_pack(expected, output)

    assert counts[FORM]["wrong_value"] == 3


def test_counts_are_kept_per_file():
    counts, _ = score_pack([entry("a"), entry("b", file=SHEET)], [extracted("a")])

    assert counts[FORM] == Counter(correct=1)
    assert counts[SHEET] == Counter(missed=1)


def test_ratios_are_computed_and_undefined_without_expected_entries():
    assert summary(Counter(correct=3, wrong_value=1), rejected_records=2) == {
        "expected": 4,
        "correct": 3,
        "wrong_value": 1,
        "missed": 0,
        "unmatched": 0,
        "duplicate": 0,
        "rejected_records": 2,
        "coverage": 1.0,
        "value_accuracy": 0.75,
    }
    only_unmatched = summary(Counter(unmatched=2), rejected_records=0)
    assert only_unmatched["coverage"] is None
    assert only_unmatched["value_accuracy"] is None
