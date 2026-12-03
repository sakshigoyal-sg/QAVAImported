"""SEC-003 (2026-11-24): every Postgres DSN builder used to fall back to the
same literal password documented in .env.example when POSTGRES_PASSWORD was
unset. Proves the shared guard refuses that silently, and that every real
DSN builder actually calls it (not just a copy that happens to agree today)."""
from urllib.parse import unquote, urlsplit

import pytest

from core.pg_password import require_postgres_password


def test_refuses_when_unset(monkeypatch):
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD is not set"):
        require_postgres_password()


def test_refuses_when_blank(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "   ")
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD is not set"):
        require_postgres_password()


def test_returns_the_value_when_set(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "s3cret")
    assert require_postgres_password() == "s3cret"


@pytest.mark.parametrize("module_name, attr", [
    ("core.job_queue", "_dsn"),
    ("core.assurance_engine", "_dsn"),
    ("core.evidence_service", "_dsn"),
])
def test_dsn_builder_refuses_without_a_password(monkeypatch, module_name, attr):
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    import importlib
    mod = importlib.import_module(module_name)
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD is not set"):
        getattr(mod, attr)()


def test_postgres_connection_provider_dsn_refuses_without_a_password(monkeypatch):
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    from core.repository import PostgresConnectionProvider
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD is not set"):
        PostgresConnectionProvider()._dsn()


def test_no_source_file_still_hardcodes_the_old_default():
    # Regression guard: the fallback must stay gone from every real DSN
    # builder, not just the shared helper.
    import pathlib
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    offenders = []
    for rel in (
        "core/repository.py",
        "core/job_queue.py",
        "core/assurance_engine.py",
        "core/evidence_service.py",
        "scripts/migrate_identity_to_postgres.py",
    ):
        text = (repo_root / rel).read_text()
        if "POSTGRES_PASSWORD', 'oracledev'" in text or 'POSTGRES_PASSWORD", "oracledev"' in text:
            offenders.append(rel)
    assert offenders == [], f"hardcoded Postgres password fallback still present in: {offenders}"


def test_shared_dsn_round_trips_reserved_characters(monkeypatch):
    from core.pg_password import postgres_dsn

    monkeypatch.setenv("POSTGRES_USER", "user@host")
    monkeypatch.setenv("POSTGRES_PASSWORD", "fake@pw:/#%")
    monkeypatch.setenv("POSTGRES_DB", "test db")
    monkeypatch.setenv("POSTGRES_HOST", "localhost")
    monkeypatch.setenv("POSTGRES_PORT", "5433")
    parts = urlsplit(postgres_dsn())
    assert (parts.hostname, parts.port) == ("localhost", 5433)
    assert unquote(parts.username) == "user@host"
    assert unquote(parts.password) == "fake@pw:/#%"
    assert unquote(parts.path) == "/test db"
