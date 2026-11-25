# QAVA — Security Remediation Tracker (Workstream A)

> Written 2026-11-08, ahead of an external VAPT. Consolidates the per-agent tracker rows produced
> during the 2026-11 remediation programme (secrets, dependencies, project isolation, agent memory,
> app runtime, attack surface, plus findings 4/5 fixed in a companion session). Status values:
> `Open → In Progress → Fixed → Tested → Verified`. **"Verified" is set only by the coordinator**,
> after independently reviewing the diff and re-running the tests — an agent's own "Tested" is not
> downgraded or inflated here.
>
> Severity is judged on real exploitability, data exposure and business impact (see the rubric each
> agent worked from), not on a mechanical CVSS-style score.

## Summary

| Severity | Count | Verified | Fixed/Tested, not yet independently verified | Open (hand-off / needs approval) |
|---|---|---|---|---|
| Critical | 0 | 0 | 0 | 0 |
| High | 9 | 4 | 3 | 2 |
| Medium | 15 | 2 | 11 | 2 |
| Low | 16 | 1 | 11 | 4 |
| **Total** | **40** | **7** | **25** | **8** |

(Counts exclude the navigation/UI accessibility tracker, privacy tracker and operations tracker,
which are separate documents below.)

**Update 2026-11-13 (coordinator pass):** the table above is the snapshot from when this doc was
written and has not been recomputed here — doing so would mean re-auditing every row's bucket, which
this pass didn't do. Seven items moved to Fixed-and-independently-verified-by-the-coordinator in this
pass (combined targeted suite re-run, file-level diff checked against source): **SEC-043** (Low),
**SEC-045** (Medium), **SEC-071** (Low), **SEC-005** (Low), **SEC-006** (Medium, code only — not yet
run against the live Fernet key), **SEC-009** (Low), **SEC-116** (Low). See each row below for detail.
VAPT-004/023/028/030/035/036/038 and PRE-007/008 also moved in `security-assessment/
06-remediation-tracker.csv` (not duplicated here). VAPT-028 (Python upgrade) landed on a separate,
unmerged branch — see that CSV's row for detail; not reflected in develop yet.

