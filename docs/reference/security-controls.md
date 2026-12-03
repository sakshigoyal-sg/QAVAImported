<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Security Controls (hardening pass 2026-10-17)

Rules to keep when touching auth, routes or the SPA. Tests: `tests/test_security_hardening.py`.

- **Privileged users** — `core/rbac.py::is_privileged_user()` is now the `super_admin` ROLE only,
  same check as `is_super_admin()` (VAPT-004 / PRE-007 / SEC-043, 2026-11-13). Until then it also
  admitted the exact `CORE_ACCOUNTS` emails in `core/seed_accounts.py` (demo1/demo2, `project_admin`
  by role); that carve-out is removed — a demo account now sees and curates only its own/visible
  projects, same as any other `project_admin`. Gate with `Depends(require_privileged())` (kept as a
  name, identical to `require_super_admin()`) for KB writes, KG reindex, mesh dispatch, and the
  unscoped knowledge-graph view. `require_super_admin()` / `is_super_admin()` remain the named check
  for actions with platform-wide effect on every tenant: platform LLM keys, prompt-store writes,
  event-lead export (`tests/test_api_authz_matrix.py::REQUIRE_SUPER_ADMIN`). A `CORE_ACCOUNTS` entry
  that is itself `super_admin` by role is unaffected — it keeps every power through the role, not
  through `CORE_ACCOUNTS` membership. Tests: `tests/test_security_hardening.py::test_demo_accounts_are_not_privileged`,
  `test_demo_account_gets_403_on_privileged_route_and_a_scoped_kg_view`;
  `tests/test_cross_project_idor.py::test_privileged_demo_account_is_scoped_to_its_own_projects` (no
  longer `xfail`).
- **Knowledge graph tenancy** — `/api/knowledge-graph/*`, `/api/coverage/heatmap` and scenario
  coverage use `_kg_for_user()` / `_kg_visible_project_ids()` in `app.py`. Non-privileged users get
  `KnowledgeGraph(visible_project_ids=[…])`, whose read methods run on a connection with TEMP views
  shadowing `kg_entities`/`kg_edges` (`graph.py::_scoped_read_conn`). Default constructor = full graph,
  unchanged for every internal caller.
