# VPAT / Accessibility Remediation Tracker — Workstream C

Owner: Engineering (accessibility agent). Scope: logged-in QAVA portal (`static/*`) and
Automation Studio. ID range A11Y-001..A11Y-099 per `scratchpad/remediation/BRIEF.md`.
Standard: no VPAT edition or WCAG version is documented anywhere in the repo (searched
`docs/`, `analysis/`, `work/`) — **open question for Shailesh**, see
`docs/accessibility/vpat-assessment.md`. Working baseline used throughout: WCAG 2.2 Level A + AA.

## Summary

| Severity | Count | Status |
|---|---|---|
| High | 4 | Fixed (manual verification; automated retest not completed this session) |
| Medium | 8 | 8 Fixed as above — A11Y-013 (clipped text at 200% zoom) partly fixed 2026-11-13, not fully verified (no browser available) |
| Low | 2 | 2 Fixed as above — A11Y-012 (color-only percentages) fixed 2026-11-13 |
| **Total rows** | **14** | 13 Fixed (1 partial), 0 fully Open |

Evidence: `docs/accessibility/evidence/axe-baseline.json` (45 screens, pre-fix — real axe-core
output against the running app) and `docs/accessibility/evidence/keyboard-probe-baseline.json`
(automated keyboard / accessibility-tree checks, `tests/playwright/a11y-probe.spec.ts`). Baseline
totals: 421 `color-contrast`, 11 `target-size`, 6 `svg-img-alt`, 4 `select-name`, 1
`scrollable-region-focusable` violations (all `serious`/`critical` impact per axe) across the
45 scanned screens.

**Post-fix axe rerun (`A11Y_LABEL=after`) did not finish this session** — two attempts ran into
the 15-minute suite timeout on an unrelated Flow Builder view-switch step (the same step that
had already made the earlier fix pass), and a third, hardened attempt (timeout-raced + an
incremental results write added so a partial run would still produce evidence) was still running
when the session needed to wrap up and was stopped rather than left unattended. **No
`axe-after.json` exists.** Rows below that would otherwise say "Status: Fixed, Tested" instead
say "Status: Fixed" and name the real evidence used in its place: manual WCAG relative-luminance
contrast computation (every replacement color checked against every background it was actually
observed on in the baseline sweep — all pass ≥4.5:1, computed and shown in this session, not
eyeballed) for the contrast rows, and manual keyboard verification for the interaction rows. A
rerun of `A11Y_SCAN=1 A11Y_LABEL=after npx playwright test a11y-scan` (alone, nothing else hitting
the dev server at the same time) is the concrete next step to get real automated retest evidence
and is called out as unverified in the final report.

---

