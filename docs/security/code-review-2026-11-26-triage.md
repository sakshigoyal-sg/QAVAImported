# Basic code review (2026-11-26) — triage and status

Source: `qava_Basic_Code_Review_2026-11-26.xlsx` (55 findings, reviewed against `main`; assessed against `develop`).

## Fixed on develop
CR-09 (shared `core/sql_identifiers.py`), CR-10, CR-11, CR-12 (root trigger files, compose line), CR-13, CR-14, CR-15 (+ chaining),
CR-16 (core/database.py: rollback/ALTER swallows now log), CR-17, CR-18 (255 raises now `from <err>`), CR-19, CR-20 (ingester summaries),
CR-22, CR-26 (`REDIS_KEY_PREFIX`), CR-28 (14 routes validated; extra keys still accepted), CR-30, CR-31, CR-32 (JSON reads; two zip loops remain),
CR-33 (bounded lock map), CR-35, CR-38 (`pyproject.toml`, `.pre-commit-config.yaml`, `requirements-dev.txt`, ruff in CI), CR-39, CR-40,
CR-41 (credentials from `QAVA_E2E_EMAIL`/`QAVA_E2E_PASSWORD`; rotate the old password), CR-44, CR-45, CR-46 (`ZIP_MAX_TOTAL_MB`/`ZIP_MAX_ENTRY_MB`),
CR-50 (`FUSION_STUDIO_EXTENSION_IDS`), CR-51, CR-52, CR-54, CR-07 (`ruff format fusion_test_studio`).

## Already addressed before the review
CR-24 (SEC-003), CR-36 (CI exists), CR-43 (seed passwords only in development), CR-25 (guard outside dev/test), CR-55 (tracked).

## Decided 2026-11-30
- CR-08/48: `core/env.py` is the single ENV reader; a misspelt value stops startup, unset still allowed (warns). **Ops step for the owner: set `ENV=production` on the live host.**
- CR-47: tool errors returned to the model are redacted (`agent/tools.py::safe_tool_error`); full text stays in the log.
- CR-53: agent uploads send `as_draft=true`; `/kb/upload` and `/api/kb/smart-ingest` store them quarantined for review (no project, no global).
- CR-23: skipped (cosmetic; server already enforces access). CR-42: deferred; keys already revoked and rotated. CR-49: deferred as its own project.
- Also fixed: the agent's KB upload form sends `type` while the route expects `entry_type` (still open, separate bug).

## Owner decisions (not changed)
- CR-41/42: rotate the exposed password; history purge (force-push) is prepared, not run.
- CR-43: seed passwords are deliberate (development only).
- CR-08/48: validate `ENV` at startup and set `ENV=production` on the live host.
- CR-47: generic tool errors to the model; CR-53: quarantine agent-written KB entries.
- CR-49: remove CSP `'unsafe-inline'` (needs inline handlers moved first).
- CR-23: demo2 gating by email needs an `allowed_features` token and a data update on the live demo account.
- CR-34: Redis-backed rate limits before scaling past one worker.
- CR-12 (work/, prototypes/): move out of the repo or archive.

## Deferred structural work (valid, multi-session)
CR-01 (split `app.py` into routers), CR-02 (split `portal.js`), CR-03 (migrations instead of a 1,300-line `init_db`), CR-04/05/06
(break up the very long functions), CR-29 (type hints; mypy configured, advisory), CR-21 (lazy log formatting), CR-27 (named limits),
CR-37 (8 failing tests: see the verification run), CR-10 leftovers (28 unused locals that need a human look).
