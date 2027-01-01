"""The four pack PDFs: records with page, table, row and column, found by layout.

Tables are found by the heading line above them, not by index; a table that runs onto the next
page is followed there. Columns are found by their header, in any order, and other words for a
known text are read as that text (`labels.py`). Label tables (a label and a value per row) give one
record per known label; row tables give one record per known column and row, until a Total row.
Unknown labels and columns are ignored. Values are taken as written.
"""

import re
from pathlib import Path

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from agri_credit.extraction import record
from agri_credit.extraction.labels import standard

APPLICATION_FORM = "application_form.pdf"
PERMIT = "permit.pdf"
MACHINERY_LIST = "machinery_list.pdf"
BALANCE_SHEET = "balance_sheet.pdf"

HEADINGS = {
    "Applicant": "applicant",
    "Application": "summary",
    "Declared existing loans": "declared_loans",
    "Permitted animals": "permit",
    "Machinery": "machinery",
    "Assets": "assets",
}
TABLES_OF = {
    APPLICATION_FORM: ("applicant", "summary", "declared_loans"),
    PERMIT: ("applicant", "permit"),
    MACHINERY_LIST: ("applicant", "machinery"),
    BALANCE_SHEET: ("applicant", "assets"),
}
COLUMN_IDS = {
    "Value": "value",
    "Value (EUR)": "value_eur",
    "Loan id": "loan_id",
    "Principal (EUR)": "principal_eur",
    "Item": "item",
}
LABEL_TABLES = {
    "applicant": {"Farm id": "farm_id", "Business": "business_name", "Register id": "register_id"},
    "summary": {
        "Requested amount (EUR)": "requested_amount_eur",
        "Stated hectares": "stated_hectares",
        "Stated animals": "stated_animals",
    },
    "permit": {"Maximum animals": "max_animals"},
    "assets": {"Machinery": "machinery_value_eur"},
}
ROW_TABLES = {
    "declared_loans": {"Loan id": "loan.id", "Principal (EUR)": "loan.principal_eur"},
    "machinery": {"Item": "machinery.item", "Value (EUR)": "machinery.value_eur"},
}
TOTALS = {"machinery": ("Value (EUR)", "total_eur")}
TOTAL_LABEL = "Total"
VALUE_COLUMNS = ("Value", "Value (EUR)")
LABEL_COLUMNS = ("Field", "Item")  # of a label table; the other known column holds the value
INTEGER_FIELDS = {
    "requested_amount_eur",
    "stated_animals",
    "max_animals",
    "machinery_value_eur",
    "loan.principal_eur",
    "machinery.value_eur",
    "total_eur",
}


def extract_pdf(folder: Path) -> list[dict]:
    """The four PDF documents of one pack, in file order."""
    return [r for name in TABLES_OF for r in extract_document(folder / name)]


def extract_document(path: Path) -> list[dict]:
    try:
        found = _tables_by_heading(path)
    except PdfminerException as error:
        raise ValueError(f"{path.name}: not a readable PDF ({error})") from error
    missing = [name for name in TABLES_OF[path.name] if name not in found]
    if missing:
        raise ValueError(f"{path.name}: missing tables {missing}")
    records = []
    for name in TABLES_OF[path.name]:
        read = _label_table if name in LABEL_TABLES else _row_table
        records += read(path.name, name, found[name])
    return records


def locate(path: Path, source: dict) -> tuple[float, float, float, float]:
    """The box (x0, top, x1, bottom) in points of the cell a record's source names, found by the
    same reading as the extraction; the table's rows on the page when the source names no row."""
    rows = _tables_by_heading(path).get(source["table"])
    if rows is None:
        raise LookupError(f"{path.name} has no table {source['table']}")
    if "row" not in source:
        boxes = [box for page, _, row in rows if page == source["page"] for box in row if box]
    else:
        column = [COLUMN_IDS.get(text) for text in rows[0][1]].index(source["column"])
        boxes = [
            row[column]
            for number, (page, _, row) in enumerate(rows)
            if (number, page) == (source["row"], source["page"]) and row[column]
        ]
    if not boxes:
        raise LookupError(f"{path.name} has no such cell")
    x0, top, x1, bottom = zip(*boxes, strict=True)
    return min(x0), min(top), max(x1), max(bottom)


