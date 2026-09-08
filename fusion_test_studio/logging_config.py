"""Self-contained structured JSON logging for fusion_test_studio.

Deliberately does NOT import core.logging_config -- this module is
intentionally isolated from the main portal (see README.md: no imports from
the Oracle AI Portal). The line shape (ts/level/logger/msg + structured
extras) mirrors core.logging_config's production JSON format exactly, so the
same log-aggregator tooling (ELK/CloudWatch/Datadog) parses both without a
special case -- it's just never wired to the main portal's own logger
instance.

Usage:
    from .logging_config import log
    log.info("execute_finished", run_id=run_id, case_id=case_id, status=status)
    log.exception("execute_failed", run_id=run_id)   # inside an except block
"""
import json
import logging
import os
import sys


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, datefmt="%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, val in getattr(record, "extra_fields", {}).items():
            payload[key] = val
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


_LOGGER = logging.getLogger("fusion_test_studio")
if not _LOGGER.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(_JsonFormatter())
    _LOGGER.addHandler(_handler)
    _LOGGER.setLevel(os.environ.get("FUSION_STUDIO_LOG_LEVEL", "INFO").upper())
    _LOGGER.propagate = False


class _StructuredLogger:
    def _emit(self, level: int, msg: str, exc_info: bool = False, **fields):
        _LOGGER.log(level, msg, exc_info=exc_info, extra={"extra_fields": fields})

    def info(self, msg: str, **fields):
        self._emit(logging.INFO, msg, **fields)

    def warning(self, msg: str, **fields):
        self._emit(logging.WARNING, msg, **fields)

    def error(self, msg: str, **fields):
        self._emit(logging.ERROR, msg, **fields)

    def exception(self, msg: str, **fields):
        self._emit(logging.ERROR, msg, exc_info=True, **fields)


log = _StructuredLogger()
