# Pass 1 — Security Architect (internal reviewer role, simulated perspective pass)

**Date:** 2026-11-17 (review started 2026-11-16). **Tree reviewed:** `develop` @ `14f92781` (== `origin/main` @ `286371de`).
**Method:** read-only source and document review; `git log/show/grep` only. No app, tests, network or live host touched.
**Evidence vocabulary:** `evidence_state` per audit prompt §3.5. Nothing below is Staging- or Production-verified; the deployed build is `Unknown` (see C-1).
**Not an external audit, certification or legal opinion.**

---

## 1. Top 5 concerns (ranked)

1. **The deployed build cannot be tied to any committed tree.** The live page's cache tag `?v=20261027b` appears in no commit's `static/index.html` on any fetched ref (full sweep of every commit touching that file; `origin/main@34174cea` carries `20261014a`, `origin/demo` `20260917a`, HEAD `20261112nav`). `.gitlab-ci.yml` is 1 byte (emptied in `dddde733`, 2026-10-08), so the pipeline `production-deployment-gap.md` says deploys `main` is not in the repo. Every "fixed on develop" claim is therefore `Code-verified` at best; nothing can reach `Production-verified` until the owner names the deployed SHA/tree. — `Unknown`.
2. **Secrets history purge is recorded as done in one tracker and as not done in two others; the blobs are still reachable.** `docs/security/security-remediation-tracker.md:92` says the Anthropic key is "Purged from history — see 'Git history purge' below" (no such section exists); `pre-assessment-checklist.md:26` and `secrets-and-key-management.md:152` say Package A is undecided. `git rev-list --all -- data/.fernet_key` still returns 2 commits; `git show dfd15466:.env.example` still contains an Anthropic-key-shaped value (count only, not copied). The key is reported revoked (owner statement, 2026-11-09) — `Documented only`. The old Fernet key can still decrypt any DB copy/backup taken while it was active. — `Code-verified` (exposure), `Documented only` (revocation).
3. **A committed default PostgreSQL password is still a runtime fallback (SEC-003, tracker says Open).** `core/repository.py:323`, `core/job_queue.py:51`, `core/evidence_service.py:55`, `core/assurance_engine.py:168`, `scripts/migrate_identity_to_postgres.py:232` all fall back to the same literal when `POSTGRES_PASSWORD` is unset; `secrets-and-key-management.md:120` records the live `.env` used that same value on 2026-11-08. IDENTITY (users, password hashes, platform LLM keys) lives on that database. — `Code-verified`.
4. **`ENV` handling is inconsistent, so a host that simply forgets `ENV=production` gets a mix of fail-open and fail-closed behaviour.** `core/auth.py:20` and `core/database.py:45` treat unset as development (ephemeral JWT secret; a *missing* Fernet key is silently regenerated); `core/settings.py:255,269` serves Swagger/`openapi.json` to anonymous callers when unset; `core/seed_accounts.py:171` and `core/test_generator.py:477` treat unset as *not* development. There is no single production preflight. `05-infrastructure-configuration-report.md:109` records production env vars as NOT TESTED. — `Code-verified`.
5. **Session security rests entirely on the absence of XSS, while CSP still allows inline script site-wide.** The bearer JWT is kept in `sessionStorage` (`static/portal.js:126`) and the CSP is `script-src 'self' 'unsafe-inline'` (`core/security_headers.py:68`). Two stored-XSS sinks were found and fixed this month (VAPT-002/003, tracker rows 3–4), which shows the class is live. Any further XSS is a 12-hour session theft (`core/auth.py:38`), with no MFA/SSO (PRE-008 "MFA out of scope"). — `Code-verified` (controls), `Risk accepted` per CLAUDE.md "CSP" note, but with no named approver, date or expiry.

---

## 2. (a) What is already covered — controls in source, and the tests that pin them

