# QAVA — Proposed Enterprise Information Architecture

> Part 2 of the IA & Navigation Blueprint. A single, decisive recommendation — not a menu of
> options — built directly against the confirmed gaps in `01-current-state-sitemap.md` and
> `03-user-journeys.md`. Assessment/proposal only; no code changes in this pass.

## Organizing principle: Discover → Author → Manage → Execute → Analyse → Govern

The candidate groupings the brief listed map onto this lifecycle as follows. This is the
recommended grouping — evaluated against the current-state evidence, not assumed:

| Lifecycle stage | Screens |
|---|---|
| **Discover** | Test Discovery (Studio), Taxonomy Coverage, Release Impact Analysis, process-map view |
| **Author** | Record & Create, Flow Builder, Test Repository, Components, Object Repository, Test Data |
| **Manage** | Test Suites, Projects workspace (test-mgmt tab), schedules |
| **Execute** | Execution Centre, run detail, rerun |
| **Analyse** | Reports & Analytics, Release Comparison/Coverage (the legacy `automation` page's real
  value — see Decision 1), Feature Adoption, Configuration Review |
| **Govern** | Environments, Settings & Governance, platform-wide Administration (RBAC, audit, platform
  API keys, prompt store) |

Projects (the per-project Health/Overview/Test Management/Run History/Integrations workspace) stays
a cross-cutting entry point above this lifecycle, not inside it — it's how a user picks *which*
project's lifecycle they're working in, confirmed already functioning coherently today.

---

## Decision 1 — Retire the legacy `automation` page as a distinct "suite execution" surface; keep its real, non-duplicate value as a renamed Analyse-stage report

**Problem, confirmed in `01`/`03`:** the legacy `automation` page and Automation Studio are two
unrelated products sharing a sidebar — different files, different suite API namespaces, no creation
UI in the legacy page, and the one cross-link between them points to the wrong Flow Builder. This is
the single largest source of "I don't know where to create vs. run vs. find a suite."

**Decision:** Do **not** keep both as general-purpose automation surfaces. The legacy page's
Repository tab and "Run Suite" capability are pure duplicates of Studio's Test Repository and
Execution Centre and should be **retired from the sidebar**, with any remaining user traffic
redirected into Studio (mirroring exactly how `flow-builder.js`'s sidebar entry was already retired
on 2026-11-04 per decision D9 — this is the same pattern, applied consistently). What the legacy page
uniquely offers — Coverage KPIs and the 26B-vs-26C Release Comparison — is real, distinct value (it
answers "what changed across a release," which Studio's own per-test/per-run reporting doesn't), so:

- Rename the surviving capability **"Release Coverage & Comparison"** and move it into the
  **Analyse** stage, next to Reports & Analytics.
- Remove its Repository and "Run Suite" tabs/actions entirely — any test or suite action a user takes
  from this view should deep-link into Studio's Test Repository / Execution Centre (one source of
  truth for suites and runs), not duplicate them.
- Fix the Impacted-tests tab's confirmed dead ends as part of this move (see Decision 4) rather than
  carrying them forward under a new name.
- Fix the stale "frontend/demo-only, no backend endpoints" comment (`index.html:2537-2540`) regardless
  of the rename — it actively misleads anyone reading the code.

This is decisive: one system owns suite creation/execution (Studio), one system owns
release-level coverage reporting (the renamed page), and they link to each other instead of
duplicating each other.

## Decision 2 — Retire the legacy `flow-builder.js` entry point, after porting its one unique capability

**Problem, confirmed:** two "Flow Builder" destinations exist with the same name. The legacy one is
mostly superseded, but it is also the **only** place Journey 1's OTM-scenario-to-flow generation
logic lives — so simply deleting it would delete the one working piece of Journey 1.

**Decision:** Port the OTM-scenario-to-flow hand-off (reading `/api/copilot/projects/{id}/otm-scenario-library`,
picking a scenario, generating a starting flow) into Automation Studio's **Test Discovery** area —
the lifecycle-correct home for it (Discover stage, immediately followed by Author). Once ported:
- Remove the Ctrl+K command-palette entry for the legacy Flow Builder (`product-shell.js`'s
  `PRODUCT_COMMANDS`/`PRODUCT_PAGE_META` rows).
- Remove the one remaining deep link from the legacy automation page's suite inspector (now pointing
  nowhere, since Decision 1 retires that page's suite-run surface anyway).
