# Phase 1 — Deployment-gap analysis: `main` vs `develop`, VAPT-001 to VAPT-042 (2026-11-10)

> **Local repository analysis only.** This compares two git branches and re-uses the local
> re-verification from [`09-local-reverification-2026-11-10.md`](09-local-reverification-2026-11-10.md).
> **No remote host was contacted and no deployment was tested.** Every "verified" below means *verified in
> local code / in-process tests*, never on a running server. No code was changed; nothing was committed.

## 0. The one thing to take away

Shipping `develop` as-is is **not** a straight security win. It closes three High findings (VAPT-001/002/003)
and part of a fourth (VAPT-004), but it **introduces** new vulnerable code that does not exist on `main` at
all — the Automation Studio and config-platform modules carry VAPT-008, 011, 014, 020, 023 (part), 026, 032
and 042. So a deploy must be paired with fixes for those, or it trades three fixed High issues for a set of
new Medium/Low ones.

| Bucket | Meaning | Findings |
|---|---|---|
| **A. Deploy fixes it** | Vulnerable on `main`, fixed on `develop`, regression test passes | VAPT-001, 002, 003 |
| **B. Deploy fixes it partly** | Part fixed on `develop`, part still open on both | VAPT-004 |
| **C. On `main` AND still open on `develop`** | Deploying `develop` does **not** fix; needs code work | VAPT-005, 006, 007, 009, 010, 012, 013, 015, 016, 017, 018, 019, 022, 024, 025, 027, 028, 029, 031, 034, 035, 037, + `main` parts of 021, 023, 030 |
| **D. New on `develop` (not on `main`)** | Risk **arrives with** the `develop` deploy | VAPT-008, 011, 014, 020, 026, 032, 042, + `develop` parts of 021, 023 |
| **E. Config / runtime, not pure code** | Depends on deploy settings, not the branch | VAPT-001 (env vars), 010 (bind host), 028 (Python runtime) |
| **F. Not established here** | Needs a look or live check | VAPT-033, 036, 038, 039, 040, 041 |

## 1. Branch facts (verified locally)

| | Value |
|---|---|
| `origin/main` | `34174ce`, 2026-10-29 ("Merge branch 'develop' into 'main'") |
| `origin/develop` | `415a414`, 2026-11-10 (= local `feature/automation-studio`, 0 ahead / 0 behind) |
| Gap | `develop` is **41 commits / ~1,970 files** ahead of `main` |
| Demo (`demo.oracleai.creatingwow.in`) deployed version | **UNKNOWN — not verified in this phase.** Stage A (2026-11-10) *passively* observed the live `/openapi.json` matching `main` (211 ops, no `develop`-only routes, `/auth/save-key` still present), but that was earlier, was not re-checked here, and I did not contact the host. Treat as UNKNOWN. |
| Production (`oracleai.creatingwow.in`) | Same basis as above: inferred `main`-like from Stage A; not verified here. |

**Spot-checks run against `origin/main` and `origin/develop` this phase (git grep / cat-file), confirming the
report's "applies to live" column is sound:**

- VAPT-001: `core/seed_accounts.py` has 1 ENV reference on `main` vs 10 on `develop` (the production gate). ✔
- VAPT-004: `/api/admin/platform-keys` and `require_super_admin` exist **only** on `develop` (0 on `main`). ✔
- VAPT-002/003: `safeHref` count 4 (`main`) → 7 (`develop`); KB priority class `replace(/\s+/g,'-')` (`main`,
  raw) → `replace(/[^A-Za-z0-9_-]+/g,'-')` (`develop`, safe char-class). ✔
- VAPT-007: `check_zip_bomb` / `core/security_utils.py` **absent on `main`**, present on `develop`. ✔
- VAPT-005/006 tenant gate: `core/scope_context.py`, `core/kb_scoped_queries.py` **absent on `main`**. ✔
- Develop-only modules **absent on `main`**: `core/automation_studio/routes.py`, `core/config_platform/routes.py`,
  `core/request_guard.py`. ✔ (This is why bucket D exists.)

## 2. Full table (VAPT-001 to VAPT-042)

Columns: **Sev** · **On main?** (is the vulnerable code on `main`) · **Fixed on develop?** · **Reg test** (does a
fix regression test pass locally) · **Verified** (always *local only* this programme) · **Affects** · **Action / priority**.