| Control | Evidence (file:line) | Pinning test(s) | evidence_state |
|---|---|---|---|
| JWT: HS256 pinned on encode and decode (no `alg` confusion), PyJWT 2.15.1 (python-jose removed 2026-11-14) | `core/auth.py:33,87,126`; `requirements.txt:70` | `tests/test_security_surface_sweep.py::test_jwt_algorithm_is_pinned_and_alg_none_is_refused` | Code-verified; Test-verified locally per tracker (not re-run by me) |
| Session TTL 12 h, `jti`, per-token revocation table, per-user "logout-all" epoch checked on every request | `core/auth.py:38,79-80,207`; `core/auth_store.py:170-228`; `app.py:3022-3066` | `tests/test_security_hardening.py::test_logout_revokes_the_token`; `tests/test_security_review_fixes.py:910`; `tests/test_vapt_batch3_core.py` (logout-all) | Code-verified |
| `PORTAL_JWT_SECRET` required when `ENV=production`, ephemeral otherwise | `core/auth.py:18-30` | none found that asserts the production raise | Code-verified |
| Download tokens: 5 min, GET-only, only kind accepted from `?token=`, bound to session `jti` and to one exact path (`dp`), 422 when minted without a path | `core/auth.py:94-117,189-196`; `app.py:3044-3056` | `tests/test_sec_remediation_2026_11_13.py::test_sec116_download_token_refused_on_a_different_path` | Code-verified |
| Password hashing: SHA-256 pre-hash → bcrypt via passlib; unknown emails pay the same bcrypt cost | `core/auth.py:43-68`; `app.py:2926-2930` | `tests/test_security_hardening.py` (lockout/timing tests) | Code-verified |
| Lockout: 3 failures → 24 h, counted atomically *before* the password check (no check-then-act race), unknown emails counted identically; per-IP 10/min login throttle, X-Forwarded-For honoured only from `EVENT_TRUSTED_PROXIES` | `core/auth_store.py:75-125`; `app.py:2877-2922`; `core/event_catalogue.py:130-160` | `tests/test_security_hardening.py::test_login_is_throttled_per_ip_independent_of_account_lockout`; `tests/test_vapt_batch2_roles_config.py::test_login_throttle_is_logged` | Code-verified |
| Change-password (12+ chars, current password, revokes other sessions); admin reset (super_admin, revokes sessions, clears lockout, password never logged); self-registration closed (403) | `app.py:3074-3144`, `2814-2822` | `tests/test_sec_remediation_2026_11_13.py:212`; `tests/test_api_authz_matrix.py` (REQUIRE_SUPER_ADMIN) | Code-verified |
| Security events (failed/locked/throttled logins, rejected tokens, every 403) → `qava.security` WARNING + append-only `audit_log`, rate-capped, email replaced by keyed pseudonym | `core/security_events.py:1-60`; `core/auth.py:176-183`; `core/rbac.py:120`; `core/database.py:259-267` (triggers) | `tests/test_vapt_batch2_roles_config.py::test_revoked_token_is_logged` | Code-verified |
| Fernet master key: env var first, else `data/.fernet_key` written 0600 from the first byte; **production refuses to auto-generate**; retired key files never read at runtime | `core/database.py:21-56`; `.gitignore:36-41` | `tests/test_secret_hygiene.py::test_missing_key_fails_closed_in_production`, `::test_write_secret_file_creates_0600`, `::test_retired_key_file_is_never_read_by_runtime_code`, `::test_key_files_are_owner_only` | Code-verified |
| Key rotation script now covers all five Fernet columns, aborts before writing if any row fails to decrypt, round-trips each value, keeps the old key 0600 | `scripts/rotate_fernet_key.py:54-117` | `tests/test_secret_hygiene.py::test_rotation_script_covers_every_encrypted_column` (schema-discovered; no longer xfail) | Code-verified; **never run against the live key** (tracker SEC-006) |
| Secret hygiene scanner and guards: `.env.example` placeholders only, no secret file tracked, gitignore coverage | `tests/test_secret_hygiene.py:43-99`; `scripts/scan_secrets.py` | same file | Code-verified |
| Seeded accounts: committed defaults only when `ENV` ∈ {development, dev, test}; restart never overwrites an existing password unless its env var is set | `core/seed_accounts.py:141-196` | `tests/test_security_review_fixes.py::test_unset_env_never_seeds_committed_default_passwords`, `::test_restart_never_reverts_a_changed_password_to_the_default` | Code-verified |
| Bind `127.0.0.1` unless `HOST` set; uvicorn `server_header=False`; `os.umask(0o077)` at process start; API docs off in production unless `ENABLE_API_DOCS` | `app.py:38,2559-2561,13581-13600`; `core/settings.py:262-269` | `tests/test_vapt_batch3_core.py` (VAPT-010/017) | Code-verified |
| Security headers from the outermost ASGI middleware (so 401/413/429/500 carry them); CSP `'unsafe-eval'`/SAMEORIGIN only on the 4 video bundle files by exact prefix; HSTS only on HTTPS | `core/security_headers.py:19-88,91-135`; `app.py:2689-2694` | `tests/test_security_hardening.py::test_video_bundle_path_exact_prefix_not_substring`, `::test_unsafe_eval_csp_not_granted_outside_the_real_bundle_path`; VAPT-033 test in `test_vapt_batch3_core.py` | Code-verified |
| CORS: explicit origin list, `allow_credentials=False`, `*` dropped | `app.py:2564-2569` | `tests/test_vapt_batch3_core.py` (VAPT-037) | Code-verified |
| Request guard: multipart refused pre-body without a valid session JWT (or a declared own-token prefix with its own MB cap); Content-Length and streamed-byte ceilings; exemptions self-checked against `app.routes` | `core/request_guard.py:69-204` | `tests/test_request_guard_exemptions.py` | Code-verified |
| Outbound SSRF: scheme/credential/hostname checks, `is_global` allow-list incl. v4-mapped/6to4/Teredo/NAT64, DNS pinning with preserved SNI/Host at the 4 real call sites + Studio `api_step`, redirects not followed at those sites | `core/url_safety.py:46-177`; `app.py:826`; `core/integration_readiness.py:43`; `core/jira_exporter.py:190`; `core/automation_studio/api_step.py:310-320` | `tests/test_url_safety_pinning.py`; `tests/test_vapt_batch3_studio.py` (VAPT-026/031) | Code-verified |
| Prompt-injection: standing untrusted-material rule appended once at the two central call sites; `fence()` neutralises forged closing tags and control chars | `core/prompt_safety.py:18-51` | `tests/test_vapt_030_remainder_fencing.py`; `tests/test_vapt_batch3_core.py` | Code-verified |
| Automation Studio runner tokens: 256-bit random, prefix `qwa_`, stored as SHA-256 only, shown once, 90-day TTL (`STUDIO_RUNNER_TOKEN_TTL_DAYS`), rotation, revocation, re-validated against the registrant's current project role on every call | `core/automation_studio/store.py:645,1416-1478`; `routes.py:2872-2922` | `tests/test_vapt_batch3_studio.py` (VAPT-032); `tests/test_cross_project_idor.py` (token scoped to project A cannot touch B) | Code-verified |
| Recorder pairing: one-time 48-bit code, expiring session, token hash only, failed claims throttled per IP, session revoked when project access or `author_automation` is lost | `store.py:1574-1612`; `routes.py:189,1947-1980` | `tests/test_vapt_batch3_studio.py` | Code-verified |
| Customer-hosted agent: HTTPS enforced (plain HTTP only to loopback with an explicit flag), TLS verification on with optional CA bundle, token from env only, runs as unprivileged `pwuser`, image contains no portal/DB/KB | `core/automation_studio/agent_cli.py:83-108`; `Dockerfile.agent` | `tests/test_automation_studio_engine.py::test_revoked_scope_blocks_and_stops` | Code-verified |
| Backups: `.fernet_key`, `.env`, FSCR tokens always encrypted (scrypt-derived Fernet); DB dumps encrypted only with `QAVA_BACKUP_ENCRYPT_ALL` | `scripts/backup_portal_data.py:53,103-135,353` | `tests/test_backup_*` (not reviewed) | Code-verified |
| Logs: JWT-shaped strings masked, CR/LF escaped, files 0600 | `core/logging_config.py:46-51,110,139` | `tests/test_vapt_batch3_core.py` (VAPT-024) | Code-verified |

