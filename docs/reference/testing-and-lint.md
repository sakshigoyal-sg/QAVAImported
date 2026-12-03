<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). -->


## Running Tests

```bash
.venv/bin/python3 -m pytest tests/test_<area>.py -q   # default: only the tests for what you touched
./dev/verify.py                                     # full gate (~3 min): on request, or before a merge to main
```

**Tests never touch the real database** (2026-11-16): `tests/conftest.py` sends IDENTITY to a separate
Postgres database `portal_test` (`QAVA_TEST_POSTGRES_DB`; create it once with the DDL in
`scripts/migrate_identity_to_postgres.py`) and SQLite to a temp file. Test projects used to pile up in the
real Projects list. `QAVA_TESTS_USE_REAL_DB=true` turns the guard off (live tests only).

**Lint (2026-11-30, code review CR-38):** `pyproject.toml` configures ruff (undefined names, unused imports,
bare `except`, lost exception chains, blocking `open()` in async code), pytest, coverage and an advisory mypy; CI runs
`ruff check --config pyproject.toml .` in the lint stage and `requirements-dev.txt` holds the tooling. Triage of the
2026-11-26 review: `docs/security/code-review-2026-11-26-triage.md`. New request bodies use a Pydantic model
(`_validated_body(Model)` in `app.py` for routes that used to take `body: dict`; it authenticates before it validates, so
an anonymous caller still gets 401). `core/api_routes/` is where routes leave `app.py` one area at a time (first:
`release_explorer.py`); `core/sql_identifiers.py` guards table/column names the two store modules interpolate into SQL.
`core/database.py::init_db()` is now a small runner over the ordered steps in `core/schema/` (`steps.py`,
per-domain SQL modules); `tests/test_schema_snapshot.py` pins the resulting `sqlite_master` and migration ledger, so a schema
change means adding a step there and regenerating that snapshot on purpose.
Running two pytest sessions at once collides on the shared `portal_test` Postgres database (duplicate key / "relation
already exists"); run them one after another.

**Default is targeted tests, not the full gate** (set by the repo owner,
2026-09-30, to cut time and tokens): after a change, run only the test files
covering the code you touched. Run the full `./dev/verify.py` only when asked
or before a merge to `main`, and never re-run it just to close out a session.
It wraps `pytest tests/` and `tests/sample_run.py` using `.venv/bin/python3`
explicitly — system `python3`/`python` are not guaranteed to be the right
interpreter. See `docs/ENGINEERING_BASELINE.md` for the baseline and its own
docstring for what's deliberately not wired in.

### Playwright portal smoke tests

Use a seeded local test server and a disposable test account. The suite in
`tests/playwright/` reads `BASE_URL` (default `http://localhost:8000`),
`QAVA_E2E_EMAIL` and `QAVA_E2E_PASSWORD` from the environment. Remote portal credentials require explicit
`QAVA_E2E_ALLOW_REMOTE=1`. The sign-in page must stay on the configured origin. Set
`QAVA_E2E_PROJECT_ID` to the seeded project ID. The existing demo convention
uses project 685 when the override is unset. `A11Y_PROJECT` takes precedence
for the full accessibility sweep. Because some smoke scenarios write to the
project, use an isolated test store. To inspect collection without logging in,
run `npm test -- --list` from `tests/playwright/` after `npm ci`. Use
`npm test -- --grep @studio --workers=1` for the tagged Studio group on a
shared disposable project. `@writes-project` marks the canvas round-trip
that creates a test record. The suite signs in through the UI once per
worker and passes the resulting session to separate browser contexts in memory.
Traces are optional and retries default to zero. Set `QAVA_E2E_TRACE=1`
for a local failure trace. Traces and screenshots can contain authenticated
page data. Keep them in the ignored artifact directory.
