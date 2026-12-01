"""
Document Parser — Extracts and normalizes text from PDF, DOCX, and XLSX files.
Supports Oracle FDD, TDD, and existing test case documents.

Every failure a user can cause with their file (scanned/encrypted/legacy/corrupt
document) is raised as DocumentParseError with a message that says what is wrong
and what to do — never a raw library exception that quotes a server temp path.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class DocumentParseError(ValueError):
    """A file the portal cannot read, with an actionable, user-safe message.
    Subclasses ValueError so existing ``except ValueError`` callers keep working."""

    @property
    def user_message(self) -> str:
        return str(self)


@dataclass
class ParsedDocument:
    raw_text: str
    sections: list = field(default_factory=list)   # [{title, content}]
    doc_type_hint: str = "AUTO"                     # FDD | TDD | EXISTING_TC | AUTO
    source_format: str = ""                         # pdf | docx | xlsx
    filename: str = ""
    page_count: int = 0
    tables_found: int = 0
    char_count: int = 0
    warnings: list = field(default_factory=list)


# ─── Upload / format pre-checks ───────────────────────────────────────────────

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"   # legacy .doc/.xls AND encrypted .docx/.xlsx
_PARSEABLE = (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".xlsm", ".csv")
# Rows read per spreadsheet sheet. Bounds memory/LLM cost on a data dump; hitting
# it is reported in ParsedDocument.warnings, never silent.
_MAX_SHEET_ROWS = 20000


def _check_signature(ext: str, head: bytes) -> None:
    """Raise DocumentParseError when the file's first bytes contradict its
    extension or mark a format we cannot read."""
    if not head:
        raise DocumentParseError("The uploaded file is empty.")
    if ext not in _PARSEABLE:
        raise DocumentParseError(
            f"Unsupported file type '{ext}'. Upload a PDF, DOCX, XLSX or CSV document "
            f"(ZIP archives go through Batch upload)."
        )
    if (ext == ".doc" or ext == ".xls") and not (ext == ".doc" and head.startswith(b"PK")):
        # (a ".doc" that is really an OOXML zip parses fine with python-docx;
        # a genuine legacy binary file never does)
        label = "Word (.doc)" if ext == ".doc" else "Excel (.xls)"
        target = ".docx" if ext == ".doc" else ".xlsx"
        raise DocumentParseError(
            f"Legacy {label} files cannot be read. Open the file in "
            f"{'Word' if ext == '.doc' else 'Excel'}, choose Save As {target}, and upload that."
        )
    if ext in (".docx", ".xlsx", ".xlsm"):
        if head.startswith(_OLE_MAGIC):
            raise DocumentParseError(
                f"This {ext} file is password-protected or encrypted (Office stores those in a "
                f"different container). Remove the password (File > Info > Protect), save, and upload again."
            )
        if not head.startswith(b"PK"):
            raise DocumentParseError(
                f"This file is not a valid {ext} document (it may be corrupted or have the wrong extension). "
                f"Re-save it from Office and upload again."
            )
    if ext == ".pdf" and b"%PDF" not in head[:1024]:
        raise DocumentParseError(
            "This file is not a valid PDF (it may be corrupted or have the wrong extension). "
            "Re-export the PDF and upload again."
        )


def validate_upload(filename: str, data: bytes) -> None:
    """Cheap pre-queue check for /upload and /batch/upload: rejects an
    unreadable file with an immediate, actionable 422 instead of queueing a job
    that fails a minute later. Looks only at the first bytes — no parsing —
    plus the ZIP central directory of an Office/ZIP upload (VAPT-007: a
    decompression bomb is refused here, before any parser inflates it), plus
    a content scan (G2-13: EICAR signature always, ClamAV when
    ENABLE_CLAMAV_SCAN=true and installed)."""
    _check_signature(Path(filename or "").suffix.lower(), bytes(data[:2048]))
    _refuse_zip_bomb(bytes_data=data)
    _refuse_unsafe_content(data=data, filename=filename)


def _refuse_unsafe_content(*, data: Optional[bytes] = None, path: Optional[str] = None,
                            filename: str = "") -> None:
    """Re-raise core.upload_scan's content-scan verdict as a DocumentParseError
    so every existing caller (already mapping DocumentParseError to a 422)
    keeps working unchanged."""
    from core.upload_scan import UnsafeUploadContentError, scan_upload, scan_upload_file
    try:
        if path is not None:
            scan_upload_file(path, filename=filename)
        elif data is not None:
            scan_upload(data, filename=filename)
    except UnsafeUploadContentError as exc:
        raise DocumentParseError(str(exc)) from exc


def _refuse_zip_bomb(bytes_data: Optional[bytes] = None, path: Optional[str] = None) -> None:
    """Re-raise core.security_utils' zip-bomb verdict as a DocumentParseError so
    every caller that already maps DocumentParseError to a 422 keeps working."""
    from core.security_utils import UnsafeUploadError, check_zip_bomb, check_zip_bomb_file
    try:
        if path is not None:
            check_zip_bomb_file(path)
        elif bytes_data is not None:
            check_zip_bomb(bytes_data)
    except UnsafeUploadError as exc:
        raise DocumentParseError(str(exc)) from exc


def _translate_parse_error(exc: Exception, ext: str) -> DocumentParseError:
    """Map a library exception to a user-safe, actionable message. The raw
    exception (which can quote the server's temp path) is only logged."""
    name = type(exc).__name__
    low = f"{name} {exc}".lower()
    if "password" in low or "encrypt" in low or "decrypt" in low:
        msg = ("This document is password-protected or encrypted. Remove the password "
               "and upload it again.")
    elif isinstance(exc, MemoryError):
        msg = ("This document is too large to process in one piece. Split it into smaller "
               "documents (for example one per functional area) and upload them separately.")
    elif any(k in low for k in ("no /root", "really a pdf", "pdfsyntaxerror", "pdfminer", "eof marker")):
        msg = ("This PDF could not be read — it may be corrupted or truncated. Re-export it "
               "from the source application and upload again.")
    elif any(k in low for k in ("badzipfile", "packagenotfound", "invalidfileexception",
                                "not a zip file", "file is not a zip", "keyerror")):
        msg = (f"This {ext} file could not be opened — it may be corrupted or not a real Office "
               f"document. Open it in Office, Save As a new file, and upload that.")
    else:
        resave = "an .xlsx or CSV file" if ext in (".xlsx", ".xlsm", ".xls", ".csv") else "a PDF or DOCX"
        msg = (f"This {ext or 'file'} could not be read. It may be corrupted, password-protected "
               f"or in an unsupported variant. Try re-saving it as {resave} and upload again.")
    return DocumentParseError(msg)


def parse_document(file_path: str, doc_type_hint: str = "AUTO") -> ParsedDocument:
    """Main entry point — detects format and dispatches to correct parser."""
    ext = Path(file_path).suffix.lower()
    filename = Path(file_path).name

    try:
        with open(file_path, "rb") as fh:
            _check_signature(ext, fh.read(2048))
        _refuse_zip_bomb(path=file_path)
        if ext == ".pdf":
            parsed = _parse_pdf(file_path)
        elif ext in (".docx", ".doc"):
            parsed = _parse_docx(file_path)
        elif ext in (".xlsx", ".xls", ".xlsm"):
            parsed = _parse_excel(file_path)
        elif ext == ".csv":
            parsed = _parse_csv(file_path)
        else:
            raise DocumentParseError(f"Unsupported file format: {ext}. Use PDF, DOCX, XLSX, or CSV.")
    except (DocumentParseError, ImportError):
        raise
    except Exception as exc:
        logger.warning("Document parse failed for %s (%s): %s", filename, type(exc).__name__, exc)
        raise _translate_parse_error(exc, ext) from exc

    parsed.filename = filename
    parsed.char_count = len(parsed.raw_text)

    # Auto-detect doc type if not provided
    if doc_type_hint == "AUTO" or not doc_type_hint:
        parsed.doc_type_hint = _detect_doc_type(parsed)
    else:
        parsed.doc_type_hint = doc_type_hint

    return parsed


# ─── PDF Parser ───────────────────────────────────────────────────────────────

def _parse_pdf(file_path: str) -> ParsedDocument:
    try:
        import pdfplumber
    except ImportError as _err:
        raise ImportError("pdfplumber not installed. Run: pip install pdfplumber") from _err

    text_parts = []
    sections = []
    tables_found = 0
    pages_with_text = 0
    current_section = {"title": "Introduction", "content": ""}

    with pdfplumber.open(file_path) as pdf:
        page_count = len(pdf.pages)
        for page_num, page in enumerate(pdf.pages, 1):
            # Extract plain text
            page_text = page.extract_text() or ""

            # Extract tables and convert to readable markdown-style grids
            tables = page.extract_tables() or []
            table_texts = []
            for table in tables:
                if table:
                    tables_found += 1
                    rows = []
                    for row in table:
                        clean_row = [str(cell or "").strip().replace("\n", " ") for cell in row]
                        rows.append(" | ".join(clean_row))
                    table_texts.append("\n".join(rows))

            combined = page_text
            if table_texts:
                combined += "\n\n[TABLE]\n" + "\n\n[TABLE]\n".join(table_texts)
            if combined.strip():
                pages_with_text += 1

            text_parts.append(f"\n--- Page {page_num} ---\n{combined}")

            # Detect section headings
            for line in page_text.split("\n"):
                stripped = line.strip()
                if _is_heading(stripped):
                    if current_section["content"].strip():
                        sections.append(current_section.copy())
                    current_section = {"title": stripped, "content": ""}
                else:
                    current_section["content"] += stripped + " "

            # pdfplumber keeps every parsed page object (and its layout caches)
            # alive until the PDF is closed — on a several-hundred-page document
            # that is the dominant memory cost. Text is already extracted.
            try:
                page.flush_cache()
            except Exception:
                pass

    if current_section["content"].strip():
        sections.append(current_section)

    # The "--- Page N ---" markers alone made a scanned / image-only PDF look
    # non-empty (the job's own empty-document guard compared the stripped text),
    # so it went to the model with nothing to read — and the model then produced
    # requirements and test cases from nothing. No extractable text is an error
    # the user can act on, not a document.
    if pages_with_text == 0:
        raise DocumentParseError(
            "No readable text was found in this PDF — it looks like a scanned or image-only document. "
            "Run OCR on it (or export it from the source application as a text PDF / DOCX) and upload again."
        )
    warnings = []
    if pages_with_text < page_count:
        warnings.append(
            f"{page_count - pages_with_text} of {page_count} PDF page(s) contain no extractable text "
            f"(scanned images?) and contributed nothing."
        )

    return ParsedDocument(
        raw_text="\n".join(text_parts),
        sections=sections,
        source_format="pdf",
        page_count=page_count,
        tables_found=tables_found,
        warnings=warnings,
    )


# ─── DOCX Parser ──────────────────────────────────────────────────────────────

def _iter_docx_blocks(parent, doc):
    """Yield ('p', Paragraph) / ('t', Table) in DOCUMENT ORDER, looking inside
    content controls (w:sdt — common in FDD templates). doc.paragraphs and
    doc.tables each return only their own kind, so the old parser appended every
    table AFTER all the prose and skipped content-control text entirely."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in parent.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield "p", Paragraph(child, doc)
        elif tag == "tbl":
            yield "t", Table(child, doc)
        elif tag == "sdt":
            content = next((c for c in child.iterchildren() if c.tag.rsplit("}", 1)[-1] == "sdtContent"), None)
            if content is not None:
                yield from _iter_docx_blocks(content, doc)


def _docx_table_text(table) -> str:
    rows = []
    for row in table.rows:
        cells, seen = [], set()
        for cell in row.cells:
            # python-docx returns the SAME cell object for every column a merged
            # cell spans — without this a 3-column merge printed its text 3 times.
            if id(cell._tc) in seen:
                continue
            seen.add(id(cell._tc))
            cells.append(cell.text.strip().replace("\n", " "))
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _parse_docx(file_path: str) -> ParsedDocument:
    try:
        from docx import Document
    except ImportError as _err:
        raise ImportError("python-docx not installed. Run: pip install python-docx") from _err

    doc = Document(file_path)
    text_parts = []
    sections = []
    tables_found = 0
    current_section = {"title": "Introduction", "content": ""}

    for kind, block in _iter_docx_blocks(doc.element.body, doc):
        if kind == "t":
            table_text = _docx_table_text(block)
            if not table_text:
                continue
            tables_found += 1
            text_parts.append(f"\n[TABLE]\n{table_text}\n")
            current_section["content"] += f" [TABLE: {table_text[:200]}] "
            continue

        para = block
        style_name = para.style.name if para.style else ""
        text = para.text.strip()
        if not text:
            continue

        is_heading = "Heading" in style_name or _is_heading(text)

        if is_heading:
            if current_section["content"].strip():
                sections.append(current_section.copy())
            current_section = {"title": text, "content": ""}
            text_parts.append(f"\n## {text}\n")
        else:
            current_section["content"] += text + " "
            text_parts.append(text)

    if current_section["content"].strip():
        sections.append(current_section)

    if not any(p.strip() for p in text_parts):
        raise DocumentParseError(
            "No readable text was found in this Word document (it may contain only images or be "
            "a scan). Export it as a text PDF or paste the content into a new .docx and upload again."
        )

    return ParsedDocument(
        raw_text="\n".join(text_parts),
        sections=sections,
        source_format="docx",
        page_count=len(doc.sections),
        tables_found=tables_found,
    )


# ─── Excel Parser ─────────────────────────────────────────────────────────────

def _parse_excel(file_path: str) -> ParsedDocument:
    try:
        import openpyxl
    except ImportError as _err:
        raise ImportError("openpyxl not installed. Run: pip install openpyxl") from _err

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    text_parts = []
    sections = []
    warnings = []
    tables_found = 0

    try:
        # wb.worksheets, not wb.sheetnames: a workbook containing a chart sheet
        # made the old loop call iter_rows() on a Chartsheet (AttributeError).
        for ws in wb.worksheets:
            sheet_name = ws.title
            hidden = str(getattr(ws, "sheet_state", "visible") or "visible") != "visible"
            try:
                # Read-only mode trusts the sheet's declared <dimension>; files
                # written by some tools declare A1 and only ONE row came back.
                ws.reset_dimensions()
            except Exception:
                pass
            rows_text = []
            row_count = 0
            capped = False

            for row in ws.iter_rows(values_only=True):
                cells = [str(c).strip() if c is not None else "" for c in row]
                while cells and not cells[-1]:
                    cells.pop()          # trailing empty columns are pure token noise
                if any(cells):
                    if row_count >= _MAX_SHEET_ROWS:
                        capped = True
                        break
                    rows_text.append(" | ".join(cells))
                    row_count += 1

            if capped:
                warnings.append(f"Sheet '{sheet_name}' has more than {_MAX_SHEET_ROWS:,} rows; only the "
                                f"first {_MAX_SHEET_ROWS:,} were read.")
            if row_count > 0:
                tables_found += 1
                label = f"{sheet_name} (hidden sheet)" if hidden else sheet_name
                if hidden:
                    warnings.append(f"Sheet '{sheet_name}' is hidden in the workbook; its content was included.")
                sheet_text = f"\n=== Sheet: {label} ===\n" + "\n".join(rows_text)
                text_parts.append(sheet_text)
                sections.append({"title": label, "content": "\n".join(rows_text)})

        sheet_count = len(wb.sheetnames)
    finally:
        wb.close()

    if not text_parts:
        raise DocumentParseError(
            "No cell values were found in this workbook. If it relies on formulas that Excel has not "
            "calculated and saved, open it in Excel, save it, and upload again."
        )

    return ParsedDocument(
        raw_text="\n".join(text_parts),
        sections=sections,
        source_format="xlsx",
        page_count=sheet_count,
        tables_found=tables_found,
        warnings=warnings,
    )


# ─── CSV Parser ───────────────────────────────────────────────────────────────

def _detect_text_encoding(file_path: str) -> str:
    """utf-8 (with optional BOM) when the first MB decodes as such, else cp1252
    (what Excel on Windows writes). The old parser hard-coded utf-8 and raised
    UnicodeDecodeError on any accented character from a Windows export."""
    import codecs
    with open(file_path, "rb") as fh:
        sample = fh.read(1024 * 1024)
    try:
        # incremental + final=False: the 1MB cut may split a multi-byte char
        codecs.getincrementaldecoder("utf-8-sig")(errors="strict").decode(sample, final=False)
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "cp1252"


def _parse_csv(file_path: str) -> ParsedDocument:
    import csv as _csv

    csv_limit = 10 * 1024 * 1024
    try:
        _csv.field_size_limit(csv_limit)       # default 128KB raises on one big cell
    except Exception:
        pass
    encoding = _detect_text_encoding(file_path)
    rows_text = []
    row_count = 0
    capped = False
    # Same "|"-joined row-grid convention _parse_excel uses, so downstream
    # extraction sees a consistent tabular format regardless of source type.
    with open(file_path, "r", encoding=encoding, errors="replace", newline="") as f:
        sample = f.read(8192)
        f.seek(0)
        try:
            dialect = _csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except _csv.Error:
            dialect = _csv.excel
        reader = _csv.reader(f, dialect)
        for row in reader:
            cells = [str(c).strip() for c in row]
            while cells and not cells[-1]:
                cells.pop()
            if any(cells):
                if row_count >= _MAX_SHEET_ROWS:
                    capped = True
                    break
                rows_text.append(" | ".join(cells))
                row_count += 1

    if row_count == 0:
        raise DocumentParseError("This CSV file contains no data rows.")

    filename = Path(file_path).stem
    text = f"\n=== Sheet: {filename} ===\n" + "\n".join(rows_text)

    return ParsedDocument(
        raw_text=text,
        sections=[{"title": filename, "content": "\n".join(rows_text)}],
        source_format="csv",
        page_count=1,
        tables_found=1,
        warnings=([f"CSV has more than {_MAX_SHEET_ROWS:,} rows; only the first {_MAX_SHEET_ROWS:,} were read."]
                  if capped else []),
    )


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _is_heading(text: str) -> bool:
    """Heuristic: short lines that look like section titles."""
    if not text or len(text) > 120:
        return False
    heading_patterns = [
        r"^\d+\.\s+[A-Z]",            # "1. Introduction"
        r"^\d+\.\d+\s+[A-Z]",         # "1.1 Background"
        r"^[A-Z][A-Z\s]{5,}$",        # "FUNCTIONAL REQUIREMENTS"
        r"^[A-Z][a-z].*:$",           # "Purpose:"
        r"^Section\s+\d+",            # "Section 1"
        r"^(Overview|Purpose|Scope|Background|Introduction|Summary|Objective)",
    ]
    return any(re.match(p, text.strip()) for p in heading_patterns)


def _detect_doc_type(parsed: ParsedDocument) -> str:
    """Score document text against keyword signals to guess document type."""
    text = parsed.raw_text.lower()

    fdd_score = sum(text.count(kw) for kw in [
        "functional design", "business requirement", "acceptance criteria",
        "as-is", "to-be", "business process", "use case", "functional requirement",
        "user story", "business rule", "process flow",
    ])
    tdd_score = sum(text.count(kw) for kw in [
        "technical design", "api", "integration", "schema", "database",
        "sequence diagram", "class diagram", "endpoint", "interface",
        "data model", "technical specification", "architecture",
    ])
    tc_score = sum(text.count(kw) for kw in [
        "test case id", "expected result", "actual result", "pass/fail",
        "test step", "test scenario", "test data", "tc-",
    ])

    # Sheet name hints for Excel
    for section in parsed.sections:
        title = section.get("title", "").lower()
        if any(k in title for k in ["test case", "test scenario", "tc "]):
            tc_score += 10
        if any(k in title for k in ["functional", "requirement", "fdd"]):
            fdd_score += 10
        if any(k in title for k in ["technical", "design", "tdd", "api"]):
            tdd_score += 10

    scores = {"FDD": fdd_score, "TDD": tdd_score, "EXISTING_TC": tc_score}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "FDD"


def truncate_for_llm(text: str, max_chars: int = 32000) -> str:
    """Truncate document text to fit within LLM context limits.
    Was 50000 (12500 tokens) → 32000 (8000 tokens): saves ~4500 tokens per call.
    Keeps first 24k (intro + requirements) + last 8k (conclusions/appendices).
    """
    if len(text) <= max_chars:
        return text
    head = int(max_chars * 0.75)   # 24000 chars — covers most FDD content
    tail = max_chars - head        # 8000  chars — catches late appendix items
    return text[:head] + "\n\n[...document truncated...]\n\n" + text[-tail:]


def split_by_sections(text: str, section_patterns: list[str]) -> list[dict]:
    """
    Split document text into named sections using a list of heading patterns.
    Returns list of {"section_name": str, "content": str, "index": int}.
    Falls back to a single section with the full text if no patterns match.

    Each pattern is matched as a heading: it must appear at the start of a line
    (optionally preceded by numbers/bullets) or be a standalone line.
    """
    import re

    if not section_patterns:
        return [{"section_name": "Full Document", "content": text, "index": 0}]

    # Build a combined regex that finds any section heading
    escaped = [re.escape(p) for p in section_patterns]
    heading_pattern = re.compile(
        r"(?m)^[\s\d\.\-]*(" + "|".join(escaped) + r")\s*$",
        re.IGNORECASE,
    )

    # Find all heading positions
    matches = list(heading_pattern.finditer(text))
    if not matches:
        return [{"section_name": "Full Document", "content": text, "index": 0}]

    sections = []
    for i, match in enumerate(matches):
        section_name = match.group(1).strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        content = text[start:end].strip()
        if content:
            sections.append({
                "section_name": section_name,
                "content": content,
                "index": i,
            })

    # If text before first heading is substantial, add as preamble
    preamble = text[:matches[0].start()].strip()
    if len(preamble) > 200:
        sections.insert(0, {"section_name": "Overview / Preamble", "content": preamble, "index": -1})

    return sections


def extract_custom_paragraphs(text: str, keywords: list[str]) -> list[dict]:
    """
    Scan text for paragraphs containing any of the given keywords (case-insensitive).
    Returns list of {"text": str, "keyword_matched": str}.
    Used for client-specific customisation extraction.
    """
    import re

    if not keywords:
        return []

    paragraphs = re.split(r"\n\s*\n", text)
    results = []
    seen = set()

    for para in paragraphs:
        para = para.strip()
        if len(para) < 30:
            continue
        para_lower = para.lower()
        for kw in keywords:
            if kw.lower() in para_lower:
                key = para[:80].lower()
                if key not in seen:
                    seen.add(key)
                    results.append({"text": para, "keyword_matched": kw})
                break  # one match per paragraph is enough

    return results


# ─── Provenance-preserving parse (configuration platform, 2026-11-01) ─────────
#
# parse_document() above flattens a document into sections and drops page
# numbers. Customer design documents need every extracted requirement to cite
# document, page and section, so this opt-in variant returns ordered blocks
# that keep both. Existing callers are unaffected.

_PAGE_MARKER = re.compile(r"^-{3}\s*Page\s+(\d+)\s*-{3}$", re.IGNORECASE)
_MD_HEADING = re.compile(r"^(#{1,4})\s+(.*\S)\s*$")
_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+[A-Z]")


def _heading_level(line: str) -> int:
    m = _NUMBERED_HEADING.match(line)
    if m:
        return m.group(1).count(".") + 1
    return 1


def _blocks_from_lines(lines, start_page=None) -> list:
    """lines: iterable of (page, text). Groups consecutive lines under the same
    page and heading path into one block."""
    blocks = []
    path: list = []
    current = None
    for page, raw in lines:
        line = raw.strip()
        if not line:
            continue
        md = _MD_HEADING.match(line)
        if md or (_is_heading(line) and len(line) <= 90):
            title = md.group(2) if md else line
            level = len(md.group(1)) if md else _heading_level(line)
            path = path[: level - 1] + [title]
            current = None
            continue
        section_path = " > ".join(path)
        if current is None or current["page"] != page or current["section_path"] != section_path:
            current = {"page": page, "section_path": section_path, "text": line}
            blocks.append(current)
        else:
            current["text"] += "\n" + line
    return blocks


def parse_document_units(file_path: str) -> list:
    """Ordered blocks [{page, section_path, text}] for PDF, DOCX, Markdown/TXT.

    PDF pages are real page numbers. DOCX has no stable pagination, so page is
    None and provenance relies on section_path. Markdown/TXT honour explicit
    `--- Page N ---` markers (the format the PDF parser itself emits)."""
    ext = Path(file_path).suffix.lower()
    _refuse_zip_bomb(path=file_path)
    if ext == ".pdf":
        import pdfplumber

        lines = []
        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages, 1):
                for line in (page.extract_text() or "").split("\n"):
                    lines.append((page_num, line))
        return _blocks_from_lines(lines)
    if ext in (".docx",):
        from docx import Document

        lines = []
        for para in Document(file_path).paragraphs:
            text = para.text.strip()
            style = para.style.name if para.style else ""
            if text and style.startswith("Heading"):
                level = int(style.split()[-1]) if style.split()[-1].isdigit() else 1
                lines.append((None, "#" * min(level, 4) + " " + text))
            elif text:
                lines.append((None, text))
        return _blocks_from_lines(lines)
    if ext in (".md", ".txt"):
        page = 1
        lines = []
        for raw in Path(file_path).read_text(encoding="utf-8", errors="replace").splitlines():
            m = _PAGE_MARKER.match(raw.strip())
            if m:
                page = int(m.group(1))
                continue
            lines.append((page, raw))
        return _blocks_from_lines(lines)
    raise ValueError(f"Unsupported file format for design documents: {ext}. Use PDF, DOCX, MD or TXT.")