---

## 3. (b) Missing controls / tests — gaps found

| # | Gap | Why it matters | Evidence |
|---|---|---|---|
| G1 | **Default Postgres password fallback in 5 files** (SEC-003). | A deployment that omits `POSTGRES_PASSWORD` connects with a password that is in git. Compounded by `secrets-and-key-management.md:120` recording that the live `.env` *was* that value. | `core/repository.py:323` etc. (see concern 3). No test forbids the fallback. |
| G2 | **No single production preflight; `ENV` unset is treated three different ways.** | Fernet auto-generation on a missing key with `ENV` unset silently orphans every stored secret (`core/database.py:50-54` logs ERROR but continues); docs are public; seeds are skipped. One `ENV=production` typo yields a working-looking but insecure host. | `core/auth.py:20`, `core/database.py:45,144`, `core/settings.py:255`, `core/seed_accounts.py:171`, `core/test_generator.py:477`. No test asserts the production-raise paths of `auth.py`/`database.py`. |
| G3 | **JWT secret has no rotation story and no key id.** Changing `PORTAL_JWT_SECRET` is a forced global logout; the ephemeral-dev fallback hides this. `decode_token` does not `require` `exp`/`jti`/`sub`. | Compromise of the single HS256 secret forges any user, including super_admin, for as long as the secret lives; a token minted without `exp` (only possible with the secret) never expires. | `core/auth.py:18-32,124-128` |
| G4 | **`revoked_tokens` and `user_token_epochs` live in SQLite (SYSTEM domain) while users live in PostgreSQL.** Revocation is only as durable as `data/portal.db`; a restore of an older `portal.db` silently un-revokes sessions and un-does "logout-all". | Session revocation is a security control; backup/restore semantics for it are undocumented. | `core/auth_store.py:1-14,42-49` |
| G5 | **Lockout rows for unknown emails are never pruned** (cleared only on a *successful* login); every failed attempt on any string inserts a row. | Unbounded growth of `login_lockouts` from one IP at 10/min, more with many IPs; a privacy sink for mistyped passwords typed into the email field (partly mitigated: the audit side is pseudonymised, the table itself is not). | `core/auth_store.py:75-125,163-167` |
| G6 | **24 h lockout from 3 failures is a cheap targeted denial of service** against any known email (VAPT-016 "kept by decision", 2026-11-10). | Product decision, but there is no named approver/expiry in `docs/DECISIONS.md` (grep for "lockout" returns nothing) — it is a risk acceptance without a record. | `core/auth_store.py:20-21`; `06-remediation-tracker.csv` row VAPT-016 |
| G7 | **Per-IP throttles and security-event caps are in-process dictionaries.** | Reset on every watchdog restart (`start_server.sh`), not shared across workers if uvicorn is ever run with `--workers`. The audit prompt (§8) explicitly asks for restart/multi-worker behaviour. | `app.py:2878`; `core/security_events.py:40-42`; `routes.py:189` |
| G8 | **`EVENT_TRUSTED_PROXIES` is not set by `start_server.sh` or documented in `.env.example`** (grep found no hit); with Caddy in front, every user shares the proxy's IP for the login throttle, or — if Caddy is not on loopback — the per-IP limit becomes a single global limit. | Rate limiting is either ineffective or self-DoS depending on an undocumented variable. | `core/event_catalogue.py:130-134`; `05-infrastructure-configuration-report.md:36` |
| G9 | **`X-XSS-Protection: 1; mode=block` is still sent** although the tracker lists "silence a legacy XSS-protection header" (SEC-118). The modern guidance is `0`/omit (the filter has caused XS-leaks). | Minor, but a code/tracker mismatch. | `core/security_headers.py:52`; `security-remediation-tracker.md:263` |
| G10 | **CSP `style-src`/`font-src` still allow `fonts.googleapis.com`/`fonts.gstatic.com`** though nothing loads them since PRIV-020. | Dead allow-list entries widen exfil paths (CSS-based) for no benefit. | `core/security_headers.py:73-74`; CLAUDE.md "Fonts (PRIV-020)" |
| G11 | **Audit-log append-only triggers are SQLite triggers in a file the app user can rewrite**; no external shipping/WORM copy. | Fine against application bugs; not evidence of tamper resistance against host compromise, which is what an assessor will ask. | `core/database.py:252-267` |
| G12 | **Agent image provenance:** `Dockerfile.agent` is pinned to a base tag, not a digest; no image signing/SBOM; the agent has no update channel or self-verification. | Audit prompt §8 "agent update provenance and host-compromise containment". | `Dockerfile.agent:12` |
| G13 | **DNS pinning uses only the first resolved address and only at 4 sites + Studio.** Copilot ingesters follow redirects and are unpinned (`follow_redirects=True`). | Those ingesters only target `docs/KNOWLEDGE_SOURCES.md` hosts and are super_admin-triggered, so exposure is low — but the matrix should say so explicitly rather than let "outbound requests are pinned" read as universal. | `core/copilot/ingestion/{oracle_doc_scraper.py:39,oracle_product_docs_ingester.py:243,release_ingester.py:159}` |
| G14 | **No test asserts the Fernet production fail-closed path on `encrypt_api_key()` being reached with a wrong key** (the warning-and-return-`""` behaviour at `core/database.py:63-70` makes a key mismatch look like "no key configured"). | A failed rotation on the live host would present as silently missing LLM keys/webhook secrets. | `core/database.py:63-70`; `secrets-and-key-management.md:27-29` |
| G15 | **The retired Fernet key file is still on disk and one Studio fixture row only decrypts with it** (Package B not executed). | Two live keys to protect instead of one; the retired file is excluded from backups by design. | `secrets-and-key-management.md:214-232`; tracker SEC-006 "not yet run for real" |
| G16 | **passlib 1.7.4 (last release 2020) pinned with bcrypt 4.0.1** (newer bcrypt breaks passlib). | Unmaintained hashing wrapper on the credential path; an assessor's SCA will flag it. Migrating to `bcrypt` directly is small (the pre-hash makes the stored format unchanged). | `requirements.txt:71-72` |
| G17 | **No threat model document exists in the repo** (the enterprise-assurance memo of 2026-11-05 is architecture, not a threat model with actors/paths/residual risk). | Audit prompt §7 requires one; without it the "defence in depth" claims cannot be mapped to the attack paths they interrupt. | `docs/enterprise-assurance/*` (reviewed by title/structure) |

