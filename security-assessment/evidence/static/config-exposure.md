# Config, information exposure, error handling, SSRF, logging, secrets: static review (develop)

Reviewer: sast-config-exposure. Branch `develop`, 2026-11-10. PoC file (15 tests, all pass, isolated temp DB, no network):
`security-assessment/evidence/static-poc/config/test_config_exposure_poc.py`
Run: `ENV=development .venv/bin/python3 -m pytest <that file> -q -p no:cacheprovider --rootdir=. -c /dev/null`

Does not duplicate SEC-003 (Postgres fallback), SEC-004, SEC-111, SEC-112, SEC-114, SEC-116..119.

---

## CFG-01: Production safety fails open when `ENV` isn't set; seeded super_admin passwords revert to the committed defaults on every start
- **Status:** CONFIRMED (when `ENV` != `production` and the `*_PASSWORD` variables are unset)
- **Where:** `core/seed_accounts.py:150-160` (production gate), `:84,96,112,128` (committed `default_password`), `core/database.py:2342-2347` (`create_user_with_role` UPDATEs `hashed_pw` on every call); also `core/auth.py:17-29` (ephemeral JWT secret), `core/database.py:45` (Fernet key auto-generated), `core/settings.py:259-267` (docs on), `core/logging_config.py:115-131` (plain-text logs, not JSON)
- **Routes:** `POST /auth/login` (for 2 super_admin and 2 demo accounts); `/api/docs`, `/openapi.json`
- **Preconditions:** the operator leaves `ENV` unset. `.env.example` lists neither `ENV`, `PORTAL_JWT_SECRET`, `PORTAL_FERNET_KEY` nor any `SUPERADMIN_PASSWORD`/`ORACLEADMIN_PASSWORD`/`DEMO1_PASSWORD`/`DEMO2_PASSWORD`, so the template never prompts for them. `start_server.sh:24` runs `python3 app.py` with no `ENV`.
- **Root cause:** every security-relevant production behaviour is opt-in through one string, and the default is `development`. In development, `ensure_core_accounts()` runs at each lifespan start and **overwrites** each core account's password with the env value, or else the committed default. So: (a) the committed default passwords become live super_admin credentials; (b) a password an admin rotated through any other path silently reverts on restart; (c) the SEC-004 rotation only holds while the env vars stay set.
- **PoC:** `test_seeded_super_admin_gets_committed_default_when_env_not_production`: `verify_password(default_password, stored_hash)` is True for both super_admins. `test_seeded_password_is_reset_on_every_start`: a rotated hash is reverted after a second `ensure_core_accounts()`.
- **CVSS 3.1:** AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:H/A:H = **8.1** (AC:H because it depends on the misconfiguration)
- **CWE:** CWE-1188 (insecure default initialization), CWE-798 (hard-coded credentials), CWE-1392 (default credentials)
- **OWASP 2021:** A05 Security Misconfiguration, A07 Identification and Authentication Failures
- **Fix:** (1) Invert the default: treat as production unless `ENV` is in `{development, test}`. Better, refuse to boot when `ENV` is unset and the host is not loopback. (2) Never fall back to `default_password`. Generate a random one-time password, log only that one was generated, and require a change. Or provision the account only when the env var is set. (3) Make `ensure_core_accounts` insert-only for `hashed_pw`, so it never resets an existing password; rotation goes through `scripts/`. (4) Add `ENV=production`, `PORTAL_JWT_SECRET`, `PORTAL_FERNET_KEY`, `HOST=127.0.0.1` and the `*_PASSWORD` variables to `.env.example` as empty, required entries. (5) Log one startup WARNING that lists every production protection currently off.
- **Regression test:** with `ENV` unset and no `*_PASSWORD`, assert that no core account's hash verifies against any `default_password`; and that calling `ensure_core_accounts()` twice keeps a changed hash.

