# Pass 1 — Web Application Architect (simulated role review)

**Scope:** SPA, APIs, auth/session, authorization and tenancy, uploads/downloads, background jobs, integrations.
**Basis:** branch `develop`, HEAD `14f92781` (2026-11-16); `origin/main` `286371de`, identical tree. Read-only; no
app, tests or network run. Every statement below is `Code-verified` at that SHA unless marked otherwise. Live
behaviour is `Unknown` throughout: the live cache tag `?v=20261027b` exists in no committed `static/index.html`
on any ref and `.gitlab-ci.yml` has been a 1-byte comment since 2026-10-08, so no deployment SHA can be tied
to the public host. This is an internal reviewer pass, not an audit, certification or penetration test.

## 1. Top 5 concerns

1. **Three LLM-start routes sit outside the cost/rate gate and the pinning test cannot see them.**
   `POST .../change-requests/{id}/execute|reconcile|verify` (`core/config_platform/routes.py:560,573,595`)
   each `bg.add_task(_bg, cx.execute|reconcile|verify, ...)`, and those run `fscr_session.run_session`
   (`core/config_execution.py:105,134-150,203,229`; `core/fscr/session.py:94,123` → `tool_llm.chat_turn`, up
   to `FSCR_SESSION_MAX_TURNS`). None matches `_LLM_ROUTE_PATTERNS` (`app.py:2600-2625`: only
   `design-documents`, `assistant/chat`, `snapshots`, `prepare`, `preflight`). The guard test
   `test_every_post_route_that_can_reach_an_llm_is_inside_the_cost_gate` (`tests/test_api_authz_matrix.py:419`)
   walks **same-module** helpers only (`_reach`, lines 218-229), so a cross-module `cx.*` call is invisible to it.
   Partial mitigation: `tool_llm.chat_turn` checks `cost_tracker.budget_exhausted()` per turn
   (`core/config_platform/tool_llm.py:151`), so the daily cap holds; the per-user RPM does not. Confirms the
   tracker note; `evidence_state=Code-verified`, `finding_status=Confirmed`.
2. **No account-disable concept and no deprovisioning path from the UI/API.** `users` has no `is_active`
   column (only `prompt_versions`/`environment_profiles` do, `core/database.py:276,684,809`); `get_current_user`
   (`core/auth.py:149-219`) accepts any decoded, un-revoked token whose subject row exists. Disabling a person
   today means admin reset-password + `revoke_all_user_tokens` or `scripts/delete_user.py` — a CLI-only path
   with no HTTP route. Registration is closed (`app.py:2814-2822`). Fine for a named-account pilot; not an
   enterprise JML story.
3. **Rate limiting and lockout are process-local and reset on restart.** The gate's `_user_request_times`
   (`app.py:2626`) and the login per-IP limiter are in-memory; `cost_tracker` RPM window is in-memory
   (`core/cost_tracker.py:170-200`; only the daily cost counter persists, OPS-013). The lockout is DB-backed
   (`core/auth_store.py`), but multi-worker / restart behaviour of the RPM gates is `Documented only` as a
   limitation and untested. A watchdog restart (start_server.sh) clears every RPM window.
4. **The route-matrix test proves less than CLAUDE.md implies.** `test_every_project_scoped_route_checks_project_visibility`
   (`tests/test_api_authz_matrix.py:351`) is an AST check that one of `SCOPE_CHECKS` (`:55-59`, including the
   very broad names `_project`, `is_privileged_user`) is *mentioned*; it does not prove the check runs before the
   side effect, nor that object ids (run_id, request_id, kb_id, session_id) are bound to that project. Object-level
   binding is real in the places I read (`_request()` `routes.py:138`, `_agent_run` `automation_studio/routes.py:2925`,
   `_assert_job_project_access` `app.py:3833`) but it is per-route hand work with ~226 + 136 + 37 routes; the
   IDOR tests (`tests/test_cross_project_idor.py`) sample it, they do not cover it.