def _tables_by_heading(path: Path) -> dict[str, list[tuple[int, list, list]]]:
    """Each known table as (page, cells, cell boxes) rows, header first.

    The heading is the nearest text line above a table. A table with no text above it continues
    the previous table onto a new page; a repeated header row there is skipped.
    """
    found = {}
    current = None  # name of the last table read, None when it was not a known table
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            tables = sorted(page.find_tables(), key=lambda table: table.bbox[1])
            lines = [
                line
                for line in page.extract_text_lines()
                if not any(_inside(line, table.bbox) for table in tables)
            ]
            for table in tables:
                rows = [
                    (page.page_number, cells, row.cells)
                    for cells, row in zip(table.extract(), table.rows, strict=True)
                ]
                header = [standard(text) for text in rows[0][1]]
                above = [line for line in lines if line["bottom"] <= table.bbox[1]]
                if not above:
                    if current is not None:
                        repeated = header == found[current][0][1]
                        found[current] += rows[1:] if repeated else rows
                    continue
                heading = max(above, key=lambda line: line["bottom"])["text"]
                current = HEADINGS.get(standard(heading))
                if current in found:
                    current = None  # only the first table with a heading is read
                elif current is not None:
                    found[current] = [(page.page_number, header, rows[0][2]), *rows[1:]]
    return found


def _inside(line: dict, bbox: tuple) -> bool:
    x0, top, x1, bottom = bbox
    return line["x0"] >= x0 and line["x1"] <= x1 and line["top"] >= top and line["bottom"] <= bottom


def _label_table(file: str, name: str, rows: list[tuple[int, list, list]]) -> list[dict]:
    (_, header, _), *data = rows
    label_at = next((i for i, text in enumerate(header) if text in LABEL_COLUMNS), None)
    value_at = next((i for i, text in enumerate(header) if text in VALUE_COLUMNS), None)
    if label_at is None or value_at is None:
        raise ValueError(f"{file}: table {name} has no known value column")
    column = COLUMN_IDS[header[value_at]]
    labels = LABEL_TABLES[name]
    return [
        _record(
            labels[standard(cells[label_at])], cells[value_at], file, page, name, number, column
        )
        for number, (page, cells, _) in enumerate(data, start=1)
        if standard(cells[label_at]) in labels
    ]


def _row_table(file: str, name: str, rows: list[tuple[int, list, list]]) -> list[dict]:
    """Rows are numbered across pages; each record keeps the page its cell is on."""
    (_, header, _), *data = rows
    columns = ROW_TABLES[name]
    index_of = {cell: i for i, cell in enumerate(header) if cell in columns}
    missing = set(columns) - set(index_of)
    if missing:
        raise ValueError(f"{file}: table {name} missing columns {sorted(missing)}")
    label_at = index_of[next(iter(columns))]
    records = []
    for number, (page, cells, _) in enumerate(data, start=1):
        total = name in TOTALS and standard(cells[label_at]) == TOTAL_LABEL
        for header_text, field in [TOTALS[name]] if total else columns.items():
            cell = cells[index_of[header_text]]
            records.append(_record(field, cell, file, page, name, number, COLUMN_IDS[header_text]))
        if total:
            break
    return records


def _record(field, text, file, page, table, row, column) -> dict:
    return record(field, _value(field, text), file, page=page, table=table, row=row, column=column)


def _value(field: str, text):
    """Integers for money and counts when written as digits; otherwise the text as written."""
    if field in INTEGER_FIELDS and text is not None and re.fullmatch(r"-?\d+", text):
        return int(text)
    return text
