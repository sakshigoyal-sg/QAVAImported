# Skill: Backend API Change

Use this skill before adding or changing a route in `app.py`. Process skill
— for how a specific feature's pipeline works, see the relevant
product-domain skill (`impact-analysis.md`, `test-generation.md`, etc.).

## Two separate concerns — don't conflate them

- **Permission** (can this role take this action) — `core/rbac.py`,
  `require_permission()`. Answers "is user X allowed to do Y at all."
- **Project-id scoping** (which project's data is visible) — enforced today
  by convention at each call site via
  `core.database.get_project(project_id, user_id)` returning `None` on
  mismatch → route raises `HTTPException(404, ...)`. Answers "does this
  specific project belong to this specific user." There is no central
  guarantee for this — see `docs/architecture/knowledge-graph.md`'s
  Invariant 1 and `tests/test_project_isolation.py` (the regression check
  that exists specifically for this).

A route can pass RBAC and still leak data across tenants if it forgets
project-id scoping, or vice versa. Check both, separately.

## Checklist for any new/changed route touching `copilot_projects`-scoped data

- [ ] RBAC permission check present if the action should be gated
      (`core/rbac.py`'s `Permission` enum + `require_permission`).
- [ ] Project-id scoping: call `core.database.get_project(project_id,
      current_user["id"])`, 404 if `None`, before touching any
      project-scoped table (`test_execution_records`, `kg_entities`,
      `automation_suites`, `executable_test_definitions`, `execution_runs`,
      etc. — anything with a `project_id` column).
- [ ] If the route joins across tables, confirm the join itself is
      project-filtered too — not just the primary object's ownership check.
      This is the realistic leak `tests/test_project_isolation.py` is
      designed to catch (ownership checked on object A, but a joined query
      for object B forgot the filter).
- [ ] Response validation, if the route returns LLM-derived output:
      `validation/validator.py` — per CLAUDE.md's "Validation never crashes"
      decision, `validate_*` functions always return a `ValidationResult`,
      never raise.
- [ ] `tests/test_project_isolation.py` still passes (`./dev/verify`,
      or directly: `.venv/bin/python3 -m pytest tests/test_project_isolation.py -v`).
      If this route is one of the high-value ones worth adding to that
      file's v1 coverage (see its own docstring for the expansion list —
      documents, tests, executions, evidence, release analysis, FDDs), add
      it there rather than leaving scoping untested.
- [ ] CLAUDE.md's `## API Routes` table updated alongside the new/changed
      route.

## Checklist for any schema change the route depends on

See `database-change.md` — don't duplicate that guidance here, just don't
skip it because you're focused on the route.
