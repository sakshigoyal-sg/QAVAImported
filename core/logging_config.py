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
import logging.handlers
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

# G2-16 (PII-aware logging, 2026-11-22): an email address landing in a free-text log
# line (an exception message, a provider error body, an f-string someone forgot to
# scrub) rather than a structured field. core/pseudonym.py already keeps emails out of
# audit_log/security_events rows at write time; this is the same intent applied to the
# general application log, which has no structured-field boundary to enforce at. The
# local part is masked, not the whole address, so a log reader can still tell two
# different accounts apart (useful for debugging) without the full address being
# recoverable from the log file.
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def _mask_email(m: "re.Match[str]") -> str:
    return f"{m.group(1)}***{m.group(2)}"


def _redact_text(text: str) -> str:
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    text = _EMAIL_RE.sub(_mask_email, text)
    # G2-16 broadened (2026-11-23): SSN and Luhn-valid card numbers, same
    # high-confidence-only shapes core/data_minimization.py uses for the
    # separate customer-content-to-LLM path — deliberately NOT phone numbers
    # or generic numeric ids here either, for the same reason: they collide
    # with Oracle's own PO/item/assignment-number formats and would make this
    # redaction destroy legitimate log content far more often than it catches
    # real PII. redact_general_log_text() does the actual work so this stays
    # a thin, reusable entry point other call sites (not just this module's
    # own formatters) could use without importing core.data_minimization.
    text = redact_general_log_text(text)
    return _AUTH_HEADER_RE.sub(r"\1\2 [REDACTED]", _API_KEY_RE.sub("[REDACTED]", text))


def redact_general_log_text(text: str) -> str:
    """G2-16: SSN/card redaction for free-text log lines, split out from
    _redact_text so it's importable without pulling in the rest of this
    module's logging-handler setup. Reuses core.data_minimization's
    high-confidence-only SSN/Luhn-card detection (never phone numbers or
    generic numeric ids — see that module's own docstring for why)."""
    from core.data_minimization import _SSN_RE, _redact_cards
    text = _SSN_RE.sub("[REDACTED_SSN]", text)
    text, _ = _redact_cards(text)
    return text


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


# ── Rotating file handler (OPS-009) ────────────────────────────────────────────

def _env_int(name: str, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


class _PrivateRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """RotatingFileHandler whose live file and every rotated backup are 0600.
    Logs carry user emails and request detail; the default umask left them 0644."""

    def _open(self):
        stream = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return stream


def build_file_handler(path: str) -> logging.Handler:
    """Size-based rotation: LOG_MAX_MB (default 50) per file, LOG_BACKUP_COUNT
    (default 10) rotated files kept as <path>.1 … <path>.N. One process per file:
    two processes rotating the same file lose lines, so the Studio worker uses its
    own LOG_FILE (see start_studio_worker.sh)."""
    max_mb = _env_int("LOG_MAX_MB", 50, minimum=1)
    backups = _env_int("LOG_BACKUP_COUNT", 10, minimum=1)
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    return _PrivateRotatingFileHandler(
        path, maxBytes=max_mb * 1024 * 1024, backupCount=backups, encoding="utf-8",
    )


# ── Public configuration function ─────────────────────────────────────────────

def configure_logging(level: str | None = None) -> None:
    """
    Configure root logger.

    - production  → JSON
    - development → plain text

    Destination: stdout by default (unchanged). When LOG_FILE is set the same
    records also go to that file through a size-rotating handler (LOG_MAX_MB,
    LOG_BACKUP_COUNT); LOG_STDOUT=false then drops the stdout copy so a shell
    redirect of stdout does not grow a second, unrotated copy. start_server.sh
    sets both.
    """
    env   = os.environ.get("ENV", "development").lower()
    level = level or os.environ.get("LOG_LEVEL", "INFO").upper()

    root = logging.getLogger()
    root.setLevel(level)

    # Remove any handlers added by basicConfig / uvicorn
    for old in list(root.handlers):
        root.removeHandler(old)
        if isinstance(old, logging.handlers.RotatingFileHandler):
            old.close()

    formatter: logging.Formatter
    if env == "production":
        formatter = _JsonFormatter()
    else:
        formatter = _DevFormatter(_DEV_FORMAT, datefmt=_DEV_DATE)

    log_file = os.environ.get("LOG_FILE", "").strip()
    file_handler = None
    file_error = ""
    if log_file:
        try:
            file_handler = build_file_handler(log_file)
        except OSError as exc:   # unwritable path: keep logging to stdout, say why
            file_error = "%s: %s" % (type(exc).__name__, exc)

    stdout_wanted = os.environ.get("LOG_STDOUT", "true").strip().lower() not in ("0", "false", "no")
    if stdout_wanted or file_handler is None:
        handler = logging.StreamHandler()
        handler.setLevel(level)
        handler.setFormatter(formatter)
        root.addHandler(handler)
    if file_handler is not None:
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    # Quieten noisy third-party loggers
    for noisy in ("httpcore", "httpx", "uvicorn.access", "multipart"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    log = logging.getLogger(__name__)
    if file_error:
        log.error("LOG_FILE=%s could not be opened (%s); logging to stdout only", log_file, file_error)
    log.info(
        "Logging configured: env=%s level=%s format=%s file=%s",
        env,
        level,
        "json" if env == "production" else "text",
        log_file if file_handler is not None else "-",
    )
