"""
Small input/output safety helpers shared by routes (2026-11-04 security review).

* check_zip_bomb()  - .docx / .xlsx / .xlsm / .pptx / .zip / .apk are ZIP containers.
  A few-hundred-KB upload can declare many GB of XML; python-docx / openpyxl then
  try to hold all of it in memory. The declared sizes in the ZIP central directory
  are reliable for Python consumers (zipfile stops at the declared size and raises
  BadZipFile on a mismatch), so rejecting on them before parsing is sound.
* csv_safe()        - CSV / spreadsheet formula injection; delegates to
  core.excel_safety.neutralize_text (the one CSV cell guard).
"""
from __future__ import annotations

import io
import os
import zipfile
from typing import Any

_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")

MAX_ZIP_ENTRIES = 20_000
# Defaults are generous because batch uploads can carry large document sets; lower them per
# deployment with ZIP_MAX_TOTAL_MB / ZIP_MAX_ENTRY_MB (CR-46) once real upload sizes are known.
MAX_ZIP_TOTAL_UNCOMPRESSED = int(os.environ.get("ZIP_MAX_TOTAL_MB", "768")) * 1024 * 1024    # whole archive
MAX_ZIP_ENTRY_UNCOMPRESSED = int(os.environ.get("ZIP_MAX_ENTRY_MB", "512")) * 1024 * 1024    # any single member
MAX_ZIP_RATIO = 1000                               # only applied to members above 10 MiB
_RATIO_FLOOR = 10 * 1024 * 1024


class UnsafeUploadError(ValueError):
    """The upload is refused; the message is safe to show the user."""


def check_zip_bomb(data: bytes) -> None:
    """Raise UnsafeUploadError if `data` is a ZIP archive that would expand
    unreasonably. Non-ZIP bytes (PDF, legacy .xls/.doc, CSV, ...) and unreadable
    archives return silently - the real parser reports its own error for those."""
    if data[:4] not in _ZIP_MAGIC:
        return
    try:
        infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return
    _check_zip_infos(infos)


def check_zip_bomb_file(path: str) -> None:
    """Same check as check_zip_bomb() for a file already on disk (VAPT-007).
    Reads only the 4-byte signature and the ZIP central directory, never the
    member data, so it is cheap to call before any Office/ZIP parser opens the
    file."""
    try:
        with open(path, "rb") as fh:
            if fh.read(4) not in _ZIP_MAGIC:
                return
            try:
                infos = zipfile.ZipFile(fh).infolist()
            except (zipfile.BadZipFile, OSError, ValueError):
                return
    except OSError:
        return
    _check_zip_infos(infos)


def _check_zip_infos(infos: list) -> None:
    if len(infos) > MAX_ZIP_ENTRIES:
        raise UnsafeUploadError("This archive contains too many files to process safely.")
    total = 0
    for info in infos:
        size = info.file_size
        if size > MAX_ZIP_ENTRY_UNCOMPRESSED:
            raise UnsafeUploadError("A file inside this archive expands to an unsafe size.")
        if size > _RATIO_FLOOR and size / max(1, info.compress_size) > MAX_ZIP_RATIO:
            raise UnsafeUploadError("This archive is compressed to an unsafe ratio (possible decompression bomb).")
        total += size
        if total > MAX_ZIP_TOTAL_UNCOMPRESSED:
            raise UnsafeUploadError("This archive expands to an unsafe total size.")


def csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formula injection in one CSV cell. Delegates to
    core.excel_safety.neutralize_text, the single CSV cell guard (VAPT-015), so
    the two helpers can never disagree again."""
    from core.excel_safety import neutralize_text
    return neutralize_text(value)
