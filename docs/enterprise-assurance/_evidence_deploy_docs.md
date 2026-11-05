# Evidence: Deployment, Infrastructure, Existing Documentation

Repo: `oracle_test_framework`, branch `develop`, commit `25f6c81e8bab3bcac36eaa6704c107b80fc16f64`.
Read-only evidence gathering. No code changed.

---

## 1. Deployment / Hosting

### 1.1 `docker-compose.yml` (repo root, full contents read)

Three services, every one explicitly a **local/optional infra dependency**, not a
deployment manifest for the app itself:

- **`redis`** (`redis:7-alpine`) — P0 agent-memory cache. Published on
  `127.0.0.1:6379` only. `--save ""` disables RDB persistence entirely — an
  explicit design choice (matches CLAUDE.md's "Redis is best-effort" decision).
  No password set.
- **`postgres`** (`postgres:16-alpine`) — "Wave 1 staged migration target
  (ADR-039/049/050)". `POSTGRES_PASSWORD` has **no default** (`:?set
  POSTGRES_PASSWORD in .env` — compose fails to start without it, a real
  guard). Published on `127.0.0.1:5432` only. Volume `postgres_data` for
  persistence (local Docker volume, not cloud-backed).
- **`qdrant`** (`qdrant/qdrant:v1.12.4`, explicitly version-pinned with a
  comment "pinned; `latest` changed under us without review" — a real,
  deliberate supply-chain-hygiene note) — P2 vector DB for a hybrid
  retriever. Published on `127.0.0.1:6333`/`6334` only.

A code comment at the top of the file states explicitly: *"Every port is
published on 127.0.0.1 only: none of these services has authentication
strong enough to sit on a network interface (Redis has no password, Qdrant
no API key). The app reaches them on localhost."* — **this is a genuine,
documented, deliberate security boundary**: these services are designed to
run on the same host as the app, not to be exposed. Deploying any of them
on a remote host reachable over the network, without adding auth, would be a
real control gap — worth flagging as a hosting-architecture requirement in
the doc (Section 12/13).

There is a stray trailing line at the very end of the file: `## Testing the
CICD` — looks like leftover scratch text, not meaningful config. Note only;
not a security finding.

Classification: **IMPLEMENTED AND VERIFIED** (these 3 services exist and run
as described) but **the app itself has no corresponding compose/deployment
service** — `docker compose up -d` never starts the FastAPI app; CLAUDE.md's
own Quick Start confirms the app runs via `python3 app.py` directly, outside
any container.

### 1.2 Dockerfile — `Dockerfile.agent` (NOT the main app — significant finding)

There is **no Dockerfile for the QAVA web application itself**. The only
Dockerfile in the repo is `Dockerfile.agent`, and it is NOT the app — it
builds the **QAVA customer-hosted execution agent** image:

```
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble
...
COPY core/automation_studio/__init__.py core/automation_studio/agent_cli.py core/automation_studio/engine.py \
     core/automation_studio/playwright_driver.py core/automation_studio/model.py core/automation_studio/adapters.py \
     core/automation_studio/locators.py core/automation_studio/redaction.py core/automation_studio/
USER pwuser
ENTRYPOINT ["python", "-m", "core.automation_studio.agent_cli"]
```

Its header comment is explicit: *"Contains only the execution engine ...
plus Playwright browsers. No QAVA web app, database, knowledge base or
customer data."* Build/run instructions in the file:

```
docker build -f Dockerfile.agent -t qava-agent:1.0.0 .
docker run --rm -e QAVA_URL=https://qava.example.com -e QAVA_AGENT_TOKEN=qwa_... \
           -e QAVA_ENV_PASSWORD_12=... qava-agent:1.0.0
```

**This is directly, materially relevant to Section 3 Model B
(customer-hosted execution agent) of the main document — it is real,
built code, not just a design sketch.** I read `core/automation_studio/agent_cli.py`
in full (its module docstring and `Agent.__init__`):

- It is a standalone polling client: `python -m core.automation_studio.agent_cli`,
  authenticates to QAVA with `QAVA_AGENT_TOKEN` (must start with `qwa_`,
  enforced: `if not token or not token.startswith("qwa_"): raise AgentConfigError(...)`),
  sent as `Authorization: Bearer <token>` via an `httpx.Client`.
- **It never touches the QAVA database** (explicit docstring claim,
  architecturally plausible since it only talks HTTPS to the QAVA API).
- **TLS is enforced**: `_check_url()` rejects `http://` URLs unless the host
  is loopback AND `QAVA_AGENT_ALLOW_HTTP=true` is explicitly set (local-test
  escape hatch only). A private CA can be supplied via `QAVA_AGENT_CA_BUNDLE`.
- **Credential model** (`credential_mode=agent_local`, per the docstring):
  when an environment is configured this way, QAVA **never sends a
  password/secret to the agent at all** — the agent reads
  `QAVA_ENV_PASSWORD_<environment id>` / `QAVA_SECRET_<NAME>` from its own
  local OS environment. This means the credential never crosses the network
  from QAVA to the agent — a real, meaningful customer-hosted deployment
  model where the customer's own Fusion credentials can stay entirely
  inside their own network boundary, under their own environment-variable
  management, never stored in QAVA's database.
- **Mid-run re-authorization**: docstring states *"Before every step the
  agent asks QAVA to re-check that the person who started the run still has
  project access (/check). If not, the run is BLOCKED and the agent stops
  at once."* — this is a real, live, per-step scope-revalidation design (I
  did not trace the `/check` route itself in this pass — flag for the
  auth/security evidence fork or a follow-up read of `app.py`'s
  `/api/studio/agent/*` routes).
