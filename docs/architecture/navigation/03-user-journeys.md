# QAVA — Current-State User Journeys

> Part 3 of the IA & Navigation Blueprint. All 7 journeys mapped against real code — nothing below
> is idealized or assumed. Written before Deliverable 2 (proposed IA) is finalized, intentionally:
> Deliverable 2's recommendations are responses to the specific breaks found here.

For each journey: starting screen → intermediate screens → transitions (the real function/route
called) → context carried → actual return destination → confirmed confusion points.

---

## Journey 1 — Discover a business process → generate scenarios → review → create automation

**Confirmed: no coded path exists end-to-end.** Three independently-coded pages, no connective
navigation:

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Discover | `taxonomy-coverage` | "Generate E2E Flows" → `POST /api/taxonomy/coverage/close-gaps`, polled | project id only |
| (dead end) | same page | Completion shows an inline "✓ N generated" line + an Excel download link | **nothing hands off anywhere** |
| Generate scenarios (different path) | `taxonomy-coverage`'s per-project section | "Open full process map" → `pmOpenForProject(projectId)` | project id |
| Review/pick a scenario | only reachable via the **legacy** `flow-builder.js`, which alone talks to `/api/copilot/projects/{id}/otm-scenario-library` | — | — |
| Create automation | Automation Studio or legacy `automation` page | — | — |

**Confusion points (confirmed):**
- "Generate E2E Flows" on Taxonomy Coverage produces a result (status line + Excel) with **no link
  into test creation, Flow Builder, or Automation Studio at all.**
- Two unrelated features share the word "scenario": the OTM/taxonomy business-process scenarios
  (reachable only through the legacy `flow-builder.js`) vs. `testgen`'s "Generate from Scenario"
  mode, which is just a manually-typed single test case form. No code links them.
- The only real OTM-scenario-to-flow pipeline lives in the **legacy, sidebar-orphaned**
  `flow-builder.js` — i.e. the one genuinely useful capability for this journey sits behind the
  duplicate/legacy entry point this blueprint already flags for retirement, not behind Studio's own
  (actively maintained) Discovery area.

---

## Journey 2 — Record a test → edit steps → save to repository

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Record | Automation Studio → Record & Create | QAVA Recorder extension streams steps; live panel polls every 2s | recording session id |
| Edit | same page, inline | Per-step ↑↓✎✕ controls; ✎ opens a modal (`stRecEditDialog`) | the in-progress step list |
| Save | "Stop & save" → `stFinishRecording` | Hands off directly into `stBuilder(newId)` | the new test id |
| Return destination | Flow Builder (the new test, open for further editing) | — | — |

