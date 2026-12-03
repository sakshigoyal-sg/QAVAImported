"""
Malware/content scanning on uploads (G2-13, 2026-11-23).

Two independent layers, both best-effort and both optional:

1. **EICAR test-signature check** — always on, zero dependencies. The EICAR
   string is the industry-standard "this is not a real virus, but every real
   AV engine flags it" test file; checking for it costs nothing and proves
   the upload path actually rejects something, which is exactly what a
   customer's own security team is most likely to test with during a pilot.
2. **ClamAV, when installed** (`ENABLE_CLAMAV_SCAN=true`, requires the host's
   own `clamscan`/`clamdscan` binary — not a Python dependency this repo can
   pin or install). Off by default: most dev/CI environments don't have
   ClamAV installed, and a hard dependency on an external antivirus binary
   has no place in requirements.txt. core.enterprise_provider /
   core.cost_tracker already establish the "best-effort external tool,
   silently degrade" pattern this follows (see core/database.py's Redis
   note in CLAUDE.md) — an unreachable/missing clamscan logs a warning and
   lets the upload through rather than blocking every upload because an
   optional scanner isn't installed.

**Known, stated limitation**: without ClamAV actually installed on the host,
this is signature-based EICAR detection only, not general malware scanning —
a real virus other than the EICAR test file is NOT caught by layer 1 alone.
This is disclosed here and in CLAUDE.md, not left implicit.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from typing import Optional

logger = logging.getLogger(__name__)

# The real EICAR test string (68 bytes, no real malicious payload — see
# https://www.eicar.org/download-anti-malware-testfile/). Checked as a raw
# substring; a genuine file never legitimately contains it.
EICAR_SIGNATURE = (
    br"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
)


class UnsafeUploadContentError(ValueError):
    """The upload is refused on content-scan grounds; message is safe to show the user."""


def _clamav_enabled() -> bool:
    return (os.environ.get("ENABLE_CLAMAV_SCAN", "") or "").strip().lower() in ("1", "true", "yes")


def _find_clamav_binary() -> Optional[str]:
    return shutil.which("clamdscan") or shutil.which("clamscan")


def scan_upload(data: bytes, *, filename: str = "") -> None:
    """Raise UnsafeUploadContentError if `data` fails the EICAR check, or
    (when ENABLE_CLAMAV_SCAN=true and a clamscan/clamdscan binary is present)
    a real ClamAV scan. Call before the file is parsed — same place
    core.document_parser.validate_upload already runs the zip-bomb check."""
    if EICAR_SIGNATURE in data:
        raise UnsafeUploadContentError(
            "This file was flagged by antivirus signature scanning (EICAR test file) and cannot be uploaded."
        )
    if not _clamav_enabled():
        return
    binary = _find_clamav_binary()
    if not binary:
        logger.warning(
            "ENABLE_CLAMAV_SCAN=true but no clamscan/clamdscan binary found on PATH — "
            "falling back to EICAR-signature-only detection for %r.", filename,
        )
        return
    try:
        proc = subprocess.run(
            [binary, "--no-summary", "-"], input=data, capture_output=True, timeout=30,
        )
    except Exception as exc:
        logger.warning("ClamAV scan failed to run for %r (%s: %s) — allowing the upload through "
                        "(best-effort, same posture as a missing optional external tool).",
                        filename, type(exc).__name__, exc)
        return
    # clamscan/clamdscan exit codes: 0 = clean, 1 = virus found, 2 = error.
    if proc.returncode == 1:
        raise UnsafeUploadContentError(
            "This file was flagged by antivirus scanning and cannot be uploaded."
        )
    if proc.returncode not in (0, 1):
        logger.warning("ClamAV scan errored for %r (exit %s): %s — allowing the upload through.",
                        filename, proc.returncode, (proc.stderr or b"").decode("utf-8", "replace")[:500])


def scan_upload_file(path: str, *, filename: str = "") -> None:
    """Same checks as scan_upload() for a file already written to disk (the
    batch-upload path, which streams each ZIP member to disk before any
    validation) — reads the whole file for the EICAR check (cheap: these are
    bounded by BATCH_MAX_UNCOMPRESSED_MB already) rather than only a 2KB
    header slice, and hands clamscan/clamdscan the path directly instead of
    piping bytes over stdin."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return
    if EICAR_SIGNATURE in data:
        raise UnsafeUploadContentError(
            "This file was flagged by antivirus signature scanning (EICAR test file) and cannot be uploaded."
        )
    if not _clamav_enabled():
        return
    binary = _find_clamav_binary()
    if not binary:
        logger.warning(
            "ENABLE_CLAMAV_SCAN=true but no clamscan/clamdscan binary found on PATH — "
            "falling back to EICAR-signature-only detection for %r.", filename or path,
        )
        return
    try:
        proc = subprocess.run([binary, "--no-summary", path], capture_output=True, timeout=30)
    except Exception as exc:
        logger.warning("ClamAV scan failed to run for %r (%s: %s) — allowing the upload through.",
                        filename or path, type(exc).__name__, exc)
        return
    if proc.returncode == 1:
        raise UnsafeUploadContentError(
            "This file was flagged by antivirus scanning and cannot be uploaded."
        )
    if proc.returncode not in (0, 1):
        logger.warning("ClamAV scan errored for %r (exit %s): %s — allowing the upload through.",
                        filename or path, proc.returncode, (proc.stderr or b"").decode("utf-8", "replace")[:500])