| ID | Sev | On `main`? | Fixed on `develop`? | Reg test | Affects (code basis) | Action · priority |
|---|---|---|---|---|---|---|
| 001 Default passwords | High | Yes (no ENV gate) | **Yes** | **Pass** (4) | main-like deploys; env-dependent | Deploy `develop` **with** `ENV=production` + `*_PASSWORD` set. Ops must confirm prod env vars (PRE-009). **P1** |
| 002 Copilot/chat XSS | High | Yes | **Yes** | **Pass** (11 + Chromium) | main-like deploys | Ship `develop`. **P1** |
| 003 KB priority XSS | High | Yes | **Yes** | **Pass** (2 + Chromium) | main-like deploys | Ship `develop`. **P1** |
| 004 Demo platform-admin | High | **Partly** | **Partly** | Partial (2 pass) | both; demo accounts | Keys/prompts/lead-export now super_admin (fixed). KB approve/reject/delete, KG reindex, mesh dispatch, FSCR conn still demo-reachable — **pending your decision**. **P1 (decision)** |
| 005 Chat-upload project id | Med | Yes | No | PoC reproduces | both | `resolve_scope` before `create_chat_session`. **P1 (tenant isolation)** |
| 006 Unscoped KB helpers | Med | Yes (wider) | No | PoC reproduces | both | Route 3 helpers through `kb_scoped_queries`. **P1 (tenant isolation)** |
| 007 Zip-bomb guard | Med | Yes (none) | No | PoC reproduces (route level) | both | `check_zip_bomb` in `validate_upload` + parsers. **P2** |
| 008 Membership role ignored | Med | **No (develop-only)** | No | PoC reproduces | **develop deploy only** | `effective_permission` = min(account, membership). Arrives with the Studio/config deploy. **P2** |
| 009 Test-data catalog | Med | Yes (worse) | No | PoC reproduces | both | Key catalog by project/org id. **P1 (tenant isolation)** |
| 010 uvicorn 0.0.0.0 | Med | Yes | No | code re-checked (`app.py:13183`) | both; runtime | Default `HOST=127.0.0.1` + set in `start_server.sh`; confirm :8000 closed at the edge. **P2 (ops)** |
| 011 Owner self-approves FSCR | Med | **No (develop-only)** | No | PoC reproduces | **develop deploy only** | Refuse copilot approve on FSCR profiles; bound expiry. **P2** |
| 012 org_admin global ops | Med | Yes | No | PoC reproduces | both | super_admin-only platform ops; drop `MANAGE_INGESTION` from org_admin. **P2** |
| 013 Viewer not enforced | Med | Yes | No | PoC reproduces | both | `require_permission(CREATE_JOB)` on LLM routes + project-create. **P2** |
| 014 Studio add-member oracle | Med | **No (develop-only)** | No | PoC reproduces | **develop deploy only** | Same-org only; uniform response; pending invites. **P2** |
| 015 CSV formula injection | Med | Yes | No | PoC reproduces (real route) | both | `csv_safe` both KG export sinks; single helper. **P2** |
| 016 Lockout / single-token logout | Med | Yes (no per-IP) | No | PoC reproduces | both | Progressive back-off; per-user revocation epoch. **P2** |
| 017 /health discloses stack | Med | Yes (seen live, PRE-004) | No | PoC reproduces | both | Return status only. **P2** |
| 018 Marketing build scripts public | Med | Yes | No | PoC reproduces | both | Move scripts out of `static/` or allow-list suffixes. **P3** |
| 019 LLM call traces keep doc text | Med | Yes | No | PoC reproduces | both | Drop previews; retention. **P3 (privacy)** |
| 020 LLM routes outside gate | Med | **No (develop-only)** | **Partly (incidental)** | No fix test | **develop deploy only** | Discovery route now gated (by Phase 3, no test); 3 config-platform routes still outside. Add to gate + matrix test. **P2** |
| 021 Agents bypass daily budget | Med | **Partly** | No | PoC reproduces | both (Copilot) + develop (tool_llm) | `check_call_budget` in `chat_turn` and `query_engine`. **P3** |
| 022 Test-chat runs Claude CLI | Med | Yes | No | PoC reproduces | both | Empty cwd, minimal env, no settings. **P2** |
| 023 No SoD in approvals | Med | **Partly** | No | PoC reproduces | both (flow) + develop (Studio/config) | Approver ≠ author; require IN_REVIEW; `allow_draft=False` for scheduled. **P2** |
| 024 Log forging CR/LF | Med | Yes | No | PoC reproduces | both | Escape CR/LF; JSON logs in prod. **P3** |
| 025 Unvalidated /api/batch/upload | Med | Yes | No | code present | both | Remove/harden route; `_read_upload_limited`. **P3** |
| 026 Studio env URL SSRF | Med | **No (develop-only)** | No | PoC reproduces | **develop deploy only** | `validate_outbound_url` on base_url + pinned resolution. **P2** |
| 027 Security events not logged | Med | Yes | No | PoC reproduces | both | `log_security_event` helper. **P3** |
| 028 EOL Python 3.9 / deps | Med | Yes (same runtime) | No | pip-audit (Stage B) | both; runtime | Upgrade interpreter; re-pin. **P2 (ops)** |
| 029 Job-stat self-XSS | Low | Yes | No | code present | both | `escapeHtml` both values. **P3** |
| 030 Prompt-injection fencing partial | Low | **Partly** | No | PoC reproduces | both | Shared `prompt_safety.fence()` everywhere. **P3** |
| 031 CGNAT treated public | Low | Yes | No | PoC reproduces | both | `is_global`-based check. **P3** |
| 032 Runner tokens never expire | Low | **No (develop-only)** | No | PoC reproduces | **develop deploy only** | Token TTL + rotation; throttle recorder claim. **P3** |
| 033 Outer-middleware no CSP | Low | **Unknown** | No | not re-tested | needs check | Outermost ASGI header middleware. **P3** |
| 034 Release code path traversal | Low | Yes | No | PoC reproduces (case-insens. FS) | both | Validate `^\d{2}[A-D]$`. **P3** |
| 035 Webhook URL in localStorage | Low | Yes | No | code present | both | Key by user id; clear on logout. **P3** |
| 036 Hand-quoted JS handlers | Info | Not checked | No | — | needs check | `jsArg`; lint test. **P4** |
| 037 CORS allow_credentials | Info | Yes | No | code present | both | `allow_credentials=False`. **P4** |
| 038 Event booth email in storage | Info | Not checked | No | — | needs check | Clear on idle. **P4** |
| 039 Error reflection / DNS oracle | Info | Not checked | No | — | needs check | One generic URL error. **P4** |
| 040 Content-Disposition from path | Info | Not checked | No | — | needs check | Restrict filename chars. **P4** |
| 041 Evidence-pack GET state write | Info | Not checked | No | — | needs check | Validate release; no state on GET. **P4** |
| 042 FSCR path check skips Windows paths | Info | **No (develop-only)** | No | test fails on Windows | **develop deploy only, Windows host only** | Normalise separators in `_validate_args`. **P4** |

## 3. What this means for the deploy decision

1. **Deploy `develop` to close the three High client-/auth-side issues (001/002/003)** — but only together with
   (a) the production env vars for 001, and (b) fixes for the bucket-D items the same deploy introduces
   (008, 011, 014, 020, 026, 032 — all in the new Automation Studio / config-platform surface).
2. **Tenant-isolation trio (005, 006, 009)** is the highest-value code work: three independent cross-tenant
   paths, all present on `main` today, none fixed by the deploy.
3. **VAPT-004 remainder** is a product decision, not code: which platform-admin actions demo accounts keep.
4. Everything in this document is **local only**. Whether any of it matches `demo.oracleai.creatingwow.in`
   is **UNKNOWN** until that environment's build is identified by someone with access to it, and the live
   checks in the Phase 2 pack are run there.

## 4. Evidence basis

- Branch diff + per-file `git grep`/`cat-file` spot-checks (section 1), this phase.
- Local re-verification `09-local-reverification-2026-11-10.md` (regression tests + PoCs), this programme.
- Detailed findings and the "applies to live" assessments in `02-detailed-vapt-report.md` / `06-remediation-tracker.csv`.
- Demo/production deployed versions: **not tested** here.
