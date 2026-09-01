# Wave 0 Engineering Baseline — 2026-08-16

**Read-only measurement.** Feeds ADR-039 (PostgreSQL migration), ADR-040
(durable jobs), and ADR-045 (tenant isolation) in `docs/DECISIONS.md`. Not
itself an ADR — this is the "before" snapshot those decisions are measured
against, and the reconciliation baseline the PostgreSQL migration checks
itself against at each staged step.

Distinct from `docs/ENGINEERING_BASELINE.md` (2026-08-11), which is a
general drift/tooling audit. This file is narrowly scoped to what Wave 0's
foundation decisions need: schema, row counts, current test posture,
reconciliation-check definitions, the tenant-isolation test matrix, the P2P
golden journey definition, and known limitations as of this date.

## 1. Current schema (SQLite, `data/portal.db`)

24 tables, 38MB, measured 2026-08-16 via direct `sqlite3` inspection (not
estimated). `users`/`organizations`/`copilot_projects` are the FK roots —
nearly every other table references `copilot_projects(id)` and/or
`users(id)`, which is why ADR-039's migration order puts them first.

| Table | Columns | FK targets | Row count |
|---|---|---|---|
| `users` | 11 | `organizations` | 16 |
| `organizations` | 3 | — | 3 |
| `copilot_projects` | 9 | `organizations`, `users` | 2 |
| `project_members` | 6 | `users` ×2, `copilot_projects` | 0 |
| `api_keys` | 5 | `users` | 0 |
| `job_history` | 17 | `copilot_projects`, `users` | 747 |
| `audit_log` | 7 | — | 503 |
| `execution_webhook_events` | 10 | — | 0 (new, ADR-038) |
| `copilot_chat_sessions` | 7 | `copilot_projects`, `users` | 53 |
| `copilot_chat_messages` | 10 | `copilot_chat_sessions` | 117 |
| `copilot_client_documents` | 8 | `users`, `copilot_projects` | 0 |
| `copilot_ingestion_logs` | 11 | — | 27 |
| `copilot_knowledge_sources` | 15 | — | 220 |
| `executable_test_definitions` | 13 | `users`, `copilot_projects` | 1,505 |
| `execution_runs` | 22 | `users`, `copilot_projects` | 6,717 |
| `execution_steps` | 11 | `execution_runs` | 20,121 |
| `automation_suites` | 7 | `copilot_projects` | 6 |
| `automation_suite_members` | 2 | `executable_test_definitions`, `automation_suites` | 1,672 |
| `test_execution_records` | 15 | `users`, `copilot_projects` | 6,724 |
| `kb_tc_index` | 18 | — | 5,772 |
| `kg_entities` | 6 | — | 4,663 |
| `kg_edges` | 5 | — | 8,443 |
| `prompt_versions` | 9 | — | 9 |
| `telemetry_events` | 15 | — | 419 |

This is real volume, not a toy dataset — `execution_steps` alone is 20K+
rows. Any PostgreSQL migration step must reconcile against these exact
counts (§3), not "approximately migrated."

## 2. Current test/tooling posture

```
.venv/bin/python3 dev/verify.py
→ PASS: pytest tests/ (78 passed, 2 skipped in ~5s)
→ PASS: tests/sample_run.py (mock-pipeline smoke test, ~11s)
```

The 2 skipped are `tests/live/test_fusion_execution.py` (env-gated, no
`FUSION_TEST_*` credentials configured in this environment — expected, not
a gap). No `pytest.ini`/`pyproject.toml` exists; `tests/conftest.py` handles
`sys.path` only. `dev/verify.py` runs `pytest tests/` (whole directory, not
a hardcoded file list) plus the standalone smoke test — confirmed by
grepping the script directly rather than trusting its own summary label
text, which undersells this by naming only 3 of the files it actually runs.

## 3. Migration reconciliation checks (for ADR-039's staged PostgreSQL migration)

Every migrated domain must pass all three before the next domain starts:

1. **Row-count match** — `SELECT COUNT(*) FROM <table>` in SQLite must equal
   the same query against PostgreSQL post-migration, per table, no
   tolerance.
2. **Checksum comparison** — for each migrated table, a deterministic
   per-row hash (e.g. `sha256` of a canonicalized column-value tuple,
   excluding auto-generated columns like `id` if the migration remaps
   primary keys) computed on both sides must match for a sampled or full
   set of rows — full set for tables under ~10K rows (everything in §1
   except `execution_steps`), sampled (≥1000 rows, stratified by
   `project_id`) for `execution_steps`.
3. **Rollback rehearsal** — before a domain migration is considered
   complete, a rehearsed rollback (restore the pre-migration SQLite file,
   confirm the application still runs against it with zero code changes)
   must be performed and recorded, not merely asserted possible. This is
   what makes "repository-interface abstraction" (ADR-039) a real
   requirement rather than a nice-to-have — the app must be able to point
   at either store during the transition window.

## 4. Security / tenant-isolation test matrix

Extends `tests/test_project_isolation.py` (currently covers 3 route
families, per its own module docstring) and `tests/test_webhook_security.py`
(11 adversarial cases, ADR-038). This matrix is the target coverage set for
Wave 0/1 — not all rows exist as tests yet; ✅ = exists today, ⬜ = gap to
close as the corresponding route/domain is touched.