**Update 2026-11-23:** two more rows closed, found already fixed or fixed in this pass, each row
below updated with the detail: **SEC-044** (High — confirmed already fixed in `app.py`, this
report's own section 36 above was stale) and the SEC-080 "**Known gap**" debate-mode cost/
minimization bypass (closed this pass, `core/debate_engine.py`, tests in
`tests/test_debate_engine_gateway.py`). Neither needed Legal/Ops approval — both were pure
engineering fixes/corrections, unlike most of what remains open in this tracker.

**Update 2026-11-24:** SEC-003's code half closed — the hard-coded `'oracledev'` Postgres password
fallback removed from all 5 files (`core/pg_password.py`, see that row below). The row stays open
because the live password itself hasn't changed; that part is still yours.

## Findings 1–6 (original priority list) — status at a glance

| # | Finding | Status | Where |
|---|---|---|---|
| 1 | Anthropic key in git history | Open — needs your revoke + a history-purge approval | SEC-001..004, 012, 013 |
| 2 | Fernet key in git history | Open — retired key cannot be deleted yet (one Studio row unmigrated) | SEC-002, SEC-006 |
| 3 | DNS-rebinding | **Verified** — committed & pushed `4b6c218c` | this doc, "Verified" section |
| 4 | Job-queue recovery race | **Verified** — merged into `develop` working tree, not yet committed | this doc, "Verified" section |
| 5 | Postgres test isolation | Fixed/Tested — real-Postgres run blocked on your approval to create `portal_test` | this doc, "Verified" section |
| 6 | Dependency security | Fixed/Tested — verified compatible on Python 3.9, full suite re-run clean | SEC-020..039 |

---

## Verified by the coordinator

### SEC-F3 — DNS rebinding (High → Fixed)
Closed the gap between `validate_outbound_url`'s check and the HTTP client's own re-resolution at
connect time. `core/url_safety.py::resolve_pinned_target()` pins the connection to the checked IP
while preserving the real hostname for TLS SNI and the `Host` header. Wired into the four real
outbound call sites (webhook, Slack, Jira, integration-readiness probe).
- **Evidence:** 64 tests pass (`test_url_safety_pinning.py`, `test_jira_slack_review_fixes.py`,
  `test_security_hardening.py`). Live HTTPS through the pinned IP to www.oracle.com (200) and
  hooks.slack.com (302) succeeds; a fresh connection with the wrong SNI, or a bare IP with no SNI,
  both fail certificate verification — proving the pin doesn't weaken TLS. `_probe` still blocks
  `169.254.169.254`.
- **Status: Verified.** Committed and pushed to `develop` as `4b6c218c`.

### SEC-091 — Job-queue envelope race (High → Fixed) / Postgres test isolation (Medium → Tested)
`app.py::_track_job` now awaits the durable-envelope write (with a logged SQLite fallback and a
CRITICAL log if even that fails) instead of fire-and-forget `asyncio.create_task`. Startup recovery
(`_recover_orphaned_jobs`) fails both the PostgreSQL-envelope orphans and the SQLite-fallback-marked
ones. A real bug found along the way — `insert_orphaned_job_history`'s `ON CONFLICT DO NOTHING` left
a crashed job stuck `queued` forever if its route had already written a row — is fixed with a
conditional `DO UPDATE` that never touches an already-terminal row. The 9 `tests/live/*postgres*`
files now refuse to run against `POSTGRES_DB=portal` (including when unset, since the internal DSN
builders default to `portal`) and document `portal_test`.
- **Evidence:** merged from the job-queue session's worktree into this checkout (both sides shared a
  common base and the edits didn't functionally overlap — confirmed by diffing hunk locations before
  merging). Re-ran independently: `tests/test_durable_job_envelope.py` + `tests/live/` → 24 passed,
  43 skipped. Combined with the isolation agent's new tests + `test_api_authz_matrix.py` → 36 passed,
  43 skipped, 3 xfailed. One missing import (`List` in `core/database.py`) caught and fixed during the
  merge. Full `./dev/verify.py` re-run after the merge: 2226 passed, 3 failed (all 3 are the
  pre-existing, unrelated failures also present before this programme started), 45 skipped, 5 xfailed
  — no new regressions.
- **Status: Verified** (the fix itself). **Real-PostgreSQL validation: Open, blocked on your
  approval** — `portal_test` does not exist yet; the session explicitly asked and the question was
  declined mid-session. See "Approvals needed" below for the exact command.
- **ADR:** proposed text for `docs/DECISIONS.md` (ADR-091) is written and ready; not yet added to
  avoid colliding with the isolation agent's own doc edits — apply after this tracker is reviewed.

---

## SEC-001..019 — Secrets and key management (sec-secrets agent; Fixed/Tested, not yet independently re-verified by the coordinator beyond reading the report)

