"""Small, dependency-light helpers shared by the Excel / Word / PDF builders.

Why this exists: every report builder in the portal writes text that came from
an LLM or from a customer's document. That text is untrusted in three ways the
file formats punish:

* control characters (a stray ``\\x0b`` from a PDF extraction) make openpyxl
  raise ``IllegalCharacterError`` and python-docx raise ``ValueError``, so one
  bad character used to cost the user the whole report;
* a model that returns ``"steps": ["a", "b"]`` where the schema said a list of
  objects, or a plain string where it said a list, used to crash a builder
  (``'str' object has no attribute 'get'``) or - worse for a string iterated as
  a list - print one bullet per *character*;
* fixed row heights clip wrapped text, so long cells looked truncated.

These helpers are pure functions with no I/O so they are easy to test. The
formula-injection guard lives in ``core.excel_safety`` (``harden_workbook``) and
is applied separately, right before ``wb.save``.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, List, Optional, Sequence

# Characters that are not legal in XML 1.0 (and therefore in .xlsx / .docx).
# TAB (0x09), LF (0x0A) and CR (0x0D) are legal and are kept.
_ILLEGAL_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")

# Excel stores at most 32,767 characters in a cell.
EXCEL_CELL_LIMIT = 32000
_TRUNCATION_MARK = "\n… [truncated]"


def clean_text(value: Any, limit: Optional[int] = None) -> str:
    """``value`` as text with characters the Office XML formats reject removed.

    ``None`` becomes ``""``. ``limit`` caps the length (a visible marker is
    appended so a truncated cell never looks complete)."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = _ILLEGAL_XML_RE.sub("", text)
    if limit is not None and len(text) > limit:
        text = text[: max(0, limit - len(_TRUNCATION_MARK))] + _TRUNCATION_MARK
    return text