- **Verdict integrity**: *"QAVA re-derives the verdict from the reported
  steps: the agent cannot report Passed without passed verifications."* —
  i.e., the agent cannot simply assert success; QAVA's own server-side logic
  computes pass/fail from the step evidence the agent sends back.
- Heartbeats: `Agent.heartbeat()` posts to `/api/studio/agent/heartbeat`
  with `status`, `current_run_id`, and capabilities (`version`, `hostname`,
  `platform`) — i.e. QAVA has basic agent liveness/fleet visibility.

Classification: **IMPLEMENTED, NOT LIVE-VERIFIED** — this is real, fairly
mature code (retries with backoff, TLS enforcement, credential isolation,
re-authorization-per-step, verdict integrity) but there is no evidence in
this pass of it having been run against a real customer network or a real
Oracle Fusion environment; it was built and (per this session's own
history) tested only against local fixture apps. **Do not conflate this
with FSCR** (the separate Oracle configuration-execution router, see the
Fusion/FSCR evidence file) — this agent is Playwright browser automation
for Automation Studio test execution, a different system from FSCR's
API-level configuration writes.

### 1.3 CI/CD

`.github/workflows/` does not exist in this repository (`ls` returned
nothing). **No CI pipeline configuration of any kind was found.**
Classification: **NOT IMPLEMENTED.**

### 1.4 Kubernetes / Terraform / IaC

No k8s manifests or Terraform files exist in the repository proper (a
`find` for `*terraform*`/`*k8s*` only matched vendored files inside
`.venv/lib/python3.9/site-packages/oci/...` — the OCI SDK's own Terraform
*client* model classes, unrelated to this app's own infrastructure).
Classification: **NOT IMPLEMENTED.**

### 1.5 `start_server.sh` (full contents read)

```bash
#!/bin/bash
# Portal watchdog — auto-restarts app.py on exit or crash
while true; do
    python3 app.py >> app.log 2>&1
    EXIT_CODE=$?
    sleep 3
done
```

This is a **single-host, single-process supervisor loop**, not a
multi-instance / load-balanced / HA deployment mechanism. It restarts the
one `app.py` process on the one machine it runs on, with a flat 3-second
backoff, no exponential backoff, no alerting on repeated crash loops, no
health-check beyond "did the process exit." It implies:

- **No built-in horizontal scaling** — one process serves all traffic.
- **No built-in multi-region or multi-AZ failover** — a host outage is a
  full outage until someone restarts the watchdog on another host.
- Confirms the earlier session's finding (re: the separate Automation
  Studio `worker.py`) that this watchdog **only supervises `app.py`**, not
  any other long-running process (e.g. the Automation Studio execution
  worker needs its own, separate supervision — an open item already
  flagged to the user in this session, unresolved).

Classification: **IMPLEMENTED AND VERIFIED** (as a single-host restart
loop) / **the multi-region, HA, and horizontal-scaling architecture
described anywhere in CLAUDE.md or elsewhere is DESIGNED/PLANNED only** —
nothing in the actual deployment tooling implements it. This is an
important, concrete fact for Section 12/13 of the main document: today's
real deployment model is "one process, one host, restarted by a bash loop
on crash," not a resilient multi-node service.

---

## 2. Database — table inventory and domain routing

`core/database.py`'s `init_db()` plus the per-feature store modules create
the following tables. Grouped by subsystem; one line each.

### 2.1 Core / IDENTITY domain (Postgres per ADR-055 in this environment; SQLite elsewhere)

- `organizations` — org records; `org_id` FK target for users/projects (added ADR-034).
- `users` — accounts, role, org_id, password hash.
- `copilot_projects` — the project/tenant boundary row (owner `user_id`, `org_id`, `modules_scope`).
- `project_members` — (G1-1 Step 3) explicit per-user project membership grants; confirmed **actively enforced**, see §5 below.
- `api_keys` — per-user saved provider API keys (Fernet-encrypted per CLAUDE.md; not independently re-verified in this pass — see auth/security evidence file).

### 2.2 Jobs / history

- `job_history` — generation/analysis job records (status, params, results).
- `test_execution_records`, `executable_test_definitions`, `execution_runs`, `execution_steps` — manual/executable test tracking and run results.
- `impact_regression_suite_lineage` — human-approved regression-suite lineage from impact analysis.
- `automation_suites`, `automation_suite_members` — grouping of automated tests (legacy/portal-level, distinct from `studio_suites` below).

### 2.3 Knowledge / RAG / copilot

