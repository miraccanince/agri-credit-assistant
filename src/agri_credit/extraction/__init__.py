"""Extraction of pack documents into records with sources (docs/design/extraction.md)."""


def record(field: str, value, file: str, /, **locator) -> dict:
    """One extracted record: a value as written, and where it was read."""
    return {"field": field, "value": value, "source": {"file": file, **locator}}
