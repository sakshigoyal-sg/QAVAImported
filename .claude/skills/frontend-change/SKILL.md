---
name: frontend-change
description: Use before editing static/portal.js, index.html or style.css: avoids mixed cosmetic-plus-behaviour diffs, with a checklist and verification steps. Pairs with frontend-portal for architecture.
---

# Skill: Frontend Change

Use this skill before editing `static/portal.js`, `static/index.html`, or
`static/style.css` — a single large JS file plus two supporting files, edited
together constantly. Process skill (how to safely make this category of
change) — see `.claude/skills/frontend-portal/SKILL.md` for how the frontend's
architecture actually works; don't duplicate that here.

## The mixed-diff problem

This session directly observed the failure mode this skill exists to
prevent: cosmetic-only changes (colors, KPI tile layout, persona/theme
tweaks) landing in the same diff as functional changes (new routes, new JS
logic), on the same commit, on the wrong branch for their purpose.

**Before committing any `static/` change:**

1. Run `git branch --show-current`.
2. Follow whatever this repository's *current* branch policy actually is —
   check CLAUDE.md's `## Branch Strategy` section and `git branch -a` for
   what branches exist right now. (Don't hardcode a specific split like
   "develop vs demo" into this skill as a permanent rule — that policy can
   and does change independently of this file. Check live, every time.)
3. Keep cosmetic-only and functional diffs in **separate commits**, even if
   they land in the same session. A revert of one should never have to
   revert the other.
4. If a change is purely cosmetic/presentation (client-facing polish, demo
   data, theming) and the current branch's policy says that belongs
   elsewhere, say so before committing — don't just commit it where you
   happen to be.

## Checklist for any static/ change

- [ ] Confirm the right branch per the check above.
- [ ] Reuse existing CSS classes/components before adding new ones — grep
      `static/style.css` and `static/index.html` for something close first.
- [ ] New user-facing text: enterprise-facing language, no engineering
      jargon in normal client-visible UI (existing project convention).
- [ ] Design tokens: use CLAUDE.md's `## Design System (InfoBeans)` table
      (`--ib-red`, `--ib-charcoal`, etc.) — don't invent new colors/spacing
      values inline.
- [ ] New feature flags gating a UI surface: check CLAUDE.md's
      `## Feature Flags` table for the existing P0/P1/P2 convention.
- [ ] New DOM IDs referenced from `portal.js`: cross-check they exist 1:1 in
      `index.html` — a common, easy-to-miss failure mode in this codebase.
- [ ] Cache-bust version strings (`portal.js?v=...`, `style.css?v=...`) in
      `index.html` bumped if either file changed — stale cached JS/CSS is a
      recurring, hard-to-diagnose issue in this deployment.

## Verification

`./dev/verify` does not include a browser-smoke step (deliberately deferred
— see `dev/verify.py`'s own docstring and the plan's E4 phase). For a UI
change, manually verify in a browser before calling it done: load the
affected page, interact with the changed element, check the browser console
for errors. Don't declare a frontend change complete from code inspection
alone.
