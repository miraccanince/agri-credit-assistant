"""Digital PDF documents with real text and tables, and the stated value of every written cell."""

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from agri_credit.synthetic.facts import Farm, Loan
from agri_credit.synthetic.ground_truth import stated
from agri_credit.synthetic.templates import STANDARD, Template

APPLICATION_FORM = "application_form.pdf"
PERMIT = "permit.pdf"
MACHINERY_LIST = "machinery_list.pdf"
BALANCE_SHEET = "balance_sheet.pdf"
TOTAL = "Total"

STYLES = getSampleStyleSheet()
GRID = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)])

# A cell is (stated key or None for a label, value).
Cell = tuple[str | None, object]


@dataclass(frozen=True)
class TableSpec:
    name: str
    heading: str
    columns: tuple[str, ...]
    rows: list[list[Cell]]


@dataclass(frozen=True)
class ApplicationForm:
    """What the applicant states; planting changes these values, not the farm facts."""

    requested_amount_eur: int
    stated_hectares: Decimal
    stated_animals: int
    declared_loans: tuple[Loan, ...]


def application_form(farm: Farm) -> ApplicationForm:
    """The form as a consistent applicant fills it in."""
    return ApplicationForm(
        requested_amount_eur=farm.requested_amount_eur,
        stated_hectares=farm.total_hectares,
        stated_animals=farm.total_animals,
        declared_loans=farm.loans,
    )


def write_application_form(
    farm: Farm, form: ApplicationForm, folder: Path, template: Template = STANDARD
) -> list[dict]:
    return _write(
        folder / APPLICATION_FORM,
        "Loan application",
        [
            _applicant_table("form", farm, with_register_id=True),
            TableSpec(
                "summary",
                "Application",
                ("Field", "Value"),
                [
                    [
                        (None, "Requested amount (EUR)"),
                        ("form.requested_amount_eur", form.requested_amount_eur),
                    ],
                    [(None, "Stated hectares"), ("form.stated_hectares", form.stated_hectares)],
                    [(None, "Stated animals"), ("form.stated_animals", form.stated_animals)],
                ],
            ),
            TableSpec(
                "declared_loans",
                "Declared existing loans",
                ("Loan id", "Principal (EUR)"),
                [
                    [
                        (f"form.declared_loans.{loan.id}.id", loan.id),
                        (f"form.declared_loans.{loan.id}.principal_eur", loan.principal_eur),
                    ]
                    for loan in form.declared_loans
                ],
            ),
        ],
        template,
    )


def write_permit(farm: Farm, folder: Path, template: Template = STANDARD) -> list[dict]:
    return _write(
        folder / PERMIT,
        "Livestock permit",
        [
            _applicant_table("permit", farm),
            TableSpec(
                "permit",
                "Permitted animals",
                ("Field", "Value"),
                [[(None, "Maximum animals"), ("permit.max_animals", farm.permit_max_animals)]],
            ),
        ],
        template,
    )


def write_machinery_list(farm: Farm, folder: Path, template: Template = STANDARD) -> list[dict]:
    rows = [
        [
            (f"machinery_list.row_{number}.item", item.item),
            (f"machinery_list.row_{number}.value_eur", item.value_eur),
        ]
        for number, item in enumerate(farm.machinery, start=1)
    ]
    rows.append([(None, TOTAL), ("machinery_list.total_eur", farm.machinery_total_eur)])
    return _write(
        folder / MACHINERY_LIST,
        "Machinery list",
        [
            _applicant_table("machinery_list", farm),
            TableSpec("machinery", "Machinery", ("Item", "Value (EUR)"), rows),
        ],
        template,
    )


def write_balance_sheet(farm: Farm, folder: Path, template: Template = STANDARD) -> list[dict]:
    value = farm.balance_sheet.machinery_value_eur
    return _write(
        folder / BALANCE_SHEET,
        "Balance sheet",
        [
            _applicant_table("balance_sheet", farm),
            TableSpec(
                "assets",
                "Assets",
                ("Item", "Value (EUR)"),
                [[(None, "Machinery"), ("balance_sheet.machinery_value_eur", value)]],
            ),
        ],
        template,
    )


def column_id(header: str) -> str:
    """`Value (EUR)` -> `value_eur`: the column name used in `stated` locations."""
    return re.sub(r"[^a-z0-9]+", "_", header.lower()).strip("_")


def _applicant_table(prefix: str, farm: Farm, with_register_id: bool = False) -> TableSpec:
    rows = [
        [(None, "Farm id"), (f"{prefix}.farm_id", farm.farm_id)],
        [(None, "Business"), (f"{prefix}.business_name", farm.business.name)],
    ]
    if with_register_id:
        rows.append([(None, "Register id"), (f"{prefix}.register_id", farm.business.register_id)])
    return TableSpec("applicant", "Applicant", ("Field", "Value"), rows)


def _text(value) -> str:
    return f"{value:.2f}" if isinstance(value, Decimal) else str(value)


def _write(path: Path, title: str, tables: list[TableSpec], template: Template) -> list[dict]:
    """`invariant=1` keeps ReportLab from writing dates and random ids."""
    flowables = [Paragraph(title, STYLES["Heading1"])]
    entries = []
    page = 1
    tables = template.ordered(tables)
    splits = [spec for spec in tables if len(spec.rows) > 1][-1:] if template.split else []
    for spec in tables:
        rows = _ordered_rows(spec.rows, template)
        columns = template.ordered(spec.columns)
        header = [template.text(column) for column in columns]
        flowables.append(Paragraph(template.text(spec.heading), STYLES["Heading2"]))
        parts = [rows[:1], rows[1:]] if spec in splits else [rows]
        written = 0
        for part in parts:
            if written:  # the rest of the table, with its header repeated
                flowables.append(PageBreak())
                page += 1
            cells = [[_cell_text(cell, template) for cell in row] for row in part]
            table = Table([header, *cells])
            table.setStyle(GRID)
            flowables.append(table)
            for number, row in enumerate(part, start=written + 1):
                for column, (key, value) in zip(columns, row, strict=True):
                    if key is not None:
                        entries.append(
                            stated(
                                key,
                                _text(value) if isinstance(value, Decimal) else value,
                                path.name,
                                page=page,
                                table=spec.name,
                                row=number,
                                column=column_id(column),
                            )
                        )
            written += len(part)
        flowables.append(Spacer(1, 12))
    SimpleDocTemplate(str(path), pagesize=A4, invariant=1, title=title).build(flowables)
    return entries


def _ordered_rows(rows: list[list[Cell]], template: Template) -> list[list[Cell]]:
    total = [row for row in rows if row[0] == (None, TOTAL)]
    others = [row for row in rows if row not in total]
    return [template.ordered(row) for row in (*template.ordered(others), *total)]


def _cell_text(cell: Cell, template: Template) -> str:
    key, value = cell
    return template.text(value) if key is None else _text(value)
