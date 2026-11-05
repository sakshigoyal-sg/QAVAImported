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


def neutralize_text(value: Any) -> Any:
    """For CSV / plain-text sinks (not .xlsx — use ``harden_workbook`` there):
    return ``value`` unchanged unless a spreadsheet would read it as a formula
    (starts with ``=``, or ``+`` / ``-`` / ``@`` not followed by a digit), in
    which case prefix a single quote so it is displayed as text."""
    if isinstance(value, str) and value:
        first = value[0]
        if first == "=" or (first in ("+", "-", "@") and len(value) > 1 and not value[1].isdigit()):
            return "'" + value
    return value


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
