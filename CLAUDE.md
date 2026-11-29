# InfoBeans QAVA — Architecture Guide

> **Agent constitution for Claude Code.** Always loaded. Always active.
> Covers: project structure, module responsibilities, agent system, feature flags,
> branch strategy, hooks, skills, and key data flows.

---

## Quick Start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in API keys
python3 app.py              # → http://localhost:8000
python3 run_agent.py --mode manager   # autonomous agent (separate terminal)
```

---

## Running Tests

```bash
.venv/bin/python3 -m pytest tests/test_<area>.py -q   # default: only the tests for what you touched
./dev/verify.py                                     # full gate (~3 min): on request, or before a merge to main
```

**Tests never touch the real database** (2026-11-16): `tests/conftest.py` sends IDENTITY to a separate
Postgres database `portal_test` (`QAVA_TEST_POSTGRES_DB`; create it once with the DDL in
`scripts/migrate_identity_to_postgres.py`) and SQLite to a temp file. Test projects used to pile up in the
real Projects list. `QAVA_TESTS_USE_REAL_DB=true` turns the guard off (live tests only).

**Default is targeted tests, not the full gate** (set by the repo owner,
2026-09-30, to cut time and tokens): after a change, run only the test files
covering the code you touched. Run the full `./dev/verify.py` only when asked
or before a merge to `main`, and never re-run it just to close out a session.
It wraps `pytest tests/` and `tests/sample_run.py` using `.venv/bin/python3`
explicitly — system `python3`/`python` are not guaranteed to be the right
interpreter. See `docs/ENGINEERING_BASELINE.md` for the baseline and its own
docstring for what's deliberately not wired in.

---

## Definition of Done

A development task is not complete until:

1. Requested behavior is implemented.
2. Targeted tests for the touched area pass; the full `./dev/verify.py` only on request or before a merge to `main` (see Running Tests).
3. Relevant tests are added or updated.
4. Any API/schema/architecture change is reflected in CLAUDE.md (and, for
   `core/knowledge_graph/`, in `docs/architecture/knowledge-graph.md`).
5. No unrelated changes are bundled into the diff.
6. Known limitations are stated explicitly, not silently accepted.

This is the canonical definition — every `.claude/skills/*.md` file that
mentions "Definition of Done" points back here rather than restating it.

---

## Branch Strategy

| Branch | Role | Rule |
|---|---|---|
| `main` | **Production** | Only receives merges from `develop` — never commit directly |
| `develop` | **All work** | Default branch for all features, fixes, experiments |

```bash
git checkout develop        # always work here
git push origin develop     # push work
# When confirmed → merge to main via PR/MR
```

**Hooks enforce this** — direct push to `main` is blocked by `.claude/settings.json`.

---

## Project Structure

Condensed map. Per-file detail (history, invariants, known limitations, ADR links) lives in
[`docs/architecture/project-structure.md`](docs/architecture/project-structure.md) — read the
entry there before changing a file, and record new detail there, not here.

```
app.py                 FastAPI server, every HTTP route (~150)
run_agent.py           autonomous agent CLI
.claude/skills/        on-demand skills: product areas + process skills
                       (feature-development, frontend-change, backend-api-change,
                       knowledge-graph-change, database-change)
core/                  business logic, no HTTP
  impact_analyzer.py ★ test_generator.py ★ video_analyzer.py ★ knowledge_base.py ★
  database.py          aiosqlite persistence via repository.py's per-domain router
                       (IDENTITY on Postgres, everything else SQLite)
  release_*.py         calendar, cycle (pilot), whats_new catalog, evidence pack, diff
  release_explorer.py  login-only read access to data/release_explorer/<release>/ (the 26D Release Explorer page)
  event_catalogue.py   PUBLIC (no login) read access to data/event_catalogue/<release>/ — the Oracle AI World
                       event booth's 26D Release Impact page; see docs/architecture/event-26d-impact.md
  configuration_review.py  deterministic BU-vs-reference comparison (country/business rules,
                       approved exceptions); datasets in data/configuration_review/project_{id}.json
  config_platform/     configuration execution platform: store (tables), routes, tool_llm, kg_sync
                       (see docs/architecture/config-execution.md); with design_extraction.py,
                       fusion_environment.py, config_change.py, config_execution.py, config_testing.py,
                       integration_readiness.py, implementation_readiness.py, verification_status.py
  fscr/                Oracle FSCR integration: router-entered sessions behind a tool boundary
  feature_adoption.py  release features vs one project's scope: relevance, effort, impact, tests;
                       data in data/feature_adoption/ (releases/, playbooks.json, project_{id}.json)
  automation_*/flow_*/scenario_*.py   Flow Builder, object repo, Scenario-to-Flow
  otm_scenario_library.py  governed OTM collection (never executable)
  regression_*.py      KG regression prediction + human-approved suite lineage
  evidence_*/assurance_engine.py/capability_gate.py  evidence + sign-off + exec gates
  knowledge_graph/     project-scoped entity graph (see docs/architecture/knowledge-graph.md);
                       producers/release_relationships.py (2026-10-04) writes GOVERNED_GLOBAL
                       CHANGE/MODULE/PROCESS/INTEGRATION/AI_AGENT/RELEASE entities from an
                       already-QC'd external release-relationships file — see
                       scripts/ingest_release_knowledge.py
  release_knowledge.py (2026-10-04) structured home for release_features/durable_oracle_
                       patterns/oracle_navigation_paths/release_image_evidence (schema in
                       core/database.py's init_db(); see analysis/portal_knowledge_schema.md)
  copilot/             RAG copilot: rag/query_engine.py, ingestion/release_ingester.py
                       (26C/26D catalogues still need a force=True re-ingest)
  model_router/ prompt_store/ evaluation/ oracle_intelligence/
  *_output_builder.py  Excel/Word/JSON writers; settings.py, rbac.py, audit.py, auth.py
agent/                 ManagerAgent + sub-agents, tools.py, memory, mesh/
plugins/               Jira, Slack
validation/            output validation, hallucination + applicability gates
orchestration/         DAG workflow engine
evaluation/            benchmark runner + fixtures
generators/            FDD generation/export
fusion_test_studio/    standalone record & playback app (port 8090)
scripts/               CLI utilities, export/import_project.py (demo data bundles)
data/                  reference JSON, release_features/{release}.json,
                       project_exports/ (committed demo bundles),
                       portal.db + .fernet_key (gitignored, NEVER commit the key)
knowledge_base/        generated KB entries (committed)
static/                SPA: index.html, portal.js, style.css, pages/, marketing/
tests/                 pytest suite; live/ self-skips without Fusion env vars
dev/verify.py          full gate (on request / before main merges)
docs/                  DECISIONS.md, KNOWLEDGE_SOURCES.md, architecture/
outputs/ uploads/      generated files (gitignored)
```

---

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
| `POSTGRES_CONNECT_TIMEOUT` | 10 | Seconds before an IDENTITY-on-Postgres connect fails (was 60) |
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

---

## Agent Architecture

### Classic Pipeline (USE_NEW_AGENTS=false)

```
ManagerAgent
  ├─ Phase 1 ──────────── MonitoringAgent   (portal health + all activity)
  ├─ Phase 2 (parallel) ─ QualityAgent      (score jobs, add KB if score < 65/100)
  │                        KnowledgeAgent   (fetch Oracle docs, enrich KB)
  └─ Phase 3 ──────────── ReportAgent       (coverage gaps + markdown report)
```

### New Pipeline (USE_NEW_AGENTS=true)

```
ManagerAgent
  └─ OrchestratorAgent (all 7 tools, MAX_TOOL_ITERATIONS=25)
       Goal → Plan → Execute → ValidatorAgent → Replan (max 2x)

ValidatorAgent (rule-based, no LLM):
  6 checks → score 0–100 → pass if ≥ 60
  [health_check_done, activity_fetched, quality_evaluated,
   kb_enriched, report_generated, result_substantive]
```

All agents share: `PortalClient` · `AgentMemory` · `ToolExecutor` · AI client

---

## Platform Services Layer

**Undocumented here until 2026-08-12** — a fresh drift audit found this whole
layer was added (commit `3ef7152`, 2026-07-08, "platform services scaffolding")
and genuinely wired into `app.py`'s startup and live routes, but never made it
into this file. It predates/parallels the simpler per-feature architecture
documented elsewhere in this file; treat both as real and current.

- **`core/model_router/`** — `ModelRouter` (`router.py`) routes by `TaskType`
  against `policy.py`'s `DEFAULT_POLICIES`. Routes: `/api/model-router/*`.
- **`core/prompt_store/`** — `PromptStore` (`store.py`), versioned system
  prompts, seeded via `seed_default_prompts()` at startup. Routes: `/api/prompts/*`.
- **`plugins/`** (top-level, not under `core/`) — `PluginRegistry`
  (`registry.py`), `Capability` ABC (`base.py`), built-in `jira/` and `slack/`
  plugins loaded via `load_builtin_plugins()` at startup. Routes: `/api/plugins/*`.
- **`agent/mesh/`** — `AgentMesh` (`mesh.py`, `get_default_mesh()`),
  `MeshAgent` ABC (`base_agent.py`), capability-index peer-to-peer dispatch
  (`protocol.py`'s `AgentCapability`/`AgentMessage`). Built-in agents:
  `knowledge_mesh_agent.py`, `quality_mesh_agent.py`,
  `release_intelligence_agent.py`. Routes: `/api/agents/mesh*`.
- **`core/audit.py`** / **`core/rbac.py`** — audit-log writes and the 5-role
  permission model (`viewer < analyst < project_admin < org_admin <
  super_admin`, see `core/rbac.py`, 79 lines). Routes: `/api/audit`.

If you're extending this layer, check for an existing capability/route first —
`grep -rn "class.*Capability\|@app\..*model-router\|@app\..*plugins" app.py core/model_router core/prompt_store plugins agent/mesh` —
this file's own drift here is exactly the kind of gap that makes rediscovery
via grep necessary rather than trusting a doc.

---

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

---

## Privacy / Data Governance (PRIV tracker, 2026-11-13 pass)

Tracked at `docs/security/privacy-data-governance-tracker.md`. This pass closed the engineering
half of several PRIV items; the ones with a Legal/Shailesh dependency are unchanged.

- **PRIV-021/022 — keyed pseudonyms, not reversible hashes.** `core/pseudonym.py` has the shared
  HMAC-SHA256 helpers: `ip_pseudonym()` (event-lead `ip_hash`, keyed by `EVENT_IP_HASH_KEY`) and
  `email_pseudonym()` (audit/security-event actor references, keyed by `AUDIT_PSEUDONYM_KEY`). Both
  fall back to a key derived from `PORTAL_JWT_SECRET` when unset, and to the process's ephemeral
  dev key as a last resort — set the dedicated variables in production so rotating the JWT secret
  doesn't also silently change every pseudonym. `core/audit.py::audit_log()` now strips any raw
  email out of `metadata`/`resource_id` before writing (keeping a pseudonym only when there is no
  `user_id` to identify the actor by instead) — a safety net, since every in-repo caller was also
  updated to stop passing one. `GET /api/audit` resolves `user_id → actor_email` at read time via
  `core.audit.attach_actor_emails()` (privileged viewers see every actor; others only their own
  organisation), so the log stays useful without storing the email. `core/security_events.py`
  writes `email_hmac` instead of `email` for an actor with no account id. Existing rows (written
  before this change) are untouched — the audit log's own append-only trigger forbids rewriting them.
- **PRIV-006 (code half)** — `core/seed_accounts.py` and `agent/portal_client.py` log an account id
  (or the account's `password_env` name) instead of an email address. `core/logging_config.py`
  itself (log rotation) is a different agent's item and was not touched.
- **PRIV-007** — `scripts/export_subject_data.py <email> [--out dir]`: read-only, exports one
  person's user row (no password hash), organisation, project memberships/ownership, job history,
  chat sessions, audit rows (by user_id, plus any legacy rows still keyed by email/resource_id) and
  event leads with that email into one JSON file.
- **PRIV-008** — `core/user_deletion.py::delete_user(user_id, dry_run=True)` (+
  `scripts/delete_user.py <email> [--execute] [--reassign-to <email>]`): deletes/anonymises a user
  across Postgres (IDENTITY) and SQLite explicitly — there is no FK cascade across that boundary.
  Audit rows are pseudonymised, never deleted. A project the user owns with other members blocks
  the deletion (clear message) unless `--reassign-to` is given. Sessions are revoked first
  (`core.auth_store.revoke_all_user_tokens`). Dry run is the default; no HTTP route exists, by design.
- **PRIV-009** — `core/knowledge_base.py::KnowledgeBase.purge_expired(grace_days, dry_run=True)`
  deletes entries whose `expires_at` has passed (plus the grace period) via the existing
  `delete_entry()` (so the KG/semantic-index cascade still runs). Wired into the existing
  `app.py::cleanup_old_jobs()` loop, gated by `KB_PURGE_EXPIRED_AFTER_DAYS` — **unset by default**
  (no purge; the retention period is a pending legal decision, same posture as PRIV-013/014).
- **PRIV-010** — `core/data_retention.py::run_lifecycle_sweep()` sweeps `job_history`,
  `copilot_chat_sessions` (explicitly cascading to `copilot_chat_messages` — this module's own
  connections never set `PRAGMA foreign_keys=ON`) and `copilot_client_documents` (+ its file on
  disk), each gated by its own `RETENTION_JOB_HISTORY_DAYS` / `RETENTION_CHAT_DAYS` /
  `RETENTION_CLIENT_DOCS_DAYS` (unset = keep forever) and all still needing `RETENTION_ENABLED=true`,
  same three-levels-of-safe-by-default posture as the existing `POLICIES` engine. Wired into
  `cleanup_old_jobs()` alongside the KB purge above. **Known gap, stated not fixed**:
  `copilot_client_documents` has no `INSERT` anywhere in this codebase today — the real per-project
  client-document text lives in ChromaDB (`client_{project_id}`, chunks tagged `source_type=
  client_doc` + `ingested_at`, see `app.py::_ingest_client_doc_bg`), which this sweep does not reach
  (no document id is stored anywhere to join a DB row to its chunks). Closing that needs either a
  document id in chunk metadata at ingest time, or a decision to sweep ChromaDB directly by
  `ingested_at` instead of through this table — a product decision, not made here.
- **PRIV-003/004/005 — provider policy decided, fully fixed (2026-11-24).** Decision (Shailesh): a
  separate curated allow-list is not required — an admin configuring a platform key for a provider
  via `POST /api/admin/platform-keys` (super_admin only) *is* the approval for customer content.
  `ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT` (comma-separated provider ids; **unset = every configured
  provider, no behaviour change**) still exists as an optional, off-by-default restriction for later
  (e.g. one customer's contract forbidding a specific provider) — it is enforced at
  `core/enterprise_provider.py::get_enterprise_providers()` (the fallback cascade skips a disallowed
  provider instead of calling it) and at explicit single-provider selection (refused with a clear
  error, not silently redirected); `DEBATE_PROVIDERS` is filtered through it before
  `core/debate_engine.py` starts, refusing debate mode outright if fewer than 2 approved providers
  remain. **Real gap found and fixed while implementing the decision**: `get_enterprise_providers()`
  — the shared cascade every actual LLM call goes through (test generation, impact analysis, video,
  nav_resolver, debate mode) — read provider keys only from raw `os.environ`, never from the
  DB-backed `platform_api_keys` table `app.py::_resolve_api_key` already consulted for an explicit
  single-provider pick. An admin setting a key through `/api/admin/platform-keys` therefore did
  nothing for most real traffic. Fixed with a small in-memory write-through cache
  (`core/enterprise_provider.py::set_platform_keys_cache`/`set_platform_key_cache_entry`/
  `clear_platform_key_cache_entry`), primed once at startup in `app.py`'s `lifespan()` and updated
  immediately by both platform-key routes; a platform key now wins over the env var, same
  precedence `_resolve_api_key` already used. A per-project override remains out of scope (a
  separate, future decision if ever needed). Tests: `tests/test_customer_content_provider_allowlist.py`.
- **G1-2 (2026-11-23) — which provider served each request is now durably recorded.**
  `core/test_generator.py::call_ai()` was already the one real dispatch chokepoint for test
  generation, impact analysis, video-step consolidation, `core/nav_resolver.py`,
  `core/chat_router.py`, `core/config_platform/llm.py` and `core/copilot/ingestion/
  release_ingester.py` — but its only record of a call was `core/call_trace.py`'s per-job,
  in-memory trace (discarded unless a job explicitly binds one; never a durable audit source).
  `call_ai()` now also calls `_record_provider_call()` on every attempt, success or failure,
  writing an always-on row to the existing `telemetry_events` table (`event_type="provider_call"`,
  provider/model/job_type/duration_ms/error — no token counts, since call_ai works with
  provider-agnostic text, not each provider's raw usage object; that's `core.cost_tracker
  .record_llm_call`'s separate `event_type="llm_call"` row, already wired in
  `core/config_platform/tool_llm.py` and `core/copilot/rag/query_engine.py`). Best-effort, never
  raises. **`generators/fdd_generator.py`'s vision helpers** (`_describe_image_anthropic`/
  `_describe_image_openai`) still call the provider SDK directly for multimodal image-description
  requests, bypassing `call_ai` — its text-only interface doesn't fit an image content block without
  a larger change; the provider allow-list check for that path was added separately, see the
  2026-11-24 entry below. Tests:
  `tests/test_testgen_review_fixes.py::test_record_provider_call_*`, `test_call_ai_records_a_provider_call_*`.
- **G1-2/G1-6 full gateway enforcement (2026-11-23).** The decision from the readiness review: the
  earlier G1-2/G1-6 work above was real but narrower than those rows actually ask for (durable
  logging, and minimization wired into only 3 document-text call sites) — a mandatory, fail-closed
  gateway and gateway-enforced minimization needed building, not just reporting as a gap. Both are
  now enforced **inside `call_ai()` itself**, the one real dispatch chokepoint every one of the 7
  features above shares:
  - **Provider allow-list (G1-2)**: `call_ai()` now calls
    `core.enterprise_provider.is_provider_allowed_for_customer_content(provider)` before dispatching
    to any provider, raising `core.enterprise_provider.ProviderNotAllowedError` (and recording the
    refusal via `call_trace` + `_record_provider_call`) if it isn't allowed — a hard backstop that
    holds even if a future caller bypasses `get_enterprise_providers()`'s own cascade-level filtering
    entirely. The existing earlier, friendlier checks (`app.py::_resolve_api_key`'s 422,
    `core/debate_engine.py`, `core/model_router/router.py`, `core/copilot/rag/query_engine.py`) are
    unchanged — this is defense in depth, not a replacement.
  - **Data minimization (G1-6)**: `call_ai()` now runs `core.data_minimization.minimize_text()` on
    both `system_prompt` and `user_prompt` before every dispatch — covering every caller (including
    `nav_resolver`/`chat_router`/`config_platform/llm.py`/`release_ingester.py`, which previously had
    none), not only the 3 document-text call sites from the earlier pass (which keep their own
    pre-minimization too — redundant but harmless, since `minimize_text()` is idempotent). Still off
    by default (`ENABLE_DATA_MINIMIZATION`), same posture as before.
  - Tests: `tests/test_testgen_review_fixes.py::test_call_ai_refuses_a_disallowed_provider_even_called_directly`,
    `test_call_ai_allows_a_listed_provider`, `test_call_ai_applies_gateway_data_minimization_when_enabled`,
    `test_call_ai_skips_minimization_when_disabled`.
  - **`generators/fdd_generator.py`'s vision helpers** still bypass `call_ai` entirely (direct SDK
    calls for image description) — minimization doesn't apply there (the payload is image bytes, not
    text); the allow-list gap was closed separately, see the 2026-11-24 entry below.
- **`core/copilot/embeddings.py` gateway closed (2026-11-24).** Found while cross-checking G1-2 for
  the enterprise readiness tracker: `embed_texts()` is the one real embedding dispatch point every
  caller shares (`knowledge_service`, `tc_semantic_index`, `vector_store`, every ingestion module) —
  it sent raw text straight to OpenAI's embeddings API whenever `OPENAI_API_KEY` was set, with
  neither the provider allow-list nor data minimization `call_ai()` already enforces for LLM calls.
  Now checks `is_provider_allowed_for_customer_content("openai")` before dispatching (a disallowed
  provider degrades to the local sentence-transformers model, zero-padded to the configured
  dimension — the same shape as an OpenAI call failure already falls back to, never an actual call
  to a disallowed provider) and runs `minimize_text()` on every input when
  `ENABLE_DATA_MINIMIZATION=true`. The local-model path is untouched (nothing leaves the process on
  that path, so minimization isn't needed there). Tests: `tests/test_embeddings_gateway.py`.
- **`generators/fdd_generator.py`'s vision gateway closed (2026-11-24).** `_describe_image()` — the
  one real image-description dispatch point every FDD source file goes through — called the
  provider SDK directly with no allow-list check, the one real gap left open by the three entries
  above. In practice the provider reaching it was always already validated for the whole job before
  any file is processed (`app.py::_resolve_api_key` for `/fdd/generate`'s single explicit provider,
  `get_enterprise_providers()`'s cascade for `/enterprise/fdd/generate` — both allow-list filtered),
  so this wasn't a live bypass in today's call paths; it's now also checked at the dispatch point
  itself (`is_provider_allowed_for_customer_content(provider)` before building the request, same
  hard-backstop pattern as `call_ai()` and `embeddings.py` above), so a future caller reaching this
  function with an unvalidated provider can't silently send image content to a disallowed one.
  `call_ai`'s text-only interface still doesn't fit an image content block, so this function
  continues to call the provider SDK directly rather than going through `call_ai` itself — closing
  that properly needs the larger multimodal-interface change, still not done. Data minimization
  doesn't apply here (the payload is image bytes, not text). Tests: `tests/test_fdd_vision_gateway.py`.
- **PRIV-013 (2026-11-23) — applied to the real local `data/portal.db`.** Shailesh approved the
  trigger migration and a 1-year `audit_log` retention period
  (`RETENTION_AUDIT_LOG_DAYS=365`, `.env`). `data/portal.db`'s `trg_audit_log_no_delete`/
  `trg_audit_log_no_update` are now the conditional form (a row is deletable only under an
  authorized, archived retention run; ad-hoc `DELETE` still aborts — verified directly). A dry run
  against the real DB reports `eligible_rows: 0` today (every row is under a year old), so nothing
  has actually been purged yet. See `docs/security/privacy-data-governance-tracker.md`'s PRIV-013
  entry for the full detail.
- **PRIV-028 (fixed 2026-11-24)** — `init_db()`'s `CREATE TRIGGER`/`CREATE TABLE` statements in
  `core/database.py` now create the `retention_authorizations` table and the same conditional,
  authorization-gated `trg_audit_log_no_delete`/`trg_event_leads_no_delete` bodies the PRIV-013
  migration already applied live to `data/portal.db` — every *new* database now starts in that
  state directly, no separate per-environment migration needed. Existing databases are unaffected
  (`CREATE TRIGGER IF NOT EXISTS` never recreates an existing differently-bodied trigger). Tests:
  `tests/test_data_retention.py`.
- **VAPT-030 remainder (2026-11-13 pass)** — re-checked every named area. `core/test_generator.py`'s
  requirement-extraction pass and Automation Studio discovery (`core/automation_studio/discovery.py`)
  were already fenced/neutralised on `develop` (ahead of the 2026-11-10 re-verification note, which
  still called them open — that note is now stale). Three builders that still embedded raw text were
  found and wrapped with `core/prompt_safety.py::fence()`: `core/impact_analyzer.py`'s release-notes
  content (both the single-pass and the per-excerpt chunked path), `generators/fdd_generator.py`'s
  `synthesize_content()` (the combined source-file text, before the two-pass extraction), and
  `core/video_analyzer.py`'s `consolidate_to_test_case()` (vision-extracted raw steps — a recorded
  screen can show arbitrary text). `with_untrusted_rule()` already covers the two central call sites
  for the system-prompt-level rule. No prompt's structural format (what its own parser depends on)
  changed — only the embedded text itself is now fenced. FDD's later test-case-generation passes
  (`generate_test_cases_from_frs` and friends) work from already-LLM-extracted structured JSON
  (`functional_requirements`, etc.), not raw document text, and were left as-is, matching the same
  distinction `test_generator.py`'s own extraction-vs-generation split already makes. Config platform's
  `tool_llm.chat_turn` and `core/design_extraction.py` were checked and have no separate raw-text
  embedding path outside the two central call sites. Tests: `tests/test_vapt_030_remainder_fencing.py`.

---

## Automation Studio: unified UI + API + multi-window model (2026-11-15)

One model (`qava.flow/1`, additive), one engine, one variable scope for browser, window, API and
wait steps. As-built record, limits and what is not verified:
[`docs/architecture/automation-studio/20-unified-automation-as-built.md`](docs/architecture/automation-studio/20-unified-automation-as-built.md)
(design docs 16–19 beside it, ADR-092..094). Rules to keep:

- **A new step type goes in `core/automation_studio/model.py::ACTIONS`**, never in a second model.
  Actions run by the engine itself are in `ENGINE_ACTIONS`; everything else goes to the `Driver`.
  A definition using the additions needs `required_capability() == 2`; an older customer agent is
  refused before the run starts.
- **API steps run in the engine** (`api_step.ApiExecutor`), not in the browser driver, so they work
  on the QAVA worker and the customer agent alike (`Dockerfile.agent` ships `api_step.py`). They may
  only call their named connection (`studio_connections`, credential = a `studio_secrets` name);
  the QAVA host pins the address with `core.url_safety`, the agent does not (same as its browser).
- **Data-changing API calls** (any method except GET/HEAD/OPTIONS) are sent once and never retried.
- **Secrets**: `${secret:NAME}` in any text; a value derived from a secret stays masked
  (`engine._Tainted`); step evidence goes through `api_step.redacted_detail` into
  `studio_run_steps.detail_json`. Never store a raw request.
- **Windows**: `PlaywrightDriver.page` is always the current window; `main` is the first. The
  recorder (`extension/qava-recorder`, 1.2.0) follows only tabs opened by a tab already recorded.
- **Recorder edits** accept `inserted` steps only from `normalizer.INSERTABLE_ACTIONS`.
- **Integrations tab**: `core/integration_dashboard.py` decides real / demo / none. Real status comes
  only from recorded results (`verification_checks`); a fixture run is never a pass.
  `core/integration_status.py` (the demo catalogue) is unchanged and still read elsewhere.
- **Ambiguous locators are fixed by pointing, never guessed.** The driver offers only anchored options
  proven unique on the live page (`playwright_driver._pick_options`, `live_pick`); they become
  `pick_element` healing suggestions a person accepts. "Pick on the live page" keeps the QAVA runner's
  browser open for `STUDIO_LIVE_PICK_SECONDS` after the run (`worker.live_pick_window`, table
  `studio_live_picks`). Never add a silent "first match".
- **Frames are named by identity, not only position.** A frame path step is a position (`0`, the original
  form, still works) or `name:` / `title:` / `src:` (percent-encoded). An identity must match exactly one frame;
  two matches fail with a message, never a guess (`playwright_driver._scope`, `_FrameProblem`).
- **Browser dialogs are never answered silently** (`handle_dialog` step, armed before the click). An alert is
  accepted and noted; an unplanned confirm, prompt or leave-page dialog is cancelled and FAILS the step. Downloads
  are kept only by a `download` step (name, size, SHA-256); an unrequested one is cancelled and noted.
- New actions `right_click`, `scroll`, `scroll_into_view`, `drag_drop`, `download`, `handle_dialog` need engine
  capability 3 (`model.INTERACTION_ACTIONS`). A failed step carries `detail.diagnosis` (covered, hidden, disabled,
  frame, page differs from the recording, closed shadow root hint). Healing: `STUDIO_HEALING=off` stops suggestions;
  a repair of a data-changing step needs `confirm_data_changing`; nothing is ever applied automatically.
- The enterprise lab (`tests/test_automation_studio_lab.py`, report via `scripts/studio_lab_report.py` into
  `docs/architecture/automation-studio/21-enterprise-lab-report.md`) is the only proof for shadow DOM, frames,
  overlays, virtual grids, dialogs, downloads and drag and drop. It uses local pages, not Oracle Fusion.
- Oracle helpers `oracle_fusion.wait_for_scheduled_process` / `wait_for_integration` are built from
  Oracle's REST documentation and are **not verified against a real pod**.
- Tests: `tests/test_automation_studio_engine.py`, `test_automation_studio_unified.py`,
  `test_automation_studio_unified_ui.py`, `test_automation_studio_recorder.py`,
  `tests/test_integration_dashboard.py`, `tests/test_automation_studio_pick.py`,
  `tests/test_automation_studio_lab.py`, `tests/test_automation_studio_interactions.py`.

---

## Fusion Test Studio (`fusion_test_studio/`)

Standalone record-and-playback test-management module, deliberately isolated from the portal:
no imports from it, never writes `data/portal.db`, its own SQLite DB (`FUSION_STUDIO_DB`, tempdir
default) and its own FastAPI app on port 8090 (`uvicorn fusion_test_studio.api:app --port 8090`),
never mounted into `app.py`. Pipeline: recording (browser extension or managed Chromium) →
semantic normalization → governed DRAFT→READY approval → Playwright playback → suites, plans and
immutable evidence reports. API-key auth with viewer/operator/admin roles (`FUSION_STUDIO_API_KEYS`,
fails closed when unset).

Full design, every hardening pass, and the known-limitations backlog:
[`docs/architecture/fusion-test-studio.md`](docs/architecture/fusion-test-studio.md). Read it before
changing anything under `fusion_test_studio/` — several approaches there (closed-shadow-DOM detection,
a generic ADF locator library) were tried and deliberately dropped.

---

## API Routes

~150 routes in `app.py`. Full table with per-route contracts, permissions and caveats:
[`docs/architecture/api-routes.md`](docs/architecture/api-routes.md). For the exact
current set, `grep -n "@app.\(get\|post\|put\|patch\|delete\)" app.py`.

**Sitemap** (which pages exist and how they're reached — real marketing URLs vs.
the portal SPA's client-side-only page tree, and the gap that the SPA has no
deep-linkable routes today): [`docs/architecture/sitemap.md`](docs/architecture/sitemap.md).

| Area | Routes |
|---|---|
| Auth | `POST /auth/login` (JWT), `/auth/register` (closed) |
| Jobs | `POST /upload` (test gen), `/scenario/generate`, `/impact/analyze`, `/enterprise/impact`, `/video/upload`, `/fdd/generate`, `/batch/*`; `GET /status/{job_id}`, `/download/{job_id}`, `/history`, `/agent/activity` |
| KB | `/kb/entries`, `/kb/upload`, `/kb/stats` (no `/api/knowledge-base`) |
| Copilot | `POST /api/copilot/sessions`, `/api/copilot/chat` (no `/api/copilot/query`) |
| Projects | `/api/copilot/projects` (org-visibility aware) and the `/api/copilot/projects/{id}/...` family: test-cases, executions, automation-suites (+ `/operations`), environments, flows/flow-versions/objects, otm-scenario-library, release-cycles (pilot), configuration-review, feature-adoption, release-assurance, integration-status, attention-queue, impact-jobs/regression-suite |
| Releases | `/api/releases`, `/api/releases/{r}/whats-new`, `/api/release-explorer/{r}` (+ `/changes/{id}`, `/changes/{id}/images/{name}`), `/api/intelligence/*` |
| Event booth (public, no login) | `/api/event/26d-impact/catalogue`, `/industry-relevance`, `POST /leads`; `/leads/export` is privileged-only |
| Platform | `/api/knowledge-graph/*`, `/api/scenarios/*`, `/api/taxonomy/*`, `/api/agents/mesh*`, `/api/prompts/*`, `/api/model-router/*`, `/api/plugins/*`, `/api/readiness/*`, `/api/regression/*`, `/api/audit`, `/api/telemetry/*`, `/api/cost-stats`, `/api/v1/workflows*` |
| Config platform | `/api/config-platform/fscr`, `/connections` (admin), `/projects/{id}/connections/{env}/approve|connect|status|preflight|disconnect` (admin), `/projects/{id}/design-documents`, `/design-requirements`, `/design-decisions`, `/integrations` (+`/check-connectivity`, `/transaction-result`), `/environments`, `/snapshots`, `/sessions`, `/assistant/chat`, `/change-requests` (+`/propose`, `/approve-plan`, `/prepare`, `/approve-execution`, `/execute`, `/reconcile`, `/resolve-reconciliation`, `/verify`, `/tests/select`, `/tests/collect`, `/close/{reject|cancel}`), `/readiness` (+`.md`, `.xlsx`) |
| Health | `GET /health` → `{"status": "ok"}` only (no `/api/health`; provider/format detail is super_admin-only `GET /api/admin/platform-info`, VAPT-017) |
| Automation Studio | `/api/studio/projects/{id}/...` (`core/automation_studio/routes.py`); environments, runner health and the agent API are listed in [`api-routes.md`](docs/architecture/api-routes.md#automation-studio-environments-and-runners-2026-11-06-phase-1); Phase 3 test intelligence (requirements, process flows, generated test cases, coverage, regression from a change, failure analysis, healing review; `core/automation_studio/intelligence.py`, tables `studio_discoveries`, `studio_requirements`, `studio_test_designs`, `studio_trace_links`) in the [Phase 3 section](docs/architecture/api-routes.md#automation-studio-test-intelligence-2026-11-10-phase-3) |

**Navigation (Stages A–D built 2026-11-12;** as-built record: [`docs/architecture/navigation/09-implementation-status.md`](docs/architecture/navigation/09-implementation-status.md)**).**
Automation Studio areas and records are deep-linkable under `/app/automation-studio/<area>` and
`/tests|components|runs/<id>`; the legacy `flow-builder` page redirects to Test Discovery and stays reachable only
as a labelled fallback; the legacy `automation` page is titled "Release coverage and comparison" (page id and
`/app/automation` unchanged). Legacy files and routes were not deleted. Tests: `tests/test_navigation_stages.py`,
`tests/test_navigation_studio_ui.py`.

**Workspace navigation (2026-11-29;** as built: [`docs/architecture/navigation/10-workspace-navigation.md`](docs/architecture/navigation/10-workspace-navigation.md)**).**
Above 820px the shell is an icon rail of workspaces plus a hideable pane for the open one
(`static/workspace-rail.js`); the workspaces are Release Validation, Implementation, Automation,
Knowledge, Administration, besides Projects/Dashboard; below that the old drawer with collapsible groups. `static/workspace-nav.js` owns the section model,
the release scope (`/app/release-validation/<release>/<page>`, e.g. `/26D/automation/coverage`), the shared
breadcrumb and the "Back to <parent>" link; `portal.js` still writes every address. Client accounts (demo1/demo2) get the same groups trimmed to their pages, always open, no release scope.
Every older address keeps
working (a plain `/app/automation/...` shows all releases). A new sidebar page needs an entry in
`QV_PAGE_SECTION` (and `QV_RELEASE_PAGES` if it works inside one release). Frontend only, no server change.
Tabs and views inside a page are registered in `QV_SECTIONS` (`static/workspace-sections.js`): they show in the pane and in the
address (`/app/<page>/<section>`). The generated sitemap is `docs/architecture/navigation/11-sitemap.md` (a test keeps it true).
Tests: `tests/test_workspace_navigation_ui.py`.

Failure reasons shown in the Automation page and the Project Dashboard attention queue come from
the execution record's real `failure_type` / notes, or read "Not yet classified" — the old
hash-of-test-id `_categorizeFailure()` (which invented root causes) was removed 2026-11-04.

---

## KB Entry Schema (P1 — post-migration)

```json
{
  "kb_id":             "uuid",
  "entry_type":        "test_generation | impact_analysis | video_analysis",
  "created_at":        "ISO datetime",
  "oracle_version":    "26A",
  "confidence":        0.8,
  "verified_by_human": false,
  "expires_at":        "created_at + 90 days",
  "usage_count":       0,
  "source":            "auto_save",
  "meta":              { "module": "...", "oracle_release": "..." }
}
```

Migration: `python3 scripts/add_kb_metadata.py` (idempotent).

---

## Data Flows and Extension Recipes

Step-by-step flows (Release Impact Analysis, What's New catalog, multi-model debate,
autonomous agent cycle, RAG copilot) and the recipes for adding a sub-agent, tool or
workflow: [`docs/architecture/data-flows.md`](docs/architecture/data-flows.md).

---

## Release Knowledge Layer (implemented 2026-10-04)

Closes the Critical/High gaps from `analysis/portal_knowledge_gaps.md` (an architecture
assessment of how the portal's existing knowledge assets — `core/knowledge_graph/`,
`core/copilot/` RAG, the Navigation Resolver, `data/oracle_taxonomy.json` — should connect
to the already-QC'd external Oracle 26D release audit). Full design docs: `analysis/portal_
knowledge_architecture_assessment.md`, `analysis/portal_knowledge_schema.md`.

- **`core/release_knowledge.py`** — structured access to four new tables (schema in
  `core/database.py`'s `init_db()`): `release_features` (change_register.json-shaped,
  upsert on `release, change_id`), `durable_oracle_patterns` (permanent_oracle_fusion_
  knowledge.json-shaped, upsert on `category, name`), `oracle_navigation_paths` (verified
  Redwood nav paths, merge semantics mirroring `graph.py::add_entity`'s atomic upsert —
  confidence is a running max, never downgraded), `release_image_evidence` (linked by
  `release, change_id`, never vectorized — see the assessment doc §10). All four are
  additive; nothing existing was altered.
- **`core/knowledge_graph/producers/release_relationships.py`** — writes a release's
  relationships file (`oracle_fusion_26d_relationships.json`-shaped) into the graph as
  **`GOVERNED_GLOBAL`** `CHANGE`/`MODULE`/`PROCESS`/`INTEGRATION`/`AI_AGENT`/`RELEASE`
  entities — release knowledge is shared reference data, never one project's state. Required
  two small additive extensions: `Observation`/`submit_observations()` in `core/knowledge_
  graph/ingestion.py` gained a `governed_global: bool = False` field (default preserves every
  existing producer's behavior); `relations.py` gained one new relation, `RELATES_TO_PROCESS`
  (`CHANGE → PROCESS`), kept deliberately distinct from `AFFECTED_BY` because the edge is
  Tier-4 shared-terminology *inference*, not an Oracle-stated fact — see the producer's own
  docstring for the full mapping from the relationships file's 11 sub-keys onto this
  vocabulary. `feature_to_related_feature` (same-pillar cross-listing) is kept as a `CHANGE`
  prop, not an edge — it's a documentation artifact, not a business relationship.
- **`core/nav_resolver.py`** — a HIGH/MEDIUM-confidence resolution is now persisted into
  `oracle_navigation_paths` (`_persist_verified_path`, best-effort, never blocks resolution).
  Repeat queries for the same work_area/task/page accumulate `observation_count` instead of
  re-deriving from scratch every time.
- **`core/knowledge_service.py`** — `get_context()` gained two new `GroundedContext` fields,
  `release_features` and `durable_patterns`, queried concurrently alongside the existing
  ChromaDB/KG calls. Lookup order for `release_features` (`_query_release_features`) was
  tuned against a real benchmark (see below): **raw module name first** (what `change_
  register.json` actually stores, e.g. "Payables Agent"), **then** `entity_registry.json`'s
  resolved canonical name (e.g. "Accounts Payable" — a confirmed, real vocabulary mismatch
  between the two), **then** a keyword fallback. This single reordering moved the benchmark's
  structured-grounding rate from 58.9% to 96.4% on the same sample — see `scripts/run_
  release_knowledge_benchmark.py`.
- **`scripts/ingest_release_knowledge.py`** — idempotent loader for the external,
  already-QC'd `change_register.json`, `oracle_fusion_26d_relationships.json`, `permanent_
  oracle_fusion_knowledge.json`, and `work/image_evidence_26D.json` (paths are external —
  see the script's own `_EXTERNAL_*` constants; this is intentional, per the Knowledge
  Layer operating rules below, not an oversight). `--dry-run` reports counts without writing.
  **Not yet run against the real `data/portal.db`** — every verification in this session ran
  against an isolated temp DB (same pattern as `tests/test_regression_suite_lineage.py`'s
  `_isolated_env` fixture); running it for real is a separate, explicit decision.
- **`scripts/run_release_knowledge_benchmark.py`** — a narrow, real benchmark (NOT the full
  `analysis/portal_evaluation_framework.md` suite — no live LLM calls, so it cannot score
  generation quality) measuring whether `get_context()` surfaces the exact, correct Oracle
  feature for a stratified 56-feature sample. Result: 96.4% structured-grounding rate, 89.3%
  KG-traversal rate (see `evaluation/results/release_knowledge_grounding_benchmark.json`).
  This is evidence toward closing the knowledge-layer gap — **not** a claim about the
  separate ">80% Oracle Fusion benchmark" question, which needs a full generation-quality run.

**Resolved 2026-11-04:** `list_release_features_sync`'s exact-match path used to cap at 10 rows,
so a module with more than 10 real feature rows could miss a specific `change_id`. The lookup is now
ranked by the query (feature-name aware) before the cap, so the right row surfaces. (Not re-run
against the 56-feature benchmark in that pass — re-run `scripts/run_release_knowledge_benchmark.py`
before quoting the 96.4% / 100.0% figures again.)

### Follow-on correctness fix (2026-10-04, same day): `_query_knowledge_graph`'s module resolution

Running the ingestion above against the real `data/portal.db` (not just an isolated test DB)
surfaced a real production-scale bug the clean-DB verification couldn't: the live graph
already holds **254 real `MODULE` entities** from genuine project/test-case activity, and
`_query_knowledge_graph`'s old `name_contains` + `limit=1` lookup could silently return an
unrelated module sharing a substring (e.g. "Payables" matching "Touchless Payables" instead
of the feature's own "Payables Agent"). Live KG-traversal rate on the same 56-feature
benchmark: **39.3%**, versus 89.3% on the clean test DB.

Fixed with a new `_resolve_module_entity_ids()` helper — deterministic, four-step resolution
(exact canonical match → exact raw-module match → `data/oracle_module_registry.json`'s
`alias_index` → a bounded, ambiguity-guarded `name_contains` fallback that returns nothing
rather than guessing when multiple distinct names collide), reusing `identity.py`'s existing
`resolve_identity`/`normalize_name` rather than inventing new matching logic. Deliberately
**unions** every exact match rather than picking one — the graph can legitimately hold the
same real module under two spellings (a release producer's raw register name and a
pre-existing job's canonical name), and both sets of related entities are real. A second,
subtler issue found during live diagnosis: even with correct resolution, a busy real module
can have more entities than the pre-existing `[:15]` result cap (confirmed: "Applications
Security" had 18 incoming `BELONGS_TO` entities, with the one `CHANGE` entity landing at
position 17) — fixed by sorting `CHANGE` entities first before the (unchanged, still 15) cap
is applied, so the cap trims the least release-relevant tail instead of arbitrarily dropping
the entity this facade's release-knowledge callers actually need.

**Result, same live DB, same 56-feature benchmark: KG-traversal rate 39.3% → 100.0%,
structured `release_features` grounding unchanged at 96.4%.** 6 new regression tests in
`tests/test_release_knowledge.py` reproduce the exact collision/ambiguity/truncation
scenarios rather than depending on the live DB's real 254 rows. `core/nav_resolver.py`,
entity/relation types, project scoping, and `GOVERNED_GLOBAL` behavior are untouched.

### `data/release_features/{release}.json` now built from the structured register, not a web crawl (2026-10-05)

The What's New/Release Diff file catalog (`core/copilot/ingestion/release_ingester.py`) was
originally built by crawling 9 configured Oracle Cloud Readiness source URLs and running LLM
extraction per page. Two real problems, found live for 26D: (1) those 9 sources only ever
covered 2 of Oracle's 5 pillars (ERP + SCM) — HCM and Industries were never in scope for the
crawl at all, no matter how many times it ran; (2) once the LLM provider cascade
(Anthropic capped, then Groq/OpenRouter/Together/Cerebras as fallback) started rate-limiting
mid-crawl, `_extract_structured_features()` silently returned `[]` for a provider failure —
indistinguishable from a page genuinely having zero features (fixed separately, see
`_EXTRACTION_FAILED` sentinel + `retry_failed_extractions()`, still useful for any future
release without a structured register).

The real fix: the external `change_register.json` — already fully ingested into
`core/release_knowledge.py`'s `release_features` SQLite table via
`scripts/ingest_release_knowledge.py` — covers all 643 real 26D features across all 5
pillars, QC'd and complete, with zero further network or LLM calls needed.
`build_catalog_from_structured_register(release)` (same file) now builds the file catalog
directly from that table. Field mapping (every value traced to a real register column, never
invented): `feature_id` ← `change_id` (the same durable key already used by the KG producer's
`CHANGE` identity and the SQLite table — not re-derived via `FeatureTaxonomy`, which exists for
fuzzy-deduping chained web pages, not needed against an already-deduped register);
`change_type` ← `our_change_nature` mapped onto the catalog's existing `new`/`enhanced`/`removed`
vocabulary; `description` ← `summary`; `opt_in_required` ← `"Opt In" in
oracle_enablement_classification`; `is_ai_related` ← `ai_related`. `effort` /
`how_to_enable` / `how_to_use` / `benefits` stay `null` — the register has no field in that
vocabulary, and guessing one from `oracle_impact_classification` (which classifies *scale*,
not implementation effort) would be exactly the fabrication the extension policy forbids.
Grouping uses the register's own (finer-grained, 159-value) `module` field rather than the
crawl path's 5 coarse buckets — a disclosed, deliberate change.

**Result: 26D's file catalog went from 141 features (3 of 5 modules populated, 2 pillars'
worth of source URLs) to 643 features across 159 real modules and all 5 pillars — built from
data the portal already had locally, zero new web requests or LLM calls.** The structured
56-feature grounding benchmark (a different, SQLite-backed code path) was unaffected: 96.4%
structured grounding / 100.0% KG traversal, unchanged. 2 new regression tests in
`tests/test_release_ingester_structured_features.py`.

**Known gaps confirmed, not fixed in that pass, closed in the follow-up below**: ChromaDB's
`COLLECTION_ORACLE` had only 400 26D chunks (5 web-crawled modules); `data/discovered_agents_
26D.json` had only 122 entries from those same modules. Release Diff's `module_coverage` gap
(chapter-level `knowledge_base/oracle_docs/` entries) was investigated and found to need a
genuinely different source (see below) — still open, honestly reported by `compare_releases()`.

### Local-corpus RAG + agent-registry ingestion (2026-10-05, same day): closing the HCM/Industries gap

The already-downloaded `Oracle_26D_Release_Notes/` markdown corpus (811 real feature files,
audited in `work/26d_local_corpus_audit.md`: 93.1% directly referenced by the 643-row register,
the rest confirmed-by-reading navigation/TOC pages) is now ingested via **`ingest_local_corpus()`**
(same file as above) — reusing the existing `chunk_text()`/`embed_texts()`/`upsert_chunks()`
machinery (local sentence-transformers embeddings, zero network, zero LLM call) into the same
`COLLECTION_ORACLE` collection the web crawl already writes to (no second RAG corpus). Files are
filtered to register-referenced content only (41 "Feature Summary.md" TOC pages + 15 thin cover
pages excluded) and content-hash-deduplicated (41 cross-pillar-listed duplicate files → 25
skipped). Chunk ids are derived from content hash, so re-running is a true no-op (verified live:
second run → 0 new chunks, all recognized as already-upserted). The existing regex-based
`_extract_ai_agents()`/`_save_discovered_agents()` (unchanged, no LLM) also ran against this
corpus, adding 183 new `discovered_agents_26D.json` entries (tagged
`discovered_from: "release_ingester_local_corpus"` with per-entry `source_file` provenance) —
122 → 305 total, now covering HCM (140 new) and Industries (15 new), not just the 5 web-crawled
modules.

**Result: 400 → 2,166 ChromaDB chunks for 26D, all 5 pillars represented** (was 2 of 5).
Retrieval verified with representative queries across HCM/Industries/Finance/SCM/cross-pillar/
AI-agent/Redwood themes — every hit carried real, traceable provenance (`source_file`/`url`/
`feature_ids`), no hallucination observed. Structured register (643/159, untouched), the
56-feature benchmark (96.4%/100.0%, unchanged), and all 180 existing + new regression tests
remain green. Full before/after, retrieval evaluation, agent-registry breakdown, and an
extended image-coverage-gap re-analysis (still 0 new images inspected, per instruction) are in
`work/26d_complete_knowledge_coverage.md`.

**Confirmed still BLOCKED, not closeable from local data**: Release Diff's `module_coverage`
needs Oracle Help Center *product guide* chapters (`oracle_product_docs_ingester.py`'s source
type), not Oracle Cloud Readiness *release notes* (what this corpus and the web crawl both are)
— a structurally different source that would require either crawling Oracle Help Center or a
separate sourcing decision. Left open and honestly reported, not fabricated.

### Verified release vs. upcoming preview — projects never get analyzed against an unreleased quarter (2026-10-05)

Once `data/release_features/26D.json` existed (previous section), `core/release_calendar.py`'s
`active_release()` — which picks the *next* release whose standard production date is still
ahead of today, used as the default release for `core/release_cycle.py`'s project cycle — started
returning `26D` well before Oracle has actually shipped it. Combined with
`should_auto_analyze()`'s catalogue-file check (also previous section), this caused a real,
observed regression on demo1 (project 685): the Release Window card auto-triggered a genuine
Impact Analysis job against the full 643-feature/159-module 26D catalogue, which is **far larger**
than the 9-source-URL web crawl it replaced. Every pillar-group LLM call hit Groq's 8,000 TPM
limit (`413 Request too large`) and failed, producing a *real, completed* job with
**0 impacted modules / 0 findings of any severity** — and that job's id got written over the
presentation-config pointer (`project_presentation/{id}.json`'s `latest_release_assessment_job_id`)
that the Release Assurance dashboard reads, replacing demo1's real 26C findings (18 modules
impacted, 14 critical) with this blank 26D result. The data itself wasn't wrong or fabricated —
it was a real but premature live-fire against a release Oracle hasn't actually released,
surfaced as if it were the project's current verified state.

Fixed by separating two concepts that were previously conflated under `active_release()`:
- **`core/release_calendar.py::current_verified_release()`** (new) — the most recent release
  whose production date has already passed, i.e. the last one Oracle has actually shipped.
  `active_release()` is unchanged and still answers "what's the next release coming" (used for
  calendar/countdown purposes); `current_verified_release()` answers "what's safe to treat as
  this project's current, analyzed state" — a release's readiness content can be real and
  already ingested ahead of its own General Availability without that release having gone live.
- **`core/release_cycle.py::get_or_create_cycle()`** — now defaults to
  `current_verified_release()` (falling back to `active_release()` only in the bootstrap edge
  case where nothing has shipped yet), so a project's cycle, auto-analysis, Release Assurance
  card, and the full Release Cycle page all operate on the last *verified* release (26C today),
  never silently fast-forwarding to an upcoming one just because its catalogue file exists.
- **`core/release_cycle.py::get_upcoming_release_preview()`** (new) — read-only: window dates
  plus `get_release_catalog()`'s real counts/AI-summary for the next, not-yet-live release.
  Never touches `project_release_cycles`, never triggers a job. Backs the new
  `GET /api/copilot/projects/{id}/release-cycles/upcoming` route.
- **Frontend** (`static/pages/release-cycle.js`, `static/index.html`): the Command Center's
  compact Release Window card and the full Release Cycle page both now show the verified
  release's real status plus a distinctly-styled, separate "What's Upcoming — Oracle {release}"
  section (amber "Preview · not yet verified against your environment" label) with its feature/
  opt-in/module/AI counts and a button straight into the existing What's New modal
  (`whatsNewOpen()`, unchanged) for the full detailed breakdown — reusing, not duplicating, that
  already-built view.
- demo1's corrupted state was repaired, not just prevented going forward:
  `project_presentation/685.json`'s `latest_release_assessment_job_id` was restored to the real
  26C job; the stray auto-fired 26D `project_release_cycles` row (id 1, the broken 0-finding
  job) is left in place as inert history — nothing reads it by default any more, since
  `get_or_create_cycle()`'s default is now 26C.
- **Resolved 2026-11-04**: the payload-size problem (`analyze_release_impact`'s per-pillar-group
  prompt exceeding Groq's 8,000 TPM limit against the 643-feature catalogue) is fixed by
  `core/impact_chunking.py` — see "Multi-agent review pass" below. A failed analysis can no longer
  finish as a "completed" job with 0 findings.
- 3 new tests in `tests/test_release_calendar.py` for `current_verified_release()`; one stale
  test in `tests/test_release_cycle_setup.py` (which had used 26D as its "no catalogue" example)
  updated to use a placeholder release code instead, since 26D now legitimately has one; 2
  existing tests in `tests/test_release_cycle_status.py` updated for `get_or_create_cycle()`'s
  new no-arg default-release signature. 90/90 relevant tests passing; live-verified against the
  real running server as demo1 — Release Assurance now shows real 26C findings, the Release
  Cycle page shows the verified 26C cycle plus the separate 26D preview card, and both preview
  entry points open the existing What's New modal correctly.

---

## Tenant-Scope Enforcement (G1-1, 2026-11)

Cross-tenant isolation for customer KB/test-case data, implemented in two steps:

- **Step 1 (KB containment)** — `core/knowledge_base.py` entries and `kb_tc_index` rows
  carry `project_id`/`scope_level`/`knowledge_tier`/`provenance_status`; read-time gates
  (`_entry_in_scope`/`_row_in_scope`) exclude quarantined/cross-project content. All 1372
  legacy KB files migrated to `provenance_status="quarantined"`
  (`scripts/migrate_kb_legacy_quarantine.py`, one-time, already run).
- **Step 2 (`core/scope_context.py`)** — `ScopeContext`/`resolve_scope(current_user,
  requested_project_id)` is the one place a request's project claim (body field, stored
  job.project_id, mesh payload key, workflow context key) gets verified against DB-recorded
  visibility (`core.database.get_project_for_user`'s owner/org/super_admin rule — the same
  one `_kg_for_user` already used) rather than trusted as-is. `ScopeDeniedError` on failure;
  callers never fall back to unscoped. `visible_project_ids(current_user)` generalizes
  `_kg_visible_project_ids`. Wired in at: chat-session creation (`POST
  /api/test-chat/message`), `GET /api/audit` (now filters by the caller's visible projects —
  `core.audit.get_audit_log`'s new `project_ids` IN-filter), `POST
  /api/agents/mesh/dispatch` (every capability's payload `project_id`, not just
  `PREDICT_REGRESSION`), `POST /api/v1/workflows/run` (context `project_id`), and
  background-job mid-run revalidation (`app.py::_revalidate_job_scope`, called before each
  job's main KB read/write phase in `run_generation_job`/`run_impact_job` — catches
  membership revoked after job creation, not just at creation time). The KG test-case
  semantic index (`core/tc_semantic_index.py`, ChromaDB `COLLECTION_KG_TC`) now carries
  `project_id` metadata and `semantic_tc_search`'s `caller_project_id` filter (closes a Step 1
  known gap).
- **`core/repository_scope.py::require_scope()`** remains the separate "a query forgot to
  pass any scope at all" guard (not yet called from any `core/database.py` site) — use
  `resolve_scope()` to produce a legitimate scope value, `require_scope()` to guard a
  repository-layer call with it.
- **Step 3 (`project_members`, 2026-11-04) — Project-Level Membership Enforcement.**
  `_project_visibility_where()` (`core/database.py`) no longer grants same-org `org_admin`
  visibility: it now reads **owner OR explicit `project_members` row**, for every non-`super_admin`
  role. This reverses ADR-034's org-level-grouping choice (`docs/DECISIONS.md`) after a reviewer's
  regression test showed same-org `org_admin` access let anyone with that role read another
  project's private KB/chat/job/embedding data — broader than the approved v3 access model allows.
  `super_admin` is unchanged (sees everything); mutating routes stay on the separate, untouched
  owner-only `get_project()`. Because `get_project_for_user`/`get_visible_projects`/`resolve_scope`/
  `visible_project_ids`/`_kg_for_user` all share this one function, the fix applies automatically
  across KB, chat, audit, workflows, agent mesh, jobs, embeddings, and Knowledge Graph — no other
  call site changed. New data-access functions: `add_project_member`/`remove_project_member`/
  `is_project_member`/`list_project_members` (`core/database.py`), each membership grant/revoke
  logged via `core.audit.AuditEvent.PROJECT_MEMBER_ADDED`/`PROJECT_MEMBER_REMOVED`. Membership is
  binary (exists = access) — `project_members.role` is stored but not yet interpreted for
  graduated permissions. No membership-management UI/routes exist yet (`list_project_members` is
  for testability only) — a deliberate, separate follow-up, not part of this step.
- **VAPT-006 (2026-11-10)** — `core/database.py`'s `search_test_cases_sync`/`get_full_tc_by_name_sync`/
  `find_tests_by_feature_tags_sync` are UNSCOPED internals; production code must use the
  `core/kb_scoped_queries.py` siblings (new: `find_tests_by_feature_tags(..., project_ids=)`), enforced by
  `tests/test_vapt_batch2_isolation.py`. `generate_flow_steps_from_kb(query, module, project_id)` and
  `chat_test_generator._hydrate_kb_hits(hits, project_id)` return nothing without a project;
  `OracleReleaseIntelligence(visible_project_ids=...)` (None = privileged) reads impact KB entries via
  `KnowledgeBase.iter_entries`, default = shared content only — `/api/intelligence/*` pass `visible_project_ids(user)`.
- **Closed (SEC-070, 2026-11-08; re-verified 2026-11-22)**: `agent/memory.py`/`agent/redis_memory.py`
  now namespace every `AgentMemory` by `MemoryScope` (`project:<id>` or `global`) — both the JSON
  file path and the Redis key are per-namespace, a state document stamped for one namespace is
  refused by another, and `AgentMemory.for_scope_context()`/`memory_for_user()` are the only
  request-path constructors, both routing through `core.scope_context.resolve_scope`. The only
  direct `AgentMemory(...)` call left in the app is `agent/agent.py`'s CLI entry point
  (`run_agent.py --project <id>` / `--platform-global`), confirmed via
  `grep -rn "AgentMemory("`. Any future mesh capability reading it must still gate with
  `core.scope_context` first — the gate itself already exists, nothing new to build.
- Tests: `tests/test_scope_context.py`, `tests/test_scope_context_routes.py`,
  `tests/test_job_scope_revalidation.py`, `tests/test_tc_semantic_index_scoping.py`,
  `tests/test_kb_tenant_scoping.py`, `tests/test_project_membership.py`.

---

## Multi-agent review pass (2026-11-04)

Eight parallel reviews (generation, impact/release, KB/RAG/KG, config/FDD/video/estimation, security/API,
portal UI, page modules + event booth, data layer/platform) merged into `develop`. The **recorder
(Automation Studio, `fusion_test_studio/`, `automation/`) was deliberately not touched.** Findings that were
reported but not fixed, with severity and file:line, are in
[`docs/REVIEW_2026-11-04.md`](docs/REVIEW_2026-11-04.md) — read it before assuming an area is clean.
Contract changes worth knowing (additive unless stated):

- **Honest failure instead of "completed, nothing found"** — impact analysis raises `ImpactAnalysisError` when
  every model call fails; a partial run carries `analysis_status`, `analysis_complete`, `failed_groups`,
  `groups_*`, `text_coverage` and is never linked as a project's assessment or saved to the KB. Release
  sign-off carries an (overridable) `analysis_incomplete` blocker; `POST /api/copilot/projects/{id}/release-cycles/{release}/reanalyze`
  re-runs a failed cycle. New result fields: `summary_lines`, `next_steps`, `severity_basis`, `detection_source`,
  `ai_detection_note`, `source_excerpts`. Modules: `core/impact_chunking.py`, `core/impact_result_utils.py`.
- **Test generation** — `Job.cancelled` / `Job.no_retry`; `/status/{id}` gains `error_message`;
  `generation_stats.warnings`; batch upload returns `skipped` and batch status/download are owner-only;
  `DocumentParseError` + `validate_upload` (zip-bomb guard, 422 for unreadable files); `/enterprise/generate`
  passes `project_id`; `core/testgen_support.py`. Truncated model JSON is salvaged per element and only the unmet
  slots are re-requested (no whole-chunk regeneration).
- **Knowledge layer** — copilot chat responses add `grounded` / `grounding_status`; `sources` may be `[]` (with `n`)
  and a zero-source answer shows an explicit banner instead of a fabricated "Knowledge Base" citation; 404/502 are
  now returned instead of ungrounded text. KB/KG listings are tenant-scoped inside the SQL/Chroma query (not after
  `LIMIT`); `get_context(project_id)` adds `source_status` and a per-source timeout; retrieved text is fenced
  against prompt injection; `retrieve_relevant_test_cases` fails closed without a project; JSON KB import
  quarantines instead of letting an entry declare itself global. New: `core/kb_index.py`, `core/kb_scoped_queries.py`,
  `core/copilot/ingestion/client_docs.py`. KG: `seed_from_kb_entry` used `tc_id[:8]`, which collapsed 3,219 test
  cases into 498 entities — fixed (re-seed to repair existing graphs).
- **Readiness, estimation, video, FDD** — readiness `overall` may be `null` and each dimension carries `assessed`
  ("Not assessed" instead of invented 50/70/80 defaults); estimation returns 422 for unknown input and an
  `assumptions` block; video analysis never invents steps for failed batches and adds `analysis_warnings`;
  `core/export_helpers.py`, `generators/fdd_normalize.py`; environment exceptions accept `expires_on`;
  integration defects are keyed `<project>:<id>`.
- **Platform** — `EvaluationResult.overall` may be `None` (unscored; the engine no longer invents 0.70/0.5);
  workflow status `not_implemented` and sub-agent status `incomplete` exist; `PromptStoreError`; 9 new indexes
  (suite rollup 441 → 0.04 ms, webhook lookup 8.6 → <0.01 ms on a synthetic 300k-row DB); `tests/conftest.py`
  carries a pytest ≥ 9 shim for sync tests that depend on async autouse fixtures.
- **UI** — `static/ui-kit.js` loads **before** `portal.js` and provides `showToast`, `uiConfirm`, `uiPrompt`
  (no native `alert/confirm/prompt`); page modules share `window.F2UI` (`product-shell.js`) whose toast delegates to
  `showToast`. Demo pacing/"Simulated" handling applies to demo accounts only. The event booth keeps its state in
  `sessionStorage` key `evt26d.v2`; `opt_in_ends_26d` now means *exactly* "ends with 26D"; the catalogue is served
  gzip + ETag (`core.event_catalogue.http_parts`).

---

## Design System (InfoBeans)

| Token | Value | Usage |
|---|---|---|
| `--ib-red` | `#ea1b3d` | Primary brand, CTA buttons |
| `--ib-charcoal` | `#2f2f39` | Dark surfaces, modal headers |
| `--ib-red-soft` | `#ffd0d8` | Offset drop-shadows |

---

## Python Compatibility

Runtime: **Python 3.12; minimum 3.10** (since 2026-11-13, VAPT-028 / OPS-023 — 3.9 is end-of-life and
`requirements.txt` no longer installs on it; see `security-assessment/python-upgrade-report.md`). Create the
venv with `python3.12 -m venv .venv`, not the macOS system `python3`. House style is unchanged: keep
`Optional[X]`/`Union[X, Y]`/`List`/`Dict` from `typing` rather than `X | None`, for consistency with the
existing code. `vendor/fscr/` keeps its own `.fscr-venv`.

---

## Infrastructure (docker-compose.yml)

```bash
docker compose up -d redis      # P0: agent memory cache (port 6379)
docker compose up -d postgres   # P2: drop-in SQLite → PostgreSQL
docker compose up -d qdrant     # P2: vector DB for RAG (port 6333)
docker compose up -d            # all three
```

---

## Key Architectural Decisions

**SQLite today for most domains; IDENTITY on PostgreSQL, staged by-domain per ADR-039/049/055.** `core/database.py` routes every connection through `core/repository.py`'s `RepositoryRouter`, keyed by `DatabaseDomain` (IDENTITY/JOBS/AUTOMATION/KNOWLEDGE/SYSTEM). No `DATABASE_URL` swap exists — backend selection is `settings.database_backend_map` (per-domain). As of Packet 1.4 (2026-08-18, ADR-055), `DATABASE_BACKEND_IDENTITY=postgres` in this environment's `.env` — users/organizations/copilot_projects/api_keys read and write PostgreSQL for real, through a thin aiosqlite-compatible shim (`core/repository.py`'s `PostgresConnectionProvider`) so the 15 IDENTITY functions in `core/database.py` needed zero changes. JOBS/AUTOMATION/KNOWLEDGE/SYSTEM remain `"sqlite"`. The shim provides SQL-dialect translation ONLY for the IDENTITY domain's specific query shapes (placeholder translation, `RETURNING id` in place of `lastrowid`) — it is not a general-purpose dialect layer; JOBS/AUTOMATION/KNOWLEDGE would each need their own translation work before cutting over. **Rule (2026-11-04):** never `JOIN`/`SELECT` an IDENTITY table (`users`, `organizations`, `copilot_projects`, `api_keys`) through a non-IDENTITY connection — with `DATABASE_BACKEND_IDENTITY=postgres` that reads a stale SQLite copy (this silently dropped post-cutover users from `/agent/activity` and rejected webhooks for new projects). Fetch the IDENTITY rows with their own call and join in Python.

**JSON KB files** — short, structured, <1000 entries. Fast full-text search. ChromaDB added for semantic search via `core/copilot/`.

**ManagerAgent over single loop** — Quality + Knowledge run in parallel. Each sub-agent has tight scope and focused prompt → more reliable tool use.

**Severity calibration** — LLMs inflate severity. Two-pass rules engine (force → upgrade → downgrade with `force_locked`) + calibration warning prevents alert fatigue.

**Validation never crashes** — `validate_*` functions always return `ValidationResult`, never raise. Failures are logged and surfaced in result as `_validation_errors`.

**Redis is best-effort** — JSON is always the source of truth. Redis failure is silent. JSON persistence is never skipped.

## Knowledge Layer — Non-Goals & Operating Rules

Full plan: `.claude/plans/crystalline-drifting-sloth.md`. Full source list:
[`docs/KNOWLEDGE_SOURCES.md`](docs/KNOWLEDGE_SOURCES.md). Decision log:
[`docs/DECISIONS.md`](docs/DECISIONS.md).

**Non-goals — explicitly out of scope unless raised and approved:**
- No general-purpose "Oracle Intelligence Platform" — every capability must trace to one of
  the four portal features (FDD Generator, Test Case Generator, Config Workbook Reviewer,
  Release Impact Analyzer) or the future-capability watchlist in the plan.
- No new vector DB collections, no new graph database — reuse the ChromaDB collections that
  already exist under `core/copilot/vector_store.py`.
- No chatbot, no generic document explorer, no "ask anything about Oracle" search box. One narrow
  exception (ADR-087): the project-scoped Configuration Assistant, which only plans against the
  project's own design documents, snapshots and the FSCR catalog, and cannot touch Fusion.
- No ingestion from any source outside `docs/KNOWLEDGE_SOURCES.md`, ever, regardless of how
  relevant it looks. Oracle Help Center search is navigation only, never a source.
- No feature redesign — knowledge-layer work only adds grounding to existing flows.

**Operating rules:**
1. Ingest only from `docs/KNOWLEDGE_SOURCES.md`'s approved tier table. No new root source
   without logging the decision in `docs/DECISIONS.md` first.
2. Never invent entity or process names — resolve against `data/oracle_taxonomy.json` first;
   new entity types not covered by it go in `data/entity_registry.json`, not inline.
3. Any static verified catalog (pattern: `data/fdd_role_report_catalog.json`) must carry a
   `_meta.extension_policy` and never be populated from general/training LLM knowledge —
   only from a confirmed real Oracle document.
4. Build only the smallest pipeline that closes the current feature's knowledge gap. Shared
   assets (`core/knowledge_service.py`, `oracle_taxonomy.json`, `entity_registry.json`) are the
   exception — build those correctly and reusably since every feature depends on them.
5. Every non-trivial architectural decision gets a row in `docs/DECISIONS.md`, including the
   reasoning and alternatives considered — not just the outcome.
6. One feature at a time, per the plan's phase order. Do not redesign other features while
   working a phase.
7. No phase is done without a before/after comparison on `evaluation/` fixtures (accuracy,
   hallucination score, citation/provenance coverage, token cost) — see the plan's
   Verification section.

---

## Release Explorer (2026-10-25)

Portal page `static/pages/release-explorer.js` (sidebar: Release Intelligence → Release Explorer): every Oracle
**26D** change by pillar and module, a full page per change, Overview / All changes / Opt-in / AI / Testing /
Geographic / Tax views. Login-only; 26D only for now. Not on the public marketing site on purpose: it embeds
Oracle's own screenshots, which are served behind login and shown from blob URLs (`_apiFetch`, never a token in a URL).

- **Data** is built offline into `data/release_explorer/26D/` (not hand-edited): `scripts/export_26d_explorer_data.py`
  (list rows from the external `change_register.json`) → `scripts/consolidate_drive_advisory.py <pass1> [<pass2>]`
  (Drive advisory PDFs → `advisory_fields.json` / `advisory_extra.json`, joined on the feature id inside the doc URL) →
  `scripts/build_26d_feature_details.py` (full Oracle text, screenshots as webp, matched tests, geo/tax, analysis; merges
  advisory fields, adds `advisory_extra` features as **not yet classified** rows, `nc: true`). Run in that order; the export
  rewrites `changes.json` from scratch.
- **Counts:** 643 register changes + 83 features Oracle's advisory pages carry that the local notes lacked (mostly Warehouse
  Management; 18 are older opt-ins). 19 opt-ins end with 26D (`ox`). SCM is 325 after a 2026-10-25 fix (see below).
- **Pillar cross-listing fix (2026-10-25):** the external register files every Procurement/Sourcing/Supplier change under
  ERP only (its `pillar`/`pillars_listed_in` columns), but Oracle's own readiness-doc URL puts them under
  `readiness/scm/` — Oracle treats Procurement as part of its SCM readiness bundle. `export_26d_explorer_data.py::row()`
  now cross-lists a change as SCM too (keeping ERP, not overriding the register) whenever its `oracle_reference` URL
  matches `readiness/scm/` and SCM isn't already listed — 57 changes affected, SCM membership 268 → 325. Found by
  comparing against Opkey's own 26D SCM advisory, which claims 305 (a number that itself doesn't reconcile with its own
  per-module breakdown, which sums to 334 — a known Opkey inconsistency, not ours).
- **Matched tests** are an embedding shortlist from `knowledge_base/test_generation` reranked by a cross-encoder: 78 of 643
  match, 32 strongly, each shown with its real `tc_id` from the generated library (not from an Oracle test pack — these
  are our own cases, seeded in part from Oracle's standard business-process taxonomy). No match is shown as a coverage
  gap, never forced.
- **Geographic / Tax** are read from Oracle's wording (country and tax terms in title, module, summary), not an Oracle
  field. Stated on the page.
- **Known limits:** two Drive PDFs (77 MB and 99 MB) would not read, Oracle's own local text covers them; the 83 added
  features have no type/priority/test classification yet; images are 47 MB under `data/` (check before committing);
  a change has its own address `/app/release-explorer/<view>/<change id>` (2026-11-29).
- Tests: `tests/test_release_explorer.py`.

## Oracle AI World event booth: 26D Release Impact page (2026-10-25)

Public, **no-login** webpage for InfoBeans' Oracle AI World booth, opened via QR code: visitor picks industry →
Fusion pillars → modules → leaves contact details → sees which real Oracle 26D changes matter to them. Separate
from the Release Explorer above on purpose — this page never shows internal data (test library, internal
analysis, internal classification codes). Full design: [`docs/architecture/event-26d-impact.md`](docs/architecture/event-26d-impact.md).

- **Frontend:** `static/marketing/oracle-ai-site/event-26d-impact/` (plain JS, no framework), served at
  `/event-26d-impact/`.
- **Data:** `scripts/export_26d_event_catalogue.py` builds `data/event_catalogue/26D/catalogue.json` from the
  already-verified `data/release_explorer/26D/` dataset, stripping every internal-only field and excluding
  changes with no traceable Oracle doc link. `core/event_catalogue.py` is the public, auth-agnostic reader
  (mirrors `core/release_explorer.py`'s shape). 652 verified changes across ERP/SCM/HCM and a synthesized
  cross-cutting "Platform, AI Agents and Redwood" pillar.
- **Known gap:** CX and EPM have zero verified 26D content (never ingested) — shown honestly on the page, not
  fabricated.
- **Idle timeout (VAPT-038, 2026-11-13):** on a shared kiosk a visitor can walk away with a typed-but-unsent
  work email in `sessionStorage`; after 3 minutes with no click/input/keydown/touch/scroll/visibility-change,
  `app.js`'s idle handler clears the journey and returns to step 0. Contact fields are also cleared from memory
  and storage immediately after a successful lead submit, not just left for the next visitor to overwrite.
- **Fonts (PRIV-020, 2026-11-13):** every page under `static/marketing/` (including this one) self-hosts Lexend
  and IBM Plex Mono from `static/marketing/oracle-ai-site/assets/fonts/` instead of loading
  `fonts.googleapis.com`/`fonts.gstatic.com` — a public page never sends a visitor's IP to Google. Licences
  (SIL OFL 1.1) are alongside the `.woff2` files. `core/security_headers.py`'s CSP still allow-lists the Google
  font hosts in `style-src`/`font-src` — harmless now that nothing loads them, but worth tightening separately.
- **Leads:** real backend storage (`core/database.py`'s `event_leads` table, SYSTEM domain, append-only), no
  CRM connected yet (`plugins/crm/__init__.py` is a registered but inert stub — see the doc above for exactly
  what's needed to activate one). `GET /api/event/26d-impact/leads/export` (privileged-only) gives a CSV today.
- **Privacy notice:** `static/marketing/oracle-ai-site/event-26d-impact/privacy.html` is a placeholder pending
  legal review — no privacy policy exists elsewhere in this repo to link to instead.
- Tests: `tests/test_event_catalogue.py`, `tests/test_event_leads.py`.

## Configuration execution platform (2026-11-01)

Customer FDD/TDD/KDD → requirements with provenance → planning assistant → two approvals → one
Oracle FSCR change in a DEV/TEST pod → Fusion readback → tests, integration readiness and a readiness
report. Full design, safety model and what is verified: [`docs/architecture/config-execution.md`](docs/architecture/config-execution.md).
ADRs 086–089.

- **FSCR only through its router.** `vendor/fscr/` (gitignored, pinned commit, `scripts/setup_fscr.py`,
  own Python 3.10+ `.fscr-venv`). Every Fusion action runs in `core/fscr/session.py`, entered at
  `router/implementation-router/SKILL.md`; `core/fscr/session_tools.py` is the enforcement boundary.
  Never call an FSCR pillar script directly; bump the pin only after `scripts/check_fscr_upgrade.py`.
- **Executable in this phase:** HCM Departments CREATE only (`core/fscr/registry.EXECUTABLE_OPERATIONS`).
  Procurement approval rules are MANUAL (FSCR advises against automating approval management).
- **Two approvals**, payload-bound, expiring; no self-approval; no retried writes; OUTCOME_UNKNOWN and
  reconciliation; success only from readback; readback PASS is never process proof
  (`core/verification_status.py`).
- **Pilot connections:** admin-only Setup page, FSCR PKCE login on the server host, per-environment
  token HOME under `data/fscr_tokens/` (gitignored). Not a hosted multi-customer model yet.
- **Not verified against a real pod yet** — every pod-dependent step reports NOT VERIFIED until one is
  connected. Tests: `tests/test_fscr_session_tools.py`, `test_fscr_session.py`, `test_design_extraction.py`,
  `test_config_change.py`, `test_config_platform_api.py`. Extraction eval: `scripts/run_design_extraction_eval.py`.
