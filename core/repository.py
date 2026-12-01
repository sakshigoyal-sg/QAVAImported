"""
Connection factory + domain-aware router for core/database.py (Wave 1 Packet
1.1, ADR-039/049).

What this module IS: a seam that consolidates every raw `aiosqlite.connect`/
`sqlite3.connect` call in core/database.py behind one factory, and routes
each call by a small set of logical domains (DatabaseDomain) so a future
packet can move ONE domain to PostgreSQL (e.g. IDENTITY) while the others
stay on SQLite in the same running process — matching ADR-039's staged,
by-domain migration design.

What this module is NOT, for SQLiteConnectionProvider: a SQL-dialect
abstraction by itself. It hands back a raw aiosqlite/sqlite3 connection.

Packet 1.4 (ADR-055) adds PostgresConnectionProvider for the IDENTITY
domain — the real dialect translation ADR-049 flagged as deferred. Rather
than rewriting core/database.py's 15 IDENTITY-domain functions to speak
asyncpg natively (per-function SQL rewrites, `?` -> `$1`, `lastrowid` ->
`RETURNING id`, a different cursor API), this packet isolates ALL of that
translation into one thin compatibility shim (_PGConn/_PGExecuteResult/
_PGCursor below) that mimics aiosqlite's exact call shape: `.row_factory`
(accepted, no-op — asyncpg's Record already supports dict()/[] access like
aiosqlite.Row), `await conn.execute(sql, params)`, `async with
conn.execute(...) as cur:`, `cur.lastrowid`, `await conn.commit()` (no-op —
asyncpg autocommits outside an explicit transaction() block). Every one of
the 15 IDENTITY functions in core/database.py is therefore byte-for-byte
unchanged by this packet — the only diff is that DATABASE_BACKEND_IDENTITY
can now legally be "postgres" instead of raising NotImplementedError.

This was a deliberate trade: a generic shim is a single place where a
dialect-translation bug can hide, versus 15 places. tests/live/
test_identity_postgres_shim.py exercises the shim directly (placeholder
translation, RETURNING-id capture, SELECT/UPDATE/UPSERT, dict(row)) against
a real local PostgreSQL instance; tests/live/test_identity_cutover_postgres.py
then exercises the actual core/database.py IDENTITY functions with the
backend flipped, proving the shim holds up under real call patterns, not
just synthetic ones. See ADR-055 for the full design record.
"""
import itertools
import os
import re
from abc import ABC, abstractmethod
from enum import Enum
from urllib.parse import quote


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
    GOVERNANCE = "governance"   # audit_log — Wave 2 Packet 2.4 (ADR-061). Added so
                                 # core/audit.py could stop bypassing this router entirely
                                 # (it previously opened its own raw sqlite3/aiosqlite
                                 # connections against DB_PATH). Defaults to sqlite like
                                 # every other domain; a future Postgres cutover for this
                                 # domain is explicitly deferred, not started here.
                                 # NOTE: the audit_log table's schema/triggers are created
                                 # via the SYSTEM domain in init_db() (same file as every
                                 # other table), while reads/writes go through GOVERNANCE —
                                 # this only works because both currently resolve to the
                                 # same physical SQLite file (same pattern KNOWLEDGE's
                                 # kb_tc_index already relies on). If GOVERNANCE is ever
                                 # cut over to Postgres before SYSTEM/schema creation moves
                                 # too, the DDL would need to move with it.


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


# Either a single-quoted string literal (kept verbatim) or a bare `?`.
_QMARK_RE = re.compile(r"'(?:[^']|'')*'|\?")


def _translate_placeholders(sql: str) -> str:
    """SQLite `?` -> Postgres `$1, $2, ...` in positional order. Placeholder-aware:
    a `?` inside a single-quoted string literal (e.g. `WHERE note LIKE '%why?%'`)
    is data, not a parameter, and is left alone — the original blind substitution
    would have renumbered it and shifted every later parameter."""
    counter = itertools.count(1)
    return _QMARK_RE.sub(lambda m: m.group(0) if m.group(0) != "?" else f"${next(counter)}", sql)


_INSERT_OR_RE = re.compile(r"^\s*INSERT\s+OR\s+(IGNORE|REPLACE)\s+INTO\b", re.IGNORECASE)


