# Skill: Frontend Portal Development

Use this skill when making changes to the frontend (portal.js, index.html, style.css), adding new pages, modifying the design, or understanding the frontend architecture.

---

## Architecture

Single-page application (SPA). No framework — vanilla JS + HTML + CSS.

| File | Role |
|---|---|
| `static/index.html` | Full SPA — all page HTML in `<div id="page-*" class="page hidden">` |
| `static/portal.js` | All JS — ~5500 lines, page logic, API calls, state |
| `static/style.css` | InfoBeans design system — ~4000 lines |

---

## Page System

Each feature is a `<div class="page hidden" id="page-*">` in `index.html`. The sidebar nav links toggle visibility:

```javascript
// Navigate to a page
showPage('test-gen');        // hides all pages, shows #page-test-gen

// Add a new page:
// 1. Add <div id="page-mypage" class="page hidden"> in index.html
// 2. Add sidebar nav item with onclick="showPage('mypage')"
// 3. Write init/load functions in portal.js
```

**Active pages (sidebar nav):**
`dashboard` | `test-gen` | `impact` | `video` | `fdd` | `estimation` | `kb` | `copilot` | `agent` | `settings`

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

1. `index.html`: add sidebar `<li>` with `onclick="showPage('mypage')"` and icon
2. `index.html`: add `<div id="page-mypage" class="page hidden">` with content
3. `portal.js`: add init function `function mypageInit() {...}` called from `showPage()`
4. `portal.js`: add API call functions using `_apiFetch`
5. `style.css`: add page-specific styles scoped to `#page-mypage`

---

## Removed Features (do not re-add)

- `page-fundamental` / Nifty 500 Research — removed entirely, was a separate product
- All `/api/fundamental/*` routes — removed from `app.py`
- `.score-pill`, `.badge-sector` CSS — removed from `style.css`

---

## Common Pitfalls

- `escapeHtml()` — always use for user content in innerHTML (XSS prevention)
- `_apiFetch` — never bypass for authenticated routes, even for GET
- `showPage()` — don't manipulate `.hidden` class directly, use `showPage()`
- Page `init` functions fire every time the page is shown — guard expensive operations with a flag if needed
