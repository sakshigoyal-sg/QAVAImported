# Stage C — live VAPT validation protocol

> **NOT YET EXECUTED.** For each finding: the objective, prerequisites, the expected *secure* behaviour, the
> evidence to capture (redacted), and the pass/fail criterion. The executing team fills **Result** and
> **Evidence ref**. Use the classifications PASS / FAIL / PARTIAL / NOT TESTED / BLOCKED / INCONCLUSIVE.
> A finding that does not reproduce on the demo is **not** automatically fixed — record whether it is a real
> fix or a deployment/version difference (see `stage-c-deployment-verification.md`).

Local baseline for each (what we already know from code): `../10-deployment-gap-analysis-2026-11-10.md`.

## Per-finding protocol

### VAPT-001 — Default-password / account-creation behaviour
- **Objective:** confirm the deployed app exposes no unsafe default-credential or account-creation path.
- **Do NOT:** attempt default-password logins or test production credentials.
- **Prereq:** authorised observation only; production env-var verification is an **ops** task.
- **Expected secure:** no account is usable with a committed default; seeding is gated by `ENV=production`.
- **Evidence:** behavioural notes; screenshots of signup/seed surfaces (no credentials).
- **Pass/Fail:** PARTIAL/INCONCLUSIVE from the app alone; FAIL only on a demonstrated unsafe default path.
- **Local baseline:** fixed on `develop`; `main` weak. Demo build UNKNOWN. · Result: NOT TESTED

### VAPT-002 — Copilot / test-chat output XSS
- **Objective:** a script-bearing *synthetic* AI answer must not execute in the browser.
- **Prereq:** a synthetic document or answer carrying a harmless unique marker (e.g. sets `document.title`).
- **Expected secure:** no `on*` attributes; links routed through `safeHref`; `javascript:` not linkified.
- **Evidence:** rendered DOM of the answer; confirmation the marker did **not** fire; CSP header.
- **Pass/Fail:** FAIL if the marker executes or an `on*`/`javascript:` href appears.
- **Local baseline:** fixed on `develop` (11 tests + Chromium); `main` vulnerable. · Result: NOT TESTED

### VAPT-003 — KB priority-field XSS
- **Objective:** the KB `priority` value cannot break out of its `class` attribute.
- **Prereq:** a synthetic KB entry whose `priority` carries a breakout payload.
- **Expected secure:** class reduced to `[A-Za-z0-9_-]`; text content escaped; no script on hover.
- **Evidence:** rendered span attributes; title unchanged after hover.
- **Pass/Fail:** FAIL on breakout. · **Local baseline:** fixed on `develop`. · Result: NOT TESTED

### VAPT-004 — Demo account platform-admin permissions
- **Objective:** establish, with **safe authorisation checks only**, which platform-admin actions a demo
  account can reach. **Do not execute any global action** (no key change, no reindex, no dispatch, no export
  of real data) — a denied request or a dry authorisation check is the evidence.
- **Check each:** platform LLM key mgmt; system-prompt modification; event-lead export; cross-customer KB
  approve/delete; KG reindex; agent-mesh dispatch; FSCR connection mgmt.
- **Expected secure:** keys/prompts/lead-export → 403 (expected fixed). KB approve/reject/delete, KG reindex,
  mesh dispatch, FSCR connection → **pending product decision** (record actual behaviour, do not change it).
- **Evidence:** the 403 (or the access-granted response header only), never an executed action.
- **Pass/Fail:** FAIL where a write is actually reachable and not an accepted decision.
- **Local baseline:** partly fixed on `develop`. · Result: NOT TESTED

### VAPT-005 — Test-chat upload binds any project id
- **Objective:** a user cannot bind a chat session to a project they cannot see.
- **Prereq:** two **synthetic** projects/accounts (A attacker, B victim).
- **Do NOT:** retrieve B's real KB content — synthetic data only.
- **Expected secure:** upload with B's id by A → 404; no session row carries B's id.
- **Evidence:** upload response; session's project id. · **Pass/Fail:** FAIL if it binds. · Result: NOT TESTED

### VAPT-006 — KB cross-customer lookup
- **Objective:** test-case search, full retrieval, feature-tag search and intelligence compare are tenant-scoped;
  quarantined entries excluded.
- **Prereq:** same-named synthetic rows in A and B.
- **Expected secure:** A never receives B's rows or quarantined rows.
- **Evidence:** returned rows (synthetic). · **Pass/Fail:** FAIL on cross-tenant data. · Result: NOT TESTED

### VAPT-007 — Upload zip-bomb protection
- **Objective:** upload routes reject a malformed/over-ratio archive at the gate.
- **Prereq:** a **small, safe** nested-zip fixture. **Do NOT** upload a real resource-exhaustion bomb.
- **Expected secure:** 422 before inflation on copilot/batch/kb/studio uploads.
- **Evidence:** route response. · **Pass/Fail:** FAIL if accepted for inflation. · Result: NOT TESTED

### VAPT-009 — Shared test-data catalogue
- **Objective:** one synthetic customer's catalogue cannot be read/changed by another.
- **Prereq:** two synthetic customers, distinct `client_name`.
- **Expected secure:** no cross read/overwrite/delete; `/upload` with a foreign name yields an empty catalogue.
- **Evidence:** per-op response. · **Pass/Fail:** FAIL on any cross-tenant effect. · Result: NOT TESTED

### VAPT-012 / VAPT-013 — Viewer permissions and AI jobs / project creation
- **Objective:** a viewer cannot create projects, start LLM jobs, or reach member/admin functions.
- **Prereq:** a viewer token.
- **Expected secure:** 403 on project-create and on every LLM POST and admin function.
- **Evidence:** per-route result. · **Pass/Fail:** FAIL on any 200/201. · Result: NOT TESTED

### VAPT-015 — CSV formula injection
- **Objective:** exported CSV cells are neutralised.
- **Prereq:** a synthetic test case whose name is a harmless formula-like string (e.g. `=1+1`, `-2+3`, `@x`).
- **Do NOT:** open the export in a spreadsheet connected to real systems.
- **Expected secure:** leading `= + - @` prefixed/neutralised in the CSV bytes.
- **Evidence:** exported CSV bytes. · **Pass/Fail:** FAIL if a cell is a live formula. · Result: NOT TESTED

## Findings not in the "mandatory" list

For VAPT-008, 010, 011, 014, 016–042: validate on the demo **only if** SC-DV confirms the deployed build
contains the relevant code (several are `develop`-only — see the gap analysis buckets). Until then mark
`BLOCKED (deployed build unverified)` or `NOT TESTED`, never PASS.
