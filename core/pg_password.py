"""SEC-003 (2026-11-24): every Postgres DSN builder used to fall back to the
literal string that's also committed in .env.example and .env — so a
deployment that forgot to set POSTGRES_PASSWORD got a known, guessable
password instead of a loud failure. Shared by every DSN builder
(core/repository.py, core/job_queue.py, core/assurance_engine.py,
core/evidence_service.py, scripts/migrate_identity_to_postgres.py) instead
of each repeating the same raise.
"""
import os
from urllib.parse import quote


def require_postgres_password() -> str:
    password = os.environ.get("POSTGRES_PASSWORD", "").strip()
    if not password:
        raise RuntimeError(
            "POSTGRES_PASSWORD is not set. Refusing to fall back to the insecure "
            "default documented in .env.example — set POSTGRES_PASSWORD in .env "
            "(or the environment) before connecting to PostgreSQL."
        )
    return password


def postgres_dsn() -> str:
    """Build an asyncpg DSN from raw environment values at connection time."""
    user = quote(os.environ.get("POSTGRES_USER", "oracle"), safe="")
    password = quote(require_postgres_password(), safe="")
    database = quote(os.environ.get("POSTGRES_DB", "portal"), safe="")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5432")
    return f"postgresql://{user}:{password}@{host}:{port}/{database}"


def postgres_connect_timeout() -> float:
    return float(os.environ.get("POSTGRES_CONNECT_TIMEOUT", "10"))
