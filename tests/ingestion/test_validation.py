import pytest

from agri_credit.ingestion.entities import entity_rows
from agri_credit.ingestion.validation import rejection


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("farm_id", "F-001"),
        ("parcel.hectares", "30.10"),
        ("animal.count", 0),
        ("animal.count", 2**63 - 1),
        ("total_eur", 5),
    ],
)
def test_values_of_their_type_pass(field, value):
    assert rejection(field, value) is None


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("farm_id", "", "non-empty text"),
        ("farm_id", 7, "non-empty text"),
        ("parcel.hectares", "12.125", "two decimals"),
        ("parcel.hectares", "-1.00", "two decimals"),
        ("parcel.hectares", 12.5, "two decimals"),
        ("animal.count", -1, "non-negative integer"),
        ("animal.count", True, "non-negative integer"),
        ("animal.count", 2**63, "up to 9223372036854775807"),
        ("requested_amount_eur", "12,000", "non-negative integer"),
        ("colour", "red", "unknown field"),
    ],
)
def test_other_values_are_rejected_with_a_reason(field, value, expected):
    assert expected in rejection(field, value)


def record(field, value, row):
    return {"field": field, "value": value, "source": {"file": "parcel_list.xlsx", "cell": row}}


def test_a_row_without_its_key_is_left_out_with_a_reason():
    records = [
        (1, record("parcel.id", "P-1", "A5")),
        (2, record("parcel.hectares", "1.00", "B5")),
        (3, record("parcel.hectares", "2.00", "B6")),
        (4, record("parcel.crop", "maize", "C6")),
    ]

    rows, left_out = entity_rows("F-001", records)

    assert [r.values for r in rows] == [
        {"farm_id": "F-001", "parcel_id": "P-1", "hectares": "1.00"}
    ]
    assert left_out == [
        (3, "parcels row has no valid parcel_id"),
        (4, "parcels row has no valid parcel_id"),
    ]


def test_a_second_value_for_one_column_is_left_out():
    records = [(1, record("parcel.id", "P-1", "A5")), (2, record("parcel.id", "P-2", "A5"))]

    _, left_out = entity_rows("F-001", records)

    assert left_out == [(2, "second value for parcels.parcel_id")]
