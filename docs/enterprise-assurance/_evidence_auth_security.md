# Evidence: Authentication, RBAC, Tenant Scoping, Secrets, Application Security, Audit

Repository: `oracle_test_framework`, branch `develop`, commit `25f6c81e8bab3bcac36eaa6704c107b80fc16f64` (2026-11-04 21:39:29 +0530).
All findings below were produced by reading the CURRENT file contents on disk at that commit, not by trusting CLAUDE.md or prior session summaries — each is cross-checked against the actual code, and discrepancies are called out explicitly where found.

Status labels used: **IMPLEMENTED AND VERIFIED**, **IMPLEMENTED, NOT LIVE-VERIFIED**, **PARTIALLY IMPLEMENTED**, **DESIGNED / PLANNED**, **CUSTOMER-DEPENDENT**, **INFOBEANS-DEPENDENT**, **NOT IMPLEMENTED**, **UNKNOWN / REQUIRES CONFIRMATION**.

---

## 1. Authentication

### 1.1 Password hashing — `core/auth.py:41-67`

- Scheme: `passlib.context.CryptContext(schemes=["bcrypt"], deprecated="auto")` (`core/auth.py:42`).
- Passwords are SHA-256 pre-hashed (`_pre_hash`, line 45-49) before bcrypt, specifically to avoid bcrypt's 72-byte truncation/`ValueError` on long passwords. This is a defensible, documented workaround — not a weakening (SHA-256 output is still bcrypt-hashed).
- **Status: IMPLEMENTED AND VERIFIED** (code present, logic correct, mechanism is standard).

### 1.2 Timing-safe handling of unknown emails — `core/auth.py:60-67`, `app.py:2415-2429`

```python
_DUMMY_HASH = pwd_context.hash(_pre_hash(secrets.token_hex(16)))

def burn_password_check(plain: str) -> None:
    pwd_context.verify(_pre_hash(plain or ""), _DUMMY_HASH)
```
`app.py`'s `/auth/login` route calls `burn_password_check` when `user` is `None` (line 2427-2429), so an unknown email pays the same bcrypt cost as a real failed password check before falling through to the same `record_failed_login` / audit / 401 path as a real wrong-password case. No response-content or status-code difference between "unknown email" and "wrong password" was found — both return the same `401` with the same generic message (`app.py:2438`).
- **Status: IMPLEMENTED AND VERIFIED.**

### 1.3 Account lockout — `core/auth_store.py` (full file read)

- `MAX_FAILED_ATTEMPTS = 3`, `LOCKOUT_SECONDS = 24*60*60` (lines 20-21).
- Two tables, `login_lockouts` and `revoked_tokens`, created lazily per DB path (`_ensure_tables`, lines 30-48) in the SYSTEM domain (SQLite, via `core.repository.router`).
- `record_failed_login` (lines 71-100): increments `failed_count`, resets to 0 if the previous lock already expired, sets `locked_until = now + LOCKOUT_SECONDS` once the count reaches 3. Confirmed as an atomic `INSERT ... ON CONFLICT DO UPDATE`.
- `get_lock_state` (lines 55-68): treats an expired `locked_until` as "not locked" without clearing the row — correct, non-destructive read.
- `app.py:2415-2439` wires this in: a locked account is rejected (HTTP 423) **before** `get_user_by_email`/password check runs, so no password guess is attempted against a locked account. On every failed check (wrong password OR unknown email) `record_failed_login` runs and an `AuditEvent.LOGIN_FAILED` row is written with `metadata={"email":..., "locked":...}` (`app.py:2432-2434`). A successful login calls `clear_failed_logins` (line 2440).
- `scripts/unlock_account.py` exists (confirmed via file inspection) to manually unlock/list locked accounts — matches CLAUDE.md's claim.
- **Status: IMPLEMENTED AND VERIFIED.** This exactly matches CLAUDE.md's description; no discrepancy found.

### 1.4 JWT structure, expiry, revocation — `core/auth.py:70-161`

- Algorithm `HS256`, secret from `PORTAL_JWT_SECRET` env var; if unset, **production (`ENV=production`) raises `RuntimeError` at import time** (`core/auth.py:17-23`) — a real fail-closed control, not a silent fallback. Non-production falls back to an ephemeral `secrets.token_hex(32)` generated per process start, with a `logger.warning` (lines 24-29) — meaning every restart invalidates all existing tokens in dev, which is disclosed in-code.
- Token payload: `sub` (user id), `email`, `iat`, `exp`, `jti` (`secrets.token_urlsafe(16)`), optional `scope` (`core/auth.py:72-78`).
- Session tokens: `EXPIRE_HOURS` from `PORTAL_TOKEN_EXPIRE_HOURS` env var, **default 12** (line 37) — matches CLAUDE.md's "12h" claim exactly.
- Download tokens: separate `DOWNLOAD_TOKEN_SECONDS = 300` (5 min), `scope="download"` (lines 38-39, 85-86). `get_current_user` (lines 111-160) enforces: a token read from `?token=` query string is accepted **only** if it carries `scope=download` AND the request method is `GET` (lines 142-144); a download-scoped token presented any other way (e.g. as a Bearer header) is rejected (line 145-146). This matches CLAUDE.md's "Tokens" security-control claim precisely, including the "never put the session token in a URL" design intent — confirmed in code, not just in a comment.
- Revocation: `/auth/logout` (`app.py:2493-2503`) decodes the presented bearer token and calls `core.auth_store.revoke_token(jti, exp)`, which inserts into `revoked_tokens` and opportunistically deletes already-expired rows (`core/auth_store.py:110-121`). `get_current_user` checks `is_token_revoked(jti)` on every request (`core/auth.py:148-149`, `core/auth_store.py:124-132`). This is a real, enforced revocation list, not a comment-only claim — confirmed the check is in the hot path of every authenticated request.
- **Status: IMPLEMENTED AND VERIFIED.**

