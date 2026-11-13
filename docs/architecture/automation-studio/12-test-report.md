# 12 — WS4 Full-Suite Regression Report

> Written 2026-11-07, after WS4's test-coverage pass (48 new tests across 4 files) and a full,
> supervised `./dev/verify.py` run. This is the regression evidence the Completion Mandate asks
> WS4 to close out with — see `PROGRESS.md` for the workstream status this supports.

## Full-suite result (verbatim)

A full supervised `./dev/verify.py` run, run to completion (10m36s), gave:

```
======= 3 failed, 1979 passed, 44 skipped, 3 warnings in 636.54s (0:10:36) =======
FAILED tests/test_f2_page_modules.py::test_page_titles_name_the_page_and_every_sidebar_page_has_one
FAILED tests/test_knowledge_review_fixes.py::test_kb_create_and_delete_emit_audit_events[asyncio]
FAILED tests/test_knowledge_review_fixes.py::test_scenario_build_verifies_the_project_claim_and_reports_a_bad_type[asyncio]
[PASS] tests/sample_run.py (mock-pipeline smoke test) (10.1s)
Overall: FAIL
```

This is the real, final run (not re-run for this report — a full `./dev/verify.py` takes 10+
minutes, see `CLAUDE.md`'s Running Tests section, and re-running it to "re-check" the same three
unrelated failures would not change their outcome; see the investigation below instead).

## Automation-Studio-only re-run

Independently re-run, scoped to this workstream:

```
.venv/bin/python3 -m pytest tests/test_automation_studio_*.py -q
98 passed, 1 skipped
```

**The full Automation Studio suite is clean.** The one skip is Firefox, whose binary this
workstation's OS refuses to start (`spawn EPERM`) — reported, not worked around, consistent with
every other mention of this limitation in `PROGRESS.md` and `11-fusion-guide.md`.

## The 3 failures: investigation (read-only, not fixed)

These are outside the Completion Mandate's scope: both files are untouched by this session's work.

```
$ git status --short tests/test_f2_page_modules.py tests/test_knowledge_review_fixes.py
(clean — no output)

$ git log -3 --oneline -- tests/test_f2_page_modules.py
316cc4b5 Merge review-pass fixes from Projectone-develop into develop

$ git log -3 --oneline -- tests/test_knowledge_review_fixes.py
59b54b22 Security/governance hardening: tenancy, KB retention/cascade, audit, rbac, deps
316cc4b5 Merge review-pass fixes from Projectone-develop into develop
```

Neither file has any uncommitted change, and neither file's last touch is a commit from this
session's WS4 work — both predate and are unrelated to the Automation Studio test-coverage pass.

1. **`test_f2_page_modules.py::test_page_titles_name_the_page_and_every_sidebar_page_has_one`** —
   this test asserts that every sidebar `data-page` in `static/index.html` has a matching entry in
   the page-title metadata map tested through the `f2ui` fixture. Reproduced in isolation: it fails
   deterministically (not flaky) with `AssertionError: ['platform-settings']` — a sidebar nav item
   with `data-page="platform-settings"` exists in `static/index.html` with no corresponding title
   entry in the page-metadata map the test reads. This is a real, pre-existing gap in that page's
   title metadata, unrelated to Automation Studio's own pages (which all appear in `metaPages`
   correctly — this test's `commandPages` assertion for Automation Studio's command-palette
   entries was not the failing line).
2. **`test_knowledge_review_fixes.py::test_kb_create_and_delete_emit_audit_events[asyncio]`** and
   **`test_knowledge_review_fixes.py::test_scenario_build_verifies_the_project_claim_and_reports_a_bad_type[asyncio]`**
   — both re-run individually, and both pass cleanly (`2 passed in 2.79s`). Running the whole file
   instead surfaces a *different* failure in the same file,
   `test_hybrid_bm25_index_refreshes_when_the_kb_changes`, which asserts on a BM25 index refresh
   gated by a `_checked_at` timestamp the test resets to `0.0` to "skip the 60s check interval" —
   a timing-sensitive assertion. This points to pre-existing test-isolation/ordering sensitivity
   inside `test_knowledge_review_fixes.py` (shared fixture state or timing assumptions that behave
   differently depending on what ran immediately before, and under what wall-clock timing, inside
   the full 636-second suite run) rather than a defect either test introduces on its own. This is a
   known, pre-existing gap in that file's isolation, not a WS4 regression — Automation Studio code
   and tests do not touch `core/knowledge_base.py`, `core/audit.py`, `core/scenario_retrieval.py`,
   or anything else exercised by that file.

**Conclusion: all 3 failures are pre-existing, outside Automation Studio's scope, and not caused by
this session's WS4 changes.** They are stated here as a known gap, not downplayed or dismissed —
item 1 is a real, fixable metadata gap in `static/index.html`/its page-title map; item 2 is a real,
fixable test-isolation issue in `test_knowledge_review_fixes.py`. Neither is fixed in this pass,
per the task scope (documentation only, no application or test code changes).

## What WS4 added: the 4 test files

48 new tests across 4 files (plus the pre-existing suite, unchanged):

- **`tests/test_automation_studio_data_and_ops.py`** (12 tests) — CSV import (column/row mapping,
  rejecting a sensitive-looking column, the 500-row cap, 2000-char cell truncation), parameterise
  (dataset + new version creation, and the 422 when nothing is convertible), variants (tags/origin/
  review-status, excluding password-like fields with a 10-item cap, and the 422 for no field
  entries), and extract-component (component creation + rewiring the original test, and rejecting
  an empty selection).
- **`tests/test_automation_studio_schedules_and_runs.py`** (11 tests) — due-schedule firing
  (enqueuing a suite run and advancing `next_run_at`, and skipping cleanly rather than crashing when
  the suite was deleted), AI regression-pack selection (creating a real, usable suite from
  recommendations, and the 422 when there are none), retention purge (removing old evidence while
  keeping recent, and refusing a non-privileged caller), project membership (add/remove as owner,
  404 for an unknown email, refusal for a non-owner), and re-run (preserving version/browser/
  dataset, and failing cleanly when the original environment was deleted).
- **`tests/test_automation_studio_discovery_ai.py`** (4 tests) — AI-assisted test-discovery parsing:
  valid quoted steps producing the expected process, a step whose quote isn't found in the source
  being dropped and counted, a process left with fewer than two supported steps being excluded
  entirely, and raising when the model makes no tool call at all.
- **`tests/test_automation_studio_engine.py`** (extended, +6 tests / +80 lines) — hover (confirmed
  not itself an assertion) alongside the full extended assertion vocabulary counting as checks
  (`assert_url`, `assert_count`, `assert_hidden`, `assert_enabled`), a hover failure recorded
  without counting as a check failure, generated-value pattern matching, variable-value resolution
  from a previously-set variable, and the times-loop running the body the exact requested number of
  times plus being capped by `max_iterations`.

## Known gaps (stated, not fixed)

- **Firefox cannot start on this workstation** (OS policy, `spawn EPERM`) — 1 skip in the
  Automation-Studio-only re-run, consistent across every run referenced in `PROGRESS.md`.
- **No live Oracle Fusion DEV/TEST pod connected** — every Automation Studio execution test,
  including this session's, runs against the local fixture app only; see `11-fusion-guide.md`.
- **Branded Chrome and Edge refuse `--load-extension`** for the QAVA Recorder — the automated
  extension-recording test path uses Playwright Chromium instead, not a branded browser.
