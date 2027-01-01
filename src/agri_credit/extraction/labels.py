"""Other words that documents use for the headings, columns and labels the extraction knows.

A text that is not listed stays as it is, so an unknown label is ignored or its document rejected,
never guessed.
"""

ALIASES = {
    "Applicant": ("Customer",),
    "Field": ("Description",),
    "Value": ("Details",),
    "Farm id": ("Farm number",),
    "Business": ("Company name",),
    "Register id": ("Company register number",),
    "Application": ("Request",),
    "Requested amount (EUR)": ("Loan amount (EUR)",),
    "Stated hectares": ("Farmland (ha)",),
    "Stated animals": ("Number of animals",),
    "Declared existing loans": ("Current loans",),
    "Loan id": ("Loan number",),
    "Principal (EUR)": ("Original amount (EUR)",),
    "Permitted animals": ("Permit conditions",),
    "Maximum animals": ("Animals allowed",),
    "Machinery": ("Machines and equipment",),
    "Item": ("Name",),
    "Value (EUR)": ("Worth (EUR)",),
    "Assets": ("Fixed assets",),
    "Total": ("Sum",),
    "Parcel id": ("Field number",),
    "Hectares": ("Area (ha)",),
    "Crop": ("Grown",),
    "Category": ("Animal group",),
    "Count": ("Number",),
}
_STANDARD = {alias: text for text, aliases in ALIASES.items() for alias in aliases}


def standard(text):
    """The known text for a heading, column or label; anything else unchanged."""
    return _STANDARD.get(text, text)