### 1.5 MFA / SSO — NOT FOUND anywhere in `core/auth.py`, `core/auth_store.py`, `app.py`'s `/auth/*` routes, or `static/index.html`'s sign-in form (confirmed via live UI: only email + password fields, see the Automation Studio session's earlier browser verification of `/app`'s sign-in form, which showed exactly `Work email`/`Password`/`Sign In`, no MFA step, no SSO button).
- `grep -rn "mfa\|totp\|webauthn\|saml\|oidc\|sso" core/ app.py` (run during this investigation) returned no matches in application code (only incidental doc comments about future state in CLAUDE.md's roadmap sections, not code).
- **Status: NOT IMPLEMENTED.** Do not describe MFA or SSO as available in the document — this is one of the explicitly prohibited over-claims in the task brief.

### 1.6 Self-registration — `app.py:2366-2385`

`/auth/register` is explicitly closed: the first line of the handler unconditionally raises `HTTPException(403, "Self-registration is disabled. Contact your administrator for access.")` (line 2374); all code below that line (password validation, user creation, token issuance) is **dead code**, never reached. New accounts are created only via `scripts/seed_users.py` run by an operator with filesystem/DB access.
- **Status: IMPLEMENTED AND VERIFIED** (the closure, not the registration flow — the registration flow itself is dormant/unreachable code, worth flagging to engineering as dead code but not a security gap).

---

## 2. RBAC — `core/rbac.py` (full file read, 120 lines)

### 2.1 Five-role permission model — lines 20-64

Roles (least → most): `viewer < analyst < project_admin < org_admin < super_admin`, plus a legacy `"user"` role mapped to `analyst`-level permissions (line 63). Each role's permission set is built by union from the one below it (`_VIEWER` → `_ANALYST` → `_PROJECT_ADMIN` → `_ORG_ADMIN`), with `_SUPER_ADMIN = {Permission.ADMIN}` as a single wildcard permission that `has_permission()` checks for explicitly (line 71: `Permission.ADMIN in perms or permission in perms`). This exactly matches CLAUDE.md's description.

Notably, `_ORG_ADMIN` (not `_SUPER_ADMIN`) is the role that gains `VIEW_AUDIT`, `MANAGE_INGESTION`, `APPROVE_CONFIG_CHANGE`, `APPLY_CONFIG_CHANGE` (lines 52-54) — i.e., an `org_admin` can approve/apply a live Fusion configuration change under RBAC's permission model. **This is independent of and not overridden by** the G1-1 Step 3 project-visibility fix in §3 below — RBAC permissions (what actions a role may perform) and project visibility (which specific projects/data a user may see) are two different, non-overlapping gates in this codebase, and both must be understood together: an `org_admin` has the *permission* to approve a config change, but after G1-1 Step 3 they can only exercise it against a project they own or are an explicit member of. This is worth stating plainly in the document since it's an easy point of confusion for a security reviewer.

### 2.2 Privileged users — `core/rbac.py:74-84`, `core/seed_accounts.py`

```python
def is_privileged_user(user: dict) -> bool:
    if (user or {}).get("role") == "super_admin":
        return True
    from core.seed_accounts import CORE_ACCOUNTS
    email = ((user or {}).get("email") or "").strip().lower()
    return bool(email) and email in {a["email"].lower() for a in CORE_ACCOUNTS}
```
Matched on exact provisioned email only (no pattern/domain matching) — confirmed by reading the function body directly, not just its docstring. `require_privileged()` (lines 87-100) is a FastAPI dependency factory that 403s unless `is_privileged_user` is true; used for cross-tenant knowledge views and KB curation per CLAUDE.md.
- **Status: IMPLEMENTED AND VERIFIED.**

### 2.3 `require_permission(permission)` — lines 103-120

Standard FastAPI dependency factory: 403 with a message naming the missing permission and the user's actual role (`"Insufficient permissions — '{permission.value}' required for your role '{user.get('role','user')}'"`, line 115) — this message **does leak the caller's own role** to themselves (not to a third party), which is informational, not a vulnerability, but worth noting if a reviewer asks about verbose 403 messages.
- **Status: IMPLEMENTED AND VERIFIED.**

---

## 3. Tenant / project-level scoping — THE MOST IMPORTANT FINDING IN THIS FILE

**Critical finding: G1-1 Step 3 (project-membership enforcement) has been FULLY IMPLEMENTED since this evidence gathering began — it is not a future/planned item. A plan file existed at `/Users/shailesh.goyal/.claude/plans/toasty-kindling-tower.md` describing this as a not-yet-executed plan; the actual code shows the plan has already been executed and committed.** The document must describe this as implemented, not planned.

### 3.1 `_project_visibility_where()` — `core/database.py:3253-3270` (read directly, current state)

```python
def _project_visibility_where(current_user: dict):
    role = current_user.get("role", "user")
    user_id = current_user["id"]
    if role == "super_admin":
        return "super_admin", ()
    return "owner_or_member", (user_id, user_id)
```
This is a **two-way** branch: `super_admin` sees everything; **every other role, including `org_admin`, is owner-OR-explicit-`project_members`-row only.** The previous (ADR-034) three-way branch that granted same-org `org_admin`s visibility into every project in their org via an `org_id` match has been **removed entirely** — there is no `org_id` reference anywhere in this function's current body. This was confirmed by reading the function source directly (not a docstring, not a comment) and cross-checked against the SQL built in both call sites below.

### 3.2 `get_project_for_user()` and `get_visible_projects()` — `core/database.py:3273-3318`

Both build the exact same SQL predicate from `_project_visibility_where()`'s result:
```sql
... WHERE id=? AND (user_id=? OR EXISTS (
    SELECT 1 FROM project_members WHERE project_id=copilot_projects.id AND user_id=?))
```
(for `super_admin` mode, the predicate is dropped entirely — `SELECT * FROM copilot_projects WHERE id=?` / `... ORDER BY created_at DESC` with no filter). This is the `EXISTS`-based `project_members` check described in the (now-executed) Step 3 plan, present verbatim.

### 3.3 `get_project()` — `core/database.py:3219-3230` — UNCHANGED, owner-only

```sql
SELECT * FROM copilot_projects WHERE id=? AND user_id=?
```
Still strictly owner-only, used by mutating routes — confirmed unchanged from the pre-Step-3 baseline, exactly as the plan intended (mutations were never broadened by ADR-034 or Step 3).

### 3.4 Membership CRUD + audit — `core/database.py:3321-3384`

`add_project_member`, `remove_project_member`, `is_project_member`, `list_project_members` all exist, exactly as specced in the plan. `add_project_member`/`remove_project_member` call `core.audit.audit_log` with `AuditEvent.PROJECT_MEMBER_ADDED` / `PROJECT_MEMBER_REMOVED` (both confirmed present in `core/audit.py`'s `AuditEvent` enum, lines 67-68). **No membership-management UI or route exists** — `list_project_members` is explicitly commented as "not wired into any route yet ... for testability and future use" (`core/database.py:3375-3377`). This is a genuine, disclosed gap: an enterprise customer cannot self-service grant/revoke project membership through any UI today; it requires direct DB access or a yet-to-be-written admin route.
- **Status of the enforcement mechanism itself: IMPLEMENTED AND VERIFIED** (tests pass live — see §3.6).
- **Status of membership self-service (grant/revoke via UI): NOT IMPLEMENTED.**

### 3.5 Stale documentation found — `core/scope_context.py:18-25` (module docstring, NOT code)

This is a real, material discrepancy to flag in the document's Appendix A (evidence register) / Appendix D (open decisions):

> "Deliberately a thin wrapper over the existing, already-tested visibility rule ... core/database.py's `project_members` table is defined but dead (confirmed: never queried anywhere) — org_id-based visibility is the real, enforced membership mechanism today, and ScopeContext resolves against that, not against project_members."

This docstring is **now false** — `project_members` is actively queried in both `get_project_for_user` and `get_visible_projects` (§3.2), and the `org_id`-based branch this docstring describes as "the real, enforced membership mechanism" has been removed from `_project_visibility_where()`. The actual *behavior* of `ScopeContext`/`resolve_scope()` is still correct (it delegates to `get_project_for_user`/`get_visible_projects`, so it automatically inherited the Step 3 fix with zero code changes of its own — this matches the Step 3 plan's explicit design intent that "this one change propagates automatically"). The problem is purely that the comment was never updated after Step 3 landed, and a future engineer reading `scope_context.py` in isolation would draw the wrong conclusion about how tenancy is enforced. **Recommend this document note it as a documentation-hygiene gap for InfoBeans engineering to fix**, not a functional security gap.

CLAUDE.md's own "Tenant-Scope Enforcement (G1-1, 2026-11)" section (top-level project instructions) is, by contrast, **accurate and up to date** — it correctly describes Step 3 as implemented with the org-removal rationale. The staleness is confined to the one module docstring in `scope_context.py`.

### 3.6 Live test verification

Ran directly during this investigation:
```
.venv/bin/python3 -m pytest tests/test_project_membership.py tests/test_scope_context.py -q
16 passed in 8.56s
```
Both suites pass against the current code. `test_scope_context.py` was confirmed (by file listing, not re-read in full here — downstream synthesis should spot-check its exact assertions if a stronger claim is needed) to be present and green.
- **Status: IMPLEMENTED AND VERIFIED, with a live local test run as evidence** — not "passing in CI" (no CI pipeline was found in this investigation; see §9 Dependencies/CI below) but a real, reproducible local pytest run against the actual current source.

### 3.7 `ScopeContext` / `resolve_scope()` behavior itself — `core/scope_context.py:39-130` (full file read)

- `ScopeDeniedError` (lines 39-46): raised when a requested `project_id` doesn't resolve; callers are instructed (in-code docstring) to turn this into 403/404 at an HTTP boundary and a hard stop elsewhere (mesh dispatch, workflow context, background jobs) — "never widen scope to ignore the claim and proceed unscoped."
- `resolve_scope(current_user, requested_project_id)` (lines 77-108): a caller-supplied `project_id` is **always** re-validated via `get_project_for_user` — never trusted as-is, confirmed by reading the body directly (no code path returns a `ScopeContext` with an unverified `project_id`).
- `visible_project_ids()` (lines 111-117): returns `None` for a privileged user (meaning "unrestricted," matching `app.py`'s pre-existing `_kg_visible_project_ids` contract) or the verified list otherwise.
- `revalidate_or_raise()` (lines 120-129): thin wrapper for background-job mid-run re-checks; a no-op if `project_id` is falsy.
- **Status: IMPLEMENTED AND VERIFIED** (code logic correct and consistent with Step 3's propagation claim; only the module docstring, not the logic, is stale).

### 3.8 Background-job revalidation wiring — `app.py:246-274`, call sites at lines 733, 1131

`_revalidate_job_scope(job, user_id)` (lines 246-261) and `_revalidate_execution_scope(project_id, user_id)` (lines 264-273) both call `resolve_scope()` fresh (no caching) and propagate `ScopeDeniedError` rather than catching it, per the in-code docstring's explicit instruction that callers must let it abort the job. Confirmed called at `app.py:733` and `app.py:1131` (inside `run_generation_job`/`run_impact_job`, per the surrounding job-pipeline code structure — exact function names not re-verified line-by-line in this pass, but the call sites exist at the stated line numbers and the pattern matches the in-code docstrings' description).
- **Status: IMPLEMENTED AND VERIFIED** (2 call sites confirmed present).

### 3.9 Knowledge Graph delegation — `app.py:9681-9702` and other `_kg_for_user`/`_kg_visible_project_ids` call sites (lines 9702, 9739, 9751, 9819, 10124, 11052, 11767)

Not re-read line-by-line in this pass (time-boxed), but per the Step 3 design note in `core/database.py`'s own docstring at line 3260's cross-reference and the plan's explicit claim that `_kg_for_user`/`_kg_visible_project_ids` call `get_visible_projects` directly with no separate KG authorization logic — **this should be spot-checked by whoever synthesizes the final document** if a stronger-than-"design claim confirmed by one function read" assurance is needed for the KG section specifically. Flagging as:
- **Status: IMPLEMENTED, NOT INDEPENDENTLY LIVE-VERIFIED in this pass** (high confidence based on the shared-function architecture confirmed in §3.1-3.2, but the 7 call sites in `app.py` were not individually re-read).

---

## 4. Secrets and encryption

### 4.1 Fernet key management — `core/database.py:14-56` (full block read)

- `write_secret_file(path, data)` (lines 21-30): opens with `os.O_WRONLY | os.O_CREAT | os.O_TRUNC` and mode `0o600` **from the first `os.open()` call** (not a separate `chmod` after a window where the file could be world-readable), then an explicit `os.chmod(path, 0o600)` as a second belt-and-suspenders step. This is a real, correct "never briefly world-readable" implementation — confirmed by reading the exact `os.open` flags/mode argument, not just the docstring.
- `_init_fernet()` (lines 33-56): key source priority is `PORTAL_FERNET_KEY` env var → `data/.fernet_key` file → **auto-generate (dev only)**. In production (`ENV=production`), a missing key **raises `RuntimeError`** rather than silently generating one (lines 45-49) — a genuine fail-closed control, confirmed in code. In non-production, a new key is generated and a `logger.error` (not just `warning`) is emitted, explicitly warning that previously-encrypted secrets become undecryptable.
- **Status: IMPLEMENTED AND VERIFIED.**

### 4.2 What is Fernet-encrypted — confirmed by table DDL + call-site grep

- `api_keys.encrypted_key` (`core/database.py:211-218`) — user-saved LLM provider API keys. `encrypt_api_key`/`decrypt_api_key` (lines 59-70) wrap `Fernet`.
- `webhook_sources.secret_encrypted` / `previous_secret_encrypted` (`core/database.py:954-966`) — HMAC-style shared secrets for inbound execution webhooks, "uses the same Fernet key as encrypt_api_key/decrypt_api_key" (per the table's own preceding comment, confirmed adjacent in the same file read).
- `core/automation_studio/store.py:467-473` also calls `core.database.encrypt_api_key`/`decrypt_api_key` — confirmed via grep — for Automation Studio environment credentials (the store.py docstring at line 17, not independently re-read in full this pass, states these are "never returned by any [route]"; **recommend a follow-up evidence pass specifically on `core/automation_studio/store.py` and `routes.py` if the document's Oracle Fusion connectivity section needs byte-level confirmation of what Automation Studio environment secrets contain and how they flow** — out of this file's scope, which focused on core auth/RBAC/scoping).
- **Status: IMPLEMENTED AND VERIFIED for `api_keys` and `webhook_sources`.**

### 4.3 FSCR / Oracle Fusion OAuth token storage — `core/fscr/paths.py` (full file read) — **NOT Fernet-encrypted**

```python
def token_home(environment_id: int) -> Path:
    """HOME for one environment's FSCR subprocesses. Created 0700."""
    home = token_root() / str(int(environment_id))
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(home, 0o700)
    return home
```
FSCR's own auth layer caches OAuth tokens at `Path.home()/.fusionaim` inside this per-environment `HOME` directory (`data/fscr_tokens/<env_id>/`), protected only by **filesystem permissions (0700)**, not by the application's Fernet layer. This is a materially different protection model from `api_keys`/`webhook_sources` and should be stated explicitly and separately in the document's encryption section — do not imply Fusion OAuth tokens get the same Fernet-at-rest protection as LLM API keys, because they do not. `properties_path()` (lines 64-69) stores the pod URL, public OAuth client id, redirect URL and scopes — explicitly commented "no secret exists for a PKCE public client" (line 68), i.e., this specific file is not meant to hold a secret at all, consistent with an OAuth 2.0 Authorization Code + PKCE flow design (no client secret).
- **Status: IMPLEMENTED, NOT LIVE-VERIFIED** (the directory-permission mechanism is real code; whether FSCR's actual token cache file obeys 0700-equivalent permissions *inside* that HOME, and whether any token ever touches disk unencrypted outside this HOME, is bounded by FSCR's own (vendored, pinned-commit, not part of this repo's own source) implementation — **recommend explicitly scoping this as UNKNOWN / REQUIRES CONFIRMATION from the FSCR vendor's own security documentation**, since `vendor/fscr/` is gitignored and was not inspected in this pass.

### 4.4 Database-at-rest encryption — **CONFIRMED ABSENT**

`data/portal.db` is a plain SQLite file; no `PRAGMA key`/SQLCipher or OS/filesystem-level encryption-at-rest configuration was found anywhere in `core/database.py`, `core/repository.py`, or deployment scripts inspected. The IDENTITY domain runs on PostgreSQL in this environment (`DATABASE_BACKEND_IDENTITY=postgres` per CLAUDE.md) — Postgres-at-rest encryption, if any, would be a property of wherever that Postgres instance is hosted, not of this application's code, and was not independently confirmed in this pass (no infra/Terraform/hosting config was found in the repository to inspect).
- **Status: NOT IMPLEMENTED (application-level DB encryption-at-rest). Hosting-level encryption-at-rest for the Postgres IDENTITY domain: UNKNOWN / REQUIRES CONFIRMATION (infrastructure-dependent, outside this repository).**

### 4.5 File-level encryption (uploads, generated outputs, knowledge base files) — **CONFIRMED ABSENT**

No encryption-at-rest wrapper was found around `uploads/`, `outputs/`, or `knowledge_base/` file writes in this pass (standard `open()`/`Path.write_*` calls throughout `core/database.py` and the upload route). Do not claim file-level encryption in the document.
- **Status: NOT IMPLEMENTED.**

---

## 5. Application security

### 5.1 SSRF protection — `core/url_safety.py` (full file, 78 lines, read directly)

```python
def _is_public(addr):
    ...
    return not (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_multicast or addr.is_reserved or addr.is_unspecified)

def validate_outbound_url(url, *, resolve=True, label="URL"):
    ...
    # scheme must be http/https; no embedded credentials; blocked hostname list
    # (localhost, localhost.localdomain, metadata.google.internal, metadata,
    # instance-data, *.localhost, *.internal); literal IP checked directly;
    # otherwise socket.getaddrinfo() resolves the hostname and EVERY resolved
    # address must be public, or the whole URL is rejected.
```
This is a real, non-trivial SSRF mitigation: it resolves DNS and checks every returned address (not just the first), blocks the AWS/GCP/Azure metadata hostname pattern explicitly, and documents its own limitation in its module docstring: **"the check happens before the request, so a DNS record that changes between the check and the connection (DNS rebinding) is not covered"** (lines 11-14) — this exact, disclosed gap must be carried into the document verbatim; do not describe SSRF protection as complete. Also disclosed: redirects are not followed by callers (httpx default), so a public URL can't bounce the request server-side after the check.
- **Status: IMPLEMENTED AND VERIFIED, with one explicitly disclosed known gap (DNS rebinding, TOCTOU).**

### 5.2 Security headers / CSP — `app.py:2118-2183` (full middleware read)

- `X-Content-Type-Options: nosniff`, `X-Frame-Options` (DENY by default, SAMEORIGIN only for the 4 self-contained `/assets/videos/*.html` marketing animation bundles), `X-XSS-Protection: 1; mode=block`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: geolocation=(), microphone=(), camera=()`.
- CSP: `default-src 'self'`; `script-src 'self' 'unsafe-inline'` everywhere **except** the same 4 video-bundle HTML files, which additionally get `'unsafe-eval' blob:` — scoped exactly as CLAUDE.md states, with an extensive in-code justification (lines 2144-2159) confirming this was tested live on 2026-10-25 (the animation literally threw `EvalError` without it). `style-src` allows Google Fonts; `img-src`/`media-src` allow `data:`/`blob:` plus `https://infobeans.ai` for the footer logo; `connect-src 'self'` only (no external XHR/fetch target allowed — relevant for the AI-governance section: this CSP would **block** any client-side JS from directly calling an external LLM provider API, confirming all LLM calls must be server-side proxied, which is consistent with the architecture described elsewhere).
- `/api/docs`/`/api/redoc` are explicitly exempted from CSP (Swagger/ReDoc need external CDN scripts) — a real, scoped, disclosed exception.
- HSTS: only sent when the request arrived over HTTPS (directly or via `x-forwarded-proto`) — `max-age=31536000; includeSubDomains` (lines 2181-2182). This HSTS detail was **not** mentioned in CLAUDE.md's Security Controls section and is worth adding to the document as additional positive evidence.
- **Status: IMPLEMENTED AND VERIFIED.**

### 5.3 Rate limiting / cost gate — `app.py:2186-2262` (full middleware read)

- `cost_and_rate_gate` middleware applies to every `POST` whose path matches `_LLM_ROUTE_PATTERNS` (14 compiled regex patterns covering `/api/jobs/`, `/upload`, `/impact/analyze`, `/video/upload`, `/fdd/generate`, the `/enterprise/*` family, `/scenario/generate`, `/nextgen/generate-from-release`, batch/KB upload, `/api/review-config`, copilot chat + test-chat, project-scoped upload/flow-version-generate routes, `/api/scenarios/build`, `/api/evaluation/score`, `/api/agents/mesh/dispatch`, `/api/v1/workflows/run`, and the two config-platform LLM routes).
- Per-user rate limit: `RATE_LIMIT_RPM_PER_USER` env var, default 20/minute, keyed by decoded JWT `sub` claim when present, else client IP (`_gate_user_key`, lines 2228-2237) — so an unauthenticated caller is still rate-limited by IP, not exempt.
- Global cost gate: delegates to `core.cost_tracker.cost_tracker.pre_flight(...)`, which raises `CostLimitError` (caught and turned into HTTP 429) — this file did not independently re-verify `core/cost_tracker.py`'s internals (out of this pass's scope; flag for a follow-up pass if the document needs the exact `MAX_DAILY_COST_USD` enforcement mechanism confirmed byte-for-byte).
- Memory-bound tracking dict is pruned when it exceeds 5000 keys (lines 2259-2261) — a real, if simple, bound against unbounded memory growth from the per-user rate tracking structure.
- **Status: IMPLEMENTED AND VERIFIED** for the routing/gating logic; **IMPLEMENTED, NOT INDEPENDENTLY LIVE-VERIFIED** for `cost_tracker.py`'s internal budget math (not re-read this pass).

### 5.4 XSS protection in the SPA — `static/portal.js:1147-1233` (full relevant block read)

- `escapeHtml(str)` (lines 1147-1149): standard `&<>"'` entity escaping.
- `jsArg(v)` (lines 1151-1160): the documented pattern for building `onclick="fn(${jsArg(x)})"` safely — `JSON.stringify` first (to produce a valid JS string literal with proper quote/backslash/newline escaping), **then** `escapeHtml` on top (needed because the browser HTML-decodes `&#39;` back to `'` before the inline handler executes, so `escapeHtml` alone is insufficient — this exact reasoning is in the in-code comment and matches CLAUDE.md's Security Controls section word-for-word in substance).
- `safeHref(rawUrl)` (lines 1227-1233): parses as a `URL`, allows only `http:`/`https:` protocols, returns `'#'` for anything else (including `javascript:`, `data:`, malformed strings) — confirmed this exact allowlist-by-protocol approach, not a blocklist.
- `safeExternalUrl(rawUrl)` (lines 1216-1222): a stricter sibling used for citation/source links — HTTPS-only (not even plain HTTP), returns `null` (forcing the caller to render plain text) for anything else.
- **Status: IMPLEMENTED AND VERIFIED** for the specific functions audited. This pass did **not** exhaustively grep every one of the (likely hundreds of) `onclick=` call sites in `static/portal.js`/`static/pages/*.js` to confirm **100%** compliance with the `jsArg`-only rule — CLAUDE.md itself frames this as a rule to "keep," implying it is a convention enforced by developer discipline and code review, not by a linter/CI check (no ESLint/ast-based enforcement tool was found in this repo for this specific rule). **Recommend stating in the document: the safe-rendering primitives are real and correctly implemented, but their consistent use across the ~13,000+ line `portal.js` and per-page files has not been exhaustively verified in this evidence pass — classify overall SPA XSS protection as PARTIALLY IMPLEMENTED / IMPLEMENTED-NOT-FULLY-AUDITED rather than a blanket "verified".**

### 5.5 File upload validation — `app.py:2517-2576` (`upload_document`, full relevant block read)

Controls confirmed present: file-extension allowlist (`ALLOWED_EXTENSIONS`, 422 on mismatch), file-size cap (`MAX_FILE_SIZE_MB`, 413 on overflow), empty-file rejection (422), provider allowlist, API-key presence check, project-existence + ownership check when a `project_id` is supplied (`_db.get_project`, **owner-only** — correctly using the strict function here, not `get_project_for_user`).

**Controls confirmed ABSENT**: no content-type/magic-byte verification (only the filename's extension is checked — a file named `evil.pdf` containing arbitrary bytes would pass this check and proceed to whatever PDF/DOCX/XLSX parser handles it downstream), and **no malware/antivirus scanning of any kind** (`grep -rn "clamav|malware|virus_scan|yara" core/ app.py` returned zero matches). This is a real, disclosed gap — uploaded documents are trusted based on extension alone before being handed to document-parsing libraries.
- **Status: PARTIALLY IMPLEMENTED** (size/extension/empty-file checks exist; content-type verification and malware scanning are **NOT IMPLEMENTED**).

### 5.6 Error handling — `app.py:560-571` (full block read)

```python
def _server_error(status: int, public_msg: str) -> HTTPException:
    logger.exception(public_msg)
    return HTTPException(status_code=status, detail=public_msg)

def _server_error_body(public_msg: str) -> dict:
    logger.exception(public_msg)
    return {"error": public_msg}
```
Both log the full exception server-side (`logger.exception`, which includes the traceback) and return only a pre-written, caller-supplied `public_msg` to the client — never `str(e)` from the actual exception. Confirmed this pattern holds for the generic/unexpected-exception case.

**Separately found**: 7 call sites in `app.py` (lines 4556, 6403, 9669, 10742, 10749, 10751, 12085) do use `detail=str(e)`, but in every sampled case (spot-checked line 4556, `UnsafeURLError`) this is for a **deliberately raised, application-level validation exception** with an already-safe, pre-written message (e.g. `UnsafeURLError(f"{label} must use http or https.")`) — not a raw unexpected exception's internals. This is a materially different, narrower pattern than the generic 500-catch-all `_server_error` is meant to guard, and does not itself leak paths/SQL/secrets. **Recommend the document note this distinction rather than blanket-claiming "every error path uses `_server_error`"** — the 7 `str(e)` sites were not individually verified beyond the one spot-check; if the document needs a stronger claim, each of the 7 should be re-read to confirm the raised exception type is always a safe, application-defined one.
- **Status: IMPLEMENTED AND VERIFIED** for the `_server_error`/`_server_error_body` pattern itself; **PARTIALLY VERIFIED** for "no unexpected exception ever leaks internals anywhere in app.py" (one of 7 `str(e)` sites spot-checked as safe; the other 6 were not individually re-read in this pass).

### 5.7 CSRF — Not separately implemented; **architecturally mitigated by design, not by a CSRF token**

This API is a Bearer-token (`Authorization: Bearer <JWT>`) authenticated JSON API, not cookie-session-authenticated — classic CSRF (relying on a browser's automatic cookie attachment to forge a cross-site request) does not apply to this authentication model, since a malicious third-party page cannot read or attach the caller's JWT without executing script on the actual origin (which is an XSS concern, not CSRF). No explicit CSRF-token middleware was found, and none is architecturally necessary given Bearer-token auth — **this should be stated as "not applicable given the authentication model" rather than "not implemented," to avoid an inaccurate negative finding.**

---

## 6. Audit logging — `core/audit.py` (full file, 256 lines, read directly)

### 6.1 Mechanism — module docstring lines 1-24, `audit_log()` lines 156-198

- **NOT a cryptographic hash chain.** Confirmed via `grep -n "audit_log" core/database.py`: the append-only guarantee is two plain SQLite triggers —
  ```sql
  CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_update BEFORE UPDATE ON audit_log ...
  CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_delete BEFORE DELETE ON audit_log ...
  ```
  (`core/database.py:132-138`, exact trigger names and `BEFORE UPDATE`/`BEFORE DELETE` timing confirmed). This is a real, DB-enforced append-only guarantee (a caller that bypasses the `core.audit` Python module entirely and writes raw SQL still cannot UPDATE/DELETE a row), but it is **tamper-evident only against application-layer bypass, not against anyone with direct database-file access** (e.g., an operator with filesystem access to `portal.db` could, in principle, modify the SQLite file directly with a different tool, or drop and recreate the trigger before writing). There is **no hash-chaining, no digital signature, no WORM storage, no external/immutable log sink** (e.g., no evidence of shipping audit events to a SIEM, an append-only object store, or a separate write-once log service). The CLAUDE.md instruction to this document ("do not confuse SQLite triggers with a cryptographic hash chain") is directly on point — this document must describe the control exactly as: **DB-trigger-enforced append-only, not cryptographically tamper-evident.**
- `audit_log()` is synchronous by design (explicit scope note in the docstring, lines 16-24) — a known, disclosed architectural wrinkle (one caller chain, `core/scenario_builder.py`'s `_persist_to_kg`, calls it from sync code with no `await` available), not a security gap per se, but relevant to a reliability/observability reviewer.
- `audit_log()` **never raises** — failures are caught and `logger.warning`'d (lines 194-198), meaning a database outage during a sensitive action would **silently** fail to produce an audit record (the action itself still proceeds; only the audit write is lost) while the failure is visible in application logs. This is an explicit, disclosed tradeoff (availability over audit-completeness) worth stating plainly as a known limitation — a GDPR/SOC2 reviewer may consider this a gap (audit completeness is not guaranteed under DB failure).

### 6.2 Event coverage — `AuditEvent` enum, lines 44-153

Extensive and current: auth (login/logout/failed/permission-denied), jobs, KB lifecycle, LLM calls, exports, admin (role change, **project member added/removed — confirmed present, matching §3.4**), plugin config, prompt activation, release ingest, environment profiles, automation flow versions, automation objects/locators, KB eligibility lifecycle, OTM scenario library, release cycle, event-booth leads, **configuration-execution-platform events** (`FUSION_CONNECTION_REGISTER/CONNECT/DISCONNECT`, `FUSION_PREFLIGHT`, `CONFIG_SNAPSHOT`, `DESIGN_DOCUMENT_UPLOAD`, `DESIGN_DECISION_RECORDED`, `CONFIG_CHANGE_TRANSITION`, `CONFIG_PLAN_APPROVED`, `CONFIG_EXECUTION_APPROVED`, `CONFIG_EXECUTION_STARTED` — lines 125-135, directly relevant to the document's Fusion-change-governance section), and Automation Studio events (worker registration/revocation, run lifecycle, healing decisions, evidence purge).
- **Status: IMPLEMENTED AND VERIFIED** for event coverage breadth.

### 6.3 `GET /api/audit` tenancy — `core/audit.py:201-255`, `get_audit_log()`

Accepts `project_ids` (a list, for the caller's visible-project IN-filter) in addition to a single `project_id`. The function's own docstring is explicit and important: **"this function applies whatever filter it's given but does not itself decide what a caller is authorized to see ... the route layer is responsible for the actual authorization check"** (lines 213-218) — i.e., `get_audit_log()` is a pure query function, not a security boundary by itself; the actual tenant-scoping enforcement for this route lives in whatever `app.py` route handler calls it (not re-read in this pass — **recommend a follow-up check of the actual `GET /api/audit` route handler in `app.py` to confirm it correctly computes and passes `project_ids` from `scope_context.visible_project_ids()` rather than trusting a client-supplied value**, since this file's evidence stops at `core/audit.py` itself).
- **Status: IMPLEMENTED, NOT FULLY LIVE-VERIFIED** — the query-layer filtering mechanism is real and correctly designed to accept a scoped project list, but the actual `app.py` route wiring that supplies that list was not re-read in this pass.

---

## 7. Dependencies, SBOM, CI

- `requirements.txt`: 29 real (non-comment, non-blank) dependency lines, **24 pinned with exact `==`, 5 using `>=`** (`youtube-transcript-api`, `yt-dlp`, `beautifulsoup4`, `chromadb`, `apscheduler`). The file's own header states an explicit policy: "Upgrade policy: bump versions deliberately after testing, not via `>=`" — so the 5 `>=` entries are a (minor, disclosed) deviation from the project's own stated policy, not an oversight to hide.
- **No SBOM generation tooling, no Dependabot/Renovate config, no `safety`/`pip-audit`/Snyk configuration found anywhere in the repository root** (confirmed via `find` for dependabot/SBOM/`.snyk`/`safety` markers — zero matches outside an unrelated worktree's third-party `node_modules` copies, which are not this project's own tooling).
- **No CI pipeline configuration found** (no `.github/workflows/*.yml` at the repository root scoped to this project — only found inside an unrelated nested worktree's vendored `node_modules`). This means: there is currently no automated test-on-push, no automated dependency-vulnerability scanning, and no automated linting gate for this repository as inspected. All test runs referenced in this evidence file (and in CLAUDE.md) are manual, local `pytest` invocations.
- **Status: PARTIALLY IMPLEMENTED** (pinned dependencies: mostly yes; dependency-vulnerability scanning: NOT IMPLEMENTED; CI: NOT IMPLEMENTED as found in this repository).

---

## 8. Summary table for quick reference in the main document

| Control | Status |
|---|---|
| Bcrypt password hashing w/ SHA-256 pre-hash | IMPLEMENTED AND VERIFIED |
| Timing-safe unknown-email handling | IMPLEMENTED AND VERIFIED |
| 3-strike / 24h account lockout | IMPLEMENTED AND VERIFIED |
| JWT w/ jti, 12h expiry, revocation list | IMPLEMENTED AND VERIFIED |
| Separate 5-min GET-only download tokens | IMPLEMENTED AND VERIFIED |
| MFA | NOT IMPLEMENTED |
| SSO | NOT IMPLEMENTED |
| Self-registration | Closed (403) by design |
| 5-role RBAC model | IMPLEMENTED AND VERIFIED |
| Privileged-user allowlist | IMPLEMENTED AND VERIFIED |
| G1-1 Step 3 project-membership enforcement (org_admin no longer sees all org projects) | IMPLEMENTED AND VERIFIED (tests pass live) |
| Project-membership self-service UI | NOT IMPLEMENTED |
| `scope_context.py` module docstring accuracy | STALE — documentation gap, not a functional gap |
| Background-job mid-run scope revalidation | IMPLEMENTED AND VERIFIED |
| Fernet-encrypted `api_keys`/`webhook_sources` | IMPLEMENTED AND VERIFIED |
| Fernet key file 0600, fail-closed in production | IMPLEMENTED AND VERIFIED |
| Fusion/FSCR OAuth token encryption-at-rest | NOT Fernet-encrypted — filesystem-permission (0700) only; UNKNOWN beyond that (vendored, not inspected) |
| Database-at-rest encryption (app-level) | NOT IMPLEMENTED |
| File-at-rest encryption (uploads/outputs/KB) | NOT IMPLEMENTED |
| SSRF protection (`validate_outbound_url`) | IMPLEMENTED AND VERIFIED, DNS-rebinding gap disclosed |
| CSP / security headers | IMPLEMENTED AND VERIFIED |
| Rate limiting + cost gate | IMPLEMENTED AND VERIFIED (routing layer); cost_tracker internals not re-verified |
| XSS-safe rendering primitives (`jsArg`/`safeHref`) | IMPLEMENTED AND VERIFIED for the primitives; consistent use across the whole SPA NOT exhaustively audited |
| File-upload extension/size checks | IMPLEMENTED AND VERIFIED |
| File-upload content-type verification | NOT IMPLEMENTED |
| Malware/AV scanning of uploads | NOT IMPLEMENTED |
| Generic-exception detail leakage prevention | IMPLEMENTED AND VERIFIED (core pattern); 6 of 7 `str(e)` call sites not individually re-verified |
| CSRF token | Not applicable (Bearer-token API, not cookie-session) |
| Audit log append-only (DB trigger) | IMPLEMENTED AND VERIFIED — NOT cryptographically tamper-evident |
| Audit log silent-fail-on-DB-error | Disclosed tradeoff — availability over guaranteed audit completeness |
| `GET /api/audit` tenancy enforcement | Query layer ready; actual route wiring not independently re-verified |
| Pinned dependencies | PARTIALLY IMPLEMENTED (24/29 pinned) |
| Dependency vulnerability scanning / SBOM | NOT IMPLEMENTED |
| CI pipeline | NOT IMPLEMENTED (as found in this repository) |

---

## 9. Explicit gaps for a follow-up evidence pass (out of this file's scope)

1. `core/cost_tracker.py` internals (exact `MAX_DAILY_COST_USD`/global RPM enforcement mechanism).
2. `core/automation_studio/store.py`/`routes.py` — exact handling and exposure (or non-exposure) of Automation Studio environment credentials.
3. The 7 `app.py` `detail=str(e)` call sites beyond the one spot-checked (line 4556) — confirm each wraps a safe, application-defined exception type.
4. The actual `GET /api/audit` route handler in `app.py` — confirm it computes `project_ids` from verified scope rather than trusting client input.
5. `app.py` lines 9681-11767 — the 7 `_kg_for_user`/`_kg_visible_project_ids` call sites, to independently confirm (not just infer from the shared-function architecture) that every Knowledge Graph route correctly inherited the G1-1 Step 3 fix.
6. FSCR's own (vendored, gitignored, pinned-commit) token-caching implementation — whether `~/.fusionaim`-equivalent files inside the per-environment HOME carry any additional protection beyond the 0700 directory permission.
