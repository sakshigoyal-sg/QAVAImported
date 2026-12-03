---
name: feature-development
description: Use as the entry point for a new end-to-end capability spanning backend and frontend, or when unsure which process skill applies; sequences frontend-change, backend-api-change, knowledge-graph-change and database-change.
---

# Skill: Feature Development

Use this skill as the entry point for any new end-to-end capability spanning
backend + frontend, or when you're not sure which of the more specific
process skills below applies. This one sequences the others — it doesn't
replace `frontend-change`, `backend-api-change`,
`knowledge-graph-change`, or `database-change`; consult those for the
detail once you know which layers a change touches.

This is a **process** skill (how to safely make a category of change),
distinct from the product-domain skills in this same directory
(`impact-analysis`, `test-generation`, etc., which explain how a
specific *feature* works). Read the relevant product-domain skill first if
one exists for the feature you're touching — this skill governs the change
process on top of that.

## Sequence

```
1. Database migration        — if new/changed schema → database-change
2. core/ module               — business logic, no HTTP, no agents
3. app.py route                — HTTP surface → backend-api-change
4. KG producer                  — if the feature emits evidence (execution
                                   results, discovered scenarios, etc.)
                                   → knowledge-graph-change
5. Frontend wiring                — static/portal.js + index.html → frontend-change
6. RBAC permission check           — if the action should be gated (core/rbac.py)
7. Product skill update             — if this is domain-worthy, add/update the
                                       relevant .claude/skills/*/SKILL.md
8. Targeted tests for touched areas — full ./dev/verify only on request or before a merge to main
```

## Checklist before starting

- [ ] Does an existing route/module/component already do most of this?
      Grep before writing — this repo has 28 `scripts/`, 16 `.claude/skills/`,
      and a large `app.py`; duplication is a real risk at this size.
- [ ] Which of the 4 portal features does this belong to (FDD Generator, Test
      Case Generator, Config Workbook Reviewer, Release Impact Analyzer) — or
      is it platform-level (KG, evidence engine, automation)? CLAUDE.md's
      "Knowledge Layer — Non-Goals" section is explicit: every capability
      must trace to one of the four features or the plan's watchlist. If it
      doesn't, that's a signal to stop and ask, not to build anyway.
- [ ] Does this need a new feature flag (`core/settings.py`)? Check the
      existing P0/P1/P2 tier convention in CLAUDE.md before adding one.

## Checklist before declaring done

- [ ] Targeted tests for the touched area pass (full `./dev/verify` only on request or before a merge to `main`).
- [ ] New route: row added to `docs/architecture/api-routes.md` (CLAUDE.md's `## API Routes` index only for a new route family).
- [ ] New file/directory: one short line in CLAUDE.md's `## Project Structure` tree, full detail in `docs/architecture/project-structure.md`
      (this repo's own drift — see `docs/ENGINEERING_BASELINE.md` — is what
      this initiative exists to stop repeating).
- [ ] No unrelated changes bundled in. Cosmetic and functional diffs stay
      separable — see `frontend-change` if this touched `static/`.
- [ ] Known limitations stated explicitly, not silently accepted — see
      CLAUDE.md's `## Definition of Done`, which this checklist implements.

## What NOT to do

- Don't build a new abstraction layer for a one-off need — three similar
  lines beat a premature abstraction (existing project convention).
- Don't perform unrelated architectural cleanup while implementing a feature
  — smallest compatible change, flag cleanup separately if it's worth doing.
- Don't skip the KG producer step because "it's just a small feature" if the
  feature produces evidence another part of the product depends on
  (execution results, test-generation output, discovered scenarios) — see
  `docs/architecture/knowledge-graph.md`'s Invariant 2 (producers own KG
  writes).
