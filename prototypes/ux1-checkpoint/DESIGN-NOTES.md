# Design Notes — Packet UX-1 Visual-Design Checkpoint

**Revision 2** — this checkpoint has not been through another 8-role council review; the
findings below are the ones the external review already returned. This revision addresses those
findings only. It has not yet been visually approved.

## What changed in this revision, and why

**Release Command Centre** was restructured from "everything visible, several competing cards"
into one dominant conclusion (a status chip, not a fabricated precision score), one primary
action, and three explicit sections (decision & blockers / impact & coverage / prioritized
queue). Detailed change categories, the readiness-factor breakdown, and the sign-off timeline
moved behind collapsible drilldowns (`shared/shell.js`'s `buildCollapsible()`) so the initial
viewport is not a wall of metrics. The composite "61" score from Revision 1 is gone — not every
contributing factor has a defined denominator and a trustworthy backend source (e.g. "Config
cross-check complete" is a rough, non-governed percentage today), so showing one precise number
overstated the data's actual precision. The status chip (`Not ready` / `At risk` / `Ready for
sign-off`) is the honest replacement; the factor breakdown is still available as a "why" drilldown,
each factor now labeled with whether it's reliable enough to count toward a real score. The
impact→evidence funnel was also corrected: earlier it drew six same-width bars implying one
shared denominator throughout. It now distinguishes **containment** transitions (a subset of the
same base, e.g. "23 of 26") from the one **fan-out** transition (one impacted finding can produce
several regression candidates — "42 from 23 findings," drawn with a branch icon, not an arrow).

**Business Process Coverage** (renamed from "Process & Coverage Explorer" — the old title was the
internal hierarchy chain, not something a customer-facing user would recognize) is a genuine
redesign, not a relabeling. The primary view is now an interactive **process map**: one real
cross-module flow (Procurement → Supply Chain → Financials, matching the Invoice Approval Routing
blocker from the Release Command Centre) with dashed, labeled connectors at every pillar handoff.
Three coordinated modes exist — Process Map, Coverage Heatmap, Hierarchy/Table — sharing one
inspector and one selection state, so switching modes never loses context. The inspector is
populated by default (the highest-risk node, "Invoice Approval & Matching," is preselected on
load) and shows all six required fields: release impacts, covered/missing/not-assessed governed
scenarios, automated/manual test counts, latest execution evidence, source & maturity, and a
recommended next action. Coverage is always shown as a numerator/denominator or an explicit
"Not assessed" state — never a bare percentage, and never conflating "not assessed" (no governed
scenario evaluated yet) with "gap" (evaluated, found uncovered) — they use different colors,
different icons (`?` vs `✗`), and a dashed vs. solid chip style.

**Automation Operations** keeps its Revision 1 foundation (suite groups, 6-state chips, evidence
distribution) and adds the operational layer the review asked for: an active-run ticker with
elapsed time and current step, a failure-triage queue grouped by likely cause (mapping issue /
real failure / environment mismatch), explicit environment-readiness blockers, recommended
regression activity, a pass-rate trend sparkline, and one computed primary action at the top of
the page. The suite inspector now has five tabs (Overview / Tests / Evidence / Run history /
Actions) covering all eight required fields: readiness, environment, mapping gaps, test
composition, run history, failure evidence, approval state, and the next permitted action.

**Shared across all three pages:** a sticky journey stepper (`Release Decision → Business Process
Coverage → Automation Operations`) now runs under the topbar on every page, giving each screen a
visible connection to the stage before and after it — clicking a step navigates directly.
Every custom interactive element (`div`/`span` with an `onclick`) now automatically receives
`tabindex="0"`, `role="button"`, and Enter/Space activation via a change to the shared `h()`
helper in `shared/shell.js` — this was a systemic fix, not per-page patches, so it covers tree
rows, map nodes, heatmap cells, queue items, and suite rows uniformly. Raw governed enums
(`RESOLVED_MODULE`, `REAL_EXECUTION_EVIDENCE`, etc.) are shown only inside inspectors, in a
smaller monospace style, never as the primary label in a card or list — the primary label is
always the human-readable form.

## Component classification

Every component below is classified into exactly one bucket:

- **(1) Available today** — a real, already-wired production API/field produces this.
- **(2) Derivable** — no new backend capability needed; existing governed data can be composed
  or aggregated into this shape with view-layer or query-layer work only.
- **(3) Requires new backend capability** — needs new computation, a new table/column, or a new
  aggregation that doesn't exist yet.
- **(4) Prototype-only** — must not enter production as shown; either the underlying concept
  doesn't map to anything real, or the mock data is standing in for something that would need to
  be built from scratch with its own design decision.

| Component | Page | Classification | Notes |
|---|---|---|---|
| Release status chip (Not ready / At risk / Ready) | 1 | **(2) Derivable** | Composable today from existing blocker count + regression-suite approval state + config cross-check stage — no new schema |
| "Why this status" factor list | 1 | **(2) Derivable** | Each factor already exists individually (`impact_analyzer.py` stats, regression-suite counts, `environment_profiles`); the honesty labeling (reliable vs. directional) is new copy/logic, not new data |
| Release change summary counts | 1 | **(1) Available today** | Directly `core/impact_analyzer.py`'s `stats` block |
| Business-process impact map (pillar strip) | 1 | **(2) Derivable** | Grouping of `_validate_module_coverage()` output by pillar — view-layer only |
| Impact→evidence flow (containment/fan-out) | 1 | **(2) Derivable** | Every stage's count already exists (findings, evidence-classified, `RegressionPredictor` candidates, `automation_suites` membership, execution-evidence states); composing them into one flow is new, the underlying counts are not |
| Prioritized attention queue | 1 | **(2) Derivable** | Would merge impact findings, regression-suite staleness, and environment-approval expiry — each real, the ranking/merge logic is new |
| Evidence inspector (Details/Evidence tabs) | 1 | **(1) Available today** | Directly `resolution_status`/`match_strength`/`applicability_status`/`integration.status`/`decision_reason`/`decision_evidence` (Packet 1F, ADR-084) |
| Journey stepper (shared shell) | 1,2,3 | **(4) Prototype-only** | Pure navigation chrome — no backend dependency, but the specific 3-stage framing is a UX decision to validate, not a data question |
| Process map nodes (coverage/automation/execution chips) | 2 | **(1) Available today** | `GET /api/copilot/projects/{id}/process-map` already returns `coverage_pct`/`coverage_bucket`/`execution_status`/`test_case_count` per node |
| Process map cross-module flow grouping (Pillar→Module levels) | 2 | **(3) Requires new backend capability** | No taxonomy↔Knowledge-Graph bridge exists — `data/oracle_taxonomy.json`'s L0-L3 tree and per-project KG `PROCESS` entities are unrelated today; building the Pillar/Module levels shown here for real needs that bridge |
| Governed scenario coverage (numerator/denominator) | 2 | **(1) Available today** | OTM Scenario Library's fixed, project-filterable 28-scenario catalog is real and already project-scoped |
| "Not assessed" vs "gap" distinction | 2 | **(2) Derivable** | The underlying states exist (a scenario is either in the governed catalog and matched, in the catalog and unmatched, or has no assessment record) — the explicit third state is new copy/logic over existing data, not new schema |
| Coverage heatmap | 2 | **(2) Derivable** | Same node data as the process map, pivoted into a matrix — view-layer only |
| Hierarchy/Table mode | 2 | **(1) Available today** | Same tree shape used in Revision 1, sourced from the same real process-map + KG entity data |
| Node inspector: release impacts | 2 | **(1) Available today** | Cross-reference of impact-analysis findings against process-map nodes — the linkage itself would need a small join, but both sides are real |
| Node inspector: source & maturity | 2 | **(3) Requires new backend capability** | "Maturity" (e.g. "SME-reviewed, pending config confirmation") is not a field that exists anywhere today — it's a new governed status that would need its own design work, not just a UI label |
| Active-run ticker (elapsed/current stage) | 3 | **(3) Requires new backend capability** | No execution runtime today reports live step-by-step progress — `automation/runner.py` runs synchronously to completion; a live-progress feed would be new |
| Environment-readiness blockers | 3 | **(1) Available today** | Directly `environment_profiles` fields (`is_active`, `approval_expires_at`, `allowed_adapter`) — just never surfaced in any UI before |
| Failure-triage grouped by cause | 3 | **(2) Derivable** | Failure reasons already exist per-execution (locator errors, assertion failures, adapter mismatches are all distinguishable from existing execution/evidence records); the categorization and grouping is new logic over existing data |
| Recommended regression activity | 3 | **(4) Prototype-only** | This is authored, not computed — a real version would need a recommendation policy (what makes an activity "recommended") that doesn't exist yet; do not ship this as if it were a real recommendation engine |
| Pass-rate/duration trend sparkline | 3 | **(1) Available today** | `execution_runs`/`execution_steps` already carry pass/fail counts and timestamps per run — this is a query, not new data |
| Contextual single primary action | 3 | **(4) Prototype-only** | The mock data hardcodes which suite is "the" priority; a real version needs a real prioritization rule (most blockers? most failures? nearest deadline?) that has not been designed |
| Suite evidence distribution (verified/attempt/mock/none counts) | 3 | **(3) Requires new backend capability** | `_derive_execution_evidence()` classifies per execution, not pre-aggregated per suite — a real version needs a small aggregation query, not a schema change, but it doesn't exist today |
| 6-state execution-evidence chips | 2,3 | **(1) Available today** | Directly `core/database.py`'s `_derive_execution_evidence()` states |
| Suite inspector: mapping gaps list | 3 | **(2) Derivable** | Locator/object_ref resolution failures already exist per test in `automation_object_repository.py`; listing them per suite is a query, not new data |
| Suite inspector: approval state text | 3 | **(2) Derivable** | Composable from `regression_suite_lineage.py`'s existing approval records + `environment_profiles` approval state |
| Command palette (⌘K) | 1,2,3 | **(4) Prototype-only** | Fuzzy-filters a small hardcoded index; a real implementation would need to decide what's searchable (entities? routes? both?) — not a data gap, a scope decision |
| Notifications dropdown | 1,2,3 | **(2) Derivable** | Every item shown maps to something already computable (blockers, stale previews, expiring approvals) — the aggregation into one feed is new, the underlying facts are not |

## Cannot honestly show yet (unchanged from Revision 1, still true)

- **Category-level coverage** in Regression Suite Review is always "Coverage not established"
  today — no governed category-coverage relationship exists.
- **`CONFIRMED_IMPACT` and `DIRECT_CONFIG_MATCH`** evidence buckets are structurally unreachable
  in the current backend (Packet 1F, Option B, deferred).
- **Per-project taxonomy (L0–L3) coverage denominators** don't exist — `core/taxonomy_coverage.py`
  is platform-global only. The Pillar/Module levels in the Business Process Coverage process map
  are illustrative of the target shape; the real taxonomy↔KG bridge does not exist yet (see table
  above).
- **Environment capability ceiling reasoning** (`core/capability_gate.py`'s L0-L4 `min()` logic)
  is currently only a plain-text `reason` string on gate failure.
- **Per-suite evidence distribution counts** are illustrative — see table above.
- **"Recommended regression activity" and the "contextual primary action"** are authored, not
  computed, in this prototype — see table above. Do not present either as a working
  recommendation engine.

## Verification performed this session (Revision 2)

- All 3 pages load with zero console errors, confirmed via a fresh (non-cached) tab after fixing
  one paren-counting syntax bug found during testing (Release Command Centre's funnel card).
- No horizontal page overflow at 1024×768 or 1440×900 on any of the 3 pages
  (`document.documentElement.scrollWidth === clientWidth` checked at both widths).
- Every page's inspector is populated on load by default (Prototype 1: top-ranked attention-queue
  item; Prototype 2: the highest-risk process-map node; Prototype 3: the suite the computed
  primary action targets) — none of the 3 default screenshots show an empty inspector.
- Process-map interactions verified: node click, keyboard Enter-to-activate (confirmed via
  `keydown` dispatch on a non-preselected node, which correctly opened its inspector and showed
  the "Not assessed" honest state for Goods Receipt), mode switching (Process Map ↔ Coverage
  Heatmap ↔ Hierarchy/Table) with the selection ring and inspector staying in sync across modes.
- Keyboard focus verified: any custom interactive element receives `tabindex="0"` and `role="button"`
  automatically (via the shared `h()` helper), confirmed programmatically on a process-map node.
- Loading/Empty/Error/Restricted dev-states re-verified on all 3 pages after this revision.
- Top-of-page state after navigation verified: scrolled Prototype 1 to `scrollTop:900`, navigated
  to Prototype 2 via a real link, confirmed `scrollTop:0` on arrival.
- `./dev/verify.py` run as a safety check (not visual approval) — see the session's final report
  for pass/fail.
- **Screenshots**: real PNG files were captured this session using Playwright + Chromium
  (installed into `.venv` for this purpose — `pip install playwright && playwright install
  chromium`) against the local `http.server` instance, saved under `screenshots/proposed/` at
  both 1440×900 and 1024×768 for all 3 pages (6 files total). This resolves the Revision 1
  limitation where no headless-browser tool was available.
- **A real bug was found and fixed because of these screenshots**, not by the DOM-level
  `scrollWidth`/`clientWidth` overflow checks alone: `shared/shell.css`'s `@media (max-width:
  1060px)` block — meant only to collapse the sidebar to icons at laptop width — also set
  `--inspector-w: 100vw`, a mobile-drawer pattern. At exactly the 1024×768 checkpoint width, this
  made the right-side inspector cover the entire viewport, hiding all page content behind it,
  on both Release Command Centre and Automation Operations (Business Process Coverage was
  unaffected — its inspector is an inline grid card, not the shared fixed-position panel). Fixed
  by splitting the breakpoint: `≤1060px` now sets `--inspector-w: 340px` (still narrows for
  laptop width, leaves page content visible), and the full-`100vw` drawer behavior only applies
  `≤640px`, a true mobile width that is out of scope for this checkpoint. All 6 screenshots were
  re-captured after the fix and show the inspector correctly sized at both target widths.
