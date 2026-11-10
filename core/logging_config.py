"""
Structured logging configuration for InfoBeans QAVA.

In production (ENV=production) logs are emitted as JSON, making them
machine-readable for log aggregation systems (ELK, CloudWatch, Datadog, etc.).

In development the default human-readable format is preserved.

Usage:
    from core.logging_config import configure_logging
    configure_logging()          # call once at app startup

All loggers created after this call will inherit the root configuration.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

# ── Sensitive-value redaction ──────────────────────────────────────────────────

_SENSITIVE_KEYS = frozenset({
    "api_key", "password", "secret", "token", "fernet_key",
    "notify_webhook", "oci_config", "authorization",
})
# FUSION_TEST_PASSWORD (Phase 4) needs no addition here: _redact()'s substring
# match on "password" below already covers it, same as every other *_PASSWORD-
# shaped key in this codebase.
_API_KEY_RE = re.compile(
    r"(sk-ant-api|sk-ant-|gsk_|sk-or-v1-|sk-proj-|csk-|AIza)\S+",
    re.IGNORECASE,
)
# An Authorization header embedded in a client library's error text, whatever the
# provider's key shape (same idea as app.py's _AUTH_HEADER_RE).
_AUTH_HEADER_RE = re.compile(
    r"(authorization[\"']?\s*[:=]\s*[\"']?)(bearer|basic|token)\s+[^\s\"',)}]+",
    re.IGNORECASE,
)


# A JWT (portal session / download token) quoted into a log line by mistake.
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+")


def _redact_text(text: str) -> str:
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    return _AUTH_HEADER_RE.sub(r"\1\2 [REDACTED]", _API_KEY_RE.sub("[REDACTED]", text))


def _escape_crlf(text: str) -> str:
    """VAPT-024: a CR/LF inside a logged value (email, filename, release code)
    must not start a new, forged log line in the plain-text format."""
    return text.replace("\r", "\\r").replace("\n", "\\n")


def _redact(value: Any) -> Any:
    """Recursively redact sensitive values from dicts/lists/strings."""
    if isinstance(value, dict):
        return {
            k: "***" if any(s in k.lower() for s in ("key", "token", "secret", "password", "webhook"))
            else _redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value


# ── JSON formatter ─────────────────────────────────────────────────────────────

class _JsonFormatter(logging.Formatter):
    """Emit each log record as a single JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts":       self.formatTime(record, datefmt="%Y-%m-%dT%H:%M:%S"),
            "level":    record.levelname,
            "logger":   record.name,
            "msg":      _redact(record.getMessage()),
        }

        # Structured extra fields (passed via `extra={"job_id": ...}`)
        for key in ("job_id", "user_id", "provider", "job_type"):
            val = record.__dict__.get(key)
            if val is not None:
                payload[key] = val

        if record.exc_info:
            # redacted like the message: a provider SDK's exception text routinely
            # embeds the key / Authorization header it was called with
            payload["exc"] = _redact(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False)


# ── Human-readable formatter (development) ────────────────────────────────────

_DEV_FORMAT = "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
_DEV_DATE   = "%Y-%m-%d %H:%M:%S"


class _DevFormatter(logging.Formatter):
    """The development format, with provider keys / Authorization headers masked.
    Only the JSON (production) formatter redacted before, but start_server.sh runs
    the portal in development mode and appends everything to app.log on disk."""

    def formatMessage(self, record: logging.LogRecord) -> str:
        # VAPT-024: escape CR/LF in the message text only; the traceback that
        # logging.Formatter.format() appends afterwards keeps its real newlines.
        original = record.message
        record.message = _escape_crlf(original)
        try:
            return super().formatMessage(record)
        finally:
            record.message = original

    def format(self, record: logging.LogRecord) -> str:
        return _redact_text(super().format(record))


# ── Public configuration function ─────────────────────────────────────────────

def configure_logging(level: str | None = None) -> None:
    """
    Configure root logger.

    - production  → JSON to stdout
    - development → coloured plain-text to stdout
    """
    env   = os.environ.get("ENV", "development").lower()
    level = level or os.environ.get("LOG_LEVEL", "INFO").upper()

    root = logging.getLogger()
    root.setLevel(level)

    # Remove any handlers added by basicConfig / uvicorn
    root.handlers.clear()

    handler = logging.StreamHandler()
    handler.setLevel(level)

    if env == "production":
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(_DevFormatter(_DEV_FORMAT, datefmt=_DEV_DATE))

    root.addHandler(handler)

    # Quieten noisy third-party loggers
    for noisy in ("httpcore", "httpx", "uvicorn.access", "multipart"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        "Logging configured: env=%s level=%s format=%s",
        env,
        level,
        "json" if env == "production" else "text",
    )