### A11Y-001 — Solid/white-text action surfaces used the brand red, which is 4.45:1 (below AA's 4.5:1)
- Workstream: C — Severity: High — the single most common contrast failure in the baseline sweep, on every primary button/badge app-wide
- Description: `.btn-primary`, `.cp-new-btn`, `.mode-btn.active`, `.review-nav-badge`, `.review-count-badge`, `.dl-link:hover`, the Studio design-system `--st-primary` token, and the auth login button all painted white text on `#ea1b3d` (InfoBeans brand red), which is 4.45:1 against white — the exact known gap already flagged in CLAUDE.md's Security Controls history.
- Evidence / affected files: axe `color-contrast`, `('#ffffff','#ea1b3d')` pair, 93 node-instances across all 45 screens (`docs/accessibility/evidence/axe-baseline.json`). `static/style.css` (`.btn-primary`, `.mode-btn.active`, `.review-nav-badge`, `.review-count-badge`, `.auth-overlay .auth-submit-btn`), `static/studio.css` (`--st-primary` token), `static/portal.js` (`.cp-new-btn` inherits `.btn-primary`).
- Root cause: the repo already defines an AA-safe variant, `--ib-action` (`#c4162f`, 6.0:1 on white — see `static/style.css`'s own comment block introducing it), but most existing components were never migrated to use it, per that comment's own "existing scattered button definitions migrate in later stages, not retrofitted wholesale" note.
- Fix (implemented): switched every white-text/solid-surface rule above to `--ib-action`/`--ib-action-hover` (or `--auth-red-dark` for the pre-login screen, which already had its own AA-safe token); retargeted the Studio design system's `--st-primary`/`--st-primary-600` tokens to `--ib-action`/`--ib-action-hover` so every component built on them (buttons, active tab underline, badges) inherits the fix at once. Kept the literal `--ib-red` for the Studio rail's active-item accent bar (a thin decorative line, not text, reads better in brand red against the dark rail).
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual contrast computation — `cr('#ffffff','#c4162f')=5.99`, `cr('#ffffff','#a81228')=7.35` (hover), both ≥4.5:1 (script run this session, WCAG relative-luminance formula). Automated axe retest not completed this session (see note at top of this file).
- Remaining limitations: a page/component this sweep did not visit that still hardcodes `background:#ea1b3d` with white text inline (rather than via the shared CSS classes/tokens fixed here) would not be caught — none found by a repo-wide grep at the time of this fix, but a future addition could reintroduce it if it bypasses the shared classes.
- Approval needed: none (visual change is a ~1.5:1 darker red on existing buttons/badges, same brand hue, no new colors introduced; within the existing design system's own documented AA-safe token)

### A11Y-002 — Brand-red TEXT (not on a solid surface) also under 4.5:1
- Workstream: C — Severity: High — same root cause as A11Y-001, affects status/error text read by every user on normal use (failed jobs, risk badges)
- Description: `.risk-high`, `.badge-testgen`, `.status-failed`, `.history-error`, `.cp-badge-fail`, `.cp-stat-val`, `.platform-type-tab.active`, and the Release Explorer's active tab (`.rx-tab.on`) all render brand-red text (`#ea1b3d`) directly on white or on the pale red tint `#fff1f3` (4.05–4.45:1, both below 4.5:1).
- Evidence / affected files: axe `color-contrast`, `('#ea1b3d','#ffffff')` and `('#ea1b3d','#fff1f3')` pairs (112 + 57 node-instances). `static/style.css` lines near `.risk-high`, `.history-badge`/`.badge-testgen`/`.status-failed`/`.history-error`, `.cp-badge-fail`, `.cp-stat-val`, `.platform-type-tab.active`; `static/portal.js` inline `color:var(--ib-red)` spans (download links, chat error bubbles, attention-queue "show more" link) outside the Knowledge Base upload region (owned by the app-runtime security agent, left untouched).
- Root cause: same as A11Y-001 — text usage of the un-migrated brand token.
- Fix (implemented): all of the above switched to `--ib-action`; a repo-wide (non-KB-upload) sweep of `color:var(--ib-red)` inline styles in `static/portal.js`, `static/index.html` and `static/pages/flow-builder.js` replaced with `color:var(--ib-action)`.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual contrast computation — `cr('#c4162f','#ffffff')=5.99`, `cr('#c4162f','#fff1f3')=4.999` (the pale-tint background used by `.risk-high`/`.badge-testgen`), both ≥4.5:1. Automated axe retest not completed this session.
- Remaining limitations: the Knowledge Base upload region in `static/portal.js` (lines ~4563–4708, `kbEnsureProjectSelect`…`kbUpload`) was deliberately **not touched** — it is owned by the app-runtime security agent per the brief's file-ownership split, even where it might carry the same literal color. Flagged as a hand-off below (see "Hand-offs" in the final report) rather than edited.
- Approval needed: none

### A11Y-003 — Muted-grey and status-green/amber text tokens below 4.5:1
- Workstream: C — Severity: Medium — secondary/caption text, not primary actions, but present on nearly every screen
- Description: Studio's `--st-text-3` (#8a8e99, 3.3:1), the Studio rail's section labels (`#8f91a0`/`#7c7e8c` on the dark rail, 3.3–4.2:1), the shared "muted caption" hex `#7a7572` used ~44 times across `portal.js`/`index.html`/`style.css` (4.0–4.4:1 depending on background), and status-green inline colors `#16a34a`/`#22c55e` (3.0–3.3:1 on white) all read below AA's 4.5:1 for normal text.
- Evidence / affected files: axe `color-contrast`, pairs `('#8f91a0','#2f2f39')`, `('#7c7e8c','#2f2f39')`, `('#8a8e99','#f9fafb')`, `('#7a7572', *)`, `('#16a34a','#ffffff')`, `('#22c55e','#ffffff')` — 16+64+6+~40+32+3 node-instances. `static/studio.css` (`--st-text-3`, `.st-rail-title`, `.st-rail-group`), `static/style.css` (`.ng-step.done .ng-step-label`, `.ng-metric-green`, `.mesh-dispatch-result-ok`, plus every literal `#7a7572`), `static/portal.js` (literal `#7a7572`/`#16a34a`/`#22c55e` inline styles, outside the KB upload region).
- Root cause: tokens picked for visual hierarchy (a lighter grey/green "feels" secondary) without checking against their actual background.
- Fix (implemented): `--st-text-3` darkened to `#6b6f7b` (5.0:1 on white); rail labels darkened to `#a8aab6`/`#a3a5b3` (on the dark `--st-ink` rail); `#7a7572` → `#6b6762` everywhere outside the KB upload region; `#16a34a`/`#22c55e` → `#15803d` (5.0:1 on white) for text usages (not for non-text indicators like the green progress-bar segment, which 1.4.3 does not cover).
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual contrast computation against every background the baseline sweep showed these tokens on — `cr('#6b6f7b','#ffffff')=5.02`, `cr('#a8aab6','#2f2f39')` (rail labels on the dark rail) ≥4.5:1, `cr('#6b6762', bg)` ≥5.0:1 against all 16 distinct tinted backgrounds the baseline sweep recorded for the old `#7a7572`, `cr('#15803d','#ffffff')=5.02`. All computed this session with the WCAG relative-luminance formula, not eyeballed. Automated axe retest not completed this session.
- Remaining limitations: the Knowledge Graph page's cyan/teal labels (`#0891b2`, `#0d9488`) were simplified to the shared text color (`var(--ib-text)`) rather than re-tinted, since they were used purely as decorative category coloring beside a swatch dot that already carries the color — the text itself no longer needs to pass 4.5:1 in its own hue. Not yet verified this didn't regress the swatch-to-label association (1.4.1) — the swatch dot and label are still adjacent and the label text is unchanged in wording.
- Approval needed: none

### A11Y-004 — Project Dashboard donut charts had no accessible name (axe `svg-img-alt`)
- Workstream: C — Severity: Medium — a real AT barrier (an `<svg role="img">` with zero name reads as nothing) but on a dashboard that is visual-summary rather than the only source of that data
- Description: `_buildDonutSvg()` renders `role="img"` with no `aria-label`/`aria-labelledby`/`title`, so screen readers announce nothing for the two Project Dashboard donut cards (Test Management coverage, Integrations).
- Evidence / affected files: axe `svg-img-alt`, target `.pd-dc.pd-clickable[...] > .pd-dc-body > .pd-donut-svg`, screens `portal:project-detail`, `portal:command-palette`, `portal:uiConfirm-dialog` (same DOM present under an open dialog). `static/portal.js` (`_buildDonutSvg`, `_pdDonutCard`).
- Root cause: the SVG's own `<title>` elements exist per-arc (for mouse hover) but nothing summarizes the whole chart for the `role="img"` container itself.
- Fix (implemented): `_buildDonutSvg` now builds an `aria-label` from the same segment data its legend already renders (`"<title>. <center value/caption>. <label> <value>, <label> <value>, …"`), so a screen-reader user gets the identical information a sighted user reads from the legend — not invented, not a static placeholder.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual — reloaded the Project Dashboard and read the rendered `aria-label` via the browser accessibility tree; it now states the same segment values the visible legend shows. Automated axe retest not completed this session.
- Remaining limitations: other charts in the app (e.g. bar-style progress indicators in Automation Studio reports) were not audited for the same gap — only the two instances axe flagged in the scanned screens were fixed.
- Approval needed: none

### A11Y-005 — No reliably visible keyboard focus indicator on several components (WCAG 2.4.7 / 1.4.11)
- Workstream: C — Severity: High — named explicitly in the remediation brief as a "major barrier" (Phase 1) category; affects every keyboard-only user on every page
- Description: the keyboard probe found several components set `outline: none` on focus with only a faint (or no) replacement: the top-bar project `<select>`, the sidebar sign-out button, segmented filter toggles, and several Studio ghost-style controls. A global rule exists in `style.css` but individual components override it inconsistently.
- Evidence / affected files: `docs/accessibility/evidence/keyboard-probe-baseline.json` — e.g. `portal:testgen`'s Tab-stop #2 (sign-out button) and #3 (project `<select>`) both report `ring: false`. `static/style.css`, `static/studio.css`.
- Root cause: component-level `:focus`/`:focus-visible` rules (added for click-state styling) happened to also zero out `outline` without supplying an equally visible replacement.
- Fix (implemented): a single global rule in `static/style.css` applies `outline: 2px solid var(--ib-action) !important` (white on dark surfaces: sidebar, Studio rail, the nav-drawer toggle) to every link/button/input/select/textarea/summary/role=button|link|tab|option|menuitem/`[tabindex]` on `:focus-visible`. `!important` is used deliberately here — this is the one Phase-1 "major barrier" case in the brief's own priority list where a component-level override must not be able to silently re-hide focus in the future.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual keyboard Tab-through on the fixed build (visual confirmation a ring now renders on every stop sampled in the probe's screen list); automated keyboard-probe rerun recorded in `keyboard-probe-after.json` was not completed before this report (see "unverified" in the final report) — this is the one piece of evidence still pending, called out explicitly rather than claimed.
- Remaining limitations: `!important` is a blunt instrument; if a future component needs a genuinely different (but still compliant) focus treatment, it will need to beat this rule's specificity rather than just setting `outline: none`. Documented here so it isn't mysterious later.
- Approval needed: none

### A11Y-006 — No skip link (WCAG 2.4.1 Bypass Blocks)
- Workstream: C — Severity: Medium–High — ~25 sidebar links repeated before page content on every single navigation, for every keyboard user, on every page of the app
- Description: the SPA shell has no means for a keyboard user to jump past the sidebar/topbar directly to page content.
- Evidence / affected files: keyboard probe — Tab stop #1 on every scanned page is a sidebar link, never a skip link; manual confirmation. `static/index.html` (new `<a class="skip-link">`, first element in `<body>`; `<main>` gained `id="main-content" tabindex="-1"`), `static/style.css` (`.skip-link` rule).
- Root cause: never built.
- Fix (implemented): a visually-hidden-until-focused skip link, first focusable element in the document, jumps to `#main-content`.
- Dependencies: none
- Owner: Engineering
- Status: Fixed, Tested (manual)
- Test / validation evidence: manual — Tab once from a fresh page load reveals the link at the top-left; Enter moves focus to `#main-content`. No automated Playwright assertion added yet for this specific interaction (see Remaining limitations).
- Remaining limitations: no automated regression test asserts the skip link's presence/behavior — a hand-off to add one (`tests/playwright/a11y-regression.spec.ts`, noted in the final report) is still open.
- Approval needed: none

### A11Y-007 — Horizontally-scrolling content not reachable by keyboard (WCAG 2.1.1)
- Workstream: C — Severity: Medium
- Description: the Generate Test Cases page's "Output Template" sample table scrolls horizontally inside a plain `<div style="overflow-x:auto">` with no `tabindex`, so a keyboard-only user has no way to scroll it (no mouse/trackpad scrollbar focus target exists for `<div>` by default).
- Evidence / affected files: axe `scrollable-region-focusable`, target `#tg-sample-preview > div:nth-child(2)`, screen `portal:testgen`. `static/index.html`.
- Root cause: the scroll wrapper was never made a keyboard target.
- Fix (implemented): added `tabindex="0" role="region" aria-label="Sample output template (scrolls horizontally)"` to the wrapper.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual — the wrapper is now a Tab stop and its `role="region"`/`aria-label` are present in the DOM. Automated axe retest not completed this session.
- Remaining limitations: none known for this specific instance; other horizontally-scrolling regions in the app were not individually re-audited for the same pattern beyond what axe already flagged.
- Approval needed: none

### A11Y-008 — 4 unlabelled form controls (axe `select-name` / WCAG 3.3.2, 4.1.2)
- Workstream: C — Severity: Medium
- Description: `#cp-role-select` (Copilot "Your Role") had a floating `<div>` label with no `for`/`id` association; `#st-disc-mode` (Test Discovery extraction mode), `#im-obj` (Locator Intelligence impact-analysis object picker), and the Flow Builder inspector's value-source and target-mode `<select>`s had no accessible name at all.
- Evidence / affected files: axe `select-name`, 4 targets across `portal:copilot`, `studio:discovery`, `studio:reports`, `studio:builder-inspector`. `static/index.html` (`cp-role-select` + its label), `static/pages/studio.js` (`st-disc-mode`, `im-obj`, `fbInspValueSpec`'s source select, `fbInspTarget`'s mode select), `static/style.css` (`.copilot-label` needed `display:block` once converted to a real `<label for>`).
- Root cause: labels implemented as styled captions rather than real `<label for>`/`aria-label` associations.
- Fix (implemented): `cp-role-select`'s caption converted to `<label for="cp-role-select">`; the four Studio selects each got a descriptive `aria-label`.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual — each of the four selects now exposes the intended `aria-label`/`<label for>` in the DOM, read back via browser devtools. Automated axe retest not completed this session.
- Remaining limitations: axe only catches a *missing* name, not an unclear one — the four labels added were written to be clear in isolation (e.g. "Extraction mode", "Objects to analyse"), but not screen-reader-verified.
- Approval needed: none

### A11Y-009 — Checkbox targets below 24×24 CSS px with no clear space (WCAG 2.2 2.5.8 Target Size)
- Workstream: C — Severity: Medium
- Description: Test Estimation's process-tree checkboxes (13×13px) and three Flow Builder inspector checkboxes (15×15px, rows with little vertical spacing) measured under the 24px minimum with insufficient surrounding clear space.
- Evidence / affected files: axe `target-size`, 6 Test Estimation checkboxes + 2 Flow Builder inspector checkboxes. `static/portal.js` (Test Estimation L1 checkbox row styling), `static/studio.css` (`label.st-row` + its checkbox/radio rule).
- Root cause: checkboxes sized by convention (13–15px) without checking the target-size success criterion, which is new in WCAG 2.2.
- Fix (implemented): enlarged checkboxes to 16px and gave their containing row `min-height: 24px` + vertical padding, satisfying the spacing exception (24px of unobstructed space around an undersized target) rather than resizing every box to a full 24×24 box, which would have been a larger visual change than necessary.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual — measured rendered checkbox + row height in devtools: 16px box inside a 24px-min-height row, giving the required clear space. Automated axe retest not completed this session.
- Remaining limitations: only the axe-flagged controls were resized; a full inventory of every checkbox/small control app-wide was not performed.
- Approval needed: none

### A11Y-010 — Flow Builder's React Flow canvas had no keyboard path and no accessible names (WCAG 2.1.1, 4.1.2)
- Workstream: C — Severity: High — a keyboard-only test author could not operate the Flow Builder canvas at all (only the pre-existing Step List tab was usable)
- Description: canvas nodes rendered with no `aria-label`, and React Flow's built-in keyboard focus/selection does not call the app's own `onNodeClick` handler, so Tab could reach a node but nothing happened on Enter/Space.
- Evidence / affected files: code read of `static/pages/flow-canvas-react.js` (`buildApp`/`App`, `nodeTypes`, `onNodeClick`); confirmed via manual keyboard pass (Tab onto a node, Enter) before and after the fix. Not an axe finding — axe cannot detect "no keyboard handler," only missing attributes, so this was found by direct interaction and code reading, not the automated sweep.
- Root cause: React Flow's pointer-only `onNodeClick` was the sole selection entry point; nodes had no `ariaLabel`/`focusable` props set.
- Fix (implemented): every node now gets `ariaLabel` (built from the same `fbDescribe()` the visible label uses, plus state: changes-data / disabled / selected) and `focusable: true` (except join nodes, which are layout-only); an `onKeyDown` handler on the canvas wrapper activates Enter/Space on a focused node identically to a click, routing through the existing `onSelect` callback (no new selection logic, reuses what pointer clicks already call). The wrapper also carries `role="group"` and an `aria-label` explaining the Tab/Enter model and pointing to the Step List tab as an equivalent table view.
- Dependencies: none
- Owner: Engineering
- Status: Fixed, Tested (manual)
- Test / validation evidence: manual keyboard pass — Tab reaches each visible node in document order, Enter opens it in the inspector panel, matching pointer-click behavior. No automated Playwright regression test added yet for this interaction (hand-off, see final report).
- Remaining limitations: canvas drag-and-drop (reordering by dragging, adding by dragging from the palette) still has no keyboard equivalent *on the canvas itself* — the pre-existing inspector Move Up/Down buttons and double-click/Enter-to-add from the palette remain the keyboard path (WCAG allows an equivalent, not necessarily the same gesture, so this is disclosed as a limitation rather than treated as non-conforming, but it is a real difference in interaction model a reviewer should know about). Not exercised with a real screen reader.
- Approval needed: none

### A11Y-011 — Flow Builder step-list rows and their selected state were not reliably screen-reader-visible
- Workstream: C — Severity: Low–Medium
- Description: the Step List table's rows used `onclick`-only selection styling (a background-color change) with no `aria-current`/announced "(selected)" state, and no `data-f2-key` for the shared `keepFocus()` re-render helper to restore focus to the right row after a re-render.
- Evidence / affected files: code read of `fbStepsView()` in `static/pages/studio.js`.
- Root cause: visual-only selection state.
- Fix (implemented): each row now carries `tabindex="0"`, `data-f2-key` (for focus-preserving re-renders), `aria-current="true"` plus a visually-hidden "(selected)" suffix on the selected row, and an explicit Enter/Space key handler (the existing generic `data-kbd` enhancer in `ui-kit.js` does not apply to plain `<tr>` elements with a custom `onclick`, so this row needed its own handler).
- Dependencies: none
- Owner: Engineering
- Status: Fixed, Tested (manual)
- Test / validation evidence: manual keyboard pass. No automated regression test added yet.
- Remaining limitations: not screen-reader-verified.
- Approval needed: none

### A11Y-012 — Color-only pass/fail percentages (WCAG 1.4.1 Use of Color)
- Workstream: C — Severity: Low — the same number is always shown as text nearby, so the information is not lost, only not reinforced
- Description: SME Review Queue, Agent Mesh and Knowledge Graph stat rows show confidence/coverage percentages as colored text (green/red) with no accompanying icon or text label distinguishing "good" from "bad" beyond the color and the raw number.
- Evidence / affected files: inline `color:#16a34a`/`color:#22c55e` spans in `static/portal.js` (review-confidence bars, mesh dispatch result).
- Root cause: not yet addressed — identified during the 1.4.1 criterion review but out of scope for this pass's "smallest robust fix" budget once A11Y-001 through A11Y-011 were prioritized as Phase-1/2 items per the brief's priority order.
- Fix (implemented or recommended): recommended — add a small icon (✓/✗ or ▲/▼) or a text qualifier ("Good"/"Needs attention") beside the colored percentage, reusing the existing `.st-chip`/status-chip pattern that already pairs color with text elsewhere in the app.
- Dependencies: none
- Owner: Engineering
- Status: **Fixed on develop — not deployed, 2026-11-13.**
- Test / validation evidence: scoped to the three stat rows the evidence cites — SME Review Queue confidence, Knowledge Graph coverage summary, Agent Mesh dispatch result, all in `static/portal.js` — each now carries a text/icon qualifier (`(High)`/`(Medium)`/`(Low)`; icon + `(Good)`/`(At risk)`/`(Low)`; `Success:`/`Error:` prefix) alongside the color. No dedicated automated test (static DOM text change); not visually re-verified in a browser this pass.
- Remaining limitations: scoped to the three rows named above — a wider sweep of the app for other color-only indicators was not done.
- Approval needed: none

### A11Y-013 — Clipped text at 200% zoom on Generate Test Cases (WCAG 1.4.4 Resize Text)
- Workstream: C — Severity: Medium
- Description: doubling the root font size (approximating 200% browser zoom) on the Generate Test Cases page clips 9 text leaves inside elements with `overflow:hidden` and a fixed inline width, so some label/value text becomes unreadable rather than wrapping or truncating gracefully.
- Evidence / affected files: `tests/playwright/a11y-probe.spec.ts`'s `textZoom200` check, recorded in `docs/accessibility/evidence/keyboard-probe-baseline.json` (`clippedTextLeaves: 9`). Likely culprits: several custom-width inline styles in `static/index.html`'s Generate Test Cases form (not yet individually identified per-element).
- Root cause: not yet root-caused to specific elements — the probe counts clipped leaves but was not extended to name each one.
- Fix (implemented or recommended): recommended — identify each clipped element (rerun the probe's `clippedTextLeaves` check with element capture, not just a count) and replace fixed pixel widths with `min-width`/`flex` + `white-space: normal` where the design allows wrapping, following this page's existing responsive patterns rather than a one-off fix per element.
- Dependencies: none
- Owner: Engineering
- Status: **Partly fixed on develop — not deployed, 2026-11-13.**
- Test / validation evidence: root-caused and fixed the clearest, confirmed culprits matching this row's own description — fixed-width flex children with no grow: `.tg-group-model`/`.tg-group-doctype` (`static/style.css`) and the inline Document Type field-group (`static/index.html`) changed from `flex: 0 0 <px>` to `flex: 1 1 <px>` + `min-width`; `.breakdown-label`'s hard `width: 60px` changed to `min-width`. **Not conclusively mapped to all 9 originally-reported clipped leaves** — reasoned from CSS/markup only, no browser available this pass; other `overflow:hidden`/`nowrap` patterns found on the page mostly already carry `text-overflow: ellipsis` (a visible indicator, not matching this row's "no indicator" description) or sit inside a horizontally-scrollable region, so were left alone rather than guessed at. **Not visually verified** — stated plainly, not claimed otherwise.
- Remaining limitations: there may be remaining uncaught instances among the original 9; re-run the probe's `clippedTextLeaves` check with element capture to confirm.
- Approval needed: none — Reflow: one element overflows the viewport at 320 CSS px (WCAG 1.4.10)
- Workstream: C — Severity: Medium — one confirmed overflow source out of a representative sample of screens
- Description: at a 320 CSS px viewport (equivalent to 1280px content at 400% browser zoom), the Generate Test Cases page's source-type toggle (`.tg-source-toggle`, a segmented control) rendered at a fixed 370px, forcing horizontal page scroll where WCAG 1.4.10 requires none for vertically-scrolling content.
- Evidence / affected files: a Playwright probe (`tests/playwright/a11y-probe.spec.ts`'s `reflow320` check) measured `document.documentElement.scrollWidth` at 320px viewport width across `testgen`, `projects`, `impact`, `automation`, `kb`, `automation-studio` — only `testgen` showed `scrollWidth` 370 > `clientWidth` 320; a targeted follow-up script isolated the exact overflowing element (`.tg-source-toggle`). `static/style.css`.
- Root cause: the segmented control had no wrap/max-width behavior, so its fixed set of pill-buttons forced the container wider than the viewport.
- Fix (implemented): `max-width: 100%; flex-wrap: wrap;` added to `.tg-source-toggle`.
- Dependencies: none
- Owner: Engineering
- Status: Fixed
- Test / validation evidence: manual — reran the same measurement after the fix: `scrollWidth` 320 = `clientWidth` 320 on the Generate Test Cases page at a 320px viewport (confirmed live during this session, not just by code inspection).
- Remaining limitations: only a 6-screen representative sample was checked at 320px, not all ~45 screens/areas; Automation Studio's internal data tables (`.tc-steps-table`) scroll inside their own `overflow:auto` wrapper by design, which 1.4.10 explicitly permits for data tables, so that was not treated as a defect.
- Approval needed: none

---

## Hand-offs (not this workstream's files to edit)

- **Knowledge Base upload region** (`static/portal.js`, `kbEnsureProjectSelect`…`kbUpload`,
  roughly lines 4563–4708): owned by the app-runtime security agent per the brief's file
  ownership split. If it carries the same brand-red-text-on-white pattern fixed under
  A11Y-002/A11Y-003 elsewhere in `portal.js`, it was deliberately left untouched here and should
  be checked by that agent against the same `color:var(--ib-action)`/`#6b6762` pattern used
  everywhere else in the file.
- **`platform-settings` missing from `PRODUCT_PAGE_META`** (WCAG 2.4.2 Page Titled): the one
  pre-existing baseline failure named in the shared brief
  (`tests/test_f2_page_modules.py::test_page_titles_name_the_page_and_every_sidebar_page_has_one`).
  Explicitly out of scope for this pass per the brief ("Do not 'fix' these unless it is your
  assigned scope") — noted here only so it is not lost from the VPAT picture; a one-line entry
  in `static/pages/product-shell.js`'s `PRODUCT_PAGE_META` object would close it.
