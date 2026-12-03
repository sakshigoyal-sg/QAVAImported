---
name: test-selection
description: Use before running tests for a change set, and whenever asked which tests to run after changing a file: pick one grouped validation batch with dev/select_tests.py instead of running tests after every edit or the full gate; also for deciding when ./dev/verify.py is justified.
---

# Test selection

1. Finish the logical unit of work first (one frontend change set, one API change, one docs change). Do not test after each edit.
2. `python3 dev/select_tests.py` prints the tests for the changed files (git status incl. untracked); `--run` runs them once; file arguments select explicitly.
3. Read the output: `UNMAPPED` files have no test that names them. Expand: run the wider area or the full gate, or write the missing test. Never treat unmapped as safe.
4. Cross-cutting paths add fixed sets (auth/tenancy/schema/frontend/knowledge/model gateway); they live in `CROSS_CUTTING` in the script. Extend it when a new shared dependency appears.
5. Docs, skills, rules and memory changes need no application tests; check links and frontmatter only.
6. Do not rerun passing tests unless a later change touches what they cover. Retain immediate checks where delay risks security or data (auth, tenancy, uploads).
7. `./dev/verify.py` (pytest tests/ plus `tests/sample_run.py`) is for merges to `main`, releases, or broad shared changes. Never automatically after edits.
8. Do not run live Oracle, paid-AI evaluation or external integration tests without the environment, authorisation and cost approval.
9. Run one pytest session at a time (shared `portal_test` Postgres). Report: tests selected, result, known pre-existing failures separately, exclusions.

Pre-existing failures are recorded in the execution checkpoint, not fixed here unless asked.

## Known blind spots (found in use by Codex, 2026-12-02; fixed in the tool where possible)
- `tests/playwright/*.spec.ts` (TypeScript smoke suite) is outside pytest and `./dev/verify.py`. The selector now prints `MANUAL` and "NOT RUN"; run `npm test` in `tests/playwright` against a running dev server with `QAVA_E2E_EMAIL`/`QAVA_E2E_PASSWORD`, or state it was not run. Never report such a change as tested by the Python suite.
- A router extracted into `core/api_routes/` has no test that imports it by name; the selector prints `UNMAPPED` plus a hint. Run `tests/test_api_authz_matrix.py` and the tests that call its routes.
