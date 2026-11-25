"""Data minimisation before customer content reaches an external LLM (G1-6).

core/prompt_safety.py keeps untrusted text from acting as *instructions* (prompt
injection). This module is the separate, narrower concern G1-6 names: a
customer's uploaded document (FDD/TDD/KDD, a recorded screen's extracted
steps, a test-generation source document) can carry real PII or business data
that has no bearing on the task — an author's email signature on a Word doc,
a real customer's SSN typed into a sample record, a card number pasted into a
screenshot's extracted text — and today that text goes to whichever provider
`core.enterprise_provider` picks, verbatim.

This redacts only structurally distinctive, high-confidence patterns, not a
general PII classifier: an email address, a US SSN (strict ###-##-#### shape)
and a Luhn-valid card number. Deliberately NOT covering phone numbers or
generic numeric identifiers — Oracle Fusion content is full of legitimate
numeric codes that read exactly like a phone number (PO numbers, item
numbers, assignment numbers; see agent/memory.py's own seed knowledge for
real examples), and a naive phone regex would redact those constantly,
degrading every generated test case's data quality for no real gain. If a
real need for broader coverage shows up, extend the pattern list here rather
than guessing one in now.

Feature flag: ENABLE_DATA_MINIMIZATION (default false — same opt-in posture
as RETENTION_ENABLED and friends: this changes what an existing document's
content looks like by the time it reaches a model, which is exactly the kind
of behaviour change this codebase defaults off until the owner turns it on).
"""
from __future__ import annotations

import os
import re
from typing import Dict, Tuple

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
# Candidate card numbers: 13-19 digits, optionally grouped with spaces/dashes.
# Luhn-checked below before redaction, so an Oracle order/PO number sequence
# that happens to be the right length is left alone unless it also happens to
# be Luhn-valid (vanishingly unlikely for a sequential/date-derived id).
_CARD_CANDIDATE_RE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")


def _is_enabled() -> bool:
    return (os.environ.get("ENABLE_DATA_MINIMIZATION", "") or "").strip().lower() in ("1", "true", "yes")


def _luhn_valid(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _redact_cards(text: str) -> Tuple[str, int]:
    count = 0

    def _sub(m: "re.Match[str]") -> str:
        nonlocal count
        digits = re.sub(r"[ -]", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            count += 1
            return "[REDACTED_CARD]"
        return m.group(0)

    return _CARD_CANDIDATE_RE.sub(_sub, text), count


def minimize(text: str) -> Tuple[str, Dict[str, int]]:
    """Redact high-confidence PII from ``text``. A no-op, returning ``text``
    unchanged with an empty count dict, when ENABLE_DATA_MINIMIZATION is not
    set. Always safe to call even when text is empty/None."""
    if not text or not _is_enabled():
        return text or "", {}
    counts: Dict[str, int] = {}
    out = text
    out, n = _EMAIL_RE.subn("[REDACTED_EMAIL]", out)
    if n:
        counts["email"] = n
    out, n = _SSN_RE.subn("[REDACTED_SSN]", out)
    if n:
        counts["ssn"] = n
    out, n = _redact_cards(out)
    if n:
        counts["card"] = n
    return out, counts


def minimize_text(text: str) -> str:
    """Convenience wrapper for call sites that only want the redacted text."""
    redacted, _ = minimize(text)
    return redacted
