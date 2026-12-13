"""Type checks for extracted values: a reason for each value that cannot be stored."""

import re

TEXT_FIELDS = {
    "farm_id",
    "business_name",
    "register_id",
    "loan.id",
    "machinery.item",
    "parcel.id",
    "parcel.crop",
    "animal.category",
}
HECTARE_FIELDS = {"stated_hectares", "parcel.hectares", "total_hectares"}
COUNT_FIELDS = {
    "requested_amount_eur",
    "stated_animals",
    "max_animals",
    "machinery_value_eur",
    "loan.principal_eur",
    "machinery.value_eur",
    "total_eur",
    "animal.count",
    "total_animals",
}
HECTARES = re.compile(r"\d+\.\d{2}")
LARGEST_INTEGER = 2**63 - 1  # SQLite stores signed 64-bit integers


def rejection(field: str, value) -> str | None:
    """None when the value has its field's type; otherwise why it is rejected."""
    if field in TEXT_FIELDS:
        ok, expected = isinstance(value, str) and value.strip() != "", "non-empty text"
    elif field in HECTARE_FIELDS:
        ok = isinstance(value, str) and HECTARES.fullmatch(value) is not None
        expected = "a non-negative number with two decimals"
    elif field in COUNT_FIELDS:
        ok = isinstance(value, int) and not isinstance(value, bool)
        ok = ok and 0 <= value <= LARGEST_INTEGER
        expected = f"a non-negative integer up to {LARGEST_INTEGER}"
    else:
        return f"{field}: unknown field"
    return None if ok else f"{field}: expected {expected}, got {value!r}"