| Case | Covered by | Status |
|---|---|---|
| User cannot read another user's project | `test_project_isolation.py` | ✅ |
| Org admin can read same-org teammate's project | `test_project_isolation.py` | ✅ |
| Org admin cannot read different-org project | `test_project_isolation.py` | ✅ |
| Unauthenticated webhook delivery rejected | `test_webhook_security.py` | ✅ |
| Webhook replay is idempotent, not double-applied | `test_webhook_security.py` | ✅ |
| Webhook cannot mutate cross-tenant KG entity | `test_webhook_security.py` (project_id scoping, ADR-038) | ✅ |
| Every mutating route has an explicit auth dependency | route inventory below (ADR-038/045/047) | ✅ (one-time inventory; not a standing automated check yet) |
| Automated inventory re-run on every new route | — | ⬜ Wave 1 — could be a `dev/verify` step |

### 4.1 Mutating-route auth inventory (2026-08-16, published per ADR-045's amendment)

Every `@app.post`/`put`/`delete`/`patch` route in `app.py` (66 total, counted via
a signature-window scan, not a fixed guess) was checked for an explicit auth
dependency. Result: **exactly one route had none — `/api/webhooks/execution`
— found and fixed the same session (ADR-038, hardened further in ADR-047).**
Every other route uses one of two patterns:

| Pattern | Example routes | Count |
|---|---|---|
| `Depends(get_current_user)` | `/download/{job_id}`, `/api/copilot/projects/{id}`, most of the app | ~54 |
| `Depends(require_permission(...))` — RBAC-gated, wraps `get_current_user` internally | `/api/copilot/admin/ingest/trigger`, `/api/copilot/projects/{id}/automation-suites`, `/api/copilot/projects/{id}/test-cases/{id}/approve-automation` | ~11 |
| No auth dependency, deliberately public | `/auth/login` (expected — issues the JWT), `/auth/register` (hard-gated to a 403, self-registration disabled), `/auth/logout` (no-op, no state mutation) | 3 |
| No auth dependency, previously a real gap | `/api/webhooks/execution` — fixed via ADR-038 (initial auth), hardened via ADR-047 (per-source tenant binding) | 1 (now 0) |

**Re-verification method:** a naive regex scan for `Depends(get_current_user)`
alone produces false positives (11 routes) because `require_permission(...)`
wraps it rather than calling it directly — the scan must follow the full
function signature (up to 60 lines, not a fixed 6-line window) and treat both
patterns as satisfying the requirement. Re-run before trusting a shallower
grep.
| Cross-project automation-suite access | — | ⬜ |
| Cross-project execution-run detail access | — | ⬜ |
| Cross-org KB entry visibility | — | ⬜ |
| PostgreSQL row-level tenant filter (post-ADR-039) | — | ⬜ Wave 1, depends on migration |

## 5. P2P golden journey (definition, not yet executed end-to-end)

The one journey every Wave 0+ foundation decision should be justified
against, per the corrected strategy's own governing promise:

```
26C release source ingested (citable)
  → applicability determined from configured Procurement/Payables/
    Receiving modules
  → impact finding computed, evidence-tiered (VERIFIED/SUPPORTED/INFERRED)
  → assurance_status gates whether the finding can become authoritative
  → affected P2P test case identified or gap flagged
  → Redwood navigation verified (not LLM-invented)
  → test converted to a structured automation flow
  → executed against a controlled Oracle sandbox (ADR-043's L3)
  → execution evidence collected (ADR-042's pattern)
  → readiness decision recorded, traceable end-to-end back to the source
```

**Status as of this baseline:** the assurance-gate half (impact analysis,
citation tiers, `validation_summary`) is built and tested
(`tests/test_impact_citation_tiers.py`). The automation-execution half
exists (`automation/` package, Phase 4, shipped) but is deliberately narrow
(one environment, no self-healing, `ENABLE_FUSION_EXECUTION` off by
default). No single test or script runs this journey end-to-end today —
that's the Wave 2 exit gate, not something Wave 0 claims.

## 6. Known limitations as of this baseline

- SQLite is the only store; no repository-interface abstraction exists yet
  (ADR-039 target, not built).
- `JOB_STORE` is in-memory only; a restart loses in-flight jobs (ADR-040
  target, not built).
- `core/knowledge_graph/` has two known direct-mutation call sites
  (`app.py::execution_webhook`, `core/scenario_builder.py`) that write to it
  as if it were transactional state rather than a projection (ADR-041,
  technical debt recorded, not resolved in Wave 0).
- No object storage exists; evidence artifacts are plain filesystem paths
  with no integrity verification (ADR-042 target, not built).
- No client-declared Oracle connectivity capability ceiling exists;
  `ENABLE_FUSION_EXECUTION` is a coarse global on/off switch (ADR-043
  target, not built).
- Tenant isolation is convention-enforced, not centrally guaranteed — this
  baseline's §4 matrix is the tracked gap list, not a claim of completeness.
- `static/portal.js` remains a single large file; no page-module split
  exists yet (ADR-046 target, not built for any Wave-0 deliverable since
  Wave 0 ships no new UI).