- `copilot_chat_sessions`, `copilot_chat_messages` — chat/copilot session history.
- `copilot_knowledge_sources`, `copilot_ingestion_logs`, `copilot_client_documents` — RAG ingestion bookkeeping and uploaded client documents.
- `kb_tc_index`, `kb_review_sync_operations`, `kb_eligibility_migration_snapshot`, `kb_design_reference_ingestions` — knowledge-base/test-case semantic index support tables.
- `release_features`, `durable_oracle_patterns`, `oracle_navigation_paths`, `release_image_evidence` — the Release Knowledge Layer (2026-10-04, documented in CLAUDE.md) tables.
- `kg_entities`, `kg_edges` — the project-scoped Knowledge Graph.
- `prompt_versions` — PromptStore's versioned system prompts.

### 2.4 Release / event-booth

- `project_release_cycles`, `release_opt_in_decisions` — Release Cycle pilot feature.
- `event_leads` — public event-booth lead capture (no CRM yet, per CLAUDE.md).

### 2.5 Environments / webhooks / telemetry / audit

- `environment_profiles` — environment tier records (DEV/TEST/PROD declarations feeding capability gating).
- `webhook_sources`, `execution_webhook_events` — inbound webhook configuration and received events.
- `telemetry_events` — operational telemetry.
- `audit_log` — the audit trail (see §6 and the auth/security evidence file for its schema and tamper-evidence analysis — out of this file's direct scope, but note: `docs/architecture/wave2-wave3-plan.md` states as an open gap, in its own words, *"`core/audit.py` bypasses the repository router entirely"* — i.e. the audit writer does not go through the same per-domain routing abstraction (`core/repository.py`'s `RepositoryRouter`) as the rest of the database layer. This is a real, admitted architectural inconsistency worth surfacing in the main document's audit-and-monitoring section; I did not independently verify the current state of this specific item beyond finding it stated as a known gap in that planning doc, dated after `core/audit.py` was first built — the auth/security evidence agent's direct reading of `core/audit.py` is the authoritative source for its current behavior.)

### 2.6 Automation Studio (`core/automation_studio/store.py`)

`studio_environments`, `studio_secrets`, `studio_tests`, `studio_test_versions`,
`studio_test_events`, `studio_objects`, `studio_object_versions`,
`studio_datasets`, `studio_suites`, `studio_runs`, `studio_run_steps`,
`studio_run_logs`, `studio_schedules`, `studio_workers`,
`studio_recorder_sessions`, `studio_recorder_events`, `studio_sources`,
`studio_processes`, `studio_healing` — the full recorder/runner/self-healing
pipeline documented at length in CLAUDE.md and this session's own earlier
work. `studio_secrets` is notable for the data inventory/classification
appendix — it is the one table whose name states outright that it holds
secret material (credentials for recorded test environments); I did not
re-open `store.py` to confirm its exact encryption treatment in this pass —
flag this specific table for the auth/security evidence agent to confirm
Fernet-encryption coverage, since CLAUDE.md's "Secrets" bullet names only
`api_keys` and `webhook_sources` as Fernet-encrypted, and does **not**
explicitly mention `studio_secrets` — this may be a real gap or just an
incomplete CLAUDE.md list; **UNKNOWN / REQUIRES CONFIRMATION.**

### 2.7 Configuration execution platform (`core/config_platform/store.py`, `core/fscr/*`)

`fusion_connections`, `customer_documents`, `design_requirements`,
`integration_requirements`, `design_decisions`, `config_snapshots`,
`fscr_sessions`, `fscr_session_events`, `config_change_requests`,
`config_change_events`, `execution_approvals`, `execution_attempts`,
`verification_checks` — the full FSCR-based configuration-execution
pipeline's own tables (two-approval workflow, execution attempts,
verification/readback checks). `fusion_connections` is the table most
relevant to the "where are Fusion credentials/tokens stored" question —
flag for the Fusion/FSCR evidence agent to confirm its exact column shape
(I did not open `store.py` fully in this pass; ADR-088, quoted in §3 below,
states tokens are cached in a per-environment file-system HOME
`data/fscr_tokens/<env>/`, **not** in this `fusion_connections` table
itself — the table likely holds only connection *metadata*, not the token
material. This distinction matters for the data-inventory appendix and
should be confirmed directly against `core/fusion_environment.py`.)

### 2.8 OTM Scenario Library

`otm_scenario_library_collections`, `otm_scenario_library_scenarios`,
`otm_scenario_library_journey_steps`, `otm_scenario_library_project_overlays`,
`otm_scenario_library_project_journey_drafts`,
`otm_scenario_library_graph_projections` — the governed, never-executable
scenario collection (per CLAUDE.md).

### 2.9 Physical location / backup

`data/portal.db` is a single SQLite file on local disk (confirmed by
CLAUDE.md's own description and the domain-routing model — only the
IDENTITY domain is on Postgres in this environment per ADR-055; everything
else is SQLite, physically `data/portal.db`). **No backup script, cron job,
or backup configuration of any kind was found anywhere in the
repository** (no `scripts/*backup*`, no cron definition, no
`docker-compose.yml` volume-snapshot tooling, no mention in `start_server.sh`
or any deploy script). Classification: **NOT IMPLEMENTED.** This is a
material gap for Section 13 (Business Continuity) — today, data loss on the
single host running `data/portal.db` (and the Postgres container's
`postgres_data` volume, and `data/.fernet_key`, and `uploads/`/`outputs/`)
has no documented recovery path.

