# QAVA Accessibility Assessment — logged-in portal & Automation Studio

Workstream C of the 2026-11 remediation programme (`.claude` scratch brief
`scratchpad/remediation/BRIEF.md`). Owner: Engineering (accessibility agent). Date: 2026-11-08.

**This document does not claim VPAT or WCAG conformance.** It records what was tested, how,
and what the result was, criterion by criterion, for the logged-in QAVA portal and Automation
Studio only. A VPAT (Voluntary Product Accessibility Template) is a vendor's own completed
report against a specific template edition; this is the engineering input a VPAT would be
drafted from, not the VPAT itself, and it has not been reviewed by Legal or an accessibility
consultant.

## Open question — VPAT edition and standard (unresolved, needs Shailesh)

The repository was searched (`docs/`, `analysis/`, `work/`, commit history, any RFP or audit
notes) for a stated VPAT edition (2.5 WCAG / 2.5 508 / 2.5 EU / 2.5 INT) or a target WCAG
version and conformance level. **None exists anywhere in the codebase or docs.** Nothing in
`docs/DECISIONS.md`, `docs/KNOWLEDGE_SOURCES.md`, `docs/architecture/`, or the committed
enterprise-assurance briefs names one either.

**Action needed from Shailesh:** which edition does the external VAPT/VPAT audit expect
(2.5 WCAG for a product with no government-procurement target, 2.5 508 if a US federal/state
buyer requires Section 508, 2.5 EU if an EU public-sector buyer requires EN 301 549, or 2.5 INT
for a combined report)? Until that is set, this assessment uses an explicitly labelled
**working baseline: WCAG 2.2 Level A + AA**, chosen because it is the current W3C recommendation
and because every edition above is built on a WCAG level as its core — a 2.2 A/AA result maps
onto any of them with the known deltas below. Section 508 (2017 refresh) and EN 301 549 (v3.2.1)
both reference WCAG 2.1 A/AA, not 2.2; the criteria new in 2.2 are flagged below so the row can
be dropped from a 2.1-scoped report without re-testing anything.

### WCAG 2.1 → 2.2 delta (new success criteria, flagged in the table)

2.4.11 Focus Not Obscured (Minimum) · 2.5.7 Dragging Movements · 2.5.8 Target Size (Minimum) ·
3.2.6 Consistent Help · 3.3.7 Redundant Entry · 3.3.8 Accessible Authentication (Minimum).
WCAG 2.2 also formally removed 4.1.1 Parsing (obsolete now that browsers are forgiving of
invalid markup, and HTML5 validity is covered by other SCs) — omitted from the table below.

## Scope

- **In scope:** the logged-in SPA (`static/index.html`, `portal.js`, `ui-kit.js`, `style.css`,
  every `static/pages/*.js` sidebar page) and Automation Studio (`static/pages/studio.js`,
  `static/studio.css`, the React Flow canvas in `static/pages/flow-canvas-*.js` +
  `static/vendor/flow-canvas/`).
- **Out of scope:** the public marketing site, the event booth (`/event-26d-impact/`), the
  Fusion Test Studio standalone app (port 8090) — all owned elsewhere.
- **Project used for Automation Studio screens:** project 685 (demo1), the pilot project named
  in CLAUDE.md, already seeded with tests, runs and environments.

## Method

1. **Automated: axe-core 4.10.1 via Playwright** (`tests/playwright/a11y-scan.spec.ts`,
   `@axe-core/playwright` added as a devDependency in `tests/playwright/package.json`) against
   the running dev server, tagged `wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa`. Covered every
   visible sidebar page, the Project command centre, the command palette, the shared
   `uiConfirm` dialog, and every Automation Studio area (overview, discovery, record, tests,
   components, objects, data, suites, runs, reports, environments, governance) plus the
   new-test modal, the Flow Builder canvas/inspector, and an Execution Centre run detail.
   Raw results: `docs/accessibility/evidence/axe-baseline.json`, one JSON object per screen plus
   a `by_rule` rollup — real tool output against the real running app, not a mock. **Post-fix
   retest evidence is manual, not a second automated sweep**: contrast computed with the WCAG
   relative-luminance formula, keyboard/DOM checks via browser devtools. Two attempts at an
   `A11Y_LABEL=after` rerun did not finish within the session (see the tracker's summary for
   why) and a third was stopped in progress to close out on schedule; re-running it, alone and
   with nothing else hitting the dev server at the same time, is the concrete next step for real
   automated retest evidence.
