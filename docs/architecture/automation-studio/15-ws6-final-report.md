# 15 — WS6 Final Validation Report (Completion Mandate)

> Written 2026-11-07, closing the six-workstream Automation Studio Completion Mandate tracked in
> `PROGRESS.md`. Branch `feature/automation-studio`. This report cites, rather than repeats, the
> workstream documents it summarizes — read them for full detail.

## Status by workstream

| WS | Title | Status |
|----|-------|--------|
| 1 | Studio UI and functional validation | **Done** (in `25f6c81`) |
| 2 | QAVA Recorder extension | **Done** (in `25f6c81`) |
| 3 | Customer-hosted execution agent | **Done** (in `25f6c81`) |
| 4 | Browser compat, security tests, legacy migration, full regression | **Done this session** — 48 new tests across 4 files, plus the extended engine suite; full-suite regression run; see `12-test-report.md` |
| 5 | Documentation (09–13) | **Done this session** — 09 capability matrix, 10 Opkey mapping, 11 Fusion guide, 12 test report, 13 agent guide |
| 6 | Final validation and report | **Done** — this document |

WS1–WS3 were already complete before this session, per `PROGRESS.md`:

- **WS1 (Studio UI and functional validation):** all 13 screens and Flow Builder built and
  validated, plus the later Enterprise UI/UX Polish pass (`14-ui-ux-polish-report.md`) on top —
  shell, navigation, design system, responsive behaviour, and 9 functional fixes found and fixed
  during that pass (see `14`'s §6 "Functional issues found and fixed").
- **WS2 (QAVA Recorder extension):** the MV3 extension, its normalizer (canonical `qava.flow/1`,
  Fusion list-of-values fold, passwords as secret references), and Studio-side recording preview
  edits (step reorder/edit/remove, unidentified/weak-locator flags) are built and tested — see
  `09-capability-matrix.md` rows 2 and `PROGRESS.md`'s Phase 2.
- **WS3 (customer-hosted execution agent):** `agent_cli.py` — polling, the shared engine/driver, no
  direct DB access, credential isolation via `agent_local` mode, and the same safety gates (access
  re-check, no retry on data-changing steps, server-side pass/fail integrity) as QAVA's own
  runners — fully described in `13-agent-guide.md`.

Nothing after commit `7c3f0dc` on `develop` is committed; this session's WS4 test files and WS5/WS6
docs remain uncommitted pending explicit approval, per the standing rule in `PROGRESS.md`.

## WS5 documentation: what each doc says

- **[`09-capability-matrix.md`](09-capability-matrix.md)** — as-built counterpart to the pre-build
  `02-competitive-matrix.md`: of the original 20-item scope, 14 are built (several "at or ahead" of
  the original MVP/R2 ask — reusable components, full assertion vocabulary, failure classification),
  self-healing and AI root-cause analysis are **not built**, and the prebuilt-library/process-mining
  items exist as backend data but sit behind a navigation-orphaned legacy page rather than Automation
  Studio's own UI.
- **[`10-opkey-mapping.md`](10-opkey-mapping.md)** — an honest, re-verdicted competitive comparison
  against Opkey's public claims: QAVA leads clearly on release-impact-to-regression auditability and
  governed-automation/tenant-isolation (neither publicly claimed by Opkey), is comparable on
  authoring/recording/data/assertions, and is explicitly **behind** on self-healing and the 7,000+
  prebuilt-test library — with explicit guidance on where not to compete yet.
- **[`11-fusion-guide.md`](11-fusion-guide.md)** — states plainly that **no live Oracle Fusion
  DEV/TEST pod has ever been connected**; documents the real, built environment-registration and
  connection-check mechanism (HTTPS validation, stored vs. `agent_local` credential modes, connection
  classification) without claiming it has been exercised against Fusion's actual Redwood/ADF UI, and
  recommends a supervised pilot against a real Fusion DEV pod as the next step.
- **[`12-test-report.md`](12-test-report.md)** — this session's regression evidence: the verbatim
  full-suite `./dev/verify.py` result (3 failed / 1979 passed / 44 skipped), the Automation-Studio-
  only re-run (98 passed, 1 skipped), an investigation confirming the 3 failures are pre-existing and
  out of this mandate's scope, and a description of what the 4 new/extended test files cover.
- **[`13-agent-guide.md`](13-agent-guide.md)** — operations-facing restatement of `agent_cli.py`'s
  own docstring: setup, environment variables, the credential-isolation mechanism for regulated
  customers, the safety gates it shares with QAVA's own runners, and what is explicitly **not yet
  verified** (a real customer network boundary — all agent testing to date ran on the same
  workstation as the QAVA server).

## Test report result (cited from `12-test-report.md`)

A full supervised `./dev/verify.py` run completed in 636.54s: **3 failed, 1979 passed, 44 skipped**.
All 3 failures are in files this session never touched (`test_f2_page_modules.py`,
`test_knowledge_review_fixes.py`), confirmed pre-existing by `git status`/`git log`, and root-caused
read-only: a real, deterministic sidebar/page-title metadata gap (`platform-settings` has no title
entry) and a test-isolation/timing sensitivity inside `test_knowledge_review_fixes.py` (a different
test in that same file, `test_hybrid_bm25_index_refreshes_when_the_kb_changes`, fails instead when
the file is run as a whole rather than the two originally-reported tests in isolation). Neither is a
WS4 regression. The Automation-Studio-only suite is independently clean: **98 passed, 1 skipped**
(Firefox).

## Known blockers (stated plainly)

- **No live Oracle Fusion DEV/TEST pod connected.** Every execution claim in `09`, `10`, `11`, `12`,
  and `13` is verified against the local fixture app only. This is the single largest open item
  before any Fusion-specific capability or competitive claim can be upgraded from "verified against a
  fixture" to "verified against real Fusion."
- **Firefox cannot start on this workstation** (OS policy, `spawn EPERM`) — unrelated to the product;
  not validated here, reported rather than worked around.
- **Branded Chrome and Edge refuse `--load-extension`** for the QAVA Recorder — the automated
  extension-recording test path uses Playwright Chromium instead of a branded browser; a real
  customer recording session would face the same browser-vendor restriction.
- **3 pre-existing, unrelated test failures** (`test_f2_page_modules.py`,
  `test_knowledge_review_fixes.py`) — real, not fabricated as unimportant, and not fixed in this pass
  (documentation-only scope); see `12-test-report.md` for the investigation.

## What "done" means here, and what remains before a GA claim

"Done" for this Completion Mandate means: every screen and workflow described in WS1's scope is
built and functionally validated against a local fixture application; the recorder, Flow Builder,
execution engine, customer-hosted agent, environment management, and governance/audit mechanisms are
real, tested code paths, not mockups; the full regression suite has been run to completion and its
three failures are confirmed pre-existing and unrelated; and the product's actual capabilities,
gaps, and competitive position are documented honestly rather than aspirationally. It does **not**
mean the product has been validated against a real Oracle Fusion environment, against real customer
network conditions (firewalls, proxies, outbound-only connectivity), at any meaningful execution
scale, or with self-healing or AI root-cause analysis, none of which exist yet. Before any
customer-facing "Automation Studio is GA for Oracle Fusion" claim is made, the recommended next step
from `11-fusion-guide.md` — a supervised pilot run against one real Fusion DEV pod, scoped to a
handful of representative business processes — should happen first, specifically to validate the
ADF/Redwood recorder and semantic-step assumptions this entire mandate has so far only exercised
against a fixture app; the three pre-existing test failures and the `platform-settings` metadata gap
should also be triaged, even though they fall outside this mandate's own scope.