| ID | Summary | Severity | Status |
|---|---|---|---|
| SEC-001 | Real Anthropic key found in `.env.example` history (`dfd15466`, `bde7de7c`; already removed in `16e669cc`) — **not** the three commits originally suspected | High | **Revoked by Shailesh (confirmed 2026-11-09).** Purged from history — see "Git history purge" below. |
| SEC-002 | Old committed Fernet key (`98a60144`/`1661988f`) decrypts nothing live today | Medium | Tested |
| SEC-003 | Live Postgres password is still the committed default, also hard-coded as a fallback in 5 files | High | **Code half fixed 2026-11-24** — the 5 hard-coded `'oracledev'` fallbacks removed (`core/pg_password.py::require_postgres_password()`, now called from `core/repository.py`, `core/job_queue.py`, `core/assurance_engine.py`, `core/evidence_service.py`, `scripts/migrate_identity_to_postgres.py`); a missing `POSTGRES_PASSWORD` now raises instead of silently connecting with the documented default. **Still open: the live/local Postgres password itself is still `oracledev`** (`.env:114`) — changing it is your action, not a code change, since every running DB user/grant assumes that value today. Tests: `tests/test_pg_password.py` (8 passed). |
| SEC-004 | Seeded demo account default passwords confirmed already rotated | Low | Tested (no action needed) |
| SEC-005 | A historical agent password is still in `.env` but matches no real user | Low | **Fixed 2026-11-13 — `AGENT_PORTAL_PASSWORD` blanked in the live `.env`** |
| SEC-006 | Key-rotation script misses Automation Studio's encrypted columns (`studio_environments`, `studio_secrets`) — one fixture row only decrypts with the retired key | Medium | **Fixed on develop 2026-11-13** — `scripts/rotate_fernet_key.py` now also re-encrypts `studio_environments.credential_secret_enc` and `studio_secrets.value_enc`; not yet run for real (needs the Package B approval below first) |
| SEC-009 | Unused `SECRET_KEY` left in `.env` | Low | **Fixed 2026-11-13 — removed from the live `.env`** (`core/auth.py` only ever reads `PORTAL_JWT_SECRET`, confirmed before removal) |
| SEC-011 | No TLS termination exists anywhere in the repo (expected — a reverse proxy's job) | Medium | Open — Ops decision |
| SEC-012 | GitHub repo visibility — `gh` still isn't installed, but unauthenticated `curl` to both `api.github.com/repos/Shaileshgoyal-ai/Projectone` and the HTML page returned 404 (2026-11-09), which is what GitHub returns for a private repo (it does not distinguish private from nonexistent to an anonymous caller). Consistent with private, not a confirmed proof — verify with an authenticated `gh repo view` or the GitHub UI when convenient. | High | Partially checked — no evidence of public exposure found |
| SEC-013 | Checked: all 2,411 live users' `hashed_pw` (bcrypt) against the 3 known historical/default plaintexts (both seeded demo-account defaults, the removed `AGENT_PORTAL_PASSWORD`) — **0 matches** (2026-11-09, scratchpad script, read-only, no password or hash printed). User count differs from the 2,220 cited when this finding was written; re-checked against the live count. **Correction 2026-11-10:** the database checked was the one this development machine's `.env` points at (`POSTGRES_HOST` = localhost), not production's. | High | **Partially checked — local development database clean; production user table not yet checked** |

New tooling: `scripts/scan_secrets.py` (fingerprint-only scanner, re-runnable), `tests/test_secret_hygiene.py` (30 tests), `docs/security/secrets-and-key-management.md` (full detail, including Approval Packages A and B below).

**Approvals needed (Shailesh) — see `docs/security/secrets-and-key-management.md` for exact commands:**
- Revoke the Anthropic key found in `.env.example` history.
- **Package A** — git history purge (`git filter-repo`) + force-push to `origin` only, after
  revocation (2026-11-09: `github` remote removed from this checkout, no longer pushed to).
- Re-encrypt (or re-enter) the one Automation Studio credential (env id 1) still tied to the retired Fernet key, once SEC-006's rotation-script fix lands.
- **Package B** — delete the retired Fernet key file, only after SEC-006 is fixed and a fresh backup exists.
- Change the local/live Postgres password away from the committed default.
- Clean up `.env` (leftover agent password, unused `SECRET_KEY`).

---

## SEC-020..039 — Dependency security (sec-deps agent)

20 rows total: 2 High (fixed), 7 Medium, 7 Low, 4 informational. Full detail and per-CVE reachability
analysis in `scratchpad/remediation/rows/sec-deps.md` and `docs/security/evidence/` (raw pip-audit,
npm-audit, bandit output + triage notes).

- **Applied to the real `.venv` by the coordinator**: `requirements.txt` pins updated (`cryptography`
  46.0.7→50.0.2, `oci` 2.168.1→2.184.1, `pyopenssl`, plus 7 transitive security pins); `.venv` updated
  with `pip install -r requirements.txt`; `tests/playwright/package.json`'s `@playwright/test` bumped
  (fixes GHSA-7mvr-c777-76hp — not yet `npm install`ed, see Hand-offs).
- **Status: Verified** — full `./dev/verify.py` re-run after applying: 2226 passed, 3 pre-existing
  failures (none new), confirming the dependency bump introduced no regression.
- **Bandit**: 80 findings, 0 real issues after manual triage (sha1 uses are non-cryptographic IDs;
  f-string "SQL" hits are all parameterized with allow-listed identifiers).
- **Risk-acceptance items for you** (not fixable by a version pin): this Python 3.9 runtime has been
  end-of-life since October 2025 and blocks ~15 packages from their fully-fixed release; the `oci`
  bump forces `urllib3` down to `1.26.20` on Python 3.9, trading 2 new advisories for 6 fixed ones;
  `python-jose`'s unpatched CVE is already mitigated by this app's explicit `algorithms=["HS256"]`
  pinning on every JWT decode.

**Hand-off:** `npm install`/`npm ci` in `tests/playwright/` still needs running (metadata-only change
applied, to avoid disrupting another agent's in-flight Playwright run at the time).

---

## SEC-040..069 — Tenant/project isolation & IDOR (sec-isolation agent)

6 rows (2 reserved ranges unused): SEC-040 enforcement primitive (High, Fixed), SEC-041 Fusion-pod
connection cross-tenant access (High, **Fixed**), SEC-042 free-text role injection (Medium, Fixed),
SEC-043 privileged-account visibility scope (Low, **Fixed on develop 2026-11-13** — see below),
SEC-044 stale chat-session project grant (High, **Fixed** — see below), SEC-045
artifact-read ownership-ordering (Medium, **Fixed on develop 2026-11-13** — see below).

- `core/repository_scope.py::require_project_scope()` now actually enforces something — it refuses a
  raw int, `None`, or an unverified context, accepting only a `ScopeContext` minted by `resolve_scope`.
  Wired into 12 of the highest-risk by-record-id functions in `core/database.py`, and every
  Automation Studio / config-platform route that reaches them.
- **Real bug found and fixed (SEC-041):** either demo account (`project_admin`, not `super_admin`)
  could approve, connect, or disconnect the *other* project's live Fusion pod connection, and the
  connections list leaked every project's pod URL to any privileged caller — both closed.
- **Evidence:** new `tests/test_repository_scope_enforcement.py` and `tests/test_cross_project_idor.py`
  (live cross-project attack tests, including confirming an agent/recorder token scoped to project A
  cannot touch project B's runs). Re-run by the coordinator with the merged job-queue changes:
  36 passed, 43 skipped, 3 xfailed (the 3 xfails are the SEC-044/045 hand-offs, intentionally pinned
  so they can't silently regress further without being noticed).
- **Status: Verified** (SEC-040, 041, 042). **SEC-043 — Fixed 2026-11-13.** Same root fix as
  VAPT-004/PRE-007 in `security-assessment/06-remediation-tracker.csv`: `core/rbac.py::
  is_privileged_user()` is now exactly `is_super_admin()`, so a demo/project_admin account no longer
  gets any privileged cross-tenant view. Tests: `tests/test_security_hardening.py`,
  `tests/test_scope_context_routes.py` (both updated).

**Hand-offs for `app.py`:**
- **SEC-044 (High) — Fixed.** `/api/test-chat/message` (`app.py`) now re-verifies a stored
  session's `project_id` via `resolve_scope()` on every reuse, and verifies a client-supplied
  `project_id` before a new session is ever created carrying it — a removed project member (or a
  user claiming a project they never had) can no longer keep a chat session grounded against that
  project's KB. Tagged in code as "VAPT-005 / SEC-044".
- **SEC-045 (Medium) — Fixed 2026-11-13.** Product decision taken: a job's owner must still have
  current project access to read its artifacts, everywhere, not only where PRE-006 already enforced
  it. Applied the same project-visibility check to `GET /history` and `GET /agent/activity`
  (`app.py::_drop_jobs_of_lost_projects`); `core/database.py`'s `get_history_for_user`/
  `get_all_activity` now carry `project_id` so the filter has something to check against. SEC-043
  (demo-account privileged-visibility scope) was fixed in the same pass — see below.

---

## SEC-070..079 — Agent memory isolation (sec-agentmem agent)

3 rows, all rated Low (no HTTP route or mesh capability reaches agent memory today, so this is
defence-in-depth, not a live exploit path):
- **SEC-070 (Tested)**: memory is now namespaced per project or explicitly global; the CLI
  (`run_agent.py`) requires `--project <id>` or `--platform-global`; a privileged `ScopeContext` is
  required for global access via the app-facing path.
- **SEC-071 — Fixed 2026-11-13.** `git rm --cached agent_memory/agent_state.json` (kept on disk and
  in history), `.gitignore` updated so it stays untracked going forward.
- **SEC-072 (Tested)**: fixed a real `TypeError` crash in `record_run` that the document-ingest tool
  was hitting right after a successful KB save.
- **Status: Verified** by the coordinator — re-ran all 145 relevant tests directly (145 passed),
  reviewed the edits to the one shared test file this agent touched outside its own file list
  (layout-only changes, no weakened assertions), and applied its `.gitignore` hand-off.
- **Limitation, stated plainly:** Redis parity was tested with a fake client only — no real Redis
  server was started for this.

---

## SEC-080..109 — App-runtime fixes (sec-runtime agent; the only agent that edited `app.py` directly)

5 rows: SEC-080 (High, cost/token limits enforced mid-job, not just at job start), SEC-081 (High,
exports/job-status no longer embed raw source text or internal diagnostics), SEC-082 (Medium,
`/kb/upload` and `/api/kb/smart-ingest` now require real project membership instead of blanket admin),
SEC-083 (Medium, event-booth lead capture's rate limiting no longer trusts `X-Forwarded-For` by
default and layers per-device/IP/email/global limits), plus one item originally reported but not fixed in that pass, **closed 2026-11-13**:
`/api/batch/*` registered a batch but never ran it. `POST /api/batch/upload` now answers HTTP 501
("Batch processing is not available") and creates no record; `static/portal.js` was confirmed to
call only the supported `/batch/*` routes (unchanged), not `/api/batch/*`.

- **Status: Verified** by the coordinator. One hand-off conflict was found and resolved directly:
  `tests/test_api_authz_matrix.py` (owned by neither agent) still pinned `/kb/upload` and
  `/api/kb/smart-ingest` as admin-only — removed those two lines (the routes intentionally no longer
  require admin) and re-ran: 85 passed.
- **Known gap, stated by the agent — now closed (2026-11-23).** Of the four paths named:
  `core/config_platform/tool_llm.py` and `core/copilot/rag/query_engine.py` already called
  `cost_tracker.budget_exhausted()`/`record_llm_call()` directly (confirmed, not re-touched);
  `core/copilot/ingestion/release_ingester.py` goes through `call_ai`, whose gateway (G1-2/G1-6,
  2026-11-23 — see CLAUDE.md) already covers it. The one real remaining gap was the multi-model
  **debate** feature (`core/debate_engine.py`): its own dispatch point, `_call_provider` (every
  phase of every debate — 1 primary + N fallback participants × generate/critique/synthesize),
  called each provider SDK directly and never went through `call_ai`'s gateway at all, so
  `ENABLE_DEBATE_MODE=true` could run well past `MAX_DAILY_COST_USD`/`MAX_TOKENS_PER_CALL` with no
  enforcement, and sent raw (non-minimized) prompt text regardless of `ENABLE_DATA_MINIMIZATION`
  (the provider-allow-list half of this was already closed separately, PRIV-004/005). Fixed by
  calling `cost_tracker.check_call_budget()` and `data_minimization.minimize_text()` at that same
  one dispatch point, mirroring `call_ai`'s gateway. **Disclosed, not fixed in this pass:** real
  per-call token/cost *recording* (`cost_tracker.record_llm_call` with actual provider-reported
  usage, as `call_ai`'s own path does) is not replicated for debate — it would need per-SDK
  response-usage extraction across 5 different providers; this closes the enforcement gap, not
  full usage-telemetry parity for debate mode specifically. Tests: `tests/test_debate_engine_gateway.py`.

---

## SEC-110..159 — Attack-surface sweep (sec-surface agent)

11 rows: 0 Critical, 0 High, 4 Medium (SEC-110..112, 114, **fixed/hand-off mixed** — see below),
7 Low. Full detail: `scratchpad/remediation/rows/sec-surface.md`.

- **Fixed (SEC-110, Medium):** the Studio token-route exemption list in `core/request_guard.py` was
  hard-coded and unchecked — a new multipart route under an exempt prefix with no real token check
  would have been silently exempted from the guard. Also found and fixed in the same pass: an
  **unauthenticated caller could push a large upload to a Studio agent evidence route and have it
  written to disk before the 401** (the token check ran inside the handler, after the body was
  already read). Now capped (16 MB) and self-checking: a new test
  (`tests/test_request_guard_exemptions.py`) introspects `app.routes` and fails if any exempt prefix
  overlaps another, matches no route, or allows an upload route with no real auth.
- **Status: Verified** — re-ran `test_request_guard_exemptions.py` (14 tests) +
  `test_security_surface_sweep.py` (9 passed, 1 expected xfail) + `test_api_authz_matrix.py` +
  `test_security_hardening.py`: 138 passed, 1 expected failure (its own tracked hand-off).

**Hand-offs for `app.py` closed 2026-11-09:**
- **SEC-111 (Medium) — Fixed.** The CSP/X-Frame `'unsafe-eval'`/SAMEORIGIN exemption for
  `/assets/videos/*.html` used a substring test (`"/assets/videos/" in path`), so any path
  merely containing that string anywhere (e.g. `/app/assets/videos/x.html`, confirmed live)
  got the weaker policy. Replaced with `_is_video_bundle_path()` (`app.py`), an exact-prefix
  check against the two real bundle directories, also rejecting any nested path under them.
  Tests: `test_video_bundle_path_exact_prefix_not_substring`,
  `test_unsafe_eval_csp_not_granted_outside_the_real_bundle_path` (`tests/test_security_hardening.py`).
- **SEC-114 (Medium) — Fixed, additive only (no lockout-policy change).** Added a per-IP sliding-window
  limit on `/auth/login` (`_check_login_ip_rate_limit`, `LOGIN_RATE_LIMIT_PER_IP_PER_MIN`, default 10/min),
  same pattern as the existing event-lead limiter (`core/event_catalogue.LeadRateLimiter`), including
  trusted-proxy-aware `client_ip()` resolution. The existing 3-failed-attempts/24h per-account lockout
  (`core/auth_store.py`) is completely unchanged — this is an orthogonal control, so an attacker can no
  longer lock an unbounded number of known accounts from one IP. Test:
  `test_login_is_throttled_per_ip_independent_of_account_lockout`. Test files that exercise real
  `/auth/login` traffic now reset the new module-level dict per test (same convention as
  `_user_request_times`): `tests/test_security_hardening.py`, `tests/test_security_review_fixes.py`,
  `tests/test_api_authz_matrix.py`'s `no_rate_limit` fixture.
- **SEC-116 — Fixed 2026-11-13.** `core/auth.py` now mints path-bound download tokens
  (`normalize_download_path`); `get_current_user` rejects a download token used on any path other
  than the one it was issued for. `POST /auth/download-token` now requires `{"path": ...}` in the
  body (422 without one); `static/portal.js::_openDownload` already sent the path as a parameter —
  its fetch body now actually carries it (one-line change).
- **SEC-117/118/119**: minor hardening (hide the server header, silence a legacy XSS-protection
  header, redact tokens from the access log, production `FORWARDED_ALLOW_IPS` — the last one is an
  Ops/infrastructure decision, not code).
- **SEC-112**: the CSP still allows inline script on every page (pre-existing, by design, per
  CLAUDE.md) — closing it fully means moving the whole SPA off inline handlers, scoped as a
  significant follow-up, not done in this pass.

---

## Not yet independently verified by the coordinator

`test_secret_hygiene.py` (29 passed, 1 expected xfail) and every test file named above have now been
re-run by the coordinator against the final merged tree, plus one full `./dev/verify.py` pass (2226
passed, 3 pre-existing failures, no new ones). What remains genuinely unverified by the coordinator —
because it requires information or access the coordinator doesn't have — is the *factual content* of
the secrets findings themselves: whether the Anthropic key is still active, whether the GitHub repo is
public, and whether any of the 2,220 real users still uses the historical leaked password (SEC-001,
SEC-012, SEC-013). Those need your own check, not another test run.