5. **Browser-side residue after logout.** `authLogout` (`static/portal.js:452-470`) clears `portal_token`
   (sessionStorage), the per-user webhook key and the provider fields, but leaves `localStorage` keys
   `qava.projectContext.u<uid>` (`static/project-context.js:26,69-77`), `st.pid`/`st.rail`
   (`static/pages/studio.js:238,300,308`), `crv:<pid>:review-state` (`static/pages/config-review.js:335-346`) and
   `fa:<pid>:<release>:review-state` (`static/pages/feature-adoption.js:140-145`). The last two hold per-finding
   review decisions keyed by project id only — on a shared browser the next account that can see the same
   project inherits them, and any account can read the previous user's project ids. Low severity, but it
   contradicts an unqualified "cleared on logout" claim.

## 2. (a) Already covered (with pinning tests)

| Control | Code | Pinning test | evidence_state |
|---|---|---|---|
| Bearer-only JWT HS256, 12h, `jti`, `iatf` epoch, server-side revoke; `?token=` only for 5-min GET download tokens path-bound via `dp` | `core/auth.py:33-40,73-87,149-219`; `app.py:3022-3060` | `tests/test_security_hardening.py`, `tests/test_vapt_batch3_core.py` (SEC-116/VAPT-016 per tracker) | Code-verified; Test-verified locally per `09-local-reverification` (not re-run here) |
| Logout-all, change-password (12-256 chars, ends other sessions, wrong current pw counts to lockout), admin reset | `app.py:3059-3119` | `tests/test_vapt_batch3_core.py` | Code-verified |
| Login: per-IP throttle, atomic 3-attempt/24h lockout, bcrypt burn for unknown emails, security events | `app.py:2899-2950`, `core/auth_store.py` | `tests/test_security_hardening.py` | Code-verified |
| Self-registration closed (403 before any work) | `app.py:2814-2822` | `tests/test_api_authz_matrix.py:62` PUBLIC_ROUTES | Code-verified |
| RBAC 5 roles, fail-safe to viewer, effective project role = min(account, membership) | `core/rbac.py:57-120` | `tests/test_vapt_batch2_roles_config.py`, `test_vapt_batch3_core.py` | Code-verified |
| Project visibility = owner OR `project_members` (org role grants nothing); `resolve_scope`; revoked-member job artefacts and listings dropped | `core/database.py::_project_visibility_where`, `core/scope_context.py`, `app.py:3833-3860` | `tests/test_project_membership.py`, `test_scope_context*.py`, `test_cross_project_idor.py` | Code-verified |
| Background jobs re-check scope before KB phase; Studio agent re-checks per step | `app.py:361-376,943,1384`; `core/automation_studio/routes.py:2925-2945` | `tests/test_job_scope_revalidation.py`, `test_legacy_execution_scope_revocation.py` | Code-verified |
| Runner tokens hashed (`token_hash`), 90-day TTL, rotate, refused when registrant loses access; recorder claim limited per IP | `core/automation_studio/store.py:326,344,1416-1441`; `routes.py:2907-2922,1969` | `tests/test_vapt_batch3_studio.py`, `test_automation_studio_isolation.py` | Code-verified |
| Pre-auth request guard (multipart needs JWT or Studio own-token prefix; 1024/32 MB, 256 KB anon) | `core/request_guard.py:16-30,70-90,128-150` | `tests/test_security_hardening.py` | Code-verified |
| Upload signature + ZIP-bomb check before queueing; 422 on unreadable | `core/document_parser.py:88-106`, `core/security_utils.py` | `tests/test_vapt_batch2_files.py` | Code-verified |
| CSV/XLSX neutralisation; `harden_workbook` before every save | `core/excel_safety.py` | `tests/test_excel_hardening_wiring.py`, `test_excel_safety.py`, `test_vapt_batch2_files.py` | Code-verified |
| Execution webhook: HMAC (current+previous key, `compare_digest`), timestamp tolerance, `delivery_id` idempotency ledger | `app.py:12740-12790,12855-13040` | `tests/test_webhook_security.py` | Code-verified |
| Outbound URL validation + DNS pinning | `core/url_safety.py` | `tests/test_url_safety_pinning.py` | Code-verified |
| CORS not credentialed, explicit origins only; CSP strict except 4 video bundles; HSTS when HTTPS; X-Frame DENY; Referrer-Policy | `app.py:2565-2570`, `core/security_headers.py:51-87` | `tests/test_security_hardening.py` | Code-verified; live headers `Unknown` |
| Inline handlers via `jsArg`, `safeHref` | `static/portal.js` | `tests/test_inline_handler_lint.py` (last touched 2026-11-13) | Code-verified |
| Every 403 logged as a security event; token rejections logged | `core/rbac.py:120`, `core/auth.py:177-185` | `tests/test_security_hardening.py` | Code-verified |
| Route matrix: public allow-list, anon/garbage rejection, super_admin set, cost-gate heuristic, CREATE_JOB on LLM POSTs | `tests/test_api_authz_matrix.py:312-445` | itself | Test-verified locally per trackers (not re-run here) |