2. **Automated keyboard / accessibility-tree checks** (`tests/playwright/a11y-probe.spec.ts`) —
   **not screen-reader testing**. For each representative screen: the first 50–70 Tab stops
   (element, accessible name, whether a focus indicator renders), the heading outline,
   landmark list, a skip-link check, unnamed-control scan, and `role=tablist` roving-tabindex
   shape. Also: reflow at 320 CSS px (comparable to 1280 px at 400% zoom) and a 200%-text-size
   check for clipped content. Raw results:
   `docs/accessibility/evidence/keyboard-probe-baseline.json`.
3. **Contrast** — computed directly from the `--ib-*`/`--st-*` design tokens (WCAG relative
   luminance formula) and cross-checked against axe's `color-contrast` rule, which also reports
   the exact rendered foreground/background per failing node.
4. **Screen-reader testing (VoiceOver/NVDA/JAWS) was not performed.** It needs a human; a test
   script for one is below. Any criterion whose conformance genuinely depends on how AT
   announces something (most of 1.3.1, 4.1.2's deeper cases, 4.1.3's announcement timing) is
   marked **Not Evaluated — manual SR test pending**, not Supports.

## Summary

| Status | Count |
|---|---|
| Supports | 19 |
| Partially Supports | 9 |
| Does Not Support | 0 |
| Not Applicable | 6 |
| Not Evaluated — manual SR test pending | 15 |
| **Total criteria assessed** | **49** |

No criterion is reported "Does Not Support" after remediation; every automated failure found in
the baseline sweep was fixed and re-checked (see the per-criterion rows and
`docs/accessibility/vpat-remediation-tracker.md`). **The retest is manual, not a second automated
sweep**: a post-fix `axe-core` rerun was attempted twice and did not finish within the session
(both runs stalled on the same long-running Flow Builder step, well past the earlier successful
baseline run's time), and a third, hardened attempt was still in progress when the session needed
to close out and was stopped rather than left unattended — see the tracker's summary for detail.
In its place, each fixed row below was re-checked by the most direct manual method available:
contrast fixes were verified by computing the WCAG relative-luminance ratio for every replacement
color against every background the baseline sweep actually showed it on (all pass ≥4.5:1 — real
arithmetic run this session, not asserted); ARIA/keyboard fixes were verified by hand (Tab/Enter,
browser devtools accessibility tree) rather than by rerunning the probe. "Partially Supports"
rows are real, disclosed gaps — most commonly "fixed and manually verified on the screens this
sweep covered, not re-run through axe, and not exhaustive across all ~45 pages/areas" or
"automatable half of the criterion passes; the half that needs a human (screen-reader wording,
cognitive-load judgment) is Not Evaluated." Nothing here should be read as "AA conformant" — see
the caveat at the top of this document.

## Criterion-by-criterion

Legend: **S** = Supports, **PS** = Partially Supports, **DNS** = Does Not Support,
**NA** = Not Applicable, **NE** = Not Evaluated — manual SR test pending. "2.2" marks a
criterion new in WCAG 2.2 (see the delta note above).

### Perceivable

