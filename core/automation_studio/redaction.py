"""Capture-time redaction and approved-host policy.

Ported from fusion_test_studio/security.py. Raw credentials never cross into a
recorder event, a stored step, a log line or a report. Values typed into a
field that looks sensitive are replaced by a secret reference placeholder the
author must bind to a project secret before the test can run.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, Optional
from urllib.parse import urlparse

SECRET_NAME_RE = re.compile(r"(password|passwd|pwd|secret|token|authorization|cookie|api.?key|session|otp|passcode)", re.I)
SECRET_VALUE_RE = re.compile(r"(?i)(bearer\s+[a-z0-9._~+/=-]+|basic\s+[a-z0-9+/=]{8,}|eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,})")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class PolicyError(ValueError):
    pass


def is_sensitive(field_hint: str, value: Optional[str] = None, input_type: str = "") -> bool:
    if (input_type or "").casefold() == "password":
        return True
    if SECRET_NAME_RE.search(field_hint or ""):
        return True
    return bool(value) and bool(SECRET_VALUE_RE.search(str(value)))


def redact_value(field_hint: str, value: Optional[str], input_type: str = "") -> Dict[str, Optional[str]]:
    if is_sensitive(field_hint, value, input_type):
        return {"classification": "SENSITIVE_REDACTED", "value": None}
    return {"classification": "CONSTANT", "value": "" if value is None else str(value)}


def sanitize_attributes(attributes: Dict[str, str]) -> Dict[str, str]:
    safe: Dict[str, str] = {}
    for k, v in (attributes or {}).items():
        k, v = str(k), str(v)
        if k == "value" or SECRET_NAME_RE.search(k) or SECRET_VALUE_RE.search(v):
            continue
        if len(k) <= 100 and len(v) <= 500:
            safe[k] = v
    return safe


def scrub_text(text: str) -> str:
    """Remove bearer tokens / JWTs from free text (error messages, logs)."""
    return SECRET_VALUE_RE.sub("[redacted]", text or "")


def normalize_base_url(url: str, allow_loopback_http: bool = False) -> str:
    raw = str(url or "").strip()
    if not raw or any(ch in raw for ch in "\r\n\t "):
        raise PolicyError("Enter a valid application URL")
    if "://" not in raw:
        raw = "https://" + raw
    p = urlparse(raw)
    host = (p.hostname or "").casefold()
    if not host or not re.fullmatch(r"[a-z0-9.:-]+", host):
        raise PolicyError("Enter a valid application URL")
    if p.username or p.password:
        raise PolicyError("Do not put credentials in the URL")
    if p.scheme != "https" and not (allow_loopback_http and p.scheme == "http" and host in LOOPBACK_HOSTS):
        raise PolicyError("The application URL must use HTTPS")
    port = f":{p.port}" if p.port else ""
    return f"{p.scheme}://{host}{port}{p.path or ''}".rstrip("/")


def host_allowed(url: str, allowed_hosts: Iterable[str]) -> bool:
    try:
        p = urlparse(url)
    except ValueError:
        return False
    host = (p.hostname or "").casefold().strip(".")
    if p.scheme not in ("https", "http") or not host:
        return False
    if p.scheme == "http" and host not in LOOPBACK_HOSTS:
        return False
    for h in allowed_hosts:
        h = str(h).casefold().strip(".")
        if host == h or (h.startswith("*.") and host.endswith(h[1:])):
            return True
    return False