def _translate_insert_or(sql: str) -> str:
    """`INSERT OR IGNORE INTO ...` is SQLite-only syntax (a syntax error on
    PostgreSQL); the equivalent is a trailing `ON CONFLICT DO NOTHING`. `INSERT OR
    REPLACE` has no generic translation (the conflict target is needed), so it
    fails loudly here instead of sending invalid SQL to the server."""
    m = _INSERT_OR_RE.match(sql)
    if not m:
        return sql
    if m.group(1).upper() == "REPLACE":
        raise NotImplementedError(
            "INSERT OR REPLACE has no generic PostgreSQL translation — "
            "write an explicit INSERT ... ON CONFLICT (...) DO UPDATE"
        )
    rest = _INSERT_OR_RE.sub("INSERT INTO", sql, count=1).rstrip().rstrip(";")
    if "ON CONFLICT" not in rest.upper():
        rest += " ON CONFLICT DO NOTHING"
    return rest


_STRING_LITERAL_RE = re.compile(r"'(?:[^']|'')*'")
_RETURNING_RE = re.compile(r"\bRETURNING\b", re.IGNORECASE)
_ROW_RETURNING_PREFIXES = ("SELECT", "WITH", "VALUES", "SHOW", "EXPLAIN", "TABLE")


def _returns_rows(sql: str) -> bool:
    """True for statements whose result rows the caller reads: a query
    (SELECT / WITH ... / VALUES ...) or any write carrying its own RETURNING
    clause. The old check only recognised a leading SELECT, so a CTE query or
    `UPDATE ... RETURNING *` came back as an empty cursor."""
    s = sql.lstrip().upper()
    if s.startswith(_ROW_RETURNING_PREFIXES):
        return True
    # look for RETURNING outside string literals ("... SET note='returning customer'")
    return bool(_RETURNING_RE.search(_STRING_LITERAL_RE.sub("''", sql)))


def _needs_returning_id(sql: str) -> bool:
    """True for a plain INSERT with no RETURNING clause of its own — the
    shape every IDENTITY INSERT uses today (including the api_keys upsert's
    `ON CONFLICT ... DO UPDATE`, which RETURNING id also works correctly
    against). Appending RETURNING id even when a caller doesn't read
    `.lastrowid` is harmless: it doesn't change what gets written, only what
    the shim additionally fetches back."""
    s = sql.strip().upper()
    return s.startswith("INSERT") and "RETURNING" not in s


def _parse_rowcount(status: str) -> int:
    """asyncpg's Connection.execute() returns a command-status string like
    'UPDATE 3' or 'DELETE 1' — last whitespace-separated token is the count.
    None of the 15 IDENTITY functions currently read `.rowcount`; this exists
    for shim completeness/defensiveness, not because a caller needs it."""
    try:
        return int(status.strip().rsplit(" ", 1)[-1])
    except (ValueError, IndexError):
        return 0


class _PGCursor:
    """aiosqlite.Cursor-compatible read surface over an already-fetched
    result set (asyncpg has no server-side cursor concept our callers need —
    every IDENTITY query is small enough to fetch eagerly)."""

    def __init__(self, records, lastrowid=None, rowcount: int = 0):
        self._records = records
        self._idx = 0
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    async def fetchone(self):
        if self._idx >= len(self._records):
            return None
        row = self._records[self._idx]
        self._idx += 1
        return row

    async def fetchall(self):
        rows = self._records[self._idx:]
        self._idx = len(self._records)
        return rows

    def __aiter__(self):
        return self

    async def __anext__(self):
        row = await self.fetchone()
        if row is None:
            raise StopAsyncIteration
        return row