def clean_tree(value: Any) -> Any:
    """A copy of a JSON-like structure with ``clean_text`` applied to every string (keys
    included). Used at the top of a builder so no later cell/paragraph write can raise on a
    control character; nothing else about the data changes."""
    if isinstance(value, str):
        return _ILLEGAL_XML_RE.sub("", value)
    if isinstance(value, dict):
        return {(_ILLEGAL_XML_RE.sub("", k) if isinstance(k, str) else k): clean_tree(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_tree(v) for v in value]
    if isinstance(value, tuple):
        return tuple(clean_tree(v) for v in value)
    return value


def clean_cell(value: Any) -> Any:
    """Prepare a value for an openpyxl cell: strings are cleaned and capped to
    Excel's cell limit, every other type (numbers, bools, None) passes through."""
    if isinstance(value, str):
        return clean_text(value, EXCEL_CELL_LIMIT)
    return value


def as_text(value: Any, sep: str = "; ") -> str:
    """Render any JSON-ish value as readable single text.

    Lists join with ``sep``; dicts render as ``key: value`` pairs; ``None`` is
    empty. Used for table cells, where a model sometimes puts a list or object
    where the schema promised a string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            rendered = as_text(v, sep)
            if rendered:
                parts.append(f"{k}: {rendered}")
        return sep.join(parts)
    if isinstance(value, (list, tuple, set)):
        return sep.join(t for t in (as_text(v, sep) for v in value) if t)
    return clean_text(value)


def as_list(value: Any) -> List[Any]:
    """Coerce to a list without ever iterating a string character by character.

    ``None`` / ``""`` -> ``[]``; a string -> ``[string]``; a dict -> ``[dict]``;
    a list/tuple/set -> a list of its non-empty items."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, (list, tuple, set)):
        return [v for v in value if v is not None and not (isinstance(v, str) and not v.strip())]
    return [value]


def as_lines(value: Any, numbered: bool = False) -> str:
    """Newline-joined text for a list-ish value (preconditions, criteria, ...)."""
    items = [as_text(v) for v in as_list(value)]
    items = [i for i in items if i]
    if numbered:
        return "\n".join(f"{n}. {i}" for n, i in enumerate(items, 1))
    return "\n".join(items)


def dict_items(value: Any) -> List[dict]:
    """The dict entries of a list-ish value; strings and other junk are dropped."""
    return [v for v in as_list(value) if isinstance(v, dict)]


def est_row_height(values: Iterable[Any], widths: Sequence[float], font_pt: float = 10,
                   min_height: float = 15.0, max_height: float = 409.0) -> float:
    """Estimate the row height (points) needed to show wrapped ``values`` fully.

    ``widths`` are Excel column widths (characters of the default font). Excel
    does not auto-fit a row once its height has been set explicitly, so builders
    that set a fixed height clip long text; this gives a height that fits.
    409 is Excel's maximum row height."""
    lines = 1
    for value, width in zip(values, widths):
        if value is None:
            continue
        text = value if isinstance(value, str) else str(value)
        # A column ``width`` holds about width * (11 / font_pt) characters of body text.
        per_line = max(4.0, float(width or 8) * (11.0 / max(font_pt, 6.0)) * 0.95)
        n = 0
        for paragraph in text.split("\n"):
            n += max(1, int(math.ceil(len(paragraph) / per_line)))
        lines = max(lines, n)
    height = lines * font_pt * 1.3 + 4
    return float(min(max_height, max(min_height, height)))


def apply_print_setup(ws: Any, header_rows: Optional[int] = 1, landscape: bool = True,
                      footer: bool = True) -> None:
    """Print-ready defaults: orientation, fit all columns on one page width and
    repeat the header row on every printed page. Never raises."""
    try:
        from openpyxl.worksheet.properties import PageSetupProperties

        ws.page_setup.orientation = "landscape" if landscape else "portrait"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.page_margins.top = ws.page_margins.bottom = 0.6
        if header_rows:
            ws.print_title_rows = f"1:{int(header_rows)}"
        if footer:
            ws.oddFooter.center.text = "Page &P of &N"
    except Exception:  # pragma: no cover - cosmetic, must never break a report
        return


def safe_sheet_title(title: str, fallback: str = "Sheet") -> str:
    """An Excel-legal sheet name (<= 31 chars, none of ``[]:*?/\\``)."""
    cleaned = re.sub(r"[\[\]:*?/\\]", " ", clean_text(title)).strip().strip("'")
    return (cleaned or fallback)[:31]


# ─── Customer-facing export minimisation (SEC-081) ───────────────────────────
# The test-generation requirements dict carries the full extracted source
# document (`_raw_text`) and every section's text (`_doc_sections`); generation
# and impact stats carry a `diagnostics` block (server hostname, git commit,
# feature flags, local KB state, and an LLM call trace with prompt / response
# previews that include the internal system prompts). All of that was written
# verbatim into the downloadable JSON and returned in /status stats. None of it
# is needed by any consumer of the export (the internal re-readers — retry
# merge, process-map generation, release assurance — read only structured
# fields), and the full diagnostics stay server-side in logs/diagnostics/.

# Keys removed wherever they appear in a customer-facing payload.
EXPORT_INTERNAL_KEYS = frozenset({
    "_raw_text",          # full source document text
    "_doc_sections",      # per-section source text
    "diagnostics",        # env fingerprint, KB state, LLM call trace
    "llm_call_trace",
    "prompt_preview", "response_preview", "system_prompt",
    "api_key", "oci_config",
})


def strip_internal_fields(value: Any, _depth: int = 0) -> Any:
    """A copy of ``value`` with EXPORT_INTERNAL_KEYS removed at every depth.
    Never mutates the input (the in-memory job/requirements objects are still
    used by the running job and the server-side diagnostics file)."""
    if _depth > 40:
        return value
    if isinstance(value, dict):
        return {k: strip_internal_fields(v, _depth + 1) for k, v in value.items()
                if k not in EXPORT_INTERNAL_KEYS}
    if isinstance(value, list):
        return [strip_internal_fields(v, _depth + 1) for v in value]
    return value
