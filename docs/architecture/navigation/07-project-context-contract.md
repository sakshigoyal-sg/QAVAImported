# 07 — Project-context contract (Stage A)

Status: **implemented 2026-11-07** (Stage A, part 2 of `06-implementation-roadmap.md`). Implements
Decision 4 of `02-proposed-information-architecture.md` and section 5 of `04-navigation-standards.md`.

The topbar switcher `<select id="product-project-context">` (`static/index.html:293`) is the **one**
project context for the whole portal. `static/project-context.js` exposes `window.QavaProjectContext`, the
only supported way to read, write and observe it. Stage B/C/D consumers are built against this contract.

The contract only **selects among** the projects the server already returned for this account
(`GET /api/copilot/projects`). It never grants access: every project-scoped route still runs its own
visibility check server-side (see `CLAUDE.md`, Tenant-Scope Enforcement). It never puts a project id in a URL.

## Loading

`static/index.html` loads `/project-context.js?v=…` after `ui-kit.js` and `automation_data.js` and **before**
`portal.js`, so every later script can use it. It binds to the switcher at load (the switcher is in the
static markup above the script) and lazily again if the element appears later.

## API

| Call | Returns | Behaviour |
|---|---|---|
| `get()` | `number \| null` | Live value of the switcher as a positive integer; `null` means "All projects". `"__new__"` (the "+ New project…" action) and anything non-numeric read as `null`. |
| `set(id, {source})` | `number \| null` (the id actually applied) | Sets the switcher's value **without firing `change`** (a `change` is the user's pick and navigates, see below), remembers it, and notifies. An id that is not one of the switcher's options is an invalid/stale reference and falls back to the first visible project, or `null` when there is none (doc 04 §5.5). `null`/`""` selects "All projects". |
| `subscribe(fn)` | `unsubscribe()` | `fn(detail)` on every change. A throwing subscriber is logged and never stops the others. |
| `'qava:project-change'` on `document` | — | `CustomEvent` whose `detail` is `{projectId, previousProjectId, source}`; `subscribe` is a thin wrapper over it, so both see the same single dispatch. `QavaProjectContext.EVENT` holds the name. |
| `validate(id, visibleIds)` | `number \| null` | `id` when it is one of `visibleIds` (ids or numeric strings), else `null`. |
| `resolve({topbar, remembered, visibleIds})` | `number \| null` | Precedence **topbar → remembered → first visible → null** (doc 04 §5.1, mirrors `studio.js:207-211`). Each option defaults to the live state (`get()`, `remembered()`, `visibleIds()`). |
| `remembered()` | `number \| null` | The signed-in user's persisted project, or `null`. |
| `visibleIds()` | `number[]` | The project ids that are options in the switcher (what the server returned). |
| `sync({source})` | `boolean` | For code that wrote `select.value` directly: reconciles, remembers and notifies if it actually changed. |
| `reset({userId})` | — | Called by `portal.js`'s `_onAuthSuccess` after it resets the switcher; switches the persistence key to the new account and notifies `{projectId: null, source: 'auth'}` if a project was selected. |

`source` values in use: `'topbar'` (user pick on the switcher, or product-shell restoring it after
"+ New project…"), `'init'` (single-project pre-select), `'auth'` (account switch), `'sync'`, `'api'` (default).

**No duplicate notifications:** a notification fires only when the project id differs from the last one
notified. A `set()` to the current value, a `sync()` with nothing changed, or product-shell putting the
previous value back after "+ New project…" all fire nothing.

**Direct user changes:** the module listens to the switcher's own `change` event, so a user pick is
remembered and notified (`source: 'topbar'`) even though the write never went through `set()`. Its
listener is registered before product-shell's and ignores `"__new__"`.

## Persistence

- `localStorage['qava.projectContext.u<userId>']` = the project id as a decimal string. Nothing else is
  stored — never a token or a project name.
