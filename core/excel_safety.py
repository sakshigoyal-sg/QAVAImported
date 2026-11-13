"""Excel formula-injection guard for every workbook the portal generates.

Why this exists
---------------
openpyxl stores any ``str`` value that starts with ``=`` as a *formula*
(``cell.data_type == "f"``). Almost every workbook this portal writes carries
text that originated outside our code — LLM output derived from an uploaded
document, a user-typed project name, a Jira summary, a customer's FDD. If that
text begins with ``=`` it becomes a live formula the moment a reader opens the
file in Excel (``=HYPERLINK(...)``, ``=WEBSERVICE(...)``, DDE via ``|``,
external workbook references, ...).

Several builders also write *intentional* formulas (``=SUM(...)``,
``=COUNTIF(...)`` on dashboard sheets), so the guard cannot simply neutralise
every formula. ``harden_workbook()`` therefore keeps a formula only if it is
made exclusively of allow-listed, side-effect-free functions and contains no
external-reference / DDE / URL syntax; anything else is converted to inert
text (``data_type = "s"``) with the original characters preserved, so the user
still sees exactly what the text said.

Usage: call ``harden_workbook(wb)`` immediately before ``wb.save(...)`` in
every builder. It never raises, and is idempotent.
"""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Functions that are pure computation over the workbook's own cells. Deliberately
# small: add a name here only when a builder genuinely needs it and it cannot
# reach outside the workbook (no HYPERLINK, WEBSERVICE, FILTERXML, RTD, CALL,
# REGISTER, EXEC, INDIRECT, OFFSET, INFO, ...).
_ALLOWED_FUNCTIONS = frozenset({
    "SUM", "SUMIF", "SUMIFS", "SUMPRODUCT", "COUNT", "COUNTA", "COUNTBLANK",
    "COUNTIF", "COUNTIFS", "AVERAGE", "AVERAGEIF", "AVERAGEIFS", "MIN", "MAX",
    "ROUND", "ROUNDUP", "ROUNDDOWN", "ABS", "INT", "MOD", "IF", "IFERROR",
    "IFS", "AND", "OR", "NOT", "LEN", "TRIM", "UPPER", "LOWER", "CONCATENATE",
    "CONCAT", "TEXT", "LEFT", "RIGHT", "MID", "SUBTOTAL", "TODAY", "ROW",
    "ROWS", "COLUMN", "COLUMNS", "ISBLANK", "ISNUMBER", "VALUE", "MEDIAN",
})

_FUNC_CALL = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(")
# Anything that points outside the workbook or smuggles a command.
_FORBIDDEN_FRAGMENTS = ("|", "[", "]", "://", "file:", "\\\\", "cmd", "powershell", "mshta")


def is_safe_formula(formula: str) -> bool:
    """True iff ``formula`` (with its leading ``=``) is built only from allow-listed
    functions and has no external-reference / DDE / URL syntax."""
    if not isinstance(formula, str) or not formula.startswith("="):
        return False
    body = formula[1:]
    low = body.lower()
    if any(frag in low for frag in _FORBIDDEN_FRAGMENTS):
        return False
    # Strip quoted string literals first so a function name inside "..." is not
    # misread as a call — but a *quote-balanced* literal can still not hide a call
    # because we look at what remains.
    stripped = re.sub(r'"(?:[^"]|"")*"', '""', body)
    for name in _FUNC_CALL.findall(stripped):
        if name.upper() not in _ALLOWED_FUNCTIONS:
            return False
    return True


# A cell that is purely a number ("-5", "+3.2", "1e-3") is not a formula and is
# left exactly as written so numeric exports stay numeric.
_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
# DDE without a leading "=": cmd|' /C calc'!A0, MSEXCEL|'\..\cmd'!''
_DDE_FORM = re.compile(r"^[\w.\\-]+\|.*!")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "|")


def neutralize_text(value: Any) -> Any:
    """The one CSV / plain-text cell guard (not .xlsx — use ``harden_workbook``
    there; ``core.security_utils.csv_safe`` delegates here). Returns ``value``
    unchanged unless a spreadsheet could read it as a formula, in which case a
    single quote is prefixed so it is displayed as text.

    Neutralised (OWASP CSV-injection set, VAPT-015): any string starting with
    ``=`` ``+`` ``-`` ``@`` TAB CR or ``|``, and a bare DDE form such as
    ``cmd|' /C calc'!A0``. A string that is purely a number (``-5``, ``+3.2``)
    is left as is. Non-strings are returned unchanged."""
    if isinstance(value, str) and value:
        if value[0] in _FORMULA_PREFIXES:
            if value == "-" or _PLAIN_NUMBER.match(value):  # a lone dash is a common "n/a" placeholder
                return value
            return "'" + value
        if _DDE_FORM.match(value):
            return "'" + value
    return value


def neutralize_row(row: Any) -> Any:
    """neutralize_text over every cell of a csv.writer row (list/tuple) or a
    csv.DictWriter row (dict)."""
    if isinstance(row, dict):
        return {k: neutralize_text(v) for k, v in row.items()}
    return [neutralize_text(v) for v in row]


def harden_workbook(wb: Any) -> int:
    """Convert every unsafe formula cell in ``wb`` to inert text. Returns the number
    of cells neutralised. Never raises."""
    neutralised = 0
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    if cell.data_type == "f" and not is_safe_formula(str(cell.value or "")):
                        text = str(cell.value)
                        cell.value = text
                        cell.data_type = "s"
                        neutralised += 1
    except Exception as exc:  # defensive: a guard must never break report generation
        logger.warning("excel_safety.harden_workbook failed (non-fatal): %s", exc)
    if neutralised:
        logger.warning("excel_safety: neutralised %d formula-like cell(s) in generated workbook", neutralised)
    return neutralised