## 3. (b) Missing controls / tests

- Cost gate: add `execute|reconcile|verify` to `_LLM_ROUTE_PATTERNS`; make `_reach` follow `cx.`/`fe.`
  attribute calls into imported modules or add an explicit allow-list of known session-starting callables.
- Account lifecycle: `users.is_active` (or `disabled_at`) + check in `get_current_user` + admin route + audit event;
  test that a disabled user's valid token is refused and its runner tokens stop working.
- Multi-worker/restart test for per-user RPM, login IP throttle and cost RPM (`Not run`; today `Documented only`).
- Browser storage: clear `st.*`, `crv:*`, `fa:*`, `qava.projectContext.*` on logout (or key them by user id);
  no test exists for storage clearing at all.
- Object-id binding tests for every `{run_id,test_id,version_id,request_id,env_id,session_id,kb_id}` route in both
  routers (two synthetic projects, valid foreign id); `test_cross_project_idor.py` samples a subset.
- Audit coverage: `app.py` has 31 `audit_log(` calls and Studio 42 for 96 enum values — no test asserts that
  each mutating route emits an event; `reconcile`, `verify`, `prepare`, `resolve-reconciliation` rely on
  `_act`/transition audit (`routes.py:587-600`), `verify`/`reconcile` have no route-level event.
- Download-token: test that a token for `/download/A` is refused on `/download/B` **and** that `jti` revocation
  of the parent session kills it (`sj` claim; `core/auth_store.py::token_rejection_reason`) — the second half is
  claimed, not pinned in a test I could identify by name.
- CSRF: bearer-only + `allow_credentials=False` (`app.py:2569`) reduces classic CSRF; record this as a design
  statement, and add a test that no route sets or reads a cookie (none found: `document.cookie` absent in `static/`).
- CSP: `'unsafe-inline'` in `script-src` on every page (`core/security_headers.py:68`) means CSP does not stop
  stored XSS; relies entirely on escaping discipline plus the inline-handler lint. No DOM-XSS test corpus for
  customer-controlled strings (test names, KB titles, Oracle text) rendered via `innerHTML` in `static/pages/*.js`.
- Malware scanning of uploads: absent (`Not applicable` today, state it).

## 4. (c) Risky assumptions, stale or overbroad claims, document conflicts

- CLAUDE.md "cost/rate gate covers every POST in `_LLM_ROUTE_PATTERNS`" is true but circular; the real claim
  "every LLM-start route is in the list" is false for the three routes above (`Confirmed`).
- `tests/test_api_authz_matrix.py:100-106` comment says the five privileged connection routes are "deliberately
  NOT visibility-checked"; they now call `_project()` (SEC-041, `routes.py:218-283`). Stale comment, harmless.