- Keyed by `_currentUserId` (set in `portal.js`'s `_onAuthSuccess`), passed explicitly through
  `reset({userId})`. With no signed-in identity nothing is persisted, so one account can never inherit
  another's choice (doc 04 §5.7). Choosing "All projects" removes the key.
- Every storage access is in `try/catch`; with storage blocked the context still works in memory.

## What the topbar owner does today (behaviour preserved exactly)

- `static/pages/product-shell.js:379-382` — `_productShellSelectProject()` writes through
  `QavaProjectContext.set` (falls back to the original direct `.value` write if the module is absent).
- `product-shell.js:424` — single-project accounts are pre-selected through it (`source: 'init'`); multi-project
  accounts still start on "All projects". Same options (`All projects`, one per visible project, `+ New project…`).
- `product-shell.js:428-438` — the user-pick `change` listener is unchanged: it still navigates to Projects and
  opens the detail; after "+ New project…" it restores the value through the contract (`source: 'topbar'`).
- `static/portal.js:343-351` — `_onAuthSuccess` still resets the switcher to "All projects" and clears
  `dataset.loaded` exactly as before, then calls `QavaProjectContext.reset({userId})`.

**Restore on reload is deliberately not switched on yet.** Doc 04 §5.6 proposes restoring a multi-project
account's last choice into the switcher after a reload. The contract persists it and `resolve()` already applies
the precedence, but `productShellInit` does not apply `remembered()` to the switcher, because that changes the
default a multi-project user sees today (and the switcher's selection alone does not navigate). Switching it on is
one line in `productShellInit` once product decides; see Open questions.

## Consumers still on their own store (Stage B/C/D migration)

| Consumer | Where | Today | Migration |
|---|---|---|---|
| Automation Studio | `static/pages/studio.js:207-211` (read), `:254-258` `stSyncTopbarProject`, `:263` `localStorage['st.pid']` | Already reads the topbar first (the reference behaviour) but writes `select.value` directly, so the contract does not notify on a Studio switch. | Replace the direct write in `stSyncTopbarProject` with `QavaProjectContext.set(st.pid, {source: 'studio'})` and the precedence block with `resolve({visibleIds: st.projects.map(p => p.id)})`; fold `st.pid` into the contract's per-user key. Not done in Stage A: Studio is not subscribed because re-rendering it on a topbar pick changes its behaviour (the topbar pick navigates away to Projects today). |
| Feature Adoption | `static/pages/feature-adoption.js:107` | Reads the switcher's value directly on first load. | Use `QavaProjectContext.resolve({visibleIds: fa.projects.map(p => p.id)})`. |
| Configuration Review | `static/pages/config-review.js:46` (`crv.projectId`), `:110`, `:224` `crvOnProject` | Fully independent project state (doc 01 §5). | Stage B: initialise from `resolve()`, write with `set()`, and `subscribe()` to re-load when the context changes while the page is open. |
| Legacy Automation page | `static/portal.js:8012`, `:8044`, `:8063`, `:8072` (`window._automationProjectId`); `static/pages/regression-suite-review.js:426` | Own global. | Stage C (page retired/renamed): read `get()`/`resolve()`, write `set()`. |
| Project Overview detail | `static/portal.js:10631`, `:10754-10758` (`window._pdCurrentProjectId`), readers such as `:10802` | Own global for the open project. | Stage C: `pdOpenDetail` calls `set(projectId, {source: 'projects'})`; readers move to `get()`. |

Rules every migrated consumer must follow (doc 04 §5):

1. **Read** with `resolve({visibleIds})` against the consumer's own freshly loaded project list, never a cached id.
2. **Write** only with `set()`; never assign `select.value` (if unavoidable, call `sync()` straight after).
3. **Observe** with `subscribe()` and unsubscribe when the page is left (`F2UI.onPageLeave`).
4. **Foreign records** (§5.4): on a change, close any open record whose `project_id` is not the new project.
5. **Unsaved edits** (§5.2/5.3): the dirty-state leave protection must run *before* `set()` is called. The
   contract has no veto hook yet; the user-pick path in product-shell is where that check belongs (Stage B).
6. Treat `null` as "All projects", not as "no access".

## Tests

- `tests/test_project_context.py` + `tests/js/project_context_harness.js` — the contract in isolation (Node vm,
  DOM stub): read, write, notify payload, de-duplication, direct user change, "+ New project…", invalid-reference
  fallback, precedence, per-user persistence, auth reset, blocked storage, missing switcher; plus source guards
  that the owner writes through the contract and the script loads before `portal.js`.
- `tests/playwright/project-context.spec.ts` — live smoke against the dev server: the module mirrors the switcher,
  a user pick still navigates to Projects and notifies at most once.

## Open questions

1. Should a multi-project account's last choice be restored into the switcher on reload (doc 04 §5.6)? Persisted
   and resolvable today, not applied.
2. A veto/confirm hook for unsaved edits before a switch (doc 04 §5.2) — part of the contract, or kept in the
   product-shell user-pick handler?
3. `set()` with an invalid id falls back to the first visible project (doc 04 §5.5). For a multi-project account that
   differs from the switcher's own default ("All projects"); no current caller passes an invalid id.
