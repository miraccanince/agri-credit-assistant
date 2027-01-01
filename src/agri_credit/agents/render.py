"""Answers rendered by code from fixed phrases and stored rows; the user reads no model text."""

from agri_credit.agents.filters import describe


def header(farm: dict | None) -> str:
    if farm is None:
        return "Applicant: none bound"
    return f"Applicant: {farm['business_name']} ({farm['farm_id']}, {farm['pack']})"


def source_text(source: dict) -> str:
    return ", ".join([source["file"], *(f"{k} {v}" for k, v in source.items() if k != "file")])


def row_lines(row: dict) -> list[str]:
    data = row["data"]
    if row["kind"] == "finding":
        values = ", ".join(str(v) for v in data["values"])
        line = (
            f"{row['ref']} {data['type']}: values {values}; difference {data['difference']}; "
            f"tolerance {data['tolerance']}"
        )
    elif row["kind"] == "loan":
        line = f"{row['ref']} bank loan " + ", ".join(f"{k} {v}" for k, v in data.items())
    elif row["kind"] == "person":
        who = ", ".join(str(v) for v in (data["role"], data["birth_date"]) if v)
        line = f"{row['ref']} {data['name']} ({who}): {data['outcome']}; {data['reason']}"
    else:
        line = f"{row['ref']} {data['entity']}.{data['field']} {data['key']}: {data['value']}"
    return [f"- {line}", *(f"  source: {source_text(s)}" for s in row["sources"])]


def answer(
    farm: dict | None,
    intent: str,
    rows: list[dict],
    review: dict | None,
    kyc: dict | None = None,
) -> str:
    lines = [header(farm)]
    if intent == "no_findings":
        name, farm_id = farm["business_name"], farm["farm_id"]
        lines.append(f"Review of {name} ({farm_id}) complete: no findings.")
    elif intent == "findings":
        lines.append(f"Review {review['completeness']}: {len(rows)} findings.")
        for row in rows:
            lines += row_lines(row)
        for skipped in review["skipped"]:
            lines.append(f"- not checked: {skipped['check']} ({skipped['reason']})")
    elif intent == "kyc":
        lines.append(f"KYC check: {kyc['outcome']}. A person decides what it means.")
        for row in rows:
            lines += row_lines(row)
    elif intent == "values":
        for row in rows:
            lines += row_lines(row)
    return "\n".join(lines)


def cannot_answer(farm: dict | None, reason: str, missing: list[dict]) -> str:
    lines = [header(farm), f"Cannot answer: {reason}."]
    for entry in missing:
        where = source_text(entry["source"]) if "source" in entry else entry["file"]
        lines.append(f"- missing {entry['field']}: {entry['reason']} ({where})")
    return "\n".join(lines)


def filtered(farm: dict | None, result: dict | None, rows: list[dict]) -> str:
    """A filter turn: `result` is the predicate with its matching refs, or None when there was
    no previous result."""
    if result is None:
        return f"{header(farm)}\nThere is no previous result to filter."
    what = describe(result["predicate"])
    if not rows:
        return f"{header(farm)}\nNo {what} in the previous result."
    lines = [header(farm), f"Filtered: {what}, {len(rows)} of {result['of']} rows."]
    for row in rows:
        lines += row_lines(row)
    return "\n".join(lines)