## CFG-02: Outbound URL validator treats 100.64.0.0/10 (shared address space, incl. Alibaba metadata 100.100.100.200) as public
- **Status:** CONFIRMED (mocked resolver)
- **Where:** `core/url_safety.py:41-45` (`_is_public` uses `is_private`/`is_loopback`/… rather than `not is_global`). Python 3.9.6 `IPv4Address('100.64.0.1').is_private` is False.
- **Routes:** every caller of `validate_outbound_url`/`resolve_pinned_target`: job-completion webhooks (`app.py:~774`), the Slack plugin, Jira export (`app.py:5241`, `core/jira_exporter.py`), the integration connectivity probe, and plugin config (`app.py:10515`)
- **Preconditions:** an authenticated user who can set a webhook, plugin or Jira URL; the host must be able to reach a 100.64/10 address (CGNAT, Tailscale, some k8s/cloud internal services, Alibaba metadata).
- **Root cause:** a deny-list of address classes instead of an allow-list of globally routable addresses.
- **PoC:** `test_cgnat_range_passes_outbound_validation`: a hostname resolving to `100.100.100.200` validates and gets pinned to that address. The literal `http://100.64.0.1/` is accepted too.
- **CVSS 3.1:** AV:N/AC:H/PR:L/UI:N/S:C/C:L/I:N/A:N = **3.5**
- **CWE:** CWE-918. **OWASP:** A10 SSRF
- **Fix:** `_is_public = lambda a: a.is_global and not a.is_multicast`, after unwrapping IPv4-mapped, 6to4 (`sixtofour`) and Teredo addresses. Also reject `64:ff9b::/96` (NAT64), which can embed 169.254.169.254.
- **Regression test:** parametrize over 100.64.0.1, 100.100.100.200, 192.0.0.1, 198.18.0.1, `64:ff9b::a9fe:a9fe`, `2002:a9fe:a9fe::1`; each must raise `UnsafeURLError`.