- `security-assessment/04-role-access-control-matrix.md` is explicitly static ("not yet validated against a running
  staging instance"); `11-local-findings` is at `415a414`, not HEAD. Neither is deployment evidence.
- `docs/security/security-remediation-tracker.md:214-219` still lists copilot chat / config assistant as bypassing
  the cost choke point; `tool_llm.py:151` and `query_engine.py:332` now call `budget_exhausted()`. Partially stale.
- Any statement that the public site runs "main" is `Unknown`: no committed index.html carries `?v=20261027b`.
- `AGENTS.md` conflicts with CLAUDE.md in places (stale Codex copy) — a reader relying on it inherits old claims.
- "Every 403 is a security event" depends on the outermost handler path (`request.state.denial_logged`); routers
  that return 404 for a non-visible project (by design) are not security events — fine, but a reviewer expecting
  "denied access is logged" should know cross-tenant probes surface as 404s, not denials.
- `allowed_origins` reads settings (`core/settings.py:245`); the deployed value is `Unknown`.

## 5. (d) Evidence that would prove each material claim

| Claim | Evidence needed |
|---|---|
| Cost gate covers every LLM route | Fixed pattern list + a reachability test that follows imported modules, green on CI; then staging request log showing 429 on the 21st POST/min to `/execute` |
| Session revocation on logout/change-password/admin reset | Local test run output at HEAD + staging: token reuse after each action returns 401 with `token_rejected` audit row |
| Tenant isolation | Two-tenant staging run of `test_cross_project_idor.py` scenarios plus manual foreign-id sweep per router, with HTTP transcripts (synthetic data) |
| Headers/CSP/CORS live | `curl -I` style capture from the named public host, timestamped, tied to a deployment SHA/build id (none exists today) |
| Rate limits under restart/multi-worker | Staging run with `uvicorn --workers 2` and a restart mid-window |
| Browser storage hygiene | Playwright-style script dumping `localStorage`/`sessionStorage` after logout and after account switch |
| Webhook replay | Local test: same `delivery_id`, fresh timestamp → `idempotent_replay`; stale timestamp → reject; old-key signature accepted only during overlap |
| Deployment currency | Build/deploy log or server-side `git rev-parse` from the host, not the cache tag |

## 6. (e) Safe execution boundaries

- **Local synthetic (no authorisation needed):** all pytest suites above with temp DBs; AST/route inventory;
  storage-key enumeration; static header/CSP review; webhook HMAC fixtures; upload parser edge cases with
  generated files (zip bombs, polyglots) in a temp dir.
- **Needs written authorisation (staging of develop, synthetic tenants):** authenticated role × route sweeps,
  foreign-id probing, rate-limit/restart tests, header capture, download-token tests, Studio runner enrolment.
- **Production, only non-invasive and separately authorised:** unauthenticated `GET /health`, header capture,
  `openapi.json` exposure check. Never: credential guessing, lockout triggering, upload bombs, webhook forgery,
  anything that creates jobs or spends LLM budget.
- **Never:** real customer data to any LLM; live Fusion pods; secrets from `data/`.

## 7. (f) Proposed changes to the audit plan

1. Add an explicit "LLM-start route inventory" step that derives the list from call graphs across modules, not
   from `_LLM_ROUTE_PATTERNS` or the same-module heuristic.
2. Add a JML (joiner/mover/leaver) scenario family: disable, role change, membership removal, runner-token owner
   leaving — currently only "removed member" is covered.
3. Make "deployment SHA known" a Phase 0 gate for anything labelled Staging/Production-verified; until a build id
   exists, cap every live claim at `Unknown`.
4. Require per-router object-id matrices (Studio 136 routes, config-platform 37) as separate deliverables.
5. Add a browser-storage and account-switch test to the authentication family (now text only).
6. Record CSRF posture as a design statement with its two preconditions (bearer-only, no credentialed CORS).

## 8. Questions for the owner

1. Which commit is live, and how is it deployed since `.gitlab-ci.yml` was emptied on 2026-10-08?
2. How many uvicorn workers run in production? (Determines whether in-memory RPM gates are per-worker.)
3. What is the intended way to disable (not delete) a user today? Is a UI/route planned?
4. Is `ALLOWED_ORIGINS` set on the host, and to what (value class, not secret)?
5. Are the three FSCR session routes expected to be reachable in production at all (`ENABLE_CONFIG_EXECUTION`)?
6. Is leaving `'unsafe-inline'` in `script-src` an accepted risk, with an owner and a date?
7. Who owns `AGENTS.md`; can it be deleted or marked superseded?

## 9. Candidate safe code remediations (ranked)

| # | File | Change | Regression test |
|---|---|---|---|
| 1 | `app.py:2600-2625` | Add `^/api/config-platform/projects/[^/]+/change-requests/[^/]+/(execute\|reconcile\|verify)$` | Extend `LLM_ROUTES_OTHER_GATE`; assert `_is_llm_route()` true for the three |
| 2 | `tests/test_api_authz_matrix.py:218-229` | `_reach` follows `Attribute` calls whose base is an imported module (`cx`, `fe`, `dx`) | The test itself fails until #1 lands |
| 3 | `core/database.py`, `core/auth.py:212-216`, `app.py` | `users.is_active`, refuse in `get_current_user`, admin disable route + `AuditEvent.USER_DISABLED`, `revoke_all_user_tokens` | New `tests/test_user_disable.py`: valid token → 401, runner token → 401 |
| 4 | `static/portal.js:452-470` | On logout remove `st.pid`, `st.rail`, `crv:*`, `fa:*`, `qava.projectContext.*` (or namespace by uid) | Node/jsdom test or lint asserting the key list in `authLogout` |
| 5 | `core/config_platform/routes.py:573,595` | Emit `audit_log` for reconcile/verify starts (match `execute`) | Assert audit row in `tests/test_config_platform_api.py` |
| 6 | `tests/test_api_authz_matrix.py:100-106` | Fix stale "NOT visibility-checked" comment; assert those routes call `_project` | Existing test + comment |
| 7 | `core/security_headers.py:68` | Move toward nonce-based `script-src` (large SPA change; plan only) | CSP header test |

## 10. Starter route inventory

Columns: method, path, auth dep, role/permission, project/object scope, mutating, cost/rate gate, audit event.
Completeness: config-platform router **complete (37/37)** from `routes.py`; Studio router sampled (6/136);
`app.py` sampled (14/~226). Everything else: `Unknown` until the matrix is generated from `app.routes` at HEAD.

| M | Path | Auth | Role/perm | Scope | Mut | Gate | Audit |
|---|---|---|---|---|---|---|---|
| POST | /auth/login | none | — | — | Y (lockout rows) | login IP throttle | LOGIN / LOGIN_FAILED / LOCKED |
| POST | /auth/register | none | — | — | N (403) | N | N |
| POST | /auth/logout | token parsed inline | — | own jti | Y | N | LOGOUT |
| POST | /auth/logout-all | get_current_user | — | own | Y | N | LOGOUT(all) |
| POST | /auth/change-password | get_current_user | — | own | Y | lockout counter | PASSWORD_CHANGED |
| POST | /auth/download-token | get_current_user | — | path-bound | N | N | N |
| POST | /api/admin/users/{id}/reset-password | require_super_admin | super_admin | — | Y | N | PASSWORD_RESET_BY_ADMIN |
| GET/POST/DELETE | /api/admin/platform-keys[/{provider}] | require_super_admin | super_admin | — | Y | N | PLATFORM_API_KEY_SET/REMOVED |
| POST | /upload | get_current_user | CREATE_JOB (per matrix) | project_id via resolve_scope | Y | Y | Unknown |
| GET | /download/{job_id} | get_current_user (download token ok) | — | `_authorize_job_artifact_read` + `_assert_job_project_access` | N | N | N |
| GET | /history, /agent/activity | get_current_user | — | own + `_drop_jobs_of_lost_projects` | N | N | N |
| POST | /api/webhooks/execution | HMAC source registry | — | source→project | Y | anon body cap | Unknown |
| POST | /api/copilot/chat | get_current_user | CREATE_JOB | project via session | Y | Y | Unknown |
| GET | /api/event/26d-impact/catalogue | none (public) | — | — | N | N | N |
| GET | /api/config-platform/fscr | get_current_user | — | — | N | N | N |
| GET/POST | /api/config-platform/connections | require_privileged | super_admin | SEC-041 project visibility on list | POST Y | N | Unknown |
| POST | …/connections/{env}/approve, connect, disconnect | require_privileged | super_admin | `_project` + `_conn_or_404` | Y | N | ENVIRONMENT_PROFILE_APPROVE / FUSION_CONNECTION_* |
| GET | …/connections/{env}/status | require_privileged | super_admin | `_project` | Y (state write) | N | N |
| POST | …/connections/{env}/preflight | require_privileged | super_admin + `_gate` read | `_project`, `_gate` | Y (session) | Y | FUSION_PREFLIGHT |
| GET | …/environments | get_current_user | visible | `_project` | N | N | N |
| POST | …/snapshots | get_current_user | PLAN_CONFIG_CHANGE + `_gate` | `_project`, env bound | Y (session) | Y | Unknown |
| GET | …/snapshots/latest, /sessions, /sessions/{id}/events | get_current_user | visible | `_project`; session id binding `Unknown` | N | N | N |
| POST | …/design-documents | get_current_user | PLAN_CONFIG_CHANGE | `_project` | Y | Y | Unknown |
| GET | …/design-documents, /design-requirements, /integrations, /change-requests, /change-requests/{id}, /readiness(.md/.xlsx) | get_current_user | visible | `_project` (+`_request` for id) | N | N | N |
| POST | …/design-decisions | get_current_user | APPROVE_CONFIG_CHANGE | `_project` | Y | N | Unknown |
| POST | …/integrations/check-connectivity, transaction-result | get_current_user | Unknown (not read) | `_project` | Y | N | Unknown |
| POST | …/assistant/chat | get_current_user | PLAN_CONFIG_CHANGE | `_project` | Y | Y | N |
| POST | …/change-requests/{id}/propose | get_current_user | PLAN_CONFIG_CHANGE | `_request` | Y | N | transition audit |
| POST | …/{id}/approve-plan | get_current_user | APPROVE_CONFIG_CHANGE | `_request` | Y | N | CONFIG_PLAN_APPROVED |
| POST | …/{id}/close/{reject\|cancel} | get_current_user | APPROVE / PLAN | `_request` | Y | N | transition audit |
| POST | …/{id}/prepare | get_current_user | APPLY_CONFIG_CHANGE + `_gate` write | `_request`, env | Y (session) | Y | N at route |
| POST | …/{id}/approve-execution | get_current_user | APPLY_CONFIG_CHANGE + `_gate` write | `_request`, baseline sha | Y | N | CONFIG_EXECUTION_APPROVED |
| POST | …/{id}/execute | get_current_user | APPLY_CONFIG_CHANGE + `_gate` write | `_request` | Y (Fusion write) | **N** | CONFIG_EXECUTION_STARTED |
| POST | …/{id}/reconcile | get_current_user | APPLY_CONFIG_CHANGE + `_gate` read | `_request` | Y (session) | **N** | N at route |
| POST | …/{id}/resolve-reconciliation | get_current_user | APPLY_CONFIG_CHANGE | `_request` | Y | N | transition audit |
| POST | …/{id}/verify | get_current_user | APPLY_CONFIG_CHANGE + `_gate` read | `_request` | Y (session) | **N** | N at route |
| POST | …/{id}/tests/select, tests/collect | get_current_user | PLAN_CONFIG_CHANGE | `_request` | Y | N | N |
| POST | /api/studio/.../runners/{id}/rotate-token | get_current_user | MANAGE_AUTOMATION_ENVIRONMENTS (via `_project`) | project+worker | Y | N | Unknown |
| POST | /api/studio/recorder/claim | pairing code, per-IP failure cap | — | session | Y | own-token cap | Unknown |
| * | /api/studio/agent/* | `_agent` runner token (hashed, TTL, owner re-check) | registrant's effective role | worker→project, run→worker | Y | N | STUDIO_RUN_BLOCKED on revoke |
| * | /api/studio/projects/{id}/* (123 routes) | get_current_user | per-route `Permission` via `_project` | `_project`/`_project_scope`; object binding per route `Unknown` | mixed | 3 AI routes | 42 `_audit` sites |

**Summary (10 lines)**
1. Branch `develop` @ `14f92781`; everything here is Code-verified; live behaviour Unknown (no deploy SHA, dead CI file).
2. Auth/session design is sound: bearer-only HS256, jti + epoch revocation, path-bound 5-min download tokens, closed registration.
3. Confirmed gap: config-platform `execute`/`reconcile`/`verify` start LLM-backed FSCR sessions outside the cost/rate gate; the pinning test is blind to cross-module calls.
4. No user disable/deactivate concept exists; leaver handling is CLI-only.
5. RPM gates and IP throttle are in-memory, per-process; restart/multi-worker behaviour is untested.
6. Tenancy model (owner OR explicit member, min(account, membership) role, mid-job and per-step re-validation) is coherent; object-id binding is hand-written per route and only sampled by tests.
7. Logout leaves project-keyed `localStorage` review state and `st.pid` behind; minor shared-browser leak.
8. Uploads, CSV/XLSX, webhooks (HMAC + tolerance + delivery ledger), outbound URL pinning, headers and CORS are implemented with tests; CSP still allows `'unsafe-inline'` scripts.
9. Several documents are stale on details (matrix test comment, tracker LLM-bypass list, AGENTS.md); none changes the risk picture materially.
10. Seven ranked safe remediations proposed; the first two (gate the three routes, fix the reachability test) are small and should land before any customer-facing assurance statement.