class _PGExecuteResult:
    """Dual awaitable + async-context-manager, matching aiosqlite's
    `Connection.execute()` return shape exactly: callers use either
    `cur = await conn.execute(...)` or `async with conn.execute(...) as cur:`
    — both patterns appear across the 15 IDENTITY functions, so `execute()`
    itself must stay a plain (non-async) method returning this wrapper,
    not an `async def`."""

    def __init__(self, coro):
        self._coro = coro

    def __await__(self):
        return self._coro.__await__()

    async def __aenter__(self):
        self._cursor = await self._coro
        return self._cursor

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _PGConn:
    """aiosqlite.Connection-compatible shim over one asyncpg connection.
    See this module's docstring and ADR-055 for why this exists instead of
    per-function rewrites."""

    def __init__(self, asyncpg_conn):
        self._conn = asyncpg_conn
        self.row_factory = None  # accepted, ignored — see module docstring

    def execute(self, sql, params=()):
        return _PGExecuteResult(self._execute(sql, params))

    async def _execute(self, sql, params) -> _PGCursor:
        params = tuple(params) if params else ()
        pg_sql = _translate_placeholders(_translate_insert_or(sql))
        if _needs_returning_id(pg_sql):
            pg_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"
            row = await self._conn.fetchrow(pg_sql, *params)
            return _PGCursor([], lastrowid=(row["id"] if row is not None else None),
                             rowcount=1 if row is not None else 0)
        if _returns_rows(pg_sql):
            records = await self._conn.fetch(pg_sql, *params)
            return _PGCursor(records, rowcount=len(records))
        status = await self._conn.execute(pg_sql, *params)
        return _PGCursor([], rowcount=_parse_rowcount(status))

    async def commit(self):
        return None  # asyncpg autocommits outside an explicit transaction() block

    async def rollback(self):
        # Same reason as commit(): every statement is already its own transaction,
        # so there is nothing to undo — but callers written against aiosqlite call
        # this from their error paths, where an AttributeError would replace the
        # real exception.
        return None


class _PGConnCtx:
    """Async context manager matching `aiosqlite.connect(...)`'s return
    shape: `async with _repo.connection(DatabaseDomain.IDENTITY) as conn:`."""

    def __init__(self, dsn: str):
        self._dsn = dsn
        self._raw = None

    async def __aenter__(self) -> _PGConn:
        import asyncpg
        # asyncpg's own default connect timeout is 60 s: with PostgreSQL down, every
        # IDENTITY call (including the user lookup on each authenticated request)
        # hung for a full minute before failing. Fail fast instead.
        timeout = float(os.environ.get("POSTGRES_CONNECT_TIMEOUT", "10"))
        self._raw = await asyncpg.connect(dsn=self._dsn, timeout=timeout)
        return _PGConn(self._raw)

    async def __aexit__(self, exc_type, exc, tb):
        if self._raw is not None:
            await self._raw.close()
        return False


class PostgresConnectionProvider(ConnectionProvider):
    """Wave 1 Packet 1.4 (ADR-055). Serves the IDENTITY domain only — no
    other domain has a PostgreSQL-compatible SQL path yet. DSN is read from
    the same POSTGRES_* env vars scripts/migrate_identity_to_postgres.py
    already uses (matches docker-compose.yml's postgres service defaults),
    read fresh on every connection() call rather than cached, mirroring
    SQLiteConnectionProvider's late-binding rationale — a test can
    monkeypatch these env vars per-test the same way.
    """

    def _dsn(self) -> str:
        # user / password / db are percent-encoded: a password containing @ / : # or %
        # otherwise produced a DSN that parsed into the wrong host or failed outright.
        from core.pg_password import require_postgres_password
        return (
            f"postgresql://{quote(os.environ.get('POSTGRES_USER', 'oracle'), safe='')}:"
            f"{quote(require_postgres_password(), safe='')}@"
            f"{os.environ.get('POSTGRES_HOST', 'localhost')}:"
            f"{os.environ.get('POSTGRES_PORT', '5432')}/"
            f"{quote(os.environ.get('POSTGRES_DB', 'portal'), safe='')}"
        )

    def connection(self):
        return _PGConnCtx(self._dsn())

    def connection_sync(self):
        raise NotImplementedError(
            "PostgresConnectionProvider has no sync path — only the "
            "KNOWLEDGE domain's _kb_sync_conn() needs connection_sync(), "
            "and KNOWLEDGE stays on SQLite (not migrated by Packet 1.4)."
        )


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

    _PROVIDERS = {
        "sqlite": SQLiteConnectionProvider(),
        "postgres": PostgresConnectionProvider(),  # Packet 1.4 (ADR-055) — IDENTITY domain only
    }

    def _provider_for(self, domain: DatabaseDomain) -> ConnectionProvider:
        from core.settings import settings
        backend = settings.database_backend_map[domain.value]
        try:
            return self._PROVIDERS[backend]
        except KeyError as _err:
            raise NotImplementedError(
                f"database backend {backend!r} for domain {domain.value!r} is not implemented yet"
            ) from _err

    def connection(self, domain: DatabaseDomain):
        return self._provider_for(domain).connection()

    def connection_sync(self, domain: DatabaseDomain):
        return self._provider_for(domain).connection_sync()


router = RepositoryRouter()