- **Roles and security events (VAPT batch 2, 2026-11-10)** — `viewer` is read-only: project creation
  and every LLM/job POST in `_LLM_ROUTE_PATTERNS` carry `_REQUIRE_CREATE_JOB` (`app.py`; pinned by
  `tests/test_api_authz_matrix.py::test_every_llm_post_route_requires_create_job` — a new LLM route needs
  it or an `LLM_ROUTES_OTHER_GATE` entry). Platform-global ingestion (ingest trigger/product-docs/logs,
  release-ingestion trigger, admin sources, admin design-references) and the OTM scenario library
  register/inspect/rollback are `require_super_admin()`; `org_admin` keeps `MANAGE_INGESTION` only for
  the tenant-scoped quarantine / eligibility views. `core/security_events.py::log_security_event` writes a
  `qava.security` WARNING plus an `audit_log` row (rate-capped per kind+IP) for RBAC 403s
  (`PERMISSION_DENIED`), rejected tokens (`TOKEN_REJECTED`), failed logins, lockouts, locked-account
  attempts and the per-IP login throttle — never passwords or tokens. **OPS-011 (verified 2026-11-13,
  closed)**: `require_privileged`/`require_super_admin`/`require_permission` all route through
  `core/rbac.py::_log_denial` and the token-rejection path through `core/auth.py`'s `_reject` already
  called `log_security_event` for every case — the finding's "not audited" claim was stale (it predates
  VAPT-027). The one real gap closed this pass: an inline `raise HTTPException(403, ...)` outside the
  three `rbac.py` dependencies (there are ~15 across `app.py` and the config-platform/Automation Studio
  routers) did not log. `app.py`'s outermost `HTTPException` handler now calls `core.rbac.log_denial`
  for any 403 the three dependencies did not already record (`request.state.denial_logged`, set by
  `get_current_user`'s `request.state.auth_user` and by `_log_denial`), so every 403 is now a security
  event regardless of which check raised it. Security headers are applied by
  the outermost ASGI middleware, so request-guard 401/413, cost-gate 429 and unhandled 500s carry them.
  `.py`/`.md`/config files and dotfiles under `static/` are never served (`_SafeStaticFiles`). The dev
  log formatter escapes CR/LF in messages and both formatters mask JWTs (`core/logging_config.py`).
  **PII-aware general logging (G2-16, 2026-11-22)**: `core/logging_config.py::_redact_text()` also
  masks an email address landing in a free-text log line (an exception message, a provider error
  body) — local part masked to its first character (`j***@example.com`), domain kept, so two
  different accounts are still distinguishable in a log file without either full address being
  recoverable. This is the general-log counterpart to `core/pseudonym.py`'s HMAC pseudonyms for
  structured `audit_log`/`security_events` fields (see Privacy / Data Governance below); it does not
  touch those tables. **Broadened (2026-11-23)**: `_redact_text()` also redacts a strict-shape SSN
  and a Luhn-valid card number in free text (`core.logging_config.redact_general_log_text()`, reusing
  `core/data_minimization.py`'s same high-confidence-only regexes) — deliberately still not phone
  numbers or generic numeric ids, for the same Oracle-ID-collision reason that module avoids them.
  Tests: `tests/test_platform_review_fixes.py::test_email_in_a_free_text_log_line_is_masked_not_removed`,
  `test_ssn_and_card_in_a_free_text_log_line_are_redacted`.
- **VAPT batch 3 (2026-11-12)** — tests `tests/test_vapt_batch3_core.py`, `tests/test_vapt_batch3_studio.py`.
  *Project roles (VAPT-008)*: inside a project a member acts with the LOWER of the account role and the
  `project_members.role` (`core/rbac.py::effective_project_role`; owner and super_admin keep the account role).
  Project helpers call `_db.attach_effective_role(project, user)` then `has_project_permission(user, project, perm)`,
  never bare `has_permission(user, …)`, for an in-project action. *Sessions (VAPT-016, PRE-008)*:
  `POST /auth/logout-all` ends every session (`core/auth_store.py::revoke_all_user_tokens`, checked against the
  token's `iatf` claim); download tokens carry the session `jti` (`sj`) and end with it; `POST /auth/change-password`
  (12+ characters) ends other sessions. **PRE-008 remainder (2026-11-13)**: `POST
  /api/admin/users/{user_id}/reset-password` (`require_super_admin()`) sets another user's password
  (same 12+ character rule), ends every one of their sessions (`revoke_all_user_tokens`), clears a
  sign-in lockout and writes `AuditEvent.PASSWORD_RESET_BY_ADMIN` — the password itself is never
  logged. An admin's own password still goes through `/auth/change-password` (needs the current one).
  MFA remains out of scope. *Approvals (VAPT-011, 023)*: an environment backing an FSCR connection is
  approved/deactivated only on the platform-admin Setup routes (owner route answers 409); owner approvals need an
  expiry within 365 days at L3+; `_gate()` requires a platform-admin, bounded approval for Fusion reads and writes;
  a flow version cannot be approved by its author (`STUDIO_ALLOW_SELF_APPROVAL=true` for single-person pilots).
  *AI spend (VAPT-020, 021)*: the FSCR-session routes are in `_LLM_ROUTE_PATTERNS`; `tool_llm.chat_turn` and the
  Copilot `_call_llm` check `cost_tracker.budget_exhausted()` first and record usage after. *Prompts (VAPT-030)*:
  `core/prompt_safety.py` — `with_untrusted_rule()` is applied in `call_ai` and `chat_turn`; wrap document text
  with `fence()` in new builders. *Traces (VAPT-019)*: no prompt/response previews unless `LLM_TRACE_PREVIEWS=true`
  and `ENV` is development; `logs/diagnostics/*.json` are deleted after `DIAGNOSTICS_RETENTION_DAYS` (30).
  *Other*: the Claude CLI provider works only when `ENV` is development/dev/test (VAPT-022); the server binds
  `127.0.0.1` unless `HOST` is set (VAPT-010); CORS is not credentialed (VAPT-037); download filenames go through
  `_content_disposition()` (VAPT-040); a project job's artifacts need current project visibility, for its owner
  too (`_assert_job_project_access`, PRE-006).
- **Login** — `core/auth_store.py` (SYSTEM domain, SQLite): 3 failed attempts → 24h lock, counted the
  same for unknown emails; unknown emails also pay the bcrypt cost (`burn_password_check`).
  `scripts/unlock_account.py <email>` / `--list`.
- **Tokens** — 12h (`PORTAL_TOKEN_EXPIRE_HOURS`), carry a `jti`, revoked by `/auth/logout`. `?token=`
  accepts only 5-minute GET-only download tokens (`POST /auth/download-token`); the SPA's
  `_openDownload(path)` / `<a data-dl="/path">` fetch one. Never put the session token in a URL.
  **SEC-116 (2026-11-13)**: a download token is bound to the one path it was minted for — the request
  body is `{"path": "/download/<id>?format=excel"}` (`core/auth.py::normalize_download_path` strips
  the query string; the token's `dp` claim is checked against `request.url.path` in
  `get_current_user`); presenting it on any other path is `download_token_wrong_path`. Minting with
  no path is a 422. `_openDownload(path)` already sends `path` in the POST body — no other SPA change
  needed.
- **Inline handlers** — build every string argument with `jsArg(x)` (`portal.js`):
  `onclick="fn(${jsArg(x)})"`. Never `'${escapeHtml(x)}'` — the browser decodes `&#39;` before the
  handler runs. Data-built links use `safeHref(url)` (http/https only). Guarded repo-wide by
  `tests/test_inline_handler_lint.py` (VAPT-036) — run it after touching any inline `on*=` handler
  under `static/`.
- **Outbound URLs** — anything the server requests on a user's behalf (webhooks, plugin config, Jira)
  goes through `core/url_safety.py::validate_outbound_url` (resolves DNS, rejects private/loopback/
  link-local/metadata). Form webhooks: `_clean_webhook()`. **DNS rebinding gap closed (2026-11-05,
  ahead of an external VAPT scan)**: `core/url_safety.py::resolve_pinned_target()` does the same
  validation, then hands the caller a `PinnedTarget` whose `request_url` has the hostname already
  substituted for the specific IP that was just checked — the HTTP client physically cannot connect
  anywhere else, closing the window where the hostname could re-resolve between check and connect.
  The original hostname is preserved via `extra_headers={"Host": ...}` and
  `extensions={"sni_hostname": ...}` (httpcore's documented mechanism for TLS SNI + cert-hostname
  verification against a different host than the connection target), so this is transparent to the
  remote server and to TLS. Wired into the 4 real outbound-request call sites: `app.py::_send_notifications`
  (job-completion webhook), `plugins/slack/__init__.py` (Slack webhook), `core/jira_exporter.py`
  (pinned once per export, reused for every issue POST), `core/integration_readiness.py::_probe`
  (connectivity check). `core/url_safety.py::validate_outbound_url` itself is unchanged and still used
  everywhere a URL is validated at config/submit time without an immediate outbound call (e.g. the
  plugin-config and webhook-form routes) — pinning only matters where the request actually happens.
  Tests: `tests/test_url_safety_pinning.py`. **`_is_public` is an allow-list (VAPT-031, 2026-11-10)**:
  only `is_global` addresses pass — CGNAT 100.64/10 (incl. 100.100.100.200), 192.0.0/24, 198.18/15 are
  refused; v4-mapped/6to4/Teredo IPv6 are judged by the embedded IPv4, NAT64 prefixes are refused.
  **Automation Studio environments (VAPT-026)**: `core/automation_studio/routes.py::_clean_env` runs
  `_check_studio_target()` on the base URL and every `allowed_hosts` entry (422 for a literal or resolved
  private/internal address; a name that does not resolve yet is accepted and the check reports DNS), and
  `check_env` fetches every hop through `resolve_pinned_target()` (reason `BLOCKED`, no request made, if
  the name now resolves privately). Escape hatches, both default off: `STUDIO_ALLOW_PRIVATE_TARGETS=true`
  (an environment really on a private network) and the existing `STUDIO_ALLOW_LOOPBACK_HTTP=true`
  (loopback fixture apps in tests). The QAVA-hosted Playwright runner blocks any request whose host resolves to a non-public address
  (`playwright_driver.py::host_is_public`, same escape hatches; the customer-hosted agent is exempt by design). Not
  closed: DNS rebinding at browser connect time, WebSockets and service-worker fetches.
  **Studio (VAPT batch 3)**: add-member is same-organisation only and always answers 202 with a neutral message
  (VAPT-014); runner tokens expire (`STUDIO_RUNNER_TOKEN_TTL_DAYS`, 90), can be rotated, and stop working when the
  registrant loses access; failed recorder claims are limited per IP (`STUDIO_RECORDER_CLAIM_MAX_FAILURES_PER_MINUTE`, 10)
  (VAPT-032); approval needs IN_REVIEW and a second person (`STUDIO_ALLOW_SELF_APPROVAL`), and suites and schedules run
  approved versions only (VAPT-023); AI discovery is capped (`STUDIO_DISCOVERY_MAX_SOURCES` 10,
  `STUDIO_DISCOVERY_MAX_CHARS` 120000). **VAPT-023 remainder (2026-11-13)**: the same second-person
  rule now covers process and requirement review (`core/automation_studio/routes.py::_need_second_person`,
  same `STUDIO_ALLOW_SELF_APPROVAL` escape hatch) — the creator or last editor of a
  `studio_processes`/`studio_requirements` row cannot approve it, only reject it or send it back for
  review. Tracked via a new `updated_by` column on both tables. Explicitly pinned unapproved
  component versions, and the config plan/execution approver being the same person, remain open
  (accepted: the requester already differs from the approver there).
- **Earlier flow approval** requires account approval permission and project ownership or an active,
  explicitly granted project-admin membership. The version author remains barred by default.
- **Cost/rate gate** — `cost_and_rate_gate` middleware covers every POST in `_LLM_ROUTE_PATTERNS`
  (global `RATE_LIMIT_RPM`/`MAX_DAILY_COST_USD` + per-user `RATE_LIMIT_RPM_PER_USER`, default 20).
  Add new LLM-backed routes to that list.
- **Debate mode now goes through the same gateway as `call_ai` (SEC-080, 2026-11-23)**: when
  `ENABLE_DEBATE_MODE=true`, `core/debate_engine.py::_call_provider` — the one real dispatch point
  for every phase of a debate (1 primary + N fallback participants × generate/critique/synthesize) —
  previously called each provider SDK directly, bypassing `core/test_generator.py::call_ai`'s
  gateway entirely: no `cost_tracker.check_call_budget()` (a debate could run well past
  `MAX_DAILY_COST_USD`/`MAX_TOKENS_PER_CALL` with zero enforcement) and no `minimize_text()` (raw
  prompt text sent regardless of `ENABLE_DATA_MINIMIZATION`). Both are now applied at that same
  dispatch point. The provider-allow-list half (PRIV-004/005,
  `is_provider_allowed_for_customer_content()`) was already wired in `_build_engine()` separately —
  unaffected by this change. **Known limitation, stated**: real per-call token/cost *recording*
  (`cost_tracker.record_llm_call` with actual provider-reported usage, as `call_ai`'s own path does)
  is not replicated for debate — it would need per-SDK response-usage extraction across 5 different
  providers; this closes the enforcement gap, not full usage-telemetry parity for debate mode
  specifically. Tests: `tests/test_debate_engine_gateway.py`.
- **No hard-coded Postgres password fallback (SEC-003, 2026-11-24)**: every DSN builder
  (`core/repository.py::PostgresConnectionProvider._dsn`, `core/job_queue.py`,
  `core/assurance_engine.py`, `core/evidence_service.py`, `scripts/migrate_identity_to_postgres.py`)
  used to fall back to the literal `oracledev` default also documented in `.env.example` whenever
  `POSTGRES_PASSWORD` was unset — a deployment that forgot to set it got a known, guessable
  password instead of a loud failure. They now call `core/pg_password.py::require_postgres_password()`,
  which raises instead. **Still open**: the live/local `.env`'s `POSTGRES_PASSWORD` itself is still
  `oracledev` — changing it is a deliberate operator action (every existing DB user/grant assumes
  that value today), not done here. Tests: `tests/test_pg_password.py`.
- **Errors** — catch-all handlers use `_server_error()` / `_server_error_body()` (log the exception,
  return a fixed message); don't put `str(e)` from an unexpected exception in a response.
- **Secrets** — `data/.fernet_key` written 0600 via `core/database.py::write_secret_file`; rotate with
  `scripts/rotate_fernet_key.py` (re-encrypts `platform_api_keys` and `webhook_sources`). In production a
  missing key is fatal instead of silently regenerated. Agent tools only fetch `AGENT_URL_ALLOWLIST` hosts
  (default `oracle.com`) and only ingest files under the upload/temp dirs.
- **LLM provider API keys are admin-managed platform-wide, never per-user** (2026-11-05). There is no
  self-service key storage any more — `/auth/save-key` was removed. `GET/POST /api/admin/platform-keys`
  and `DELETE /api/admin/platform-keys/{provider}` (`require_super_admin()` — the super_admin role only;
  the demo accounts pass `require_privileged()` and must not, VAPT-004) manage
  `core/database.py`'s `platform_api_keys` table (Fernet-encrypted, same key as above); every LLM call
  resolves a provider's key via `app.py::_resolve_api_key` — an explicit one-off value typed for a single
  request (never persisted) first, else the platform key, else that provider's env var
  (`core/enterprise_provider.py::_API_KEY_ENVS`). The legacy per-user `api_keys` table is retired —
  `scripts/remove_legacy_user_api_keys.py` wipes and drops it on an existing DB.
- **CSP `'unsafe-eval'`** (`core/security_headers.py`, the outermost `SecurityHeadersMiddleware`) is granted only on
  `/assets/videos/*.html` (the 4 self-contained marketing-site product-tab animation
  bundles, which compile JSX to JS at load time via `new Function(...)`) — confirmed live
  2026-10-25 that without it the browser throws `EvalError` and the animation never
  renders. Never extend `'unsafe-eval'` to any other route; every other page keeps the
  strict `script-src 'self' 'unsafe-inline'`.
- **Request guard** (`core/request_guard.py`, outermost ASGI middleware, 2026-11-04) — FastAPI parses a
  body before it resolves auth, so an anonymous multipart upload used to be spooled to disk before the
  401. The guard refuses `multipart/form-data` unless the caller presents a valid portal session JWT (or
  is on a Studio own-token prefix — `OWN_AUTH_PREFIXES`, **hard-coded**: a new token-authenticated upload
  route elsewhere must be added there or it gets a 401) and caps bodies: `MAX_UPLOAD_BODY_MB` (1024)
  authenticated multipart, `MAX_JSON_BODY_MB` (32) other authenticated, `MAX_ANON_BODY_KB` (256)
  anonymous (login, lead form, execution webhook). Route-level limits (e.g. 150 MB documents) still apply.
- **Route matrix** — `tests/test_api_authz_matrix.py` introspects `app.routes`, pins the intentionally
  public allow-list (health, login/logout/register, event-booth catalogue + lead POST,
  `/api/copilot/roles`, the HMAC-signed execution webhook, static/marketing/SPA pages, Studio token
  routes) and requires every other route to reject anonymous and garbage tokens and every
  `{project_id}` route to run a visibility check. A new public route must be added to that list on
  purpose. `/api/docs`, `/api/redoc` and `/openapi.json` are off when `ENV=production` unless
  `ENABLE_API_DOCS=true`.
- **Seeded accounts** — the committed default passwords in `core/seed_accounts.py::CORE_ACCOUNTS` are
  used **only when `ENV` is explicitly `development`/`dev`/`test`** (VAPT-001, 2026-11-10; before, `ENV`
  unset meant development). Otherwise an account whose `*_PASSWORD` env var is unset is **not provisioned**.
  A restart never resets an existing account's password unless its variable is set
  (`create_user_with_role(update_password=False)`). A fresh dev database needs `ENV=development` in `.env`.
  Login lockout (`core/auth_store.py`) is atomic: concurrent guesses cannot exceed the 3 attempts.
- **Workbooks** — every generated `.xlsx` passes through `core/excel_safety.py::harden_workbook(wb)`
  immediately before `wb.save(...)` (all builders and the five `app.py` sites). openpyxl turns any string
  starting with `=` into a live formula; the guard keeps only allow-listed pure functions and converts
  the rest to inert text. New builders must call it (`tests/test_excel_hardening_wiring.py` guards the
  builders). CSV sinks call `core/excel_safety.py::neutralize_text()` (or `neutralize_row()` per row;
  `core/security_utils.py::csv_safe()` delegates to it): every CSV download route in `app.py` (KG
  module test-case export, event-leads export) neutralises each cell. It covers the OWASP set — a
  string starting with `=` `+` `-` `@` TAB CR or `|`, and bare DDE forms like `cmd|'/C calc'!A0` —
  and leaves purely numeric strings (`-5`) as is (VAPT-015). A new `csv.writer`/`DictWriter` in
  `app.py`/`core/` must call it (`tests/test_vapt_batch2_files.py` has a static guard).
- **Jobs and uploads** — the stall reaper (`app.py::cleanup_old_jobs`) fails any unfinished job with no
  log activity for `JOB_STALL_SECONDS` (default 3600; it used to compare against a status that does not
  exist and never fired) and sets `job.cancelled` so a merely slow worker stops at its next checkpoint;
  `UPLOAD_RETENTION_HOURS` (24) sweeps orphaned temp uploads. `GET /agent/activity` returns a non-admin
  only their own jobs (plus KB events of their visible projects). Prompt-store writes
  (`POST /api/prompts/*`) are platform-admin actions, and approving an environment for an L4 Fusion
  **write** needs a platform admin plus a valid expiry of at most 365 days (`write_approval_problem`).
  `GET /api/telemetry/dashboard?project_id=` runs `resolve_scope`; without `project_id` it now requires
  `is_privileged_user()` (2026-11-05 — was the platform-wide aggregate for any signed-in user).
  **SEC-045 (2026-11-13)**: the owner-always-wins rule for a project-scoped job's artifacts
  (`_assert_job_project_access`, PRE-006) now also applies to job *listings*, not only the two
  single-job read routes — `GET /history` and `GET /agent/activity` drop any record (live or
  `job_history`) whose `project_id` the caller can no longer see (`app.py::_drop_jobs_of_lost_projects`,
  reusing `core.scope_context.visible_project_ids`); a job with no `project_id` is unaffected.
  **SEC-batch (2026-11-13)**: `/api/batch/upload` (distinct from the supported `/batch/upload`) is
  retired — it answers a fixed `501 Batch processing is not available` and creates no `BatchProcessor`
  record; `/api/batch/{id}/status` is unreachable (always 404) since nothing populates `BATCH_STORE`
  any more. Nothing in `static/` calls the `/api/batch/*` path (the SPA's batch UI uses the supported
  `/batch/upload` / `/batch/status/{id}` / `/batch/download/{id}` routes, unchanged).
- **Compression** — `core/http_compression.py::SelectiveGZipMiddleware` gzips text-like responses only
  (SPA js/css, JSON, CSV); binary downloads, 206 and already-encoded responses pass through untouched.
- **Governance/GDPR follow-ups (2026-11-05, code-fixable items from `docs/REVIEW_2026-11-04.md`)** —
  `/api/project-config/test-data-catalog` (GET/POST/DELETE) is keyed by free-text `client_name` with no
  project_id column; it now requires the caller to be privileged or to own/be a member of a visible
  project with that `client_name` (`app.py::_require_client_name_access`). **VAPT-009 (2026-11-10)**: that
  alone let a stranger in by creating a same-named project, so a catalog is now bound to its creator and
  the creator's org (sidecar `<name>.owner.json`, `core/project_config.py::get_test_data_catalog_owner`):
  access = privileged, the creator, or a same-org user with a visible project of that `client_name`
  (`app.py::_catalog_access_allowed`); a legacy catalog with no owner record is privileged-only. `/upload` and
  `/enterprise/generate` set `params["test_data_catalog_allowed"]` with the same check and
  `build_client_config(include_test_data_catalog=...)` skips the catalog otherwise. KB `expires_at` (written at
  save time per the P1 schema) is now honoured on read — `core/knowledge_base.py::_entry_expired()` gates
  both `_entry_in_scope` and `_entry_visible_to`; fails open on a missing/unparseable value so pre-field
  entries are unaffected. Deleting a KB entry (`KnowledgeBase.delete_entry`) now cascades to its
  `seed_from_kb_entry()` graph nodes via `KnowledgeGraph.remove_kb_entry()` — removes only that entry's
  own `KB_ENTRY`/`TEST_CASE` nodes, never the shared `governed_global` MODULE/RELEASE entities. KB
  create/delete/smart-ingest now emit `AuditEvent.KB_CREATE`/`KB_DELETE`/`KB_SMART_INGEST` (the enum
  values existed but nothing called them). `core/rbac.py::has_permission` now fails safe to viewer-level
  for an unrecognized role (was defaulting to analyst-level; the explicit legacy `"user"` → analyst
  mapping is unchanged). The `cost_and_rate_gate` middleware's cost-limit catch narrowed from
  `except Exception` + `"limit" in str(e)` to `except CostLimitError` specifically — the old heuristic
  could leak an unrelated internal exception's raw text to the client whenever its message happened to
  contain "limit". `requirements.txt`: `PyPDF2` (unmaintained, unpatched parsing-DoS reports) replaced
  with an explicit `pypdf` pin — both PDF extraction call sites already preferred `pypdf` and only fell
  back to `PyPDF2`, which was riding along as pdfplumber's undeclared transitive dependency; the five
  previously-`>=` Copilot ingestion deps and the test suite's `pytest`/`anyio` are now pinned too, per
  this file's own stated policy. `core/url_safety.py`'s DNS-rebinding gap (previously left as a
  documented, accepted limitation) is now closed — see the Security Controls "Outbound URLs" entry
  above for `resolve_pinned_target()`. **Deferred as a product decision, not a code bug**:
  `core/scenario_retrieval.py` serving unowned legacy/starter-library rows is deliberate (TENANT mode,
  not STRICT) — flipping it would turn every Scenario-to-Flow action into a GAP; see the module's own
  docstring.
