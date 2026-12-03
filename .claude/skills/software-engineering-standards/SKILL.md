---
name: software-engineering-standards
description: Use for design and review decisions in Python, JavaScript, API design, SQLite and Postgres usage, architecture documentation (C4, ADRs), observability, reliability targets and technical-debt triage in this codebase. Source-backed practices, not a generic checklist.
---

Sources read 2026-12-01 (UNREAD gaps are listed at the end). Project rules in `CLAUDE.md` win on conflict.

## Python (PEP 8, asyncio docs)
- Minimal `try` blocks, never bare `except:`; either every return gives a value or none. https://peps.python.org/pep-0008/
- Never run blocking or CPU code directly in a coroutine; offload (`loop.run_in_executor()` is what the cited page names; `asyncio.to_thread` is its convenience wrapper, documented elsewhere). Await tasks or retrieve their results: an unretrieved exception is only logged at garbage collection ("Task exception was never retrieved"). Test with asyncio debug mode (slow callbacks over 100 ms, never-awaited coroutines). https://docs.python.org/3/library/asyncio-dev.html
- QAVA: ruff enforces async-blocking `open()`; house style keeps `typing.Optional/List/Dict`.

## JavaScript (MDN promises)
- Return the promise inside `.then`, one `.catch` at the end, independent awaits through `Promise.all`; the Promise constructor only to wrap callback APIs. https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Using_promises

## API design
- Pagination from day one: optional `page_size` with default and max, opaque `next_page_token`, tokens never grant authorisation (re-check per request). https://google.aip.dev/158
- Plural nouns, PUT idempotent, long operations answer 202, choose and document a versioning strategy. https://learn.microsoft.com/en-us/azure/architecture/best-practices/api-design
- OpenAPI: unique `operationId`, reuse via `components`, declare `securitySchemes` and a default `security`. https://spec.openapis.org/oas/latest.html
- QAVA: request bodies are Pydantic models (`_validated_body`); new routes go in the authz matrix.

## Databases
- SQLite: set `foreign_keys` explicitly on every connection, outside any transaction (the pragma is a no-op inside one; the OFF default is documented "as of 3.6.19" and may change, so do not rely on it), `busy_timeout`, WAL (one writer; long readers stall checkpoints), keep the `-wal` file with the database when copying or moving it (`-shm` is a wal-index recreated by SQLite), `user_version` is an application-defined integer SQLite does not use (using it as the schema version is a QAVA convention, not stated on the page), verify a pragma took effect. https://www.sqlite.org/wal.html ; https://www.sqlite.org/pragma.html
- Postgres: Read Committed re-evaluates rows after concurrent updates; use `FOR UPDATE` or Serializable for multi-row invariants and retry the whole transaction on SQLSTATE 40001; include only what integrity needs in one transaction and avoid idle-in-transaction connections; `LIKE '%x'` cannot use a B-tree (only start-anchored patterns can; in a non-C locale `LIKE 'x%'` needs a `text_pattern_ops` operator class). https://www.postgresql.org/docs/current/transaction-iso.html ; https://www.postgresql.org/docs/current/indexes-types.html
- Connection budgets (demonstrated in `core/postgres_bootstrap.py`, fixed in `afc4218d`): connect and close each get an explicit bound (the same `postgres_connect_timeout()` as the IDENTITY path), never the driver default or none. Cleanup runs inside the same discipline: bound `close()`, and if close fails or is cancelled, terminate the connection so no socket outlives the request. Treat `asyncio.CancelledError` as a first-class path in `finally`/cleanup (it is a `BaseException`; `except Exception` misses it) and re-raise it after cleanup. Test with simulated default and configured timeouts and a cancellation during cleanup, never a real database.
- Row-level security caveats (owners bypass without FORCE, unique/FK checks leak) are in `security-data-governance`.

## Architecture documentation
- C4: context, container, component, code levels; notation-independent. https://c4model.com/
- ADR (Nygard): title, context, decision, status (proposed/accepted/deprecated/superseded), consequences including negative ones; short, numbered, never deleted, superseded instead. QAVA keeps them in `docs/DECISIONS.md`.

## Observability and reliability
- OpenTelemetry: span status Unset on success and Error on failure; set attributes at span creation; span links for queued work. https://opentelemetry.io/docs/concepts/signals/traces/
- Few SLOs from user-visible SLIs, percentiles not means, never 100%; an error-budget policy that freezes non-urgent releases when exhausted. https://sre.google/sre-book/service-level-objectives/ ; https://sre.google/workbook/error-budget-policy/ (QAVA has no SLOs defined yet: a target, not an implemented control.)

## Technical debt
Classify as prudent/reckless x deliberate/inadvertent; do not repay debt in rarely changed code by default. https://martinfowler.com/bliki/TechnicalDebtQuadrant.html. The CR-01..CR-29 register is the one list.

UNREAD: Postgres multicolumn/partial indexes, C4 notation rules, OpenAPI response rules, OpenTelemetry naming rules.

## QAVA architecture map (verified 2026-12-02)
- Layering: HTTP only in `app.py` and `core/api_routes/` (thin routes target; `app.py` still holds most of ~150 routes, CR-01); business logic in `core/`; persistence through `core/repository.py` per-domain routing (IDENTITY on Postgres, JOBS/AUTOMATION/KNOWLEDGE/SYSTEM on SQLite); schema steps in `core/schema/` with a regenerated snapshot test. New logic goes in `core/` behind a thin route, never into `app.py`.
- Cross-cutting chokepoints (do not bypass): `call_ai` (LLM), `resolve_scope` (tenancy), `url_safety` (outbound), `harden_workbook` (Excel), `fence` (untrusted text).
- Decisions live in `docs/DECISIONS.md` (ADR-001..099); structural debt is the CR-01..CR-29 register. Ownership: Claude owns Oracle intelligence, knowledge, benchmark and AI integration; Codex owns the structured framework architecture and code cleanup; shared decisions are logged in `docs/DECISIONS.md` and the coordination board (`CONTEXT_INDEX.md` section 5).