## CFG-03: Automation Studio environment URL has no internal-address check, so the server makes HTTP requests and drives a browser to internal hosts
- **Status:** CONFIRMED for the connection check (mocked transport); POTENTIAL for the browser runner (not executed)
- **Where:** `core/automation_studio/redaction.py:53-68` (`normalize_base_url` checks only the scheme and the host's character set); `core/automation_studio/routes.py:296-316` (`_clean_env`), `:470-525` (`check_env` GETs `base_url` and follows redirects to any host in the user-supplied `allowed_hosts`); `core/automation_studio/playwright_driver.py:99-112,273-278` (a local Chromium on the portal host navigates to `base_url`; only main-frame navigation is host-checked and subresources are not; screenshots are stored as evidence)
- **Routes:** `POST /api/studio/projects/{id}/environments` (+ update), `POST …/environments/{env_id}/check`, `…/sign-in-check`, test runs with `runner_provider=local`
- **Preconditions:** `project_admin` on one project (`MANAGE_AUTOMATION_ENVIRONMENTS`; the demo accounts hold this role). HTTPS only, unless `STUDIO_ALLOW_LOOPBACK_HTTP=true`.
- **Impact:** blind SSRF and port/TLS scanning of the portal's network. The check returns `http_status`, `elapsed_ms`, `reason` (DNS/REFUSED/TIMEOUT/TLS), a redirect host, and a sign-in-form detection. With the local runner, an in-network HTTPS admin UI is rendered and screenshotted into evidence the attacker can read.
- **PoC:** `test_studio_base_url_accepts_internal_targets` (10.0.0.5, 169.254.169.254, 192.168.1.1, 172.16.0.10, 0.0.0.0, 100.100.100.200 accepted). `test_studio_connection_check_requests_internal_url` (the handler requests `https://10.0.0.5` and reports REACHABLE/200).
- **CVSS 3.1:** AV:N/AC:L/PR:H/UI:N/S:C/C:L/I:N/A:N = **4.1** (higher if the local runner's screenshots reach a sensitive internal UI)
- **CWE:** CWE-918. **OWASP:** A10
- **Fix:** run `validate_outbound_url` on `base_url` and on every `allowed_hosts` entry at save time. Run `resolve_pinned_target` in `check_env` and on each redirect hop. In the Playwright `_route` handler, resolve every request (not only the main frame) and abort non-public targets. Gate private targets behind an explicit admin-approved `allow_private_network` flag on the environment for the `agent` runner only. The customer agent's own network is the intended path for private pods.
- **Regression test:** creating an environment with `https://10.0.0.5` returns 422; `check_env` with a hostname resolving to 10/8 returns 422 and makes no request (MockTransport records nothing).

## CFG-04: Responses from the outer middlewares carry no CSP or framing headers (request guard 401/413, cost gate 429, unhandled 500)
- **Status:** CONFIRMED
- **Where:** `app.py:2475` `add_security_headers` is registered before `cost_and_rate_gate` (`:2611`), `SelectiveGZipMiddleware` (`:2647`) and `RequestGuardMiddleware` (`:2650`), so those run outside it. Starlette's `ServerErrorMiddleware` 500s also bypass it.
- **Routes:** any multipart or oversized POST rejected by the guard; any LLM route at 429; any unhandled exception
- **PoC:** `test_request_guard_and_rate_gate_responses_lack_security_headers`: anonymous multipart `POST /upload` returns 401 with no `X-Frame-Options`, `Content-Security-Policy` or `Referrer-Policy` (the guard sets `nosniff` itself); `/health` for contrast has `DENY`.
- **CVSS 3.1:** AV:N/AC:H/PR:N/UI:R/S:U/C:N/I:L/A:N = **3.1** (JSON bodies; mostly a scanner finding)
- **CWE:** CWE-693, CWE-1021. **OWASP:** A05
- **Fix:** move the headers into a pure ASGI middleware added **last** (outermost, wrapping `RequestGuardMiddleware`) that injects headers on `http.response.start`. That also covers 500s from `ServerErrorMiddleware` if it wraps the app via `app.middleware_stack`, or catch the exception and render 500 in the same middleware.
- **Regression test:** for `[guard 401, guard 413, cost-gate 429, forced 500, StaticFiles 404, /health]`, assert `X-Frame-Options`, `Content-Security-Policy`, `X-Content-Type-Options` and `Referrer-Policy` are all present.

## CFG-05: Security events aren't logged (authorization denials, bad/expired/revoked tokens, locked-account attempts, login IP throttling)
- **Status:** CONFIRMED
- **Where:** `core/rbac.py:93-125` (`require_privileged`/`require_permission` raise 403 with no audit or log); `core/auth.py` `get_current_user` (401s, no log); `app.py:2843-2845` (a locked-account attempt returns 423 before any audit); `app.py:2835-2837` (per-IP 429, no log). `AuditEvent.PERMISSION_DENIED` is emitted only from the capability-gate job path (`app.py:1627,1644`). Cross-tenant 404s from `get_project_for_user` are also silent.
- **PoC:** `test_privileged_route_403_not_audited`: an analyst gets 403 on `GET /api/admin/platform-keys`, and a garbage token gets 401; `audit_log` receives no event in either case.
- **CVSS 3.1:** n/a (detective control); rate Medium for CERT-In logging expectations
- **CWE:** CWE-778. **OWASP:** A09 Security Logging and Monitoring Failures
- **Fix:** a single helper `log_security_event(kind, request, user_id?, detail)` that writes `audit_log` + a WARNING with the client IP (via `client_ip`), path, method and user id. Call it from `require_*` denials, `get_current_user` failures (reason: missing/invalid/expired/revoked/download-scope misuse; rate-limit per IP so this isn't a log-flood vector), 423/429 on login, and `ScopeDeniedError`/project-404 on `{project_id}` routes. CERT-In expects 180-day log retention; record that in ops.
- **Regression test:** for one privileged route, one RBAC route, a revoked token and a locked account, assert exactly one `PERMISSION_DENIED`/`AUTH_FAILED`/`LOGIN_LOCKED` audit event with IP and path.

## CFG-06: Log forging in development-mode logs (which is how production `app.log` is written)
- **Status:** CONFIRMED (formatter level)
- **Where:** `core/logging_config.py:94-103,124-127` (`_DevFormatter` doesn't escape CR/LF); `start_server.sh:24` appends stdout to `app.log`. User-controlled values are logged with `%s` in many places, e.g. emails, filenames, release codes.
- **PoC:** `test_dev_formatter_allows_log_forging`: an argument containing `\n<timestamp> [INFO] auth — admin login ok` produces a second, forged-looking line.
- **CVSS 3.1:** AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:N = **4.3**
- **CWE:** CWE-117. **OWASP:** A09
- **Fix:** in `_DevFormatter.format`, replace `\r`/`\n` in the formatted message with `\\r`/`\\n` (keep the traceback block). Set `ENV=production` so JSON logs are used (CFG-01). Also extend `_redact_text` to mask JWTs (`eyJ[\w-]+\.[\w-]+\.[\w-]+`); see SEC-117 for the access log.
- **Regression test:** the formatted output of a CRLF argument contains no raw newline before the exception section.

## CFG-07: Marketing-site build source code is downloadable without login
- **Status:** CONFIRMED
- **Where:** `app.py:13077-13121` `serve_oracle_ai_site` serves any file under `static/marketing/oracle-ai-site/`, including `pages.py`, `build_site.py`, `build_variant_c.py`; the `StaticFiles` mount (`app.py:13160`) would serve them too.
- **Routes:** `GET /marketing/oracle-ai-site/pages.py`, `/build_site.py`, `/build_variant_c.py` (also via `/assets/..`? no; only the `oracle-ai-site/` root)
- **PoC:** `test_marketing_build_scripts_public` (200, Python source).
- **CVSS 3.1:** AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N = **5.3** (low sensitivity in practice: copy/build logic, no secrets found on a read-through; scanners will still flag it)
- **CWE:** CWE-538 / CWE-540. **OWASP:** A05
- **Fix:** move the build scripts out of `static/` (e.g. `scripts/marketing/`), or allow-list servable suffixes in `serve_oracle_ai_site` (`.html .css .js .svg .png .jpg .webp .woff2 .ico .mp4 .json`?) and in a custom `StaticFiles` subclass.
- **Regression test:** GET each `*.py` and `*.md` path under `static/` returns 404.

## CFG-08: `uvicorn` binds 0.0.0.0 by default behind Caddy
- **Status:** POTENTIAL (depends on the host firewall, which can't be verified from code)
- **Where:** `app.py:13180` (`HOST` default `0.0.0.0`); `start_server.sh:24` doesn't set `HOST`.
- **Impact:** if port 8000 is reachable from the internet, it bypasses Caddy's TLS (cleartext credentials/JWT) and HSTS, and any Caddy-level controls. The X-Forwarded-For handling is still safe (uvicorn 0.39 trusts XFF only from `127.0.0.1`).
- **CVSS 3.1:** AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N = **5.9** if exposed
- **CWE:** CWE-1327 / CWE-319. **OWASP:** A05
- **Fix:** default `HOST` to `127.0.0.1`, with `0.0.0.0` opt-in; set `HOST=127.0.0.1` in `start_server.sh`. Ops: confirm with an external port scan that :8000 is closed.
- **Regression test:** a unit test that the `__main__` default host is loopback (parse the source with `ast`, or factor out `_bind_host()`).

## CFG-09: Unauthenticated information disclosure (low)
- **Status:** CONFIRMED (`/health`), INFORMATIONAL (the rest)
- `/health` (`app.py:2656-2673`) returns `version` (a hard-coded `"1.3.0"`, stale against `settings.app_version` 1.4.0), the full `supported_providers` list (LLM vendor stack fingerprint), `supported_formats`, and `current_release`. PoC: `test_health_discloses_providers_and_formats`. CVSS AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N = 5.3 (scanner-rated; real impact Low). CWE-200, A05. Fix: return `{"status": "ok"}` only; move the rest behind auth (`/api/meta`).
- `/api/config/current-release` returns a release code (acceptable). `/api/copilot/roles` returns static labels (acceptable).
- `static/sample_data/*.xlsx` and `demo2_procurement_discovery_call_transcript.txt` are public. Content reads as fictional demo data (invented names), referenced by the SPA. Acceptable if confirmed fictional; otherwise move behind login.
- `static/vendor/flow-canvas/README.md` is public (harmless).
- Startup banner `app.py:13174` prints `/docs` (wrong path, cosmetic).

## CFG-10: Minor error-message reflection (INFORMATIONAL)
- `str(e)` is returned only for controlled exception types: `UnsafeUploadError` (`app.py:1883`), `UnsafeURLError` (`:5244`, `:10521`), `ValueError` from our validators (`:2697,3015,7194,11622,11707`), `CostLimitError` (`:2632`), `InvalidReleaseError` (`:6942`), and pydantic `ValidationError` (`:12982`, echoes the submitted payload values back, so self-only). `UnsafeURLError` distinguishes "could not be resolved" from "resolves to a private address", which gives a small DNS oracle for internal hostnames (CWE-204). Fix: one generic message for both.
- `/oci/test` (`app.py:5285-5296`) returns a ValueError message plus the `tenancy` prefix the user just supplied (self-only).

## DoS-shaped notes (not tested)
- `/auth/login` per-IP limit (`LOGIN_RATE_LIMIT_PER_IP_PER_MIN`=10) is keyed on `request.client.host`. If uvicorn's proxy-header rewrite isn't active (Caddy on another host, or a custom `FORWARDED_ALLOW_IPS`), every visitor shares Caddy's IP, so 10 requests/min from anyone blocks logins for everyone. The same applies to the event-booth lead limits. Verify on the production host that `request.client.host` is the real client.
- `check_env` reads up to 200 KB of body and follows up to 5 redirects, 10 s each; it has no per-user rate limit.
- `_login_ip_attempt_times` and `_user_request_times` are per-process dicts (fine for one process; they don't scale to workers).

---

## Checked and found sound
- JWT secret: `core/auth.py:17-23` refuses to boot in production without `PORTAL_JWT_SECRET`; in dev it uses an ephemeral random secret, not a constant.
- Fernet: `core/database.py:33-56`: env key first, then a 0600 file, fatal in production when missing; decrypt failures are logged without the value.
- No `debug=True`; `reload=False` (`app.py:13180`); no generic exception handler echoing tracebacks; Starlette 500 body is `Internal Server Error`.
- `_server_error`/`_server_error_body` (`app.py:701-711`) log server-side and return a fixed message; `tests/test_api_authz_matrix.py` statically blocks `str(e)` in broad handlers.
- CORS (`app.py:2446-2452`, `core/settings.py:242-248`): explicit origin list (localhost default), no wildcard with credentials; auth is a bearer header, not cookies, so CSRF/CORS exposure is limited. Production should still set `ALLOWED_ORIGINS=https://oracleai.creatingwow.in`.
- Path traversal on the marketing route: resolve-then-contain (`app.py:13097-13110`).
- Redirects: all outbound clients use `follow_redirects=False` (`app.py:774`, `plugins/slack/__init__.py:87`, `core/jira_exporter.py:190`, `core/integration_readiness.py:43`, `agent/knowledge_ingester.py:298`, Studio `check_env` with an allow-listed manual follow). `follow_redirects=True` appears only in the ingesters (`release_ingester.py:159`, `oracle_doc_scraper.py:39`, `oracle_product_docs_ingester.py:243`), which fetch server-configured Oracle URLs; no route supplies their URLs.
- `orchestration/workflow_loader.py:42` uses `PORTAL_URL` from env only (previous SSRF fixed). `core/source_catalog.py:192` `urlopen` uses catalog `root_url`s from a committed file; no route writes them.
- DNS pinning (`core/url_safety.py:resolve_pinned_target`) is used at the 4 call sites that send requests; it rejects credentials-in-URL, non-http(s) schemes and `.internal`/`.localhost`.
- `client_ip()` (`core/event_catalogue.py:145-163`) ignores XFF unless the peer is in `EVENT_TRUSTED_PROXIES` (empty by default), walks from the right and fails to the peer on malformed input. uvicorn 0.39's own proxy handling trusts only 127.0.0.1 by default.
- Logging redaction: `core/logging_config.py:24-60` masks provider key shapes and Authorization headers in both formatters; the JSON formatter redacts sensitive dict keys.
- Login: lockout counted atomically, unknown emails pay the bcrypt cost (`app.py:2843-2853`); LOGIN, LOGIN_FAILED (with lock state) and LOGOUT are audited; platform-key set/remove and Studio admin actions are audited.
- HSTS is sent only over HTTPS (`app.py:2552`); `Cache-Control: no-store` on `/auth/*`.
- FSCR connection registration is `require_privileged()` with HTTPS validation (`core/config_platform/routes.py:171-180`).

## Production configuration checklist
| Variable | Value | Why |
|---|---|---|
| `ENV` | `production` | turns off docs, refuses default seeded passwords, makes a missing JWT secret or Fernet key fatal, JSON logs (CFG-01, CFG-06) |
| `PORTAL_JWT_SECRET` | 32+ random bytes, hex | otherwise an ephemeral key in dev mode, or a boot failure in prod |
| `PORTAL_FERNET_KEY` (or `data/.fernet_key` 0600, backed up) | Fernet key | encrypted platform keys/webhooks |
| `SUPERADMIN_PASSWORD`, `ORACLEADMIN_PASSWORD`, `DEMO1_PASSWORD`, `DEMO2_PASSWORD` | unique strong values, or unset with `ENV=production` | otherwise committed defaults are re-applied at every start (CFG-01) |
| `HOST` | `127.0.0.1` | only Caddy reaches uvicorn (CFG-08) |
| `ALLOWED_ORIGINS` | `https://oracleai.creatingwow.in` | CORS default is localhost |
| `ENABLE_API_DOCS` | unset / `false` | keeps Swagger/OpenAPI off |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` (Caddy's address only), never `*` | XFF spoofing of login/booth limits (SEC-119) |
| `EVENT_TRUSTED_PROXIES` | empty if uvicorn already rewrites the client IP; else Caddy's IP | avoids double processing or spoofing |
| `STUDIO_ALLOW_LOOPBACK_HTTP` | `false` | keeps Studio from targeting local HTTP services |
| `LOG_LEVEL` | `INFO` | avoids debug payload/prompt logging |
| `POSTGRES_PASSWORD` | non-default (SEC-003) | committed fallback |
| `AGENT_URL_ALLOWLIST` | `oracle.com` (default) | agent fetch tool |