---

## 4. (c) Risky assumptions and conflicts in the existing artefacts and the prompt

| # | Assumption / conflict | Where | Why risky |
|---|---|---|---|
| C-1 | "Live = `main` (`34174cea`)" vs. live cache tag `20261027b` which no committed `static/index.html` ever carried. | `08-external-audit-readiness-checklist.md:A2`; `production-deployment-gap.md:3-8`; coordinator's established fact | The live tree is not any fetched ref. Candidates: an unfetched branch, the removed `github` remote's diverged history (`secrets-and-key-management.md:187-191`), or a hand-edited server checkout. Until identified, every "applies to live" column in `06-remediation-tracker.csv` is a guess. |
| C-2 | Tracker row says Anthropic key "Purged from history"; two sibling docs and the repo itself say not purged. | `security-remediation-tracker.md:92` vs. `pre-assessment-checklist.md:26`, `secrets-and-key-management.md:152`; `git rev-list --all -- data/.fernet_key` = 2 | A reader of the tracker alone would carry a false "closed". |
| C-3 | "`.gitlab-ci.yml` pipeline deploys `main` on push (confirmed by Shailesh)". | `production-deployment-gap.md:5-7` | The tracked file is empty since 2026-10-08. Either the pipeline is defined outside the repo (GitLab UI/other project) or deploys are manual. Either way the repo offers no CI/CD evidence; the Cloud reviewer must obtain it. |
| C-4 | The audit prompt (§14) names `AGENTS.md` and `.Codex/skills/` as the process guidance to follow. | prompt §11.3, §14 | Coordinator's fact: `CLAUDE.md` is current, `AGENTS.md` is a stale Codex copy. A reviewer following the prompt literally will read the wrong constitution. |
| C-5 | Prompt §11.6 requires `./dev/verify` as the completion gate. | prompt §11.6 | CLAUDE.md "Running Tests" sets targeted tests as the default and the full gate only before a merge to `main`. The prompt should defer to the repo rule, or the coordinator must budget the ~3 min gate explicitly. |
| C-6 | "Verified" counts in the tracker summary are a 2026-11-08 snapshot "not recomputed" on 11-13; Python-3.9 statements (`tracker:131-134`, `checklist:59-60`) are stale after the 3.12 upgrade (CLAUDE.md "Python Compatibility", VAPT-028 row). | `security-remediation-tracker.md:15-34,131-134`; `pre-assessment-checklist.md:59` | A reader can quote an obsolete runtime risk or an obsolete count. |
| C-7 | `05-infrastructure-configuration-report.md:34` and `10-deployment-gap:63` still say `HOST` defaults to `0.0.0.0` at `app.py:13180/13183`. | those files | On HEAD the default is `127.0.0.1` (`app.py:13581`). Stale, in the safe direction, but still a wrong citation. |
| C-8 | `05-infra:49` says CORS `allow_credentials=True`. | that file | HEAD: `False` (`app.py:2569`). Stale. |
| C-9 | SEC-013/PRE-009: "2,411 users checked, 0 matches" was run against the *local* database, corrected 11-10. | tracker SEC-013; checklist line 22-25 | Any summary that repeats "no user has the leaked password" without "local only" overstates. Production user table unchecked. |
| C-10 | "DNS rebinding closed" (CLAUDE.md Security Controls) | CLAUDE.md; tracker SEC-F3 | True for the 4 sites + Studio API steps; CLAUDE.md itself lists the open residuals (browser-connect-time rebinding, WebSockets, service workers, copilot ingesters follow redirects). Keep the scope qualifier whenever the claim is reused. |
| C-11 | The 2026-11-05 enterprise-assurance memo predates VAPT batches 2–3, PRIV pass, SEC-116, Python upgrade. | `docs/enterprise-assurance/*` dated 11-05 | Must not be reused for provider counts, session claims or runtime version without reconciliation (prompt §5 already says so; restating because it is the customer-facing one). |
| C-12 | Prompt §3.5 treats "Test-verified locally" as a status; the tracker's "Static retest passed … runtime retest on staging pending" strings are free text in a CSV cell with pipe-joined history. | `06-remediation-tracker.csv` | Machine-unfriendly; the Pass-3 ledger should re-key every row to the three enumerations rather than inherit the strings. |

