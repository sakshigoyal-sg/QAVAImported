"""
Document Parser — Extracts and normalizes text from PDF, DOCX, and XLSX files.
Supports Oracle FDD, TDD, and existing test case documents.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path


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


def parse_document(file_path: str, doc_type_hint: str = "AUTO") -> ParsedDocument:
    """Main entry point — detects format and dispatches to correct parser."""
    ext = Path(file_path).suffix.lower()
    filename = Path(file_path).name

    if ext == ".pdf":
        parsed = _parse_pdf(file_path)
    elif ext in (".docx", ".doc"):
        parsed = _parse_docx(file_path)
    elif ext in (".xlsx", ".xls", ".xlsm"):
        parsed = _parse_excel(file_path)
    elif ext == ".csv":
        parsed = _parse_csv(file_path)
    else:
        raise ValueError(f"Unsupported file format: {ext}. Use PDF, DOCX, XLSX, or CSV.")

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
    except ImportError:
        raise ImportError("pdfplumber not installed. Run: pip install pdfplumber")

    text_parts = []
    sections = []
    tables_found = 0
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

    if current_section["content"].strip():
        sections.append(current_section)

    return ParsedDocument(
        raw_text="\n".join(text_parts),
        sections=sections,
        source_format="pdf",
        page_count=page_count,
        tables_found=tables_found,
    )


# ─── DOCX Parser ──────────────────────────────────────────────────────────────

def _parse_docx(file_path: str) -> ParsedDocument:
    try:
        from docx import Document
    except ImportError:
        raise ImportError("python-docx not installed. Run: pip install python-docx")

    doc = Document(file_path)
    text_parts = []
    sections = []
    tables_found = 0
    current_section = {"title": "Introduction", "content": ""}

    for para in doc.paragraphs:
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

    # Extract tables
    for table in doc.tables:
        tables_found += 1
        rows = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            rows.append(" | ".join(cells))
        table_text = "\n".join(rows)
        text_parts.append(f"\n[TABLE]\n{table_text}\n")
        current_section["content"] += f" [TABLE: {table_text[:200]}] "

    if current_section["content"].strip():
        sections.append(current_section)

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
    except ImportError:
        raise ImportError("openpyxl not installed. Run: pip install openpyxl")

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    text_parts = []
    sections = []
    tables_found = 0

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows_text = []
        row_count = 0

        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() if c is not None else "" for c in row]
            if any(cells):
                rows_text.append(" | ".join(cells))
                row_count += 1

        if row_count > 0:
            tables_found += 1
            sheet_text = f"\n=== Sheet: {sheet_name} ===\n" + "\n".join(rows_text)
            text_parts.append(sheet_text)
            sections.append({"title": sheet_name, "content": "\n".join(rows_text)})

    sheet_count = len(wb.sheetnames)
    wb.close()

    return ParsedDocument(
        raw_text="\n".join(text_parts),
        sections=sections,
        source_format="xlsx",
        page_count=sheet_count,
        tables_found=tables_found,
    )


# ─── CSV Parser ───────────────────────────────────────────────────────────────

def _parse_csv(file_path: str) -> ParsedDocument:
    import csv as _csv

    rows_text = []
    row_count = 0
    # Same "|"-joined row-grid convention _parse_excel uses, so downstream
    # extraction sees a consistent tabular format regardless of source type.
    with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = _csv.reader(f)
        for row in reader:
            cells = [str(c).strip() for c in row]
            if any(cells):
                rows_text.append(" | ".join(cells))
                row_count += 1

    filename = Path(file_path).stem
    text = f"\n=== Sheet: {filename} ===\n" + "\n".join(rows_text)

    return ParsedDocument(
        raw_text=text,
        sections=[{"title": filename, "content": "\n".join(rows_text)}],
        source_format="csv",
        page_count=1,
        tables_found=1 if row_count > 0 else 0,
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
