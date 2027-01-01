"""Document templates: the same facts under other labels, in another order or over two pages.

Contract: docs/design/synthetic-data.md (templates). The standard template changes nothing.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Template:
    name: str
    labels: dict[str, str] = field(default_factory=dict)  # standard text -> text in this template
    reverse: bool = False  # tables, rows and columns in the opposite order; a total stays last
    split: bool = False  # the last PDF table with two rows or more continues on the next page

    def text(self, standard: str) -> str:
        return self.labels.get(standard, standard)

    def ordered(self, items) -> list:
        return list(reversed(items)) if self.reverse else list(items)


STANDARD = Template("standard")
RELABELLED = Template(
    "relabelled",
    labels={
        # applicant
        "Applicant": "Customer",
        "Field": "Description",
        "Value": "Details",
        "Farm id": "Farm number",
        "Business": "Company name",
        "Register id": "Company register number",
        # application form
        "Application": "Request",
        "Requested amount (EUR)": "Loan amount (EUR)",
        "Stated hectares": "Farmland (ha)",
        "Stated animals": "Number of animals",
        "Declared existing loans": "Current loans",
        "Loan id": "Loan number",
        "Principal (EUR)": "Original amount (EUR)",
        # permit, machinery list and balance sheet
        "Permitted animals": "Permit conditions",
        "Maximum animals": "Animals allowed",
        "Machinery": "Machines and equipment",
        "Item": "Name",
        "Value (EUR)": "Worth (EUR)",
        "Assets": "Fixed assets",
        "Total": "Sum",
        # parcel list and animal register
        "Parcel id": "Field number",
        "Hectares": "Area (ha)",
        "Crop": "Grown",
        "Category": "Animal group",
        "Count": "Number",
    },
)
REORDERED = Template("reordered", reverse=True)
TWO_PAGES = Template("two-pages", split=True)
TEMPLATES = {t.name: t for t in (STANDARD, RELABELLED, REORDERED, TWO_PAGES)}