- Delete `static/pages/flow-builder.js` and its container/script-tag from `index.html` once nothing
  references it — not before, to avoid a dangling reference.

This also directly fixes Journey 1: Discover (Taxonomy Coverage or Studio's own Test Discovery) now
has a real, single path into Author (Studio's Flow Builder), instead of a dead-end status line plus
a capability hidden in an orphaned page.

## Decision 3 — Studio's "Configure" group (Environments, Governance) stays project-scoped; a separate portal-wide Govern section is NOT merged into it

**Problem to resolve:** the brief's lifecycle list includes "Administration, security and
governance" as a candidate group, and Studio already has its own "Configure" rail group
(Environments, Settings & Governance).

**Decision:** Keep these as two deliberately distinct things, clearly labeled so they're never
confused: Studio's "Configure" is project+environment execution configuration (who can run what,
which Fusion environment, evidence retention); the portal's existing platform-wide administration
(RBAC roles, platform API keys, prompt store, model router, plugin registry, audit log — already
real `/api/admin/*`/`/api/audit`/`/api/prompts/*` surfaces per `CLAUDE.md`'s Security Controls) is a
separate **Govern** top-level section, unchanged in ownership, just given a consistent label and
position in the sidebar so a user doesn't go looking for platform admin inside Studio or vice versa.
No merge — the confusion risk of combining project-level config with platform-level admin under one
label is worse than the minor duplication of having "Configure" and "Govern" both exist, as long as
their scope is unambiguous from the label and from where they sit.

## Decision 4 — Unify project context on the existing topbar switcher

**Problem, confirmed:** three uncoordinated "current project" stores (`#product-project-context`,
`config-review.js`'s own state, `window._pdCurrentProjectId`/`_automationProjectId`).

**Decision:** `#product-project-context` (the shared topbar switcher) becomes the single source of
truth. `config-review.js` and the renamed Analyse-stage report (Decision 1) read/write it instead of
independent state; `taxonomy-coverage` and Studio already do this correctly today and need no change.
This is additive/consolidating, not a new mechanism — reuses what's already built and already works
for two of the four current consumers.

## Decision 5 — A shared breadcrumb component, reused everywhere (not invented per-page)

**Problem, confirmed:** only two real breadcrumbs exist (`.assurance-journey`, Studio's own
`st-crumbs`), each bespoke, one with duplicated/drifted CSS. Neither grows a segment for an open
record.

**Decision:** Promote a single breadcrumb component into `static/ui-kit.js` (which today has no
breadcrumb primitive at all — confirmed in `01-current-state-sitemap.md` §7), built to the rules in
`04-navigation-standards.md`, and have Studio's `st-crumbs` and any future breadcrumb consume it
rather than each page styling its own. `.assurance-journey`'s existing gating logic
(`_gateAssuranceJourneySteps`, disabling rather than hiding an unreachable step for scoped accounts)
is worth preserving as a pattern the shared component supports generically.

---

## What does NOT change

- No new top-level sidebar section beyond relabeling for clarity — the brief explicitly warns against
  adding menu items without clear need, and none of the above decisions require one net-new section
  (Decision 1 renames/repositions an existing page; Decision 3 clarifies labeling of two sections that
  already effectively exist).
- Projects workspace's 5 tabs — already coherent, untouched.
- Execution Centre's run-detail flow (Journey 5) — already the best-functioning journey in the
  product, used as the reference pattern for fixing the others, not itself changed.
- No new frontend framework or dependency — everything above reuses `static/ui-kit.js`,
  `static/portal.js`'s existing `_PAGE_URL_SEGMENT`/`_routeFromPath`/`_applyRoute` mechanism, and
  Studio's existing `stModal` pattern.

## Why this resolves the reported confusion

Every decision above traces to a specific, named confusion point confirmed in `01`/`03`, not a
generic best-practice assumption: the suite/test duplication (Decision 1), the duplicate Flow
Builder (Decision 2), the Configure-vs-Govern ambiguity the lifecycle grouping itself invites if left
unaddressed (Decision 3), the three project-context stores (Decision 4), and the two bespoke,
non-standard breadcrumbs (Decision 5). Four of the seven mapped user journeys were confirmed broken;
these five decisions directly unblock Journeys 1, 4, and 7, and materially improve 3 and 6.

## Visual diagram

A future-state sitemap diagram (Mermaid) is published as an Artifact alongside this document.
