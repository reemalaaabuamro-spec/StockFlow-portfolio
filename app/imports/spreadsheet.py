"""The error file is opened in a spreadsheet, which runs a cell that starts like a formula.

Such a cell gets a leading apostrophe (shown as text), and the importer takes that apostrophe off
again, so the file can be fixed and uploaded without changing any value.
"""

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def escape(value) -> str:
    value = str(value)
    return f"'{value}" if value.startswith(FORMULA_STARTS) else value


def unescape(value: str) -> str:
    return value[1:] if value.startswith("'") and value[1:].startswith(FORMULA_STARTS) else value