---

## 3. Existing security/privacy/governance documentation in the repo

**Searched explicitly** for prior security assessments, GDPR assessments,
enterprise-readiness reports, data inventories, or data-flow diagrams under
`docs/` and `analysis/`. Result: **none exist.** The only remotely adjacent
document is `docs/architecture/data-flows.md`, which is a **feature** data-flow
document (Release Impact Analysis, What's New catalog, multi-model debate,
autonomous agent cycle, RAG copilot — i.e., "how does feature X move data
through its own pipeline"), not a security/privacy/compliance data-flow or
inventory document. **It does not duplicate or conflict with the document
being written; it should simply be cited as a sibling reference for
feature-level mechanics**, not treated as prior security/privacy coverage.

Classification: no prior GDPR/security/privacy assessment exists —
**NOT IMPLEMENTED** (as a documentation artifact). The document being
written is the first of its kind in this repository.

### 3.1 `docs/DECISIONS.md` — relevant ADRs (full text quoted where most load-bearing)

The decision log runs to over 100 ADRs; most are feature/accuracy decisions
unrelated to security/privacy/governance. The following are the ones that
matter for this document, with their outcome quoted or closely paraphrased:

- **ADR-034** (2026-08-11) — *Tenant visibility model, first version.*
  Established `organizations` + nullable `org_id` on `users`/`copilot_projects`,
  and broadened **read** visibility so `org_admin` sees every project in
  their org, `super_admin` sees everything; **all mutating routes stayed
  owner-only** (`get_project()`, never broadened). Explicit scoping decision
  quoted: *"only the 8 GET project routes + the project list migrate; all 11
  POST/mutating routes keep owner-only `get_project()`, because broadening
  writes lets an org_admin trigger automation or approve on a project they
  don't operate."* **This rule has since been superseded — see ADR context
  in §5 below: the org-level grounds for `org_admin` visibility were later
  found to be too broad and were removed entirely as part of "G1-1 Step 3."**
- **ADR-039/049/050/055** — the staged SQLite→PostgreSQL migration
  (`core/repository.py`'s `RepositoryRouter`, `DatabaseDomain` enum). ADR-055
  (2026-08-18) is the one that actually cut the IDENTITY domain over to real
  PostgreSQL via a hand-written `asyncpg` shim (`PostgresConnectionProvider`)
  because "ADR-049 explicitly left SQL-dialect translation unsolved." This
  is real, substantive, already-implemented infrastructure work — not
  aspirational.
- **ADR-060** (2026-08-18) — confirms `ENABLE_FUSION_EXECUTION` is "a single
  global on/off switch — no per-project, per-environment declared ceiling
  exists" as of that ADR; the L0–L4 capability-gate enforcement described in
  CLAUDE.md's `ENABLE_ENVIRONMENT_CAPABILITY_GATE` flag was built in
  response to this gap (Wave 2 Packet 2.2) — confirms the gate is a
  genuinely later addition closing a real, previously-open hole, not
  something that was always there.
- **ADR-062** (2026-08-19) — confirms that even after an `evidence_metadata`
  table with an append-only trigger existed on PostgreSQL, "zero producers"
  were wired to it as of that ADR — i.e. a tamper-evident evidence store was
  *built* before anything *used* it. Relevant for Section 7's audit/evidence
  claims: don't assume a table's existence means it's populated end-to-end;
  confirm current wiring directly, don't infer from schema alone.
- **ADR-063** (2026-08-19) — confirms, by explicit grep before the ADR was
  written, that **no `assurance_status` column or persisted sign-off state
  existed anywhere** prior to that packet; `ENABLE_ASSURANCE_STATE_MACHINE`
  (now true per CLAUDE.md) is the fix. Useful precedent: this repo's own ADR
  process repeatedly finds real gaps between a documented aspiration and the
  actual code, which is exactly the posture the governance document itself
  must take (verify, don't assume).
- **ADR-086** (2026-11-01) — establishes FSCR (Oracle's own open-source
  Fusion Setup and Configuration Registry, UPL-1.0 licensed,
  `github.com/oracle/Fusion-Setup-Configuration-Registry`) as the execution
  route for Fusion configuration changes, explicitly noting it is "not an
  Oracle Fusion Cloud product feature" (i.e., a third-party/community tool
  wrapping Oracle's own data-loader mechanisms, not an Oracle-blessed
  product) and that it needs its own Python 3.10+ virtualenv since QAVA
  targets 3.9.
- **ADR-087** (2026-11-01) — the one deliberate, narrow exception to the
  Knowledge Layer's "no chatbot" non-goal: a project-scoped Configuration
  Assistant (`agent/config_assistant.py`), read-only tools only, scoped to
  one project's own design documents/snapshots/FSCR catalog, explicitly
  **cannot touch Fusion** (planning/advisory only).
- **ADR-088** (2026-11-01) — **the authoritative statement of how Fusion
  authentication actually works today**, quoted in full because it is
  central to Section 2 of the main document:

  > "FSCR supports only OAuth 2 PKCE browser login with a public client and
  > caches tokens in `~/.fusionaim`." Decision: *"Phase 1 is L1/L2 reads
  > only (`capability_gate.authorize_config_action`, action class
  > `config_read`). Pilot connection model: platform administrators register
  > environments (Setup › Fusion connections), FSCR's login runs on the
  > server host, each environment gets its own HOME
  > (`data/fscr_tokens/<env>/`, 0700) so tokens never mix and never enter
  > QAVA tables, logs or prompts; disconnect deletes the cache. Production
  > gates before hosted, multi-customer use: redirect-based OAuth, encrypted
  > tenant-scoped token storage, IdP-side revocation, per-organisation
  > connection ownership."*

  This is extremely important and must be stated precisely in the main
  document: (a) authentication is **interactive OAuth2 PKCE browser login**,
  not a stored password, not client-credentials; (b) it runs **on the QAVA
  server host today**, not customer-side and not via a redirect flow back to
  the customer's own browser — i.e. in this pilot model, **an InfoBeans
  platform administrator**, not the end customer, is the one completing the
  login; (c) tokens are **file-system-based** (`data/fscr_tokens/<env>/`,
  mode 0700), not in any SQL table, not Fernet-encrypted-at-rest by the
  application layer (this is a gap the ADR itself names as needing to close
  before hosted multi-customer use: *"encrypted tenant-scoped token
  storage"* is explicitly listed as a **production gate not yet met**); (d)
  "IdP-side revocation" and "per-organisation connection ownership" are
  explicitly **not yet built** — named as required before broader rollout.
  **This is a DESIGNED/DOCUMENTED, PARTIALLY IMPLEMENTED control — real for
  a single-pilot-admin model, explicitly insufficient by Oracle's own
  authors for multi-customer hosted use**, and the main document must not
  overstate it.

- **ADR-089** (2026-11-01) — the two-approval execution-control design,
  quoted because it is the backbone of Section 10:

  > *"`authorize_config_action('config_write')`: `ENABLE_CONFIG_EXECUTION`
  > (default false), DEV/TEST tier only, environment profile approved at L4,
  > preflight passed. `core/config_change.py`: plan approval (business
  > change, cited requirements, decisions for conflicts) separate from
  > execution approval bound to environment fingerprint, recorded command
  > hash, artifact bytes, FSCR commit and Fusion baseline, expiring on any
  > change or after 30 minutes; requester cannot approve; append-only
  > events. `core/config_execution.py`: QAVA runs the approved command
  > (never the LLM), one attempt per approval (UNIQUE idempotency marker),
  > OUTCOME_UNKNOWN on any uncertain result, reconciliation by read before
  > anything else, restart moves EXECUTING to OUTCOME_UNKNOWN, success only
  > from Fusion readback. Reversibility shown on the approval: conditionally
  > reversible (inactivate; the logical record cannot be deleted)."*

  Key facts for the main document: execution is **restricted to DEV/TEST
  tier by a technical gate** (`environment profile approved at L4`), not
  just policy discipline; approvals **expire after 30 minutes or on any
  payload change**; **the LLM never executes anything** — only a
  human-approved, hash-pinned command does, run by QAVA's own code; and
  Fusion configuration changes in this system are **never hard-deleted**,
  only logically inactivated (a real, meaningful "no destructive rollback"
  constraint worth stating plainly in the Fusion-governance section).

No ADR specifically named "G1-1" was found by ADR-number grep (G1-1 appears
to be a project/ticket label used in CLAUDE.md and the plan file, not a
formal ADR entry) — the Step 3 tenant-membership change is documented
directly in code comments (see §5) and CLAUDE.md's own "Tenant-Scope
Enforcement (G1-1, 2026-11)" section, not as a numbered ADR row in
`docs/DECISIONS.md`. Worth a one-line caveat in Appendix A (Evidence
Register) that this particular control's provenance is a code-comment +
CLAUDE.md pairing, not a `docs/DECISIONS.md` ADR row.

### 3.2 Other `docs/architecture/*.md` files — relevance to this document

- **`docs/architecture/knowledge-graph.md`** — describes the project-scoped
  Knowledge Graph's purpose and shape. Not directly a security document, but
  relevant to Section 6 (tenant isolation) since the KG is one of the
  "systems that must respect project boundaries" the main document needs to
  cover. No new security facts beyond what CLAUDE.md already summarizes.
- **`docs/architecture/mcp-a2a-integration.md`** — **Status: "proposal,
  nothing built."** Describes exposing QAVA's agents over MCP/A2A protocols
  to external agent platforms (Google Gemini Enterprise, Claude, Copilot
  Studio). **This is squarely relevant to a future AI-governance risk**: if
  ever built, it would mean QAVA accepting calls *from* external agent
  platforms, a new inbound trust boundary not covered by any existing
  control in this repo. Since it is explicitly unbuilt, the main document
  should list it only as a **DESIGNED/PLANNED, not-yet-built** future
  surface in the roadmap/non-goals framing — do not describe it as a live
  integration.
- **`docs/architecture/wave0-baseline.md`** — a dated (2026-08-16),
  read-only measurement snapshot feeding ADR-039/040/045. Its own framing:
  *"the 'before' snapshot those decisions are measured against."* Useful
  only as historical provenance for the PostgreSQL migration and tenant
  isolation ADRs; it is explicitly superseded by current state (ADR-055
  already cut IDENTITY to Postgres; G1-1 Step 3 already superseded ADR-034's
  rule). Do not cite its numbers as current.
- **`docs/architecture/wave1-foundation-plan.md`** — explicitly: *"Status:
  PLANNING ONLY. Not started."* A work-packet breakdown that is gated on
  ADRs 039–046 being human-approved before any packet begins. Since ADR-039
  etc. **were** later approved and implemented (per ADR-055 above), this
  document is a historical planning artifact, not a description of current
  unimplemented work — but its "Not started" framing should not be quoted
  in the main document without the caveat that at least part of what it
  describes has since shipped (verify per-packet before citing anything
  specific from it as still-pending).
- **`docs/architecture/wave2-wave3-plan.md`** — **Status: "DRAFT — awaiting
  approval."** 1,263 lines; a strict, governance-first implementation
  directive explicitly stating *"Nothing in this document authorizes
  starting Packet 2.1 or any other packet."* Of direct relevance to this
  document: it names, in its own preamble, at least one concrete gap found
  by grepping the actual code before the draft was written — **"`core/audit.py`
  bypasses the repository router entirely"** — i.e. the audit-log writer
  does not go through the same per-domain connection-routing abstraction
  the rest of the database layer uses. This is a genuine, admitted
  architectural inconsistency (not necessarily a security hole by itself,
  but relevant to any claim about audit-log consistency/completeness across
  the Postgres/SQLite domain split) and should be cited as an **open,
  self-identified gap**, not resolved by this evidence pass — the
  auth/security evidence agent's direct read of `core/audit.py`'s current
  behavior is the authoritative source for whether/how this affects audit
  completeness today.

None of these five documents describe a currently-shipped security,
privacy, or multi-region/HA capability beyond what is already covered
above and in CLAUDE.md; they are planning/measurement artifacts, several
explicitly marked not-yet-approved or not-yet-started.

---

## 4. `.env.example` — security/governance-relevant environment variables

Read in full (159+ lines). Relevant variables, grouped:

**Secrets/encryption:**
- Fernet key for "stored user API keys" (`core/database.py`'s
  `encrypt_api_key`/decrypt pair, per the file's own comment) — generated
  via `python -c "import secrets; print(secrets.token_hex(32))"` for the
  session-signing secret (separate from the Fernet key file on disk,
  `data/.fernet_key`, per CLAUDE.md).
- `PORTAL_TOKEN_EXPIRE_HOURS` (default 12) — session JWT lifetime, "Tokens
  are revoked on sign-out" per the comment.

**Rate limiting / cost control:**
- `RATE_LIMIT_RPM_PER_USER` (default 20) — per-user cap "on top of the
  global `RATE_LIMIT_RPM` and `MAX_DAILY_COST_USD`."
- `EXECUTION_WEBHOOK_RATE_LIMIT_PER_MINUTE` (default 60) — inbound webhook
  rate limit, confirming webhook ingestion is itself rate-gated.

**Provider / region:**
- `OCI_REGION` (example: `us-chicago-1`) — this is the **only**
  region-related setting found anywhere in `.env.example`. It configures
  where OCI Generative AI inference happens for that one provider; **it is
  not a general "choose your data-processing region" control** — there is
  no equivalent setting for any other provider, for the primary database,
  for file storage, or for where the app itself runs. **Confirms: no
  general data-residency control exists today** — this is an important,
  concrete negative finding for Section 8 (GDPR) and Section 12 (Hosting/
  Residency).
- `COPILOT_LLM_PROVIDER` (default `openai`) — confirms OpenAI is a real,
  configured default provider for the copilot RAG answer path specifically
  (cross-reference with the AI/data evidence file's fuller provider
  inventory).

**Feature flags relevant to governance surface area** (values/semantics
already covered in CLAUDE.md's own table; confirmed present in
`.env.example` as commented-out defaults, not hardcoded-on): `ENABLE_NAV_RESOLVER`,
`ENABLE_EVIDENCE_ENGINE` (default true, uncommented), `ENABLE_FUSION_EXECUTION`
(default false), `ENABLE_QUERY_REWRITING`/`ENABLE_HYBRID_RETRIEVAL`/`ENABLE_RERANKING`
(all default false).

Classification: data residency / region selection — **NOT IMPLEMENTED**
(beyond one provider's inference-region setting). Rate limiting and cost
caps — **IMPLEMENTED AND VERIFIED** as configuration surface (actual
runtime enforcement is the auth/security evidence file's territory —
`cost_and_rate_gate` middleware).

---

## 5. Organizations / tenant model — exact current code (re-confirms and extends §3.1's ADR-034 note)

I read `core/database.py` directly (not just the ADR log) to resolve
whether the org-level `org_admin` visibility rule from ADR-034 is still the
live rule, since CLAUDE.md's "Tenant-Scope Enforcement (G1-1, 2026-11)"
section claims it was superseded. **Confirmed: it has been superseded, and
the current code matches CLAUDE.md's claim exactly** — this is an important
cross-check for the whole document's credibility, since the project's own
rule is "verify, don't assume CLAUDE.md is current."

`core/database.py:3253`, `_project_visibility_where()`, quoted in full
(docstring and body):

```python
def _project_visibility_where(current_user: dict):
    """Shared visibility rule for get_project_for_user / get_visible_projects,
    so the two never drift. Returns (mode, params_tuple).

    - super_admin: everything, org-independent.
    - everyone else (including org_admin): owner OR explicit project_members
      row for that (project, user). Same-org admin access alone is NOT
      sufficient — closed in G1-1 Step 3 (2026-11-04): org-level visibility
      previously granted here (ADR-034) let any org_admin read another
      project's private KB/chat/job/embedding data just by org_id matching,
      contradicting the approved v3 access model. See CLAUDE.md's
      Tenant-Scope Enforcement section and docs/DECISIONS.md's ADR-034 for
      the superseded rule and why this reverses it."""
    role = current_user.get("role", "user")
    user_id = current_user["id"]
    if role == "super_admin":
        return "super_admin", ()
    return "owner_or_member", (user_id, user_id)
```

`get_project_for_user()` (`core/database.py:3273`) and `get_visible_projects()`
(`core/database.py:3297`) both build their SQL from this shared function.
The non-`super_admin` query shape (identical in both):

```sql
SELECT * FROM copilot_projects WHERE id=? AND (user_id=? OR EXISTS (
    SELECT 1 FROM project_members WHERE project_id=copilot_projects.id AND user_id=?
))
```

And the strictly owner-only mutating-route function, unchanged since
ADR-034 and still the gate for all writes (`core/database.py:3219`):

```python
async def get_project(project_id: int, user_id: int) -> Optional[dict]:
    ...
    "SELECT * FROM copilot_projects WHERE id=? AND user_id=?", (project_id, user_id)
```

**Conclusion for the main document (Section 6, Tenant and Project
Isolation):** the current, live rule is **owner OR explicit
`project_members` row**, for every role except `super_admin`. Same-org
membership via `org_id` **alone is no longer sufficient** for any
read/list visibility — this was true from 2026-08-11 (ADR-034) through
2026-11-04, and is **no longer true today**. Mutating routes have been
owner-only the entire time, unchanged by either version of the rule. This
should be stated as **IMPLEMENTED AND VERIFIED** (read directly from
current source, not from a summary or a stale plan file) — with the caveat
that live-environment verification (i.e., has this exact code path been
exercised against production-scale real data since the 2026-11-04 change)
is a separate question the auth/security evidence agent or test-suite
results should confirm (`tests/test_project_membership.py`,
`tests/test_scope_context.py`'s updated acceptance matrix, per CLAUDE.md's
own description of what Step 3 added).

I did not independently verify the one remaining explicit known gap
CLAUDE.md states alongside this change — `agent/memory.py`/`agent/redis_memory.py`
has zero tenant scoping — that is the AI/data evidence agent's territory;
flagging only so it isn't silently dropped from the main document's
Section 6 "known limitations" list.

---

## 6. Logging / monitoring / observability tooling

`core/logging_config.py` (read in full header + redaction logic):

- Provides **structured JSON logging in production** (`ENV=production`),
  human-readable in development — a real, implemented capability, not
  aspirational.
- **Built-in sensitive-value redaction**, confirmed by direct code read:

  ```python
  _SENSITIVE_KEYS = frozenset({
      "api_key", "password", "secret", "token", "fernet_key",
      "notify_webhook", "oci_config", "authorization",
  })
  _API_KEY_RE = re.compile(
      r"(sk-ant-api|sk-ant-|gsk_|sk-or-v1-|AIza)\S+",
      re.IGNORECASE,
  )
  ```

  This recursively redacts dict/list/string values whose key matches the
  set above, and separately regex-redacts provider API-key-shaped strings
  wherever they appear in logged text, by provider-specific prefix
  (Anthropic, Groq, OpenRouter, Google/Gemini). **This is a genuine,
  concrete, positive control** worth citing directly in Section 7
  (Security Architecture → Audit and monitoring, and Secrets) — it reduces
  (does not eliminate — regex-based, prefix-specific, can miss unknown
  formats) the risk of a secret leaking into application logs.
- The module's own docstring mentions ELK/CloudWatch/Datadog only as
  *examples of what a JSON log format is compatible with*, not as
  integrations that exist. **No actual APM, error-tracking, or log
  shipping integration was found** — a repo-wide grep for
  Sentry/Datadog/New Relic/Prometheus/Grafana matched only this same
  comment (and its duplicate inside a `.claude/worktrees/` copy of the
  file, which is a separate git worktree artifact, not a second real
  deployment). Classification: **NOT IMPLEMENTED** (structured-log-ready,
  but no shipping/alerting/APM pipeline exists).

---

## 7. `requirements.txt` — dependency pinning

55 lines total; **24 lines use an exact pin (`==`)**, the remainder use a
floating minimum version (`>=`), for example:

```
youtube-transcript-api>=0.6.2
yt-dlp>=2024.1.0
beautifulsoup4>=4.12.0
chromadb>=0.5.0
apscheduler>=3.10.0
```

Classification: **PARTIALLY IMPLEMENTED** — roughly half the dependency
tree is pinned to an exact version, the rest can silently pull a newer
(potentially breaking or vulnerable, or conversely patched) version on a
fresh install. No lockfile (`requirements.lock`, `poetry.lock`, `Pipfile.lock`)
was found alongside it. **No SBOM tooling or dependency-vulnerability
scanner configuration was found anywhere in the repo** (no
`dependabot.yml`, no `safety`/`pip-audit` config, no Snyk config).
Classification: **NOT IMPLEMENTED.** I did not perform a live CVE lookup
against the pinned versions (out of scope for a repo-evidence pass and
would require network access / a vulnerability database) — flagged as an
explicit open item for Section 14 (P1: "Dependency scanning and SBOM").

---

## 8. Taxonomy / registry files (for the Glossary appendix)

- **`data/oracle_taxonomy.json`** — a flat JSON object keyed by Oracle's
  own high-level business-process-area names (e.g. "Acquire to Retire",
  "Hire to Retire", "Order to Cash", "Plan to Produce", "Record to
  Report" — Oracle's standard cross-pillar process taxonomy), used (per
  CLAUDE.md's Knowledge Layer rules) as the first-resort entity-name
  resolution source before anything is invented.
- **`data/entity_registry.json`** — has an explicit `_meta` block stating
  its purpose: *"Canonical entity vocabulary for the knowledge layer...
  extracted verbatim from `core/impact_analyzer.py`'s
  `ORACLE_CANONICAL_MODULES`."* Carries its own `extension_policy` guard:
  *"Do not add a module or pillar entry from general/training knowledge
  alone. New modules must match Oracle's published product family list."*
  This kind of explicit, machine-readable extension policy on a
  static-knowledge file is a genuinely good practice worth citing as a
  positive AI-governance control in Section 9 (preventing fabricated
  taxonomy entries from training-data guesses).
- **`data/oracle_module_registry.json`** — reconciles two previously
  disagreeing module-name sources (`data/oracle_modules.json`, 110 Oracle
  product names, vs. `data/entity_registry.json`, 51 colloquial
  short-names/technology components) into one `alias_index`. 125 total
  entries (118 functional modules + 7 technology components), 11 aliased,
  36 found in both sources, **8 explicitly flagged `needs_verification`**
  (Collections, Contracts, Marketing, Sales, Service, Shipping, Treasury,
  Workforce Management) — an honest, machine-readable admission that not
  every entry has been independently confirmed against an Oracle document
  yet. Worth citing in the Glossary appendix as an example of the project's
  general "disclose what's unverified" posture, which the main document is
  itself expected to follow.

---

## Summary of classifications (quick index for the author)

| Area | Classification |
|---|---|
| App containerization / Dockerfile for the web app | NOT IMPLEMENTED |
| Customer-hosted execution agent (`Dockerfile.agent`, `agent_cli.py`) | IMPLEMENTED, NOT LIVE-VERIFIED |
| CI/CD pipeline | NOT IMPLEMENTED |
| IaC (Terraform/k8s) | NOT IMPLEMENTED |
| Multi-host / HA / auto-scaling deployment | NOT IMPLEMENTED (single-host bash watchdog only) |
| Database backups | NOT IMPLEMENTED |
| Data-residency / region selection (general) | NOT IMPLEMENTED (one provider's inference region only) |
| Prior security/privacy/GDPR assessment | NOT IMPLEMENTED (this is the first) |
| Project-level tenant isolation (owner-or-member) | IMPLEMENTED AND VERIFIED (current code, 2026-11-04 change) |
| Org-level `org_admin` broad visibility (ADR-034) | SUPERSEDED — no longer the live rule |
| Fusion OAuth2 PKCE authentication | IMPLEMENTED, PARTIALLY — pilot/single-admin model; multi-customer hardening explicitly not yet built (per ADR-088 itself) |
| Two-approval Fusion write workflow | IMPLEMENTED AND VERIFIED (per ADR-089's own description; live-pod verification is a separate, already-flagged open item elsewhere) |
| Structured logging with secret redaction | IMPLEMENTED AND VERIFIED |
| APM / error tracking / log shipping | NOT IMPLEMENTED |
| Dependency pinning | PARTIALLY IMPLEMENTED |
| Dependency scanning / SBOM | NOT IMPLEMENTED |
| `studio_secrets` encryption coverage | UNKNOWN / REQUIRES CONFIRMATION |
| `core/audit.py` repository-router bypass (self-identified gap) | PARTIALLY IMPLEMENTED / open gap per `wave2-wave3-plan.md`, needs direct confirmation from the auth/security evidence pass |

