---
name: database-change
description: Use before adding a column, table or index: schema steps in core/schema, the migration ledger, SQLite vs IDENTITY-on-Postgres routing, and regenerating the schema snapshot test.
---

# Skill: Database Change

Use this skill before adding a column, table, or index in `core/database.py`.
This is SQLite today (per CLAUDE.md's "Key Architectural Decisions" — a
staged, by-domain PostgreSQL migration is underway per ADR-039/049, but no
domain has actually cut over yet), so migrations should stay simple and
guarded, not assume a full migration framework. Connections go through
`core/repository.py`'s `RepositoryRouter` (Wave 1 Packet 1.1) — never call
`aiosqlite.connect`/`sqlite3.connect` directly in new code; use
`router.connection(DatabaseDomain.X)` / `router.connection_sync(DatabaseDomain.X)`
instead, tagged with whichever `DatabaseDomain` the new table/column belongs
to (see `core/repository.py`'s `DatabaseDomain` docstring).

## The established pattern — reuse it, don't invent a new one

Every schema change in `init_db()` follows this shape (confirmed live at
multiple points in `core/database.py`, e.g. `suite_run_id`/`release_phase`
on `execution_runs`):

```python
try:
    await conn.execute("ALTER TABLE <table> ADD COLUMN <col> <TYPE>")
    await conn.commit()
except Exception:
    pass  # column already exists — this runs on every startup, idempotently
```

Guarded, additive, runs unconditionally at startup (`init_db()`), safe to
re-run. New indexes follow the same shape with
`CREATE INDEX IF NOT EXISTS ...`. Write a comment above the migration
explaining *why* the column exists and what `NULL`/default means for
pre-existing rows — every existing migration in this file does this, and
it's what lets someone understand a column's history without archaeology.

## Checklist

- [ ] New column: guarded `ALTER TABLE ... ADD COLUMN`, in `init_db()`,
      following the exact pattern above.
- [ ] New table: `CREATE TABLE IF NOT EXISTS`, also in `init_db()`.
- [ ] Additive only — don't drop or rename columns/tables in this migration
      style; there's no down-migration path. If a genuine breaking schema
      change is needed, that's a bigger decision — log it in
      `docs/DECISIONS.md` first, don't just do it inline.
- [ ] If the new/changed table carries a `project_id` column: it's now
      tenant-scoped data. Read `backend-api-change`'s scoping section —
      every route reading this table needs the same
      `get_project(project_id, user_id)` check, and
      `tests/test_project_isolation.py` should arguably expand to cover it
      (see that file's own docstring for the expansion list).
- [ ] After any schema change, run `test_project_isolation.py`
      and `test_phase4_evidence.py`; both depend on `core/database.py`'s
      shape and will catch breakage.

## What NOT to do

- Never delete/hard-reset `data/portal.db` — this is enforced by
  `.claude/settings.json`'s deny rule (`rm -rf data/portal.db*`), but that
  rule only blocks that one glob pattern and `knowledge_base/*` /
  `agent_memory/agent_state.json`. It does **not** cover arbitrary
  destructive SQL executed via `python3 -c "..."` (e.g. a bare `DELETE FROM
  copilot_projects` with no `WHERE`). That's a real residual gap this skill
  flags but doesn't close — treat any destructive raw-SQL script against the
  real database with the same caution as if the hook weren't there, and ask
  before running one against `data/portal.db` outside of test-only rows you
  created and are cleaning up yourself (see `tests/test_project_isolation.py`
  for the pattern: create test rows, clean them up in the same run).
- Don't add a migration framework (Alembic, etc.) speculatively — the
  guarded-`ALTER TABLE` pattern has worked for every migration in this file
  so far; introduce a real framework only when a genuine need (down
  migrations, multi-environment schema drift) actually shows up.
