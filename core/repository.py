"""
Connection factory + domain-aware router for core/database.py (Wave 1 Packet
1.1, ADR-039/049).

What this module IS: a seam that consolidates every raw `aiosqlite.connect`/
`sqlite3.connect` call in core/database.py behind one factory, and routes
each call by a small set of logical domains (DatabaseDomain) so a future
packet can move ONE domain to PostgreSQL (e.g. IDENTITY) while the others
stay on SQLite in the same running process — matching ADR-039's staged,
by-domain migration design.

What this module is NOT: a SQL-dialect abstraction. It hands back a raw
aiosqlite/sqlite3 connection; nothing here translates SQLite's `?`
placeholders, `PRAGMA` statements, `executescript`, `lastrowid`, or the
JSON1 `json_extract`/`json_patch` functions core/database.py and
core/knowledge_graph/graph.py rely on into a PostgreSQL-compatible form.
That translation is Packet 1.4's job (operation-level repository
implementations per domain), once a real second backend exists. See
docs/DECISIONS.md ADR-049 for the full reasoning, including why an earlier
draft of this design was sent back for conflating the two.
"""
from abc import ABC, abstractmethod
from enum import Enum


class DatabaseDomain(Enum):
    """The logical groupings ADR-039's staged migration moves one at a time.
    Assignment reflects what actually exists in core/database.py today, not
    a forced mapping onto ADR-039's aspirational stage names — there are no
    functions yet for ADR-039's stage-3 ("release assessments/assurance
    state") or stage-4 ("test cases/versions/reviews") domains; that data
    currently lives in core/project_config.py, core/release_whats_new.py,
    and KB JSON files, not here."""
    IDENTITY = "identity"      # users, projects, organizations — ADR-039 stage 1
    JOBS = "jobs"               # job_history — ADR-039 stage 2
    AUTOMATION = "automation"   # webhooks, execution runs/steps, automation suites,
                                 # executable test definitions, execution records — ADR-039 stage 5
    KNOWLEDGE = "knowledge"     # chat sessions, knowledge sources/ingestion,
                                 # KB/test-case index, telemetry — ADR-039 stage 6
    SYSTEM = "system"           # schema bootstrap, cross-cutting stats — no ADR-039 stage,
                                 # migrates last


class ConnectionProvider(ABC):
    """One backend's connection factory. Two methods because core/database.py
    has two real callers: async functions (aiosqlite) and the sync
    KB-index path (_kb_sync_conn, sqlite3)."""

    @abstractmethod
    def connection(self):
        """Async context manager yielding an aiosqlite-compatible connection."""

    @abstractmethod
    def connection_sync(self):
        """Sync connection to the same physical database, for the
        sqlite3-based KB-index path."""


class SQLiteConnectionProvider(ConnectionProvider):
    """Today's (and, for every domain, currently the only) backend.

    DB_PATH is resolved via a deferred `import core.database` inside each
    method body, read fresh on every call — never captured at import time.
    This is the same late-binding pattern core/knowledge_graph/graph.py's
    _conn() already uses, and it's load-bearing: tests/test_webhook_security.py
    and tests/test_project_isolation.py both do
    `monkeypatch.setattr(core.database, "DB_PATH", tmp_path)` to redirect
    every DB call to an isolated temp file. Caching DB_PATH here (e.g. in
    __init__) would silently break that isolation and start hitting the
    real data/portal.db from tests.
    """

    def connection(self):
        import aiosqlite
        import core.database as _db
        return aiosqlite.connect(_db.DB_PATH)

    def connection_sync(self):
        import sqlite3
        import core.database as _db
        return sqlite3.connect(str(_db.DB_PATH))


class RepositoryRouter:
    """Resolves which backend serves a given domain. Today every domain
    resolves to SQLite; this is the seam a later packet uses to move
    IDENTITY to PostgreSQL while JOBS/AUTOMATION/KNOWLEDGE stay on SQLite in
    the same process — without this class needing to change shape, only its
    mapping (core/settings.py's database_backend_map).

    Backend selection is looked up live on every call via
    core.settings.settings, not cached at construction — so a per-domain
    override (a test monkeypatching the map, or a future config reload)
    takes effect immediately without re-instantiating the router. The
    provider instances themselves ARE safely cached (_PROVIDERS below):
    SQLiteConnectionProvider holds no state of its own, only DB_PATH lookups
    need to stay fresh, and those already happen per-call inside the
    provider (see its docstring).
    """

    _PROVIDERS = {"sqlite": SQLiteConnectionProvider()}
    # "postgres": ... added once a later packet actually implements it —
    # deliberately absent until then, not a placeholder stub, so a
    # misconfigured DATABASE_BACKEND_* value fails loudly (see
    # core/settings.py's load-time validation) rather than resolving to
    # something silently wrong.

    def _provider_for(self, domain: DatabaseDomain) -> ConnectionProvider:
        from core.settings import settings
        backend = settings.database_backend_map[domain.value]
        try:
            return self._PROVIDERS[backend]
        except KeyError:
            raise NotImplementedError(
                f"database backend {backend!r} for domain {domain.value!r} is not implemented yet"
            )

    def connection(self, domain: DatabaseDomain):
        return self._provider_for(domain).connection()

    def connection_sync(self, domain: DatabaseDomain):
        return self._provider_for(domain).connection_sync()


router = RepositoryRouter()
