"""
Text extraction for customer-uploaded documents that feed the per-project
Copilot collection (``client_<project_id>`` in ChromaDB).

Why this exists (review fix): ``app.py::_ingest_client_doc_bg`` called
``parse_document(path)`` and then ``parsed.get("full_text")`` /
``parsed.get("requirements")``. ``parse_document`` returns a ``ParsedDocument``
dataclass, which has no ``.get`` — every upload therefore raised
``AttributeError``, was swallowed by the task's catch-all, and logged as an
ingestion error. The "upload client documents" feature queued files and never
indexed a single chunk. The route also accepts ``.txt`` while
``parse_document`` supports only pdf/docx/xlsx/csv, so every ``.txt`` upload
failed for a second reason.
"""
from __future__ import annotations

from pathlib import Path

_TEXT_SUFFIXES = {".txt", ".md"}


def extract_client_doc_text(file_path: str) -> str:
    """Return the plain text of an uploaded client document ("" if it has none).
    Raises on an unreadable/unsupported file so the caller can log the reason."""
    suffix = Path(file_path).suffix.lower()
    if suffix in _TEXT_SUFFIXES:
        return Path(file_path).read_text(encoding="utf-8", errors="replace")
    from core.document_parser import parse_document
    parsed = parse_document(file_path)
    return (getattr(parsed, "raw_text", "") or "").strip()