---

## 5. (d) Evidence that would prove each material claim

| Claim | Proof artefact | From which environment/build |
|---|---|---|
| Deployed build identity | `git rev-parse HEAD` + `git status --porcelain` + `sha256sum static/index.html` from the server checkout; the Caddy/systemd unit; the deploy job log | the production host, timestamped, by the host owner |
| CI/CD exists and deploys `main` | GitLab project CI settings export or the external pipeline definition; last 3 pipeline runs with commit SHAs | GitLab instance `git.creatingwow.in` |
| `ENV=production`, `PORTAL_JWT_SECRET`, `PORTAL_FERNET_KEY`/key file, `*_PASSWORD`, `POSTGRES_PASSWORD`, `EVENT_TRUSTED_PROXIES`, `HOST`, `ALLOWED_ORIGINS`, `ENABLE_API_DOCS` set | `env -0 \| cut -d= -f1` (names only) from the running process (`/proc/<pid>/environ` names) + `ls -l data/.fernet_key` | production host |
| Anthropic key revoked | Anthropic console key list screenshot (no key values) or an API call with the old key returning 401, run by the owner | Anthropic account |
| History purge done | fresh `git clone --mirror` + `scripts/scan_secrets.py --history` output with 0 HIGH; `git rev-list --all -- data/.fernet_key` empty | origin after force-push |
| Default Postgres password not in use | `psql` auth failure with the committed literal (owner-run, result only); code diff removing the fallback + regression test | production DB + repo |
| No production user has a leaked/default password | the existing offline bcrypt check (`tracker SEC-013` method) run read-only against the production `users` table; count-only output | production DB |
| Rotation script works on the live key | `rotate_fernet_key.py --dry-run` output ("N rows checked", 0 ABORT) on the live DB, then the real run + a decryption probe showing 0 rows decrypt only with the retired key | production host, after a backup |
| Session revocation survives restart/restore | restart test: token revoked → watchdog restart → token still 401; restore-drill note on whether `portal.db` is restored with the identity DB | staging |
| Throttle/lockout under concurrency and restart | the existing `reserve_login_attempt` race test (local) + a staging run of 20 concurrent wrong passwords → ≤3 bcrypt checks; restart → per-IP counter reset observed and documented | local + staging |
| Headers/CSP/HSTS/docs-off as deployed | `curl -sI` of `/`, `/auth/login`, `/api/docs`, `/openapi.json`, an `/assets/videos/*.html` and a non-bundle path, through Caddy | production (passive, read-only GET — still needs the Phase 0 note) |
| Runner-token TTL/revocation | staging: register runner, call `/api/studio/agent/...` after revoke → 401; after registrant loses role → 401 | staging |
| Backups encrypted at rest and restorable | manifest showing `fernet_key_fingerprint`, file modes, `QAVA_BACKUP_ENCRYPT_ALL` setting; one restore into a disposable target | backup host / disposable VM |