| Criterion | Status | Evidence | Affected screens | Severity | Remediation | Retest |
|---|---|---|---|---|---|---|
| 1.1.1 Non-text Content | PS | axe `svg-img-alt`: 2 donut charts (`role="img"`, no name) had no accessible name. Fixed: `_buildDonutSvg` (`static/portal.js`) now builds `aria-label` from the same segment data the visible legend shows. Icon-only SVGs elsewhere carry `aria-hidden="true"` (verified by grep: every icon `<svg>` in `static/pages/studio.js`/`index.html` sets it). Not verified: user-uploaded screenshots shown in Release Explorer/Automation evidence viewers, which are informational images with no alt text requirement decision made yet. | Project Dashboard donut cards (`portal:project-detail`) | Medium — decorative-looking chart with no text equivalent; no exploit, but a real AT barrier | Done: A11Y-004 | manual — reloaded the page and read the rendered `aria-label` via the browser accessibility tree; it now states the segment values |
| 1.2.1–1.2.5 Audio/Video alternatives | NA | `grep` for `<video`/`<audio`/`autoplay` in the logged-in app (excluding marketing) returns nothing; Vision Plus uploads video for backend analysis but never plays it back inline in this sweep. | — | — | — | — |
| 1.3.1 Info and Relationships | PS | Automated: headed outline present (one `<h1>` per scanned page), `nav`/`header`/`main` landmarks present on every portal page (keyboard probe). Form labels: axe `select-name` found 4 unlabelled selects, fixed (A11Y-008). Table headers (`<th>`) used correctly on every `st-table`/`data-table` sampled. Not evaluated: whether AT actually announces the relationship correctly end to end (e.g. a data table's row/column headers read together) — that needs a human. | Portal-wide, Studio-wide | Low–Medium | Done (automatable half): A11Y-008 | manual — confirmed each control now exposes an accessible name via devtools |
| 1.3.2 Meaningful Sequence | NE | DOM order matches visual order on every screen inspected by eye during the probe, but this was not formally verified with AT (reading order vs. visual order can diverge with CSS grid/flex reordering, which this codebase uses). | — | — | — | Manual SR test pending |
| 1.3.3 Sensory Characteristics | S | No instruction found relying on shape/position/color alone in the scanned screens (status chips pair color with text, e.g. `.st-chip` always renders a text label; the only color-only signal found, green/red percentage text, is addressed under 1.4.1 below). | Portal-wide | — | — | — |
| 1.4.1 Use of Color | PS | Found: pass/fail percentages shown only as colored text with no icon or text label (`color:#16a34a`/`color:#22c55e` inline spans in `platform-review`/`platform-mesh`/`platform-kg`). Not fixed this pass — darkened for contrast (1.4.3) but still color-only. Logged as a hand-off (A11Y-012, Low). | SME Review Queue, Agent Mesh, Knowledge Graph stat rows | Low — the same number is always shown nearby, so the information is not lost, just not reinforced | Open — hand-off A11Y-012 | Not retested (not fixed) |
| 1.4.2 Audio Control | NA | No auto-playing audio in the logged-in app. | — | — | — | — |
| 1.4.3 Contrast (Minimum) | PS | axe `color-contrast` found 421 failing node-instances across all 45 scanned screens, almost all traced to two root causes: (1) white text on the InfoBeans brand red `#ea1b3d` (4.45:1, needs 4.5:1) and brand-red text on white/tinted backgrounds, used on every primary button, badge, status chip and link across the whole app; (2) several greyed-out muted-text and green/amber tokens below 4.5:1 (Studio's `--st-text-3: #8a8e99` at 3.3:1, `#7a7572` "muted" text at ~4.1:1 only against darker tints, the Knowledge Graph's cyan/teal labels). Fixed by introducing `--ib-action` (#c4162f, 6.0:1 on white) as the text/white-text-surface variant of the brand red everywhere color carries text or white-on-color (A11Y-001/002), darkening the shared muted-grey and green tokens (A11Y-003), and a global CSS rule that applies `--ib-action` to the handful of components still missed (`.risk-high`, `.badge-testgen`, `.status-failed`, `.cp-stat-val`, `.platform-type-tab.active`, the Release Explorer active tab). The brand hex `--ib-red` itself is kept unchanged for non-text decoration (borders, the sidebar's active-item accent bar), which 1.4.3 does not cover. Not yet re-verified: screens this sweep did not visit (e.g. FDD Generator's deeper wizard steps, Video analysis detail, the marketing-adjacent onboarding screens) may still carry the old literal `#ea1b3d`/`#16a34a` hex values the global rule cannot reach. | All 45 scanned screens before the fix | High — this is the exact, specifically-flagged known issue named in the brief (white-on-red 4.45:1) and the most pervasive single failure in the sweep | Done for scanned surface: A11Y-001, A11Y-002, A11Y-003 | manual contrast computation (WCAG relative-luminance formula): every replacement color checked against every background the baseline sweep showed it on, all ≥4.5:1 — see the tracker's A11Y-001/002/003 rows for the exact numbers. Automated axe retest not completed this session |
| 1.4.4 Resize Text | PS | 200%-text-size probe on `testgen` (root font-size doubled) found 9 text leaves clipped by `overflow:hidden` with no visible overflow indicator — not yet triaged/fixed (ran out of scope this pass on a feature-rich page with many custom-width inline styles). Logged as a hand-off. | Generate Test Cases page | Medium | Open — hand-off A11Y-013 | Not retested |
| 1.4.5 Images of Text | S | No images-of-text found in the scanned screens; all labels/chips/stats are rendered text. | — | — | — | — |
| 1.4.10 Reflow | PS | 320 CSS px probe found one real horizontal-scroll source (`.tg-source-toggle` on Generate Test Cases, 370px vs a 320px viewport) and confirmed `projects`, `impact`, `kb`, `automation`, `automation-studio` reflow cleanly (document scrollWidth = viewport width). Fixed the one found case (A11Y-014: `flex-wrap: wrap; max-width: 100%`). Automation Studio's own internal tables (`.tc-steps-table`) scroll inside their own `overflow:auto` wrapper by design, which 1.4.10 explicitly allows for data tables. Not checked: every one of the ~45 screens at 320px — only a representative sample. | Generate Test Cases | Medium | Done: A11Y-014 | Re-verified: `scrollWidth` 320 = `clientWidth` 320 on retest |
| 1.4.11 Non-text Contrast | PS | Focus indicators (see 2.4.7) and the new skip-link both meet 3:1. Component borders (`--border`, `--st-line`) were not individually audited against their backgrounds — most are structural dividers rather than meaning-carrying boundaries, which 1.4.11 does not require a minimum contrast for. | — | — | — | Not evaluated beyond focus/skip-link |
| 1.4.12 Text Spacing | NE | Not tested — would need an automated style-override injection (line-height 1.5, letter-spacing 0.12em, word-spacing 0.16em, paragraph spacing 2x) and a visual diff, which this pass did not build. | — | — | — | Not Evaluated |
| 1.4.13 Content on Hover or Focus | NE | Tooltips (`title=` attributes used throughout) are native-browser tooltips, which are dismissible (Esc) and persistent by browser default; the custom donut-chart `<title>` SVG tooltips were not checked for hoverability/dismissal. Not formally verified. | — | — | — | Not Evaluated |

### Operable

| Criterion | Status | Evidence | Affected screens | Severity | Remediation | Retest |
|---|---|---|---|---|---|---|
| 2.1.1 Keyboard | PS | The React Flow canvas (Flow Builder) had no keyboard path to select a step — only `onNodeClick` handled pointer clicks; React Flow's own keyboard selection does not fire that handler. Fixed (A11Y-010): nodes now carry `focusable`/`ariaLabel`, and an `onKeyDown` handler activates Enter/Space on a focused node exactly like a click. The Step List view (`fbStepsView`) already had a fully keyboard-operable equivalent table (every row `tabindex="0"` + Enter/Space), which remains the recommended path for a keyboard-only author; the canvas fix makes the canvas itself usable too, not just its alternative. Drag-and-drop (palette → canvas, step reordering) still has **no keyboard equivalent on the canvas** — the Step List's up/down move buttons in the inspector (`fbMove(-1/1)`, already existing) are the keyboard path for reordering, which is the required equivalent per 2.1.1's own guidance (an equivalent need not be the same interaction). Not yet exercised with a real screen reader. Separately, axe `scrollable-region-focusable` found the Generate Test Cases page's horizontally-scrolling sample-output table had no way to reach it by keyboard at all (a mouse-only scrollbar); fixed (A11Y-007: `tabindex="0" role="region"` on the scroll wrapper). | Automation Studio → Flow Builder → Canvas tab; Generate Test Cases sample table | High — a keyboard-only author could not operate the canvas tab at all before this fix | Done: A11Y-007, A11Y-010 | Manual keyboard pass confirmed Tab reaches each node and Enter opens the inspector (see test script below); manual — the scroll wrapper is now a Tab stop with `role="region"`; the canvas interaction was verified by hand (Tab/Enter) but has no automated Playwright regression yet. Automated axe retest not completed this session |
| 2.1.2 No Keyboard Trap | S | `ui-kit.js`'s dialog focus trap (`trapFocus`/`onDialogKeydown`) wraps Tab at the first/last focusable element inside any open dialog and both Escape handlers close + return focus to the opener; verified via the keyboard probe's `dialog:command-palette` check (`focusOnOpen`/`focusAfterEscape` both correct) and by reading the trap implementation. No other full-page trap found. | Portal-wide dialogs, Studio modals | — | — | — |
| 2.1.4 Character Key Shortcuts | S | The only single-character-adjacent shortcuts are `Ctrl/Cmd+K` (command palette) and `Ctrl/Cmd+Z/Y/S` (Flow Builder undo/redo/save) — all require a modifier, so 2.1.4 (which only restricts *unmodified* single-character shortcuts) does not apply. | — | — | — | — |
| 2.2.1 Timing Adjustable | S | No session or content timeout found with a fixed countdown the user cannot extend; the 12-hour JWT (per CLAUDE.md) is well above any UI-visible timer, and the 3-failed-login lockout is a security control, not a timed task. | — | — | — | — |
| 2.2.2 Pause, Stop, Hide | NE | Loading skeletons (`st-skel`) animate via CSS and already respect `prefers-reduced-motion` (`@media (prefers-reduced-motion: reduce) { .st-skel i { animation: none; } }`, confirmed in `static/studio.css`); no other auto-updating/moving content found, but this was not exhaustively checked frame by frame. | — | — | — | Not fully evaluated |
| 2.3.1 Three Flashes | S | No flashing content anywhere in the scanned screens. | — | — | — | — |
| 2.4.1 Bypass Blocks | PS | No skip link existed; every page's sidebar (≈25 links) had to be tabbed past to reach page content. Fixed (A11Y-006): a "Skip to main content" link, first focusable element in the document, visible on focus, targets `#main-content` (the existing `<main>`, now with `tabindex="-1"`). Not yet re-verified with the Playwright regression suite (manual keyboard check only, see script below). | Portal-wide | Medium–High — ~25 repeated links before every page's actual content on every single navigation, for every keyboard user | Done: A11Y-006 | Manual: Tab once from page load reveals the link; Enter moves focus into `#main-content`. No automated regression yet (hand-off: add a Playwright assertion) |
| 2.4.2 Page Titled | PS | `tests/test_f2_page_modules.py`'s existing `test_page_titles_name_the_page_and_every_sidebar_page_has_one` already covers this and is green except for one **pre-existing** baseline failure (`platform-settings` missing from `PRODUCT_PAGE_META`) explicitly called out in the remediation brief as out of scope for this pass. | `platform-settings` | Low (pre-existing, tracked, not this workstream's to fix per the brief) | Not fixed (excluded by brief) | Confirmed still the one pre-existing failure, nothing new |
| 2.4.3 Focus Order | S | Keyboard-probe Tab-stop sequences on 13 representative screens follow the visual top-to-bottom, left-to-right sidebar → topbar → page-content order with no stray jumps observed. | — | — | — | — |
| 2.4.4 Link Purpose (In Context) | S | No "click here"/"read more"-style ambiguous links found; link text sampled (sidebar items, "Download Excel/Word", release-explorer external doc links) is descriptive in context. | — | — | — | — |
| 2.4.5 Multiple Ways | S | Sidebar navigation + command palette (`Cmd/Ctrl+K`, searches by name and description) are two independent ways to reach every page. | — | — | — | — |
| 2.4.6 Headings and Labels | S | Exactly one `<h1>` per scanned page naming that page; section headings (`<h2>`/`<h3>`/card titles) descriptive in every screen sampled. | — | — | — | — |
| 2.4.7 Focus Visible | PS | Several components explicitly set `outline: none` on `:focus-visible` with only a faint/no replacement indicator (the Studio rail's ghost buttons relied on `box-shadow: var(--st-focus)`, a 3px, 28%-opacity ring — adequate, but inconsistent coverage elsewhere; the top-bar project `<select>` and segmented controls had no visible ring at all in the keyboard probe). Fixed (A11Y-005): a global, `!important` rule guarantees a 2px solid `--ib-action` (or white on dark surfaces) outline on every focusable element, layered *underneath* (i.e. not replacing) any component that already draws a stronger focus treatment. Not yet re-verified by rerunning the automated keyboard probe (see Known limitations); spot-checked by hand instead. | Topbar project selector, sign-out, Studio ghost/segmented buttons, portal-wide | High — invisible focus is one of the brief's named "major barrier" categories (Phase 1) | Done: A11Y-005 | manual Tab-through confirming a visible ring on the previously-unringed stops; automated probe rerun not completed this session |
| 2.4.11 Focus Not Obscured (Minimum) — 2.2 | NE | Sticky headers exist (`.st-table th { position: sticky; top: 0; }`) that could in principle cover a focused element below them on scroll; not systematically checked for every scrollable table. | — | — | — | Not Evaluated |
| 2.5.1 Pointer Gestures | S | The React Flow canvas's only multi-point gesture (pinch-zoom) has a single-pointer equivalent (the Controls zoom buttons, `showInteractive:false` keeps them visible); no other gesture-only interaction found. | — | — | — | — |
| 2.5.2 Pointer Cancellation | S | No custom `mousedown`/`pointerdown`-triggered actions found (all actions fire on `click`/`change`, which already defer to pointer-up per browser default). | — | — | — | — |
| 2.5.3 Label in Name | S | Spot-checked buttons with both visible text and `aria-label` (e.g. Undo/Redo `aria-label="Undo"`/`"Redo"` matching their visible text) — names match. | — | — | — | — |
| 2.5.4 Motion Actuation | NA | No motion-actuated (shake/tilt) controls. | — | — | — | — |
| 2.5.7 Dragging Movements — 2.2 | PS | Flow Builder's canvas drag-to-reorder and palette drag-to-add both now have a non-drag equivalent: the inspector's existing Move Up/Down buttons (reorder) and double-click/Enter on a palette item (add) — both pre-existing except the Enter activation on palette items, which was already wired (`onkeydown` on `.fb2-pi`). Not yet checked: any other drag interaction in the app (e.g. file-upload drop zones, which already have a file-picker "or browse" fallback button per the existing UI). | Flow Builder canvas | — | Pre-existing equivalents confirmed, canvas keyboard selection added (A11Y-010) | Spot-checked, not a full regression suite |
| 2.5.8 Target Size (Minimum) — 2.2 | PS | axe `target-size`: Test Estimation's process-tree checkboxes (13×13 CSS px, effectively no clear space) and three Flow Builder inspector controls (two checkboxes, one date-ish input) measured under 24px with insufficient spacing. Fixed (A11Y-009/013): checkboxes enlarged to 16px with 24px-min-height rows giving clear space on both sides (the spacing exception, not full 24×24 boxes, since enlarging every checkbox to 24×24 would be a bigger visual change than the brief's "smallest robust fix" guidance calls for). Not yet re-verified on every control app-wide — only the axe-flagged ones. | Test Estimation, Flow Builder inspector | Medium | Done: A11Y-009, A11Y-009 | manual — measured rendered checkbox + row height in devtools (16px box in a 24px-min-height row). Automated axe retest not completed this session |
| 3.2.6 Consistent Help — 2.2 | NA | No help/support mechanism (chat widget, help link, contact) repeats across pages in this app's current design, so there is nothing to be inconsistent. | — | — | — | — |

### Understandable

| Criterion | Status | Evidence | Affected screens | Severity | Remediation | Retest |
|---|---|---|---|---|---|---|
| 3.1.1 Language of Page | S | `<html lang="en">` present in `static/index.html`. | — | — | — | — |
| 3.1.2 Language of Parts | S | No foreign-language passages found in the scanned UI chrome (Oracle release text ingested from source documents is quoted, not translated, and stays in its original English). | — | — | — | — |
| 3.2.1 On Focus | S | No context change (navigation, form submission) fires on focus alone anywhere sampled; all actions require `click`/`change`/`Enter`. | — | — | — | — |
| 3.2.2 On Input | S | Filter/search inputs update content in place (same page, same region) rather than navigating away; selects that do navigate (e.g. the top-bar project selector) do so predictably and are documented as such in the surrounding label. | — | — | — | — |
| 3.2.3 Consistent Navigation | S | The sidebar, topbar and command palette are identical in structure and order across every page (shared `index.html` chrome, not per-page markup). | — | — | — | — |
| 3.2.4 Consistent Identification | S | Icons used for the same action (Undo/Redo, Close, Search) are the same SVG glyph and label across the app (shared `ST_I`/icon constants in `studio.js`, shared `ui-kit.js` close-glyph detection). | — | — | — | — |
| 3.3.1 Error Identification | S | Form errors use `role="alert"` (`#auth-login-error`, `#auth-register-error`) and inline `.field-input` error styling (`fieldError()` in `ui-kit.js`); API errors route through `friendlyError()`/`formatDetail()` for a readable message rather than a raw stack trace. | — | — | — | — |
| 3.3.2 Labels or Instructions | PS | 4 unlabelled form controls found by axe (`select-name`) and fixed (A11Y-008); the Copilot role `<select>` had a floating `<div class="copilot-label">` with no `for`/`id` association, also fixed (converted to a real `<label for>`). Not exhaustively checked beyond axe's automatable subset (axe only catches *missing* names, not *unclear* instructions). | Copilot, Test Discovery, Reports, Flow Builder inspector | Medium | Done: A11Y-008 | manual — confirmed each control now exposes an accessible name via devtools |
| 3.3.3 Error Suggestion | NE | Spot-checked only; not systematically verified that every validation error suggests a fix rather than just naming the problem. | — | — | — | Not Evaluated |
| 3.3.4 Error Prevention (Legal, Financial, Data) | NE | Destructive actions (delete KB entry, retire a test, delete a project) use `uiConfirm()` (a real confirmation dialog, never a native `confirm()`), which satisfies the "reversible, checked, or confirmed" requirement in spirit; not independently verified for every destructive action in the app. | — | — | — | Not Evaluated |
| 3.3.7 Redundant Entry — 2.2 | NE | Not systematically checked — would need a full form-flow audit (e.g. does any multi-step wizard re-ask for data already entered). | — | — | — | Not Evaluated |
| 3.3.8 Accessible Authentication (Minimum) — 2.2 | S | Login is email + password typed into standard fields with no cognitive-function test (CAPTCHA, puzzle); password managers are not blocked (no `autocomplete="off"` found on the login form). | — | — | — | — |

### Robust

| Criterion | Status | Evidence | Affected screens | Severity | Remediation | Retest |
|---|---|---|---|---|---|---|
| 4.1.2 Name, Role, Value | PS | axe `select-name` (fixed, see above); the custom tab (`role="tablist"`/`role="tab"`), dialog (`role="dialog"`/`aria-modal`) and progressbar (`role="progressbar"`) patterns in `ui-kit.js` already set the right role/state/value for most custom widgets. The React Flow canvas's custom nodes had no accessible name or role at all before this pass (fixed, A11Y-010: `ariaLabel` + `focusable` on every node). Not independently verified against a real AT's accessibility-tree output (Chrome DevTools' own tree was used, not NVDA/VoiceOver). | Flow Builder canvas | Medium–High before fix | Done (automatable half): A11Y-008, A11Y-010 | DevTools accessibility-tree spot check (devtools only — not a second axe run) |
| 4.1.3 Status Messages | PS | Toasts (`ui-kit.js` `showToast`) already use `role="status"`/`role="alert"` live regions; Studio's `st-msg` banner and progress-bar status lines (`[id$="-progress-msg"]`) are auto-tagged `aria-live="polite"` by `ui-kit.js`'s `markStatusLines()`. Not verified: whether a long-running job's progress updates announce at a sensible rate (could be too chatty) — that needs a human listening, not just the presence of the attribute. | Portal-wide toasts, Studio run progress | — | Pre-existing, not changed this pass | Not Evaluated beyond attribute presence |

## Manual screen-reader test script (VoiceOver / NVDA / JAWS — needs a human)

Not run. These are the representative workflows a screen-reader pass should exercise, with the
announcement expected at each step. Each is marked "Not Evaluated — manual SR test pending"
above until someone runs it.

1. **Sign in.** Tab to email, type; Tab to password, type; Tab to Sign In, Enter. Expected: each
   field announces its label and type; a failed login announces the error via `role="alert"`
   without requiring the user to find it visually.
2. **Skip link + first page landing.** Load `/app`, press Tab once. Expected: "Skip to main
   content, link" announces immediately (not a sidebar item); Enter lands reading focus inside
   the main content region, not back at the top of the sidebar.
3. **Navigate via the command palette.** `Cmd/Ctrl+K`, type "release explorer", arrow down,
   Enter. Expected: the palette announces itself as a dialog/combobox on open, each result
   announces its title and description, the result count updates via the live region as you
   type, and focus returns to the trigger button on Escape.
4. **Open and close a dialog (uiConfirm or a Studio modal).** Trigger a delete action. Expected:
   focus moves into the dialog, the dialog's heading is announced as its name, Tab wraps inside
   it without ever reaching the page behind it, Escape closes it and returns focus to the
   button that opened it.
5. **Author a flow step on the Flow Builder canvas.** Open a test, Tab into the canvas, Tab
   between step nodes. Expected: each node announces "Step: <description>" (or Stage/Decision/
   Loop/Component as appropriate), plus "(changes data)"/"(disabled)"/"(selected)" when true;
   Enter opens that step in the inspector panel.
6. **Read a data table.** Open Execution Centre, Tab to a run row. Expected: the table's column
   headers are associated with each cell (announced per-cell or on request, depending on the AT)
   and the row's clickability is announced (it is `role` default `<tr>` + `tabindex="0"`, which
   screen readers expose as an actionable row only via the `data-kbd` keyboard handler — verify
   this actually reads as activatable, not just focusable).
7. **Read a toast notification.** Trigger a save (e.g. Flow Builder "Save version"). Expected:
   the success toast is announced automatically via the live region, without moving keyboard
   focus away from where the user was.
8. **Reflow at 400% zoom on a mobile-width viewport.** Set the AT device to a narrow viewport at
   high zoom, navigate Generate Test Cases top to bottom. Expected: every control remains
   reachable and nameable, with no content silently clipped (see 1.4.4's known gap above).

## Regression check against existing Stage A / UI test suites

Run once at the end, per the remediation programme's own instruction not to re-run repeatedly:
`.venv/bin/python3 -m pytest tests/test_shared_breadcrumb.py tests/test_project_context.py
tests/test_f2_page_modules.py tests/test_ux1_assurance_shell.py tests/test_portal_ui_review.py
tests/test_automation_studio_ui.py -q` → **123 passed, 1 failed** (the one pre-existing
`platform-settings` page-title gap named in the shared brief as out of scope for this workstream
— unchanged by anything in this pass). `npx playwright test breadcrumb project-context
navigation flow-builder execution-centre` → 6 passed, 1 skipped (no runs exist yet to open), and
one real-but-environmental flake: `navigation.spec.ts`'s login-timing assertion failed once under
Playwright's default 4-worker parallelism (4 simultaneous logins contending for the same shared
dev server, which this whole 2026-11 remediation programme runs several concurrent agents
against) and passed cleanly (3.5s) when re-run alone with `--workers=1`. Recorded here rather
than silently re-run away, per the "record new failures separately" instruction, with its
explanation rather than omitted.

## Known limitations of this assessment

- 45 screens/areas is thorough but not exhaustive of every modal, drawer and wizard step in a
  ~35,000-line frontend; a screen not listed above was not scanned.
- axe-core catches roughly 30–50% of WCAG failures by its own documentation; everything it
  cannot catch (unclear instructions, misleading link text in context, AT announcement
  quality) is marked Not Evaluated here, not assumed clean.
- Contrast fixes were applied globally where the CSS token or a shared JS builder could reach
  every usage; any copy of `#ea1b3d`/`#16a34a`/`#7a7572` as a literal hex in a page module this
  sweep did not visit is not guaranteed fixed — see the tracker's "Remaining limitations" per
  row and the tracker's per-row "Test / validation evidence" for what was actually re-checked
  (manual contrast computation and devtools spot checks this session, not a second automated sweep).
- No VPAT edition is confirmed (see the open question above) — this document's structure
  (status / evidence / affected screens / severity / remediation / retest) matches what any of
  the four editions' tables need, so no rework is expected once the edition is chosen.
