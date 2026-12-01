---
name: software-engineering-standards
description: Use for design and review decisions in Python, JavaScript, API design, SQLite and Postgres usage, architecture documentation (C4, ADRs), observability, reliability targets and technical-debt triage in this codebase. Source-backed practices, not a generic checklist.
---

Sources read 2026-12-01 (UNREAD gaps are listed at the end). Project rules in `CLAUDE.md` win on conflict.

## Python (PEP 8, asyncio docs)
- Minimal `try` blocks, never bare `except:`; either every return gives a value or none. https://peps.python.org/pep-0008/
- Never run blocking or CPU code directly in a coroutine; offload (`run_in_executor`, `asyncio.to_thread`). Await or gather every task or its exception is lost. Test with asyncio debug mode (slow callbacks over 100 ms, never-awaited coroutines). https://docs.python.org/3/library/asyncio-dev.html
- QAVA: ruff enforces async-blocking `open()`; house style keeps `typing.Optional/List/Dict`.

## JavaScript (MDN promises)
- Return the promise inside `.then`, one `.catch` at the end, independent awaits through `Promise.all`; the Promise constructor only to wrap callback APIs. https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Using_promises

## API design
- Pagination from day one: optional `page_size` with default and max, opaque `next_page_token`, tokens never grant authorisation (re-check per request). https://google.aip.dev/158
- Plural nouns, PUT idempotent, long operations answer 202, choose and document a versioning strategy. https://learn.microsoft.com/en-us/azure/architecture/best-practices/api-design
- OpenAPI: unique `operationId`, reuse via `components`, declare `securitySchemes` and a default `security`. https://spec.openapis.org/oas/latest.html
- QAVA: request bodies are Pydantic models (`_validated_body`); new routes go in the authz matrix.

## Databases
- SQLite: `foreign_keys=ON` on every connection (off by default), `busy_timeout`, WAL (one writer; long readers stall checkpoints), copy `-wal/-shm` with the file, `user_version` for migrations, verify a pragma took effect. https://www.sqlite.org/wal.html ; https://www.sqlite.org/pragma.html
- Postgres: Read Committed re-evaluates rows after concurrent updates; use `FOR UPDATE` or Serializable for multi-row invariants and retry the whole transaction on SQLSTATE 40001; keep transactions short; `LIKE '%x'` cannot use a B-tree. https://www.postgresql.org/docs/current/transaction-iso.html ; https://www.postgresql.org/docs/current/indexes-types.html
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