---

## 6. (e) Safe execution boundaries

**Safe locally now (synthetic data, isolated temp DBs, no network):** every pytest file listed in §2; `scripts/scan_secrets.py` on the working tree and history (prints fingerprints only); `scripts/rotate_fernet_key.py --dry-run` **only against a copy** of `data/portal.db` with `POSTGRES_*` unset or pointed at a disposable DB; static header/CSP assertions via the in-process test client; an in-process concurrency test of `reserve_login_attempt`; AST/grep guards (e.g. "no `POSTGRES_PASSWORD` default literal").

**Needs written authorisation (Phase 0):** any request to `oracleai.creatingwow.in` or `demo.*` including passive `curl -I`; reading the production `.env`/environment names or `data/` permissions; the production bcrypt check; `rotate_fernet_key.py` for real; deleting the retired key; the git-history purge and force-push; changing the Postgres password; any Studio runner/recorder test against a non-loopback host; any live Fusion/FSCR action.

**Must never be run by this programme:** brute-force or lockout tests against production accounts (each 3 wrong guesses locks a real user for 24 h); fuzzing the request guard on production; DNS-rebinding/SSRF probes against production; using any historical key or password to "confirm" it works; restoring a backup over the live `data/` or identity DB; tests with real customer documents or real Oracle pods.

---

## 7. (f) Proposed changes to the audit prompt / plan

