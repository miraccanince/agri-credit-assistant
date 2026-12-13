import pytest

from agri_credit.tools.rules import (
    DECLARED_LOANS,
    Value,
    animal_count,
    bank_loan_source,
    hectares,
    machinery,
    permit,
    undisclosed_loan,
)

A = {"file": "a.pdf", "page": 1, "table": "t", "row": 1, "column": "value"}
B = {"file": "b.xlsx", "sheet": "S", "cell": "B2"}


def pair(check, a, b):
    return check(Value(a, A), Value(b, B))


@pytest.mark.parametrize(
    ("stated", "total", "difference"),
    [("60.00", "59.50", None), ("60.00", "59.51", None), ("60.00", "59.49", "0.51")],
)
def test_hectares_at_inside_and_outside_the_tolerance(stated, total, difference):
    finding = pair(hectares, stated, total)
    if difference is None:
        assert finding is None
    else:
        assert finding == {
            "type": "hectares",
            "values": [stated, total],
            "difference": difference,
            "tolerance": "0.50",
            "sources": [A, B],
        }


@pytest.mark.parametrize(
    ("listed", "balance", "found"),
    [
        (10100, 10000, False),  # 100 x 100 == 10000: at the tolerance
        (10099, 10000, False),
        (10101, 10000, True),
        (9899, 10000, True),
        (0, 0, False),
        (1, 0, True),
    ],
)
def test_machinery_at_inside_and_outside_one_percent_of_the_balance_value(listed, balance, found):
    finding = pair(machinery, listed, balance)
    assert (finding is not None) == found
    if found:
        assert finding["difference"] == abs(listed - balance)
        assert finding["tolerance"] == f"{balance / 100:.2f}"


@pytest.mark.parametrize(("stated", "total", "found"), [(170, 170, False), (169, 170, True)])
def test_animal_count_has_zero_tolerance(stated, total, found):
    finding = pair(animal_count, stated, total)
    assert (finding is not None) == found
    if found:
        assert (finding["values"], finding["difference"], finding["tolerance"]) == (
            [169, 170],
            1,
            0,
        )


@pytest.mark.parametrize(
    ("total", "maximum", "difference"), [(221, 221, None), (220, 221, None), (222, 221, 1)]
)
def test_permit_needs_a_total_strictly_above_the_maximum(total, maximum, difference):
    finding = pair(permit, total, maximum)
    if difference is None:
        assert finding is None
    else:
        assert (finding["values"], finding["difference"]) == ([total, maximum], difference)


def test_undisclosed_loan_names_each_missing_bank_loan_and_the_declared_table():
    assert undisclosed_loan(["LN-0101", "LN-0102"], {"LN-0101", "LN-0102"}) is None
    assert undisclosed_loan(["LN-0101"], {"LN-0101", "LN-0999"}) is None
    assert undisclosed_loan(["LN-0101"], set())["values"] == ["LN-0101"]  # valid empty table

    finding = undisclosed_loan(["LN-0103", "LN-0101", "LN-0102"], {"LN-0101"})

    assert finding == {
        "type": "undisclosed_loan",
        "values": ["LN-0102", "LN-0103"],
        "difference": 2,
        "tolerance": 0,
        "sources": [bank_loan_source("LN-0102"), bank_loan_source("LN-0103"), DECLARED_LOANS],
    }