**Confusion points:** none confirmed structurally — this journey is coherent end-to-end. The only
caveat: "save to repository" lands you *inside the editor for that test*, not on the Repository list
itself, so a user expecting to see their new test in a list (as the brief's phrasing implies) instead
sees it already open in Flow Builder. Minor expectation mismatch, not a broken flow.

---

## Journey 3 — Open a test → edit in Flow Builder → save → return to the originating screen

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Open | Test Repository (or Components, or Reports row) | `stGo('builder', t.id)` | test id only |
| Edit | Flow Builder (canvas/steps/code tabs + inspector) | in-page tab switches | — |
| Save | `fbSave()` | POSTs new version, then **calls `stBuilder(t.id)` again** | same test id |
| Return destination | **Stays in Flow Builder on the same test** — does NOT return to Repository | — | — |

**Confusion points (confirmed, Critical-candidate):**
- There is **no "← Back to Repository" control anywhere in the Flow Builder header**. The only ways
  out are: the rail (loses the open test with no confirmation), or `fbMore('delete')` (which *does*
  explicitly `stGo('tests')`/`stGo('components')` afterward — i.e. the only screen that correctly
  "returns" does so because the test no longer exists).
- Save does not return you to "the originating screen" as the brief's journey expects — it keeps you
  in the editor. For a user who opened the test to make one change and leave, there is no
  single-click way back.

---

## Journey 4 — Create a test suite → select tests → execute

**Confirmed split across two unrelated systems:**

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Create | Automation Studio → Test Suites (`stSuiteEdit`/`stSuiteSave`) | `POST /api/studio/projects/{pid}/suites` | project id |
| Select tests | same modal | — | — |
| Execute | **Either** Studio's own Execution Centre, **or** the legacy `automation` page's "Run Suite" | legacy: `_automationRunSuiteReal` → `POST /api/copilot/projects/{id}/automation-suites/{id}/run` | — |

**Confusion points (confirmed, Critical):**
- Studio's suites (`/api/studio/.../suites`) and the legacy page's suites
  (`/api/copilot/.../automation-suites`) are **different API namespaces with no cross-reference**. A
  suite created in Studio will not appear in the legacy page's suite list, and vice versa — "create a
  suite then run it" only completes as one journey if the user stays entirely inside Studio.
- The legacy `automation` page has **no suite-creation UI at all** (confirmed by grep — no
  `createSuite`/"New Suite" string exists) — it can only select-and-run suites that already exist in
  its own namespace.
- The legacy page's own code acknowledges a related gap: its suite inspector's Actions tab explicitly
  states *"Suite-level approval... has no governed workflow in this portal today"* and links out to
  the **legacy** Flow Builder for flow-level approval instead — the only cross-link between the two
  systems anywhere in the code, and it points to the wrong (orphaned) Flow Builder.

---

## Journey 5 — Open Execution Centre → inspect a run → inspect failed step → view evidence → return to run list

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Open | Execution Centre, run list | `stGo('runs', id)` | filters/segment/search (`st.runStatus`/`st.runQ`/`st.runFilter`, retained in module state) |
| Inspect run | Run detail (full-area swap) | `stRunDetail(id)` | run id |
| Inspect step | inline timeline on the same page (not a further nested page) | — | — |
| View evidence | lightbox overlay on a screenshot thumbnail | — | — |
| Return | `← All runs` button | `st.runId=null; stRuns()` | filters/segment/search persist (module state); **no pagination to lose — the run list is unpaginated** |

**Confusion points:** none structurally Critical — this is the most coherent journey in the product.
One real gap: a suite run's detail page shows "↑ Suite run #N" and child-test rows link to their own
run detail, but there is no breadcrumb segment naming the suite — only the button label hints at the
hierarchy.

---

## Journey 6 — Configure an environment → validate connection → use it for execution

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Configure | Automation Studio → Environments | Register/Edit modal (`stEnvEdit`) | — |
| Validate | same card, in place | `stEnvCheck`/`stEnvSignIn` re-render the same card with the result embedded | environment id |
| Use for execution | any run/suite/schedule/record picker elsewhere in Studio | deactivated environments are filtered out of these pickers | — |

**Confusion points (confirmed, Medium):**
- Deactivate/Remove use a plain browser `confirm()` dialog — **no structured "blocked by: 2 queued
  runs, 1 enabled schedule" list in the UI**, even though the backend's 409 response already contains
  exactly that structured reason. The blocker text only ever surfaces as a one-line toast
  (`stMsg(e.message, 'bad')`), losing the backend's structure.
- Connection-check results are embedded in the card rather than in a toast/dialog, which is
  consistent and fine — not a confusion point, noted for completeness.

---

## Journey 7 — Open reports → investigate failures → navigate to relevant test and execution

**Confirmed broken in the legacy `automation` page; Studio's own Reports has no equivalent failure
drill-down flow at all (Reports & Analytics links a *test*, not a *failure*, to the builder).**

| Step | Screen | Transition | Context carried |
|---|---|---|---|
| Open reports | legacy `automation` page, "Failed & Impacted Tests" tab | — | — |
| Investigate | same table | **no onclick/link on any row or cell** (confirmed by reading `_automationRenderImpacted`) | — |
| (compare) adjacent "Runs" tab | same page | rows ARE clickable → `automationRunDetailOpen` | run id |
| Navigate further | **dead end** — empty state literally says *"Release-impacted tests for a project are on the Release Assurance page"* as plain unlinked text | — | — |
| "Release Assurance" | turns out to be a summary card on the `impact` (Impact Analysis) page, fed from 3 unrelated sources, not itself a drill-down | — | — |

**Confusion points (confirmed, Critical):**
- Impacted Tests rows have no links at all, while the adjacent Runs tab's rows do — an internal
  inconsistency within the same page, not just a missing feature.
- The empty-state's pointer to "Release Assurance" is unlinked plain text; the user must find that
  page themselves, and once there it is not a drill-down to a specific test/run either (its own code
  comment admits "nothing sequences them and nothing depends on anything else").
- `feature-adoption.js` and `config-review.js` (two other reporting-style pages) never call
  `navigateTo()` at all — confirmed by grep, zero matches in either file. Neither supports navigating
  from a reported issue to the relevant test/execution.

---

## Cross-journey summary

| Journey | Health |
|---|---|
| 1. Discover → scenarios → automation | **Broken** — no coded connective path at all |
| 2. Record → edit → save | Coherent |
| 3. Open test → Flow Builder → return | **Broken** — no return control exists |
| 4. Suite create → select → execute | **Broken** — two unrelated API namespaces, no creation UI in one of them |
| 5. Execution Centre drill-down → return | Coherent (best-in-class example in the product) |
| 6. Environment config → validate → use | Mostly coherent — one structured-dialog gap |
| 7. Reports → failure → test/execution | **Broken** — dead links, unlinked pointer text, no real drill-down anywhere |

Four of seven journeys are confirmed broken at a structural level, not merely unpolished — this
quantifies the "users lose track of where they are and how to get back" complaint with evidence
rather than impression.
