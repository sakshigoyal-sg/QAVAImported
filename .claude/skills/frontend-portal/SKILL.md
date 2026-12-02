---
name: frontend-portal
description: Use for how the SPA is built: page system, design tokens, API calls, state, job polling, adding a page, removed features and pitfalls (static/portal.js, workspace-nav.js).
---

# Skill: Frontend Portal Development

Use this skill when making changes to the frontend (portal.js, index.html, style.css), adding new pages, modifying the design, or understanding the frontend architecture.

---

## Architecture

Single-page application (SPA). No framework — vanilla JS + HTML + CSS.

| File | Role |
|---|---|
| `static/index.html` | Full SPA — all page HTML in `<div id="page-*" class="page hidden">` |
| `static/portal.js` | All JS — ~10,825 lines (verified 2026-09-12; grows fast, treat as approximate), page logic, API calls, state |
| `static/style.css` | InfoBeans design system — ~5,205 lines (verified 2026-09-12) |

---

## Page System

**Corrected 2026-09-12 — `showPage()` no longer exists anywhere in the
codebase (0 hits).** Navigation is `navigateTo(page)` (`portal.js:551`),
which delegates to `_doNavigate(page)` after checking for a running job on
the current page (`_pageHasRunningJob`) and warning before navigating away
if so:

```javascript
// Navigate to a page
navigateTo('testgen');       // hides all pages, shows #page-testgen (warns first if a job is running)

// Add a new page:
// 1. Add <div id="page-mypage" class="page hidden"> in index.html
// 2. Add sidebar nav item with onclick="navigateTo('mypage')" and data-page="mypage"
// 3. Write init/load functions in portal.js
```

**Active pages (verified against real `id="page-*"` elements in `index.html`,
2026-09-12 — this list grows; grep `id="page-` for the current set rather
than trusting this one indefinitely):**
`projects` | `testgen` | `test-chat` | `config` | `video` | `nextgen` | `fdd` | `est` | `flow-builder` | `impact` | `impact-detail` | `platform-intel` | `taxonomy-coverage` | `platform-dash` | `platform-kg` | `platform-mesh` | `platform-review` | `copilot` | `copilot-admin` | `automation` | `automation-run-detail` | `regression-suite-review` | `kb` | `history`

Note the naming drift from the old list: `test-gen` is now `testgen`, there
is no `dashboard`/`agent`/`settings` page id, and the Flow Builder,
Automation Operations, Regression Suite Review, and Platform Intel/KG/Mesh/
Review pages (all covered elsewhere in CLAUDE.md) don't appear in the old
version of this list at all.

---

## InfoBeans Design System

| Token | Value | Use |
|---|---|---|
| `--ib-red` | `#ea1b3d` | Primary brand, CTA buttons |
| `--ib-charcoal` | `#2f2f39` | Dark surfaces, modal headers, sidebar |
| `--ib-red-soft` | `#ffd0d8` | Drop shadows |
| Shadow | `8px 8px 0 var(--ib-red-soft)` | Cards, modals |
| Border radius | `4px` cards / `2px` buttons | Geometric — not rounded |

**Standard button classes:**
```html
<button class="btn-primary">Primary Action</button>
<button class="btn-outline">Secondary</button>
<button class="btn-danger">Destructive</button>
```

**Standard card:**
```html
<div class="card">
  <div class="card-header"><h3>Title</h3></div>
  <div class="card-body">content</div>
</div>
```

---

## API Calls

All authenticated requests use `_apiFetch()` — never use raw `fetch()`:

```javascript
// _apiFetch auto-attaches Authorization: Bearer <token>
const res = await _apiFetch('/api/some-endpoint', {
  method: 'POST',
  body: formData,       // or JSON.stringify(data) with Content-Type header
});
const data = await res.json();
if (!res.ok) throw new Error(data.detail || 'Request failed');
```

Auth token is stored in `_authToken` (module-level let). Set on login, cleared on logout.

---

## State Variables Convention

Page-level state uses module-level `let` with prefix:
```javascript
let kbUploadFile = null;           // KB page — current selected file
let _agentInterval = null;         // Agent page — polling interval handle
let _impactJobId = null;           // Impact page — current job ID
```

---

## Job Polling Pattern

Most jobs (test gen, impact, video) are async. Standard polling pattern:
```javascript
// Start job → get job_id
const { job_id } = await _apiFetch('/upload', ...).then(r => r.json());

// Poll every 3s
const poll = setInterval(async () => {
  const status = await _apiFetch(`/status/${job_id}`).then(r => r.json());
  if (status.status === 'completed') {
    clearInterval(poll);
    showResults(status);
  } else if (status.status === 'failed') {
    clearInterval(poll);
    showError(status.error);
  }
}, 3000);
```

---

## Adding a New Page — Checklist

1. `index.html`: add sidebar `<li>` with `onclick="navigateTo('mypage')"` and `data-page="mypage"`
2. `index.html`: add `<div id="page-mypage" class="page hidden">` with content
3. `portal.js`: add init function, wired into `_doNavigate()`'s per-page dispatch
4. `portal.js`: add API call functions using `_apiFetch`
5. `style.css`: add page-specific styles scoped to `#page-mypage`

---


## Supporting reference

File lists, verification, pitfalls and operational detail: [reference.md](reference.md).

## Extracting a page out of `portal.js` (pattern in the tree since 2026-12-02)
`portal.js` is about 13.5k lines. Two pages were moved out by Codex's framework cleanup: `static/pages/estimation.js` plus `estimation.css`, and `static/pages/config-workbook-review.js`, each loaded from `static/index.html` with a versioned tag (`<script src="/pages/estimation.js?v=1">`; bump `?v=` when the file changes). Page functions stay global because inline handlers and `navigateTo` call them by name. `tests/test_portal_capability_assets.py` drives the moved pages in a real browser (Python Playwright; skipped when it is not installed). Rules: move one page per change, keep behaviour identical, run that test plus `tests/test_portal_ui_review.py`, and do not bundle cosmetic edits. Measured baseline and remaining candidates: `docs/engineering/framework-architecture-baseline.md`.

