"""Capture-time redaction and host policy. Raw credentials never cross contracts."""

import re
from typing import Dict, Iterable, Optional
from urllib.parse import urlparse


SECRET_NAME_RE = re.compile(r"(password|passwd|secret|token|authorization|cookie|api.?key|session)", re.I)
SECRET_VALUE_RE = re.compile(r"(?i)(bearer\s+[a-z0-9._~+/=-]+|basic\s+[a-z0-9+/=]+)")


class SecurityPolicyError(ValueError):
    pass


def normalize_recording_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise SecurityPolicyError("Enter your Fusion test-environment URL or hostname")
    if any(char in raw for char in ("\r", "\n", "\t")):
        raise SecurityPolicyError("The Fusion URL contains invalid characters")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.hostname or not re.fullmatch(r"[A-Za-z0-9.-]+", parsed.hostname):
        raise SecurityPolicyError("Enter a valid HTTPS Fusion URL, for example https://tenant.fa.oraclecloud.com")
    if parsed.username or parsed.password:
        raise SecurityPolicyError("Do not include credentials in the Fusion URL")
    path = parsed.path or ""
    return f"https://{parsed.hostname}{(':' + str(parsed.port)) if parsed.port else ''}{path}"


def validate_recording_url(url: str, allowed_hosts: Iterable[str]) -> str:
    parsed = urlparse(normalize_recording_url(url))
    hosts = {host.casefold().strip(".") for host in allowed_hosts}
    if parsed.scheme != "https" or not parsed.hostname:
        raise SecurityPolicyError("recording requires an absolute HTTPS URL")
    if parsed.username or parsed.password or parsed.hostname.casefold().strip(".") not in hosts:
        raise SecurityPolicyError("recording host is not authorized")
    return parsed.hostname.casefold()


def classify_value(
    field_name: str, value: Optional[str], declared_secret_ref: Optional[str] = None
) -> Dict[str, Optional[str]]:
    if declared_secret_ref:
        return {"classification": "SECRET_REFERENCE", "reference": declared_secret_ref, "value": None}
    text = "" if value is None else str(value)
    if SECRET_NAME_RE.search(field_name) or SECRET_VALUE_RE.search(text):
        return {"classification": "SENSITIVE_REDACTED", "reference": None, "value": None}
    return {"classification": "CONSTANT", "reference": None, "value": text}


def sanitize_attributes(attributes: Dict[str, str]) -> Dict[str, str]:
    safe: Dict[str, str] = {}
    for key, value in attributes.items():
        if SECRET_NAME_RE.search(key) or SECRET_VALUE_RE.search(str(value)):
            continue
        if len(key) <= 100 and len(str(value)) <= 500:
            safe[str(key)] = str(value)
    return safe
