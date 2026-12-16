import pytest

from agri_credit.agents.filters import describe, is_request, matches, parse


def predicate(type_=None, file=None, op=None, number=None):
    return {"type": type_, "file": file, "op": op, "number": number}


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("only the hectares ones", predicate("hectares")),
        ("Only the area findings.", predicate("hectares")),
        ("just loans", predicate("undisclosed_loan")),
        ("only under 8", predicate(op="<", number="8")),
        ("only over 8", predicate(op=">", number="8")),
        ("only findings with a difference of at least 2", None),  # "of" is not in the grammar
        ("only findings with a difference at least 2", predicate(op=">=", number="2")),
        ("filter less than 3.5", predicate(op="<", number="3.5")),
        ("only at most 10", predicate(op="<=", number="10")),
        ("only more than 10", predicate(op=">", number="10")),
        ("only rows from parcel_list", predicate(file="parcel_list.xlsx")),
        (
            "just the permit ones from permit.pdf above 5",
            predicate("permit", "permit.pdf", ">", "5"),
        ),
        ("only the 8 ones", None),
        ("only hectares and permit", None),
        ("only over 5 and under 8", None),
        ("only under -8", predicate(op="<", number="-8")),
        ("only under \u22128", predicate(op="<", number="-8")),  # Unicode minus
        ("only at least +2.5", predicate(op=">=", number="+2.5")),
        ("only under - 8", None),
        ("only under 8-", None),
        ("only over", None),
        ("only over eight", None),
        ("only", None),
        ("only the ones", None),
        ("only the big ones", None),
    ],
)
def test_the_grammar_parses_whole_predicates_or_nothing(message, expected):
    assert is_request(message)
    assert parse(message) == expected


@pytest.mark.parametrize("message", ["only-ish", "show only hectares", "onlyhectares", "review"])
def test_a_filter_request_starts_with_only_just_or_filter(message):
    assert not is_request(message)


def finding(type_, difference, file="a.pdf"):
    data = {"type": type_, "values": [], "difference": difference, "tolerance": 0}
    return {"ref": "s1.r1", "kind": "finding", "data": data, "sources": [{"file": file}]}


def test_bounds_compare_the_difference_as_a_decimal_in_their_direction():
    row = finding("hectares", "7.70")
    assert matches(row, predicate(op="<", number="8"))
    assert not matches(row, predicate(op=">", number="8"))
    assert matches(row, predicate(op=">=", number="7.7"))
    assert not matches(row, predicate(op="<", number="7.70"))
    assert matches(row, predicate(op=">", number="-8"))
    assert not matches(row, predicate(op="<", number="-8"))


def test_type_and_file_must_both_match_and_text_values_never_match_a_bound():
    row = finding("permit", 12, "permit.pdf")
    assert matches(row, predicate("permit", "permit.pdf"))
    assert not matches(row, predicate("permit", "parcel_list.xlsx"))
    assert not matches(row, predicate("hectares"))
    crop = {"kind": "value", "data": {"value": "wheat"}, "sources": [{"file": "parcel_list.xlsx"}]}
    assert not matches(crop, predicate(op=">", number="0"))
    assert not matches(crop, predicate("hectares"))


def test_a_predicate_is_described_in_fixed_words():
    assert describe(predicate("hectares")) == "hectares findings"
    assert describe(predicate(file="permit.pdf", op="<", number="8")) == (
        "rows from permit.pdf with value < 8"
    )
