"""The document behind a source: a PDF page or a table, and where the cited value is.

Contract: docs/design/api.md (sources). Only the documents of ingested packs and the pack's own
bank loans can be read; everything else is a LookupError.
"""

import io
from pathlib import Path

import pdfplumber
from openpyxl import load_workbook
from openpyxl.utils import coordinate_to_tuple, get_column_letter

from agri_credit.extraction.excel import ANIMAL_REGISTER, PARCEL_LIST
from agri_credit.extraction.pdf import TABLES_OF, locate
from agri_credit.ingestion.store import read_only
from agri_credit.tools.read import BANK_COLUMNS
from agri_credit.tools.rules import BANK_RECORDS

RESOLUTION = 144  # dots per inch of a page image: sharp at the panel's width


class Sources:
    def __init__(self, set_folder: Path, db: Path):
        connection = read_only(db)
        self._farms = dict(connection.execute("SELECT pack, farm_id FROM packs"))
        connection.close()
        self._set = set_folder

    def view(self, pack: str, source: dict) -> dict:
        """`page` with its size and the value's box in points, or `table` with the marked cell."""
        file = source.get("file")
        try:
            if file == BANK_RECORDS:
                return self._loan(pack, source["key"], source["column"])
            if file in (PARCEL_LIST, ANIMAL_REGISTER):
                return _sheet(self._path(pack, file), source["sheet"], source["cell"])
            path = self._path(pack, file)
            box = locate(path, source)
            with pdfplumber.open(path) as pdf:
                page = pdf.pages[source["page"] - 1]
                return {"kind": "page", "width": page.width, "height": page.height, "box": box}
        except (KeyError, IndexError, TypeError, ValueError) as error:  # not a stored locator
            raise LookupError(str(error)) from error

    def page_image(self, pack: str, file: str, page: int) -> bytes:
        path = self._path(pack, file)
        if path.suffix != ".pdf":
            raise LookupError(f"{file} has no pages")
        with pdfplumber.open(path) as pdf:
            if not 1 <= page <= len(pdf.pages):
                raise LookupError(f"{file} has no page {page}")
            buffer = io.BytesIO()
            pdf.pages[page - 1].to_image(resolution=RESOLUTION).original.save(buffer, "PNG")
        return buffer.getvalue()

    def _path(self, pack: str, file: str) -> Path:
        if pack not in self._farms or file not in (*TABLES_OF, PARCEL_LIST, ANIMAL_REGISTER):
            raise LookupError(f"no document {file} of {pack}")
        return self._set / "packs" / pack / file

    def _loan(self, pack: str, loan_id: str, column: str) -> dict:
        bank = read_only(self._set / BANK_RECORDS)
        try:
            loan = bank.execute(
                f"SELECT {', '.join(BANK_COLUMNS)} FROM loans WHERE loan_id = ? AND farm_id = ?",
                (loan_id, self._farms[pack]),
            ).fetchone()
        finally:
            bank.close()
        if loan is None:
            raise LookupError(f"{pack} has no bank loan {loan_id}")
        row = {"label": "loans", "cells": [str(value) for value in loan]}
        mark = (0, BANK_COLUMNS.index(column))
        return {"kind": "table", "columns": BANK_COLUMNS, "rows": [row], "mark": mark}


def _sheet(path: Path, name: str, cell: str) -> dict:
    row, column = coordinate_to_tuple(cell)
    sheet = load_workbook(path)[name]
    if row > sheet.max_row or column > sheet.max_column:
        raise LookupError(f"{path.name} has no cell {cell}")
    return {
        "kind": "table",
        "columns": [get_column_letter(c) for c in range(1, sheet.max_column + 1)],
        "rows": [
            {"label": str(n), "cells": ["" if v is None else str(v) for v in values]}
            for n, values in enumerate(sheet.iter_rows(values_only=True), start=1)
        ],
        "mark": (row - 1, column - 1),
    }
