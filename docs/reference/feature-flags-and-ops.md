<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Feature Flags (all in .env)

| Flag | Default | Layer | What it does |
|---|---|---|---|
| `ENABLE_AI_VALIDATION` | false | P0 | Schema + confidence gate on all LLM outputs |
| `AI_VALIDATION_CONFIDENCE` | 0.7 | P0 | Minimum confidence score (0.0–1.0) |
| `ENABLE_REDIS` | false | P0 | Hybrid agent memory (Redis TTL + JSON fallback) |
| `REDIS_URL` | redis://localhost:6379 | P0 | Redis connection string |
| `MAX_TOKENS_PER_REQUEST` | 8000 | P0 | Hard token cap per LLM call |
| `MAX_DAILY_COST_USD` | 50 | P0 | Hard daily spend cap |
| `RATE_LIMIT_RPM` | 60 | P0 | Max job requests per minute (global) |
| `USE_NEW_AGENTS` | false | P1 | OrchestratorAgent + ValidatorAgent loop |
| `ENABLE_DEBATE_MODE` | false | P1 | Multi-model debate: parallel gen → cross-critique → synthesis |
| `DEBATE_PROVIDERS` | groq | P1 | Comma-separated secondary providers for debate (primary auto-included) |
| `ENABLE_DATA_MINIMIZATION` | false | G1-6 | `core/data_minimization.py` strips high-confidence PII (email, strict-shape SSN, Luhn-valid card numbers only — deliberately not phone numbers/generic ids, which collide with Oracle's own numeric codes) from customer content before it reaches an external LLM. Wired into the three real customer-document-to-prompt paths: `core/test_generator.py::_fence_doc` (FDD/TDD/KDD requirement extraction), `generators/fdd_generator.py` (combined source material), `core/video_analyzer.py` (vision-extracted recording steps). Off by default, same posture as `RETENTION_ENABLED` — this changes what reaches a model, which is the owner's call to turn on. Tests: `tests/test_data_minimization.py` |
| `ENABLE_QUERY_REWRITING` | false | P2 | 3-variant RAG query expansion |
| `ENABLE_HYBRID_RETRIEVAL` | false | P2 | Vector + BM25 RRF fusion |
| `ENABLE_RERANKING` | false | P2 | Cross-encoder post-reranking |
| `RERANKER_MODEL` | cross-encoder/ms-marco-MiniLM-L-6-v2 | P2 | Reranker model |
| `ENABLE_NAV_RESOLVER` | false | P2 | Resolve+verify Oracle Fusion Redwood navigation via retrieval (`core/nav_resolver.py`) before test-case generation, instead of letting the generator invent it |
| `ENABLE_EVIDENCE_ENGINE` | **true** | P4 | `core/evidence_engine.py` aggregation — Project Dashboard's attention queue depends on this |
| `ENABLE_FUSION_EXECUTION` | false | P4 | Real Oracle Fusion browser execution vs `automation/mock_adapter.py` |
| `ENABLE_EVIDENCE_AI_SUMMARY` | false | P4 | LLM-generated summary layered on top of evidence-engine aggregation |
| `ENABLE_ENVIRONMENT_CAPABILITY_GATE` | false | Wave 2 | `core/capability_gate.py`'s L0–L4 execution-authorization gate (ADR-060) |
| `ENABLE_EVIDENCE_METADATA_SERVICE` | false | Wave 2 | `core/evidence_service.py`'s content-addressed evidence writes (ADR-062) |
| `ENABLE_ASSURANCE_STATE_MACHINE` | false | Wave 2 | `core/assurance_engine.py`'s event-sourced approval state machine (ADR-063) |
| `ENABLE_RELEASE_CYCLE` | false | Pilot | Quarterly Release Cycle feature (`core/release_cycle.py`) — gated additionally by `RELEASE_CYCLE_PILOT_PROJECT_IDS` below |
| `ENABLE_CONFIG_EXECUTION` | false | Config platform | Allows the one approved L4 Fusion write (FSCR Departments CREATE, DEV/TEST only, ADR-089) |
| `CONFIG_ALLOW_SELF_APPROVAL` | false | Config platform | Lets a requester approve their own change (single-person pilots only) |
| `CONFIG_EXECUTION_APPROVAL_TTL_SECONDS` | 1800 | Config platform | Execution approval lifetime |
| `FSCR_SESSION_MAX_TURNS` / `CONFIG_AGENT_ANTHROPIC_MODEL` | 40 / claude-opus-5-5 | Config platform | FSCR session turn cap; Anthropic model for the two agents (OpenAI-compatible providers are the fallback) |
| `RELEASE_CYCLE_PILOT_PROJECT_IDS` | (empty) | Pilot | Comma-separated project ids allowed to see the Release Cycle feature; every route 404s for any other project even when `ENABLE_RELEASE_CYCLE=true`. Currently `685` (demo1) only |

Not centralized in `core/settings.py` — read directly via `os.environ` in their
own modules instead: `ENABLE_QUERY_REWRITING` (`hybrid_retriever.py`... actually
`query_rewriter.py`), `ENABLE_HYBRID_RETRIEVAL` (`hybrid_retriever.py`),
`ENABLE_RERANKING` (`reranker.py`). Functionally identical to the others —
just don't assume every flag lives in `settings.py` when grepping for one.

**Operational tunables (2026-11-04 review; all optional, all in `.env`):**

| Variable | Default | What it does |
|---|---|---|
| `IMPACT_MAX_CHUNKS` / `IMPACT_CHUNK_CONCURRENCY` / `IMPACT_FAILED_CHUNK_COOLOFF` / `IMPACT_TIGHT_TPM_CEILING` | see `core/impact_chunking.py` | Impact analysis splits release text over ~32K chars (or over a low-TPM provider's ceiling) into excerpts and merges the results; no flag — unchanged behaviour at or below 32K chars |
| `JOB_STALL_SECONDS` / `UPLOAD_RETENTION_HOURS` | 3600 / 24 | Stall reaper window; age at which orphaned temp uploads are deleted |
| `MAX_UPLOAD_BODY_MB` / `MAX_JSON_BODY_MB` / `MAX_ANON_BODY_KB` | 1024 / 32 / 256 | Request-guard body ceilings (see Security Controls) |
| `ENABLE_API_DOCS` | on in dev, off if `ENV=production` | Swagger / ReDoc / `openapi.json` |
| `KNOWLEDGE_SOURCE_TIMEOUT_SECONDS` / `COPILOT_LLM_TIMEOUT_SECONDS` | 60 / 90 | Per-source timeout inside `get_context()`; copilot answer timeout |
| `FDD_MAX_FILES` | 15 | Files accepted per FDD generation upload |
| `POSTGRES_CONNECT_TIMEOUT` | 10 | Seconds allowed for PostgreSQL connection establishment and optional service bootstrap cleanup |
| `WATCHDOG_MIN_BACKOFF` / `WATCHDOG_MAX_BACKOFF` / `WATCHDOG_HEALTHY_SECONDS` | 3 / 60 / 60 | `start_server.sh` AND `start_studio_worker.sh` restart back-off (same variables, both scripts) |
| `LOG_FILE` / `LOG_MAX_MB` / `LOG_BACKUP_COUNT` / `LOG_STDOUT` | unset / 50 / 10 / true | OPS-009: `core/logging_config.py::configure_logging()` adds a size-rotating file handler when `LOG_FILE` is set (`start_server.sh` sets it to `app.log`, `start_studio_worker.sh` to `studio_worker.log`); `LOG_STDOUT=false` drops the duplicate stdout copy. The shell's own `>> app.log` redirect in `start_server.sh` still catches anything written before `configure_logging()` runs or straight to a raw fd — that residual file is not rotated by Python |
| `QAVA_BACKUP_ENCRYPT_ALL` / `--encrypt-all` | false | OPS-004: `scripts/backup_portal_data.py` normally encrypts only `secrets.tar.enc`; this also encrypts `stores.tar.gz`, every SQLite copy and the Postgres dump (needs `$QAVA_BACKUP_PASSPHRASE`). Opt-in, not default-on with a passphrase, so the existing plaintext-reading test suite and any already-scripted restore drill keep working unless explicitly asked for this |
| `QAVA_BACKUP_OUT_DIR` / `QAVA_BACKUP_PASSPHRASE` / `QAVA_BACKUP_RETENTION_DAYS` | — / — / 14 | OPS-003/OPS-004 (2026-11-22): `scripts/run_scheduled_backup.sh` is the cron/systemd entry point for `backup_portal_data.py` — it **requires** a passphrase and forces `--encrypt-all` when `ENV=production` (refuses to run rather than writing a plaintext prod backup), and prunes `qava-backup-*` dirs older than the retention window. Posts to `OPS_ALERT_WEBHOOK` on failure, same `core.url_safety`-validated path as `ops_healthcheck.py`. The script exists; **nobody has installed the cron entry on the production host yet** — that's a separate infrastructure decision (suggested cron/systemd lines are in the script's own header) |
| `DIAGNOSTICS_RETENTION_DAYS` | 30 | OPS-028 (2026-11-23): `scripts/run_monthly_maintenance.py` is the cron entry point for the §6.3 routine-maintenance checklist — `PRAGMA optimize` + a passive WAL checkpoint on `data/portal.db`/`chroma_db/chroma.sqlite3`, and a `login_failed` burst report from `audit_log`. Reads this variable only to report it, doesn't change its behavior (`app.py` itself already prunes `logs/diagnostics` on this schedule, VAPT-019). Same "script exists, cron not installed on production yet" caveat as the backup wrapper above. Tests: `tests/test_monthly_maintenance.py` |
| `FUSION_STUDIO_DB` | OS temp dir in dev/test; **required** otherwise | OPS-030: `fusion_test_studio/api.py` refuses to start when `ENV` is not development/dev/test and the DB path is unset or resolves under the OS temp directory (wiped on reboot/cleanup) |
| `OPS_ALERT_WEBHOOK` / `--alert-webhook` | unset | OPS-008: `scripts/ops_healthcheck.py` POSTs a JSON failure summary here on any FAIL, after validating the URL with `core/url_safety.py` (same outbound-URL rule as every other webhook in the app) |
| `ENABLE_CLAMAV_SCAN` | false | G2-13 | `core/upload_scan.py` content-scans every upload (EICAR test-signature check is always on, zero dependencies; this flag adds a real ClamAV scan via a `clamscan`/`clamdscan` binary on PATH — not installed in dev/CI, so off by default). Missing binary or a scan error degrades to EICAR-only detection with a logged warning, never blocks an upload on an optional tool being absent. Wired into `core/document_parser.py::validate_upload` (the two in-memory upload routes), the batch-upload per-member path (`app.py`, full-file scan since the head-only check above only sees 2KB), and `app.py::_write_temp_file` (KB upload, config-review, Studio sources, and anything else routed through it). **Known limitation, stated**: without ClamAV actually installed, this catches the EICAR test file only, not real malware — disclosed here, not left implicit. Tests: `tests/test_upload_scan.py` |

**Daily LLM cost cap persistence (OPS-013, no flag):** `core/cost_tracker.py`'s `(utc_day, cost_usd,
tokens)` counters are now also written through to a `daily_cost_counters` table (SYSTEM domain SQLite,
`core/cost_tracker_store.py`) and reloaded at construction, so a watchdog restart no longer resets the
day's spend to $0 while `MAX_DAILY_COST_USD` is still meant to be a hard cap. Best-effort: a persistence
failure is logged at ERROR and the in-memory counter (this process's source of truth) is left untouched —
it never silently resets to zero on a write failure.

**Schema migration ledger (OPS-018, no flag):** `core/database.py::init_db()`'s additive `ALTER
TABLE`/`CREATE INDEX`/`CREATE TABLE` steps now go through `_schema_step()`, which records every step
in a `schema_migrations` table (`list_schema_migrations()`) and narrows the swallowed exception to
SQLite's own "duplicate column"/"already exists" case — anything else is logged at ERROR and, when
`ENV=production`, raised instead of silently passing. Behaviour on an already-migrated database is
unchanged (every step still just re-applies harmlessly on every start).

**Single version source (OPS-027, no flag):** the repository-root `VERSION` file is the only place the
app version is set; `core/version.py::APP_VERSION` reads it once at import and `settings.app_version`
is derived from it — nothing else should carry its own version literal. `/health` still returns only
`{"status": "ok"}` by design (VAPT-017).

**Store file permissions (OPS-032, no flag):** `app.py`, the Studio worker and `fusion_test_studio/api.py`
now set `os.umask(0o077)` at process start, so every file/directory they create (SQLite DBs, Chroma's
store, logs, evidence) defaults to 0600/0700 instead of the umask-022 default. `scripts/fix_store_permissions.py`
(dry-run by default, `--apply` to fix) covers files that existed before this change.

**Quarterly access review (G2-3, no flag, 2026-11-23):** `scripts/access_review_report.py` is the
review artifact — decision made: quarterly, reviewed by Shailesh, matching the existing
restore-drill cadence. Lists every `org_admin`/`super_admin` account with last-login age, every
account that has never logged in, and every project's owner plus its explicit `project_members`
rows. Read-only — it reports, it doesn't revoke; act on findings with `core.database`'s existing
`update_user_role`/`remove_project_member`. Tests: `tests/test_access_review_report.py`.

**Time-bound support access (G2-4, no flag, 2026-11-23):** `project_members` rows may now carry an
optional `expires_at` (decision: support access is a time-boxed membership grant, not a separate
mechanism). `core.database.add_project_member(..., expires_at=...)` sets it; `get_project_member_role`/
`is_project_member`/`get_project_for_user`/`get_visible_projects` all exclude a row past its expiry in
real time (not just after the next sweep), so access ends the moment the grant expires, not whenever
cleanup next runs. `core.database.sweep_expired_project_members()` (called from `app.py::cleanup_old_jobs`,
same loop as the other periodic sweeps) physically deletes expired rows so they don't accumulate.
Operational entry point: `scripts/grant_support_access.py grant <project_id> <email> [--hours 24]
[--role analyst]` / `revoke` / `list` — no new UI/route, same posture as `scripts/unlock_account.py`.
Every grant/revoke is already audited via the existing `PROJECT_MEMBER_ADDED`/`PROJECT_MEMBER_REMOVED`
events. On this environment's `DATABASE_BACKEND_IDENTITY=postgres`, the `expires_at` column is added to
the real Postgres table by `core.database._ensure_project_members_expiry_column_on_identity_backend()`
(best-effort, called from `init_db()` — a Postgres hiccup at startup must not block the app booting; the
SQLite-only `_schema_step` ALTER earlier in `init_db()` only reaches a non-cutover SQLite IDENTITY backend).
Tests: `tests/test_project_membership.py`.

**Automation Studio worker supervision (OPS-015):** `start_studio_worker.sh` (same back-off variables as
`start_server.sh`) runs `python -m core.automation_studio.worker`. A schedule that fires while no worker
is running to claim it is never silently dropped — `service.record_missed_schedules()` runs once at worker
start, logs a WARNING per overdue schedule, and accumulates the count in `studio_schedules.missed_run_count`.

**Startup job reconciliation (OPS-006):** `app.py::_recover_orphaned_jobs()` now also runs a catch-all
sweep (`core.database.fail_unmarked_orphaned_job_history`) failing every `job_history` row still
`queued`/`running` at startup, not just rows carrying the ADR-091 `ENVELOPE_FALLBACK_MARKER` — `JOB_STORE`
is in-memory and wiped on every restart, so any such row predates this process regardless of marker. This
closes the gap that let a pre-ADR-091 row stay `queued` indefinitely.

**Fernet key rotation coverage (SEC-006):** `scripts/rotate_fernet_key.py` now also re-encrypts
Automation Studio's own Fernet-encrypted columns (`studio_environments.credential_secret_enc`,
`studio_secrets.value_enc`) — previously missed, which is why a retired key could not be deleted
(one row only decrypted with it).

**Secrets lifecycle test, backup ⨯ rotation (G2-15, 2026-11-23):** a backup taken before a Fernet
key rotation must still restore self-consistently afterwards — the rotated (current) key must
never be able to decrypt it, only the retired key file `rotate_fernet_key.py` deliberately keeps
alongside. `tests/test_ops_backup_restore.py::test_backup_taken_before_rotation_restores_self_consistently_with_its_own_key`
proves this end-to-end through the real `backup_portal_data.py`/`restore_portal_data.py` tools: take
a backup, rotate in place, take a second backup, restore both, confirm each restores with its own
key and that the rotated key fails against the pre-rotation backup's ciphertext.

**Release governance (G2-5, 2026-11-23):** `docs/operations/release-governance.md` formalizes the
G1-4 CI pipeline into the full process the row asks for — release approval (PR + second-person
approval, mirroring the no-self-approval rule `STUDIO_ALLOW_SELF_APPROVAL`/`CONFIG_ALLOW_SELF_APPROVAL`
already enforce elsewhere), environment promotion (`develop` → `main`, confirmed by
`docs/security/production-deployment-gap.md` to auto-deploy on push to `main` — there is no separate
staging tier, stated as a known gap, not hidden), change records (a new `CHANGELOG.md`, created at
the next `main` merge), rollback (revert-and-redeploy through the same CI/CD, since there is no
separate deploy-time switch), and deployment evidence (commit SHA + pipeline id + approver, logged
per release). Docs-only — no code changed; `ci-pipeline-proposal.md`'s earlier "G1-4 / G2-5" status
line was corrected (it only ever closed G1-4).

**Incident response plan (G2-8, 2026-11-23):** `docs/security/incident-response-plan.md` — roles,
severity levels (reusing the existing Critical/High/Medium vocabulary), the 6 response phases with
real tooling named at each step (`core.auth_store.revoke_all_user_tokens`,
`scripts/rotate_fernet_key.py`, `scripts/restore_portal_data.py`), and a tabletop-exercise scenario
to run as the row's acceptance test. **Customer notification timeline and wording are explicit
placeholders pending Legal** — the row's own blocker — not final text; do not send them to a
customer.

**Recurring vulnerability scanning + SLA (G3-5, 2026-11-23):** `scripts/run_vuln_scan.py` runs
`pip-audit` (degrading to a graceful SKIPPED, not a failure, when it isn't installed — same posture
as `core/upload_scan.py`'s optional ClamAV check) and tracks each finding's first-seen date in
`data/vuln_scan_state.json` (gitignored) so a remediation SLA (default: critical 7 days / high 30 /
medium 90, all overridable) can be enforced across repeated runs, not just a single point-in-time
scan. Meant to run on the same quarterly cadence as `scripts/access_review_report.py` (G2-3) — this
is the recurring-scanning half of G3-5; access recertification is already built. **Known limitation,
stated**: the acceptance test ("two consecutive quarterly cycles completed and documented") needs
real elapsed calendar time and can't be satisfied by writing the script — this closes the mechanism,
not the two-quarters-of-evidence requirement itself. Tests: `tests/test_vuln_scan.py`.

**Legacy agent-memory file untracked (SEC-071):** `agent_memory/agent_state.json` is no longer
git-tracked (`git rm --cached`, kept on disk) and `.gitignore` now excludes it, predating the
per-project/global namespacing in SEC-070.

**Currently active (develop branch):** most P0/P1 flags ON, plus `ENABLE_EVIDENCE_ENGINE` (defaults true), `ENABLE_ASSURANCE_STATE_MACHINE`, `ENABLE_RELEASE_CYCLE` (pilot, project 685 only). Verify against `.env` for the exact current set rather than trusting this line — it drifts.