1. **Replace `AGENTS.md`/`.Codex/skills/` with `CLAUDE.md`/`.claude/skills/`** in §5, §11.3, §14 — the former is stale (coordinator's fact); otherwise reviewers read the wrong process rules.
2. **Add an explicit Phase 1 task "identify the deployed tree"** with the `?v=20261027b` fact as the starting evidence and the acceptance criterion "server checkout SHA + working-tree status + index.html hash obtained from the host owner". Nothing in §12 may be `Production-verified` before it.
3. **Make `./dev/verify` conditional** in §11.6: targeted tests per CLAUDE.md, full gate once before any merge to `main`, not per fix.
4. **Add "ENV-unset posture" as a required scenario** under §8 "Infrastructure": start the app with `ENV` unset and with `ENV=production`, assert docs/JWT/Fernet/seed behaviour; the current code's mixed defaults are a finding in their own right.
5. **Require every risk acceptance to be a DECISIONS.md row** (approver, date, expiry, compensating control). Today the 24 h lockout, CSP `'unsafe-inline'`, `'unsafe-eval'` on video bundles and "MFA out of scope" are accepted in prose only.
6. **Add a reconciliation step for tracker-internal contradictions** (C-2, C-6..C-8): the Pass-3 ledger must cite the newest primary source per row and mark superseded rows as such, not average them.
7. **Add "secret in git history" as its own finding family** with three sub-states — reachable in history / revoked at provider / purged from origin / purged from all clones — because today one word ("fixed") covers four different facts.
8. **State that the Security Testing lead, not the Security Architect, owns the staging header/CSP curl checks**, so the passive production GETs are not run twice under two reviewers' names.
9. **Require a dated threat-model artefact** (`04-threat-model-and-control-matrix.csv` already exists in §13) to list, per attack path, which of the controls in §2 above interrupts it — this is the only way the "defence in depth" claim becomes checkable.
10. **Drop "Python 3.9" language** from any carried-forward text; the runtime floor is 3.10 and the venv target 3.12 (CLAUDE.md). Keep "deployed runtime version: Unknown".

---

## 8. Questions only the system owner can answer

1. Which SHA (and is the working tree clean?) is checked out on the host serving `oracleai.creatingwow.in`, and where is the deploy pipeline defined now that `.gitlab-ci.yml` is empty?
2. Is `ENV=production` set on that host? Which of `PORTAL_JWT_SECRET`, `PORTAL_FERNET_KEY`/`data/.fernet_key`, `*_PASSWORD`, `POSTGRES_PASSWORD`, `EVENT_TRUSTED_PROXIES`, `ALLOWED_ORIGINS`, `HOST` are set (names only)?
3. Has the production PostgreSQL password been changed from the committed default (SEC-003), and when?
4. Was the Anthropic key revoked at the provider (2026-11-09 statement) — can a console screenshot or a 401 probe be produced? Has the Fernet-key-era database/backup set been treated as exposed (any copies taken 2026-04-06 → 2026-05-08 or restored from them)?
5. Decision on Package A (history purge + force-push) and Package B (retired key deletion) — approve, defer with date, or risk-accept with named approver.
6. Is Caddy on the same host (loopback) as uvicorn? Does it strip inbound `X-Forwarded-*` from clients? Is port 8000 reachable from outside?
7. Was the production `users` table checked for the leaked/default passwords (PRE-009)?
8. Who is the named approver, and what is the review date, for: 24 h lockout, CSP `'unsafe-inline'`, no MFA/SSO, `'unsafe-eval'` on the video bundles?
9. Is `fusion_test_studio` (port 8090) deployed anywhere, and with `FUSION_STUDIO_API_KEYS` set?
10. Are any customer-hosted agents (`Dockerfile.agent`) deployed today, and how is the image delivered/verified to the customer?

---

## 9. Candidate code-level remediations safe to implement now (ranked; coordinator decides)

| Rank | File / change | Regression test | Notes |
|---|---|---|---|
| 1 | **Remove the default Postgres password fallback** in `core/repository.py:323`, `core/job_queue.py:51`, `core/evidence_service.py:55`, `core/assurance_engine.py:168`, `scripts/migrate_identity_to_postgres.py:232`: read `POSTGRES_PASSWORD` with no default; raise a clear `RuntimeError` when the IDENTITY backend is `postgres` and it is unset; tests may set it explicitly. | AST/grep guard in `tests/test_secret_hygiene.py`: no `POSTGRES_PASSWORD` `environ.get` with a non-empty default anywhere in `core/`/`scripts/`; a unit test that the DSN builder raises when unset. | Closes SEC-003's code half. Needs `tests/live/*` and `docker-compose` docs to set the variable (compose already requires it). |
| 2 | **Single production preflight** `core/production_preflight.py::check()` called first in `app.py` lifespan: when `ENV=production` require `PORTAL_JWT_SECRET`, Fernet key present, `HOST`/`ALLOWED_ORIGINS` set, docs off unless `ENABLE_API_DOCS`, `EVENT_TRUSTED_PROXIES` set when not bound to loopback; when `ENV` unset log one WARNING line naming every fail-open default. Normalise `core/auth.py:20` and `core/database.py:45` to one helper (`core/settings.settings.is_production`). | `tests/test_production_preflight.py`: unset-ENV warning list; production with each variable missing raises; production with all set passes. | Does not change behaviour for dev/test. |
| 3 | **Harden `decode_token`**: `jwt.decode(..., options={"require": ["exp", "sub", "jti"]})`; keep `algorithms=["HS256"]`. | Extend `tests/test_security_surface_sweep.py::test_jwt_algorithm_is_pinned_and_alg_none_is_refused` with a signed token lacking `exp` → rejected. | Zero impact on tokens minted by `_encode` (all carry the claims). |
| 4 | **Prune `login_lockouts`**: in `reserve_login_attempt` (or the existing `cleanup_old_jobs` loop) delete rows with `locked_until=0 AND last_failed_at < now-24h`. | `tests/test_security_hardening.py`: 100 failed attempts on random emails, run the sweep, table ≤ rows with a live lock. | Bounds G5 without touching the lockout policy. |
| 5 | **Send `X-XSS-Protection: 0`** (`core/security_headers.py:52`) and **drop the Google-fonts hosts** from `style-src`/`font-src` (lines 73-74) now that fonts are self-hosted. | `tests/test_security_hardening.py` header assertions updated; a static grep that no file under `static/` references `fonts.googleapis.com`/`gstatic` (pin the precondition). | Closes G9/G10; matches tracker SEC-118. |
| 6 | **Document `EVENT_TRUSTED_PROXIES`, `HOST`, `ENV`, `PORTAL_JWT_SECRET` in `.env.example`** (the proxy variable is absent today) and set `EVENT_TRUSTED_PROXIES` guidance in `start_server.sh` comments. | `tests/test_secret_hygiene.py::test_env_example_has_placeholders_only` still passes; new assertion that the named variable keys are present. | Documentation-only but removes G8's silent misconfiguration. |
| 7 | **Record the four prose-only risk acceptances as ADR rows** in `docs/DECISIONS.md` (24 h lockout, `'unsafe-inline'`, `'unsafe-eval'` on bundles, MFA out of scope) with approver/expiry placeholders for the owner to fill. | none (doc) | Needed before any customer-facing statement. |
| 8 | **Fix stale citations** in `security-remediation-tracker.md:92` ("Purged from history") and the summary counts; add a 2026-11-17 note rather than editing history (prompt §3.10). | none (doc) | Prevents C-2/C-6 from propagating into Pass 3. |
| 9 | **Pin `Dockerfile.agent` base image by digest** and add the digest to the as-built record. | `tests/test_automation_studio_*`: static check that the `FROM` line carries `@sha256:`. | Addresses G12's cheapest half; signing/SBOM remains an ops item. |
| 10 | **Replace passlib with direct `bcrypt`** in `core/auth.py:43-68` (same `$2b$` output; `verify_password` falls back to passlib-formatted hashes if any exist — they are identical). | existing login tests + a round-trip test against a hash produced by the current code. | Defers to coordinator: touches the credential path, so only with the full gate before `main`. |

---

## 10-line summary

1. Deployed build is `Unknown`: the live cache tag `?v=20261027b` exists in no committed `static/index.html`; `.gitlab-ci.yml` is empty — nothing can be Production-verified yet.
2. Secrets history is NOT purged (`data/.fernet_key` blobs and the `.env.example` key blob still reachable); one tracker row wrongly says it is.
3. The committed default Postgres password is still a runtime fallback in 5 files (SEC-003 open) and was the live value on 2026-11-08.
4. `ENV` unset yields a mixed fail-open/closed posture (ephemeral JWT, silent Fernet regeneration, public API docs, seeds skipped); no production preflight exists.
5. JWT/session design is sound on HEAD (HS256 pinned, jti + epoch revocation, path-bound download tokens) but revocation state lives in SQLite beside a PostgreSQL identity store, and the secret has no rotation story.
6. Lockout/throttle are atomic and per-IP but in-process, unpruned, and the 24 h lockout DoS is an unrecorded risk acceptance.
7. Bearer token in `sessionStorage` + site-wide `'unsafe-inline'` means any new XSS is session theft; two stored-XSS sinks were real this month.
8. SSRF/DNS pinning, request guard, security headers, prompt fencing and Studio token model are well built and test-pinned; scope qualifiers must travel with the claims.
9. Several assessment artefacts are stale against HEAD (HOST default, CORS credentials, Python 3.9, verified counts) and the prompt points at the wrong constitution (`AGENTS.md`).
10. Ten ranked code/doc remediations are listed in §9; items 1–5 are small, test-backed and safe on `develop` now.
