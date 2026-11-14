"""OPS-009: app.log (and the Studio worker's own log) must rotate by size
instead of growing forever. Exercises core.logging_config.configure_logging()
against a temp file — never the real app.log or watchdog.log.
"""
import importlib
import logging
import logging.handlers
import os

import pytest

import core.logging_config as logging_config


@pytest.fixture(autouse=True)
def _clean_root_logger():
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    yield
    for h in list(root.handlers):
        root.removeHandler(h)
        if isinstance(h, logging.handlers.RotatingFileHandler):
            h.close()
    for h in saved_handlers:
        root.addHandler(h)
    root.setLevel(saved_level)


def test_build_file_handler_defaults(monkeypatch, tmp_path):
    monkeypatch.delenv("LOG_MAX_MB", raising=False)
    monkeypatch.delenv("LOG_BACKUP_COUNT", raising=False)
    path = tmp_path / "app.log"
    h = logging_config.build_file_handler(str(path))
    try:
        assert isinstance(h, logging.handlers.RotatingFileHandler)
        assert h.maxBytes == 50 * 1024 * 1024
        assert h.backupCount == 10
    finally:
        h.close()


def test_build_file_handler_reads_env_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_MAX_MB", "5")
    monkeypatch.setenv("LOG_BACKUP_COUNT", "3")
    path = tmp_path / "app.log"
    h = logging_config.build_file_handler(str(path))
    try:
        assert h.maxBytes == 5 * 1024 * 1024
        assert h.backupCount == 3
    finally:
        h.close()


def test_build_file_handler_invalid_env_falls_back_to_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_MAX_MB", "not-a-number")
    path = tmp_path / "app.log"
    h = logging_config.build_file_handler(str(path))
    try:
        assert h.maxBytes == 50 * 1024 * 1024
    finally:
        h.close()


def test_log_file_is_created_0600(monkeypatch, tmp_path):
    log_path = tmp_path / "app.log"
    monkeypatch.setenv("LOG_FILE", str(log_path))
    monkeypatch.setenv("ENV", "development")
    logging_config.configure_logging()
    logging.getLogger("x").info("hello")
    assert log_path.exists()
    assert oct(log_path.stat().st_mode)[-3:] == "600"


def test_rotation_actually_rolls_over(monkeypatch, tmp_path):
    log_path = tmp_path / "app.log"
    monkeypatch.setenv("LOG_FILE", str(log_path))
    monkeypatch.setenv("LOG_MAX_MB", "1")   # smallest accepted value: 1 MB
    monkeypatch.setenv("LOG_BACKUP_COUNT", "2")
    monkeypatch.setenv("ENV", "development")
    logging_config.configure_logging()
    logger = logging.getLogger("rotation-test")
    big_line = "x" * 10000
    for _ in range(200):   # ~2 MB total, over the 1 MB cap
        logger.info(big_line)
    assert log_path.exists()
    assert (tmp_path / "app.log.1").exists()
    # never more than backupCount rotated files
    assert not (tmp_path / "app.log.3").exists()


def test_log_stdout_false_drops_stream_handler(monkeypatch, tmp_path):
    log_path = tmp_path / "app.log"
    monkeypatch.setenv("LOG_FILE", str(log_path))
    monkeypatch.setenv("LOG_STDOUT", "false")
    monkeypatch.setenv("ENV", "development")
    logging_config.configure_logging()
    root = logging.getLogger()
    kinds = [type(h) for h in root.handlers]
    assert logging.handlers.RotatingFileHandler not in [k for k in kinds if k is logging.StreamHandler]
    assert not any(k is logging.StreamHandler for k in kinds)
    assert any(issubclass(k, logging.handlers.RotatingFileHandler) for k in kinds)


def test_no_log_file_keeps_stdout_only_behavior(monkeypatch):
    monkeypatch.delenv("LOG_FILE", raising=False)
    monkeypatch.setenv("ENV", "development")
    logging_config.configure_logging()
    root = logging.getLogger()
    assert any(type(h) is logging.StreamHandler for h in root.handlers)
    assert not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers)


def test_unwritable_log_file_path_falls_back_to_stdout(monkeypatch):
    # A directory that cannot be created (parent is actually a file) makes
    # build_file_handler raise OSError; configure_logging must not crash,
    # and must keep logging to stdout.
    import tempfile
    with tempfile.NamedTemporaryFile() as f:
        bad_path = os.path.join(f.name, "app.log")  # f.name is a file, not a dir
        monkeypatch.setenv("LOG_FILE", bad_path)
        monkeypatch.setenv("ENV", "development")
        logging_config.configure_logging()   # must not raise
        root = logging.getLogger()
        assert any(type(h) is logging.StreamHandler for h in root.handlers)
