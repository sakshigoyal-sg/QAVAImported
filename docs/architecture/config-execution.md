# Configuration execution platform

Status: Phases 1–5 built on 2026-11-01. Everything that needs a live Oracle Fusion pod is **not yet verified**. No pod was connected while this was built (see "What is verified" below).

The platform takes a customer's design (FDD, TDD, KDD) and a natural-language request through to a supported Fusion configuration change. It then verifies that change by reading it back and reports how ready the business process is, with evidence at each step.

It does the configuration work itself only where Oracle's FSCR supports it and only after two human approvals. Everything else it reports as manual.

## Flow

```
Design documents ──► requirements with provenance, conflicts, integrations      (Phase 1)
Fusion pod ───────► admin-registered connection, preflight, read-only snapshot    (Phase 1)
User request ─────► Configuration Assistant ─► DRAFT change request              (Phase 2)
  ► plan validation ► plan approval ► FSCR preparation (router session)
  ► execution approval of the exact recorded command ► QAVA runs it once
  ► reconciliation if uncertain ► Fusion readback ► VERIFIED / PARTIAL / FAILED
After a change ──► existing test library selected, real results imported        (Phase 3)
Integrations ─────► readiness, connectivity check, recorded transaction results  (Phase 4)
Project ──────────► readiness report: overall, per process, traceability, actions (Phase 5)
```

## Modules

| Module | Role |
|---|---|
| `core/fscr/paths.py` | Vendored FSCR location, pinned commit, per-environment token homes, workspaces |
| `core/fscr/registry.py` | Read-only catalog of FSCR skills from SKILL.md front matter; `EXECUTABLE_OPERATIONS` (Phase 2: `PER_MANAGE_DEPARTMENT` CREATE only) |
| `core/fscr/session_tools.py` | The enforcement boundary: router-first loading, routed scripts only, reviewed script classes, side effects recorded not run, path jail, auth flags refused, `--properties` injected, redaction |
| `core/fscr/script_classes.json` | Reviewed `read` / `preview` / `side_effect` classes. Unlisted scripts are `side_effect` and blocked |
| `core/fscr/session.py` | Router-entered FSCR session (LLM tool loop) with outcome rules |
| `core/config_platform/tool_llm.py` | One tool-calling turn over the configured providers (Anthropic native, OpenAI-compatible fallback), neutral message format |
| `core/config_platform/store.py` | All tables (AUTOMATION domain), append-only audit tables, idempotency marker |
| `core/config_platform/routes.py` | `/api/config-platform/*`, mounted by `app.py` |
| `core/config_platform/kg_sync.py` | Best-effort mirror into the knowledge graph |
| `core/design_extraction.py` | FDD/TDD/KDD → requirements and integrations, deterministic validation |
| `core/fusion_environment.py` | Connections, FSCR enrollment and PKCE login, preflight, snapshots |
| `core/config_change.py` | Plan validation, state machine, the two approvals |
| `core/config_execution.py` | Prepare, execute, reconcile, verify, restart recovery |
| `agent/config_assistant.py` | Project-scoped planning assistant |
| `core/config_testing.py` | Phase 3: test selection from the existing library, result import |
| `core/integration_readiness.py` | Phase 4: integration readiness, connectivity, recorded transaction results |
| `core/implementation_readiness.py` | Phase 5: readiness report, markdown and Excel |
| `core/verification_status.py` | Shared status contract: PASS, FAIL, BLOCKED, NOT_EXECUTED, NEEDS_MANUAL_VALIDATION |
| `static/pages/config-studio.js` | Configuration Studio and Setup: Fusion connections pages |

## Oracle FSCR

These facts were verified against the repository at the pinned commit `2801695703b9…` ("FSCR 26D Release", 2026-10-20). That commit was still upstream `main` on 2026-11-01.

- **What it is:** UPL-1.0 sample skills. Oracle states it is not a Fusion product feature and offers no support for it. It requires Python 3.10+ and Release 26D with the 16 October 2026 maintenance pack. There is no rollback.
- **The router is not a program.** `router/implementation-router/SKILL.md` is written for an LLM agent to follow. FSCR's AGENTS.md forbids any route the active workflow did not select, reads included. So QAVA hosts an agent session that always starts at the router, and QAVA never calls a pillar skill directly.
- **Departments.** `pillars/hcm/global-human-resources/departments/manage-departments`:
  - reads through `/hcmRestApi/resources/{version}/departments`
  - writes through `core.data-loader` in REST mode
  - binds approval to the source, DAT and ZIP SHA-256
  - supports create, edit, inactivate, and deletion of future splits; the logical record cannot be deleted
- **The side effect QAVA gates.** `core/data-loader/scripts/upload_and_initiate.py` with `--approve-upload` (or `--confirm-upload` or `--approved-sha256`) uploads and starts the load. Without those flags it only validates and writes the immutable preflight envelope.
- **Run Book.** FSCR refuses any data load until the project's Run Book is active. `create_project_runbook.py` without `--dry-run` creates one in Fusion, which is also a gated side effect.
- **Procurement approvals.** Requisition, PO and BPM approval rules are not covered. FSCR's supplier approval-management guidance says "Do not automate Approval Management". The assistant reports these requests as MANUAL.
- **Authentication.** OAuth 2 PKCE with a public client only. `fusion_auth_setup.py trust` performs unauthenticated discovery and enrollment. `fusion_login.py` opens a browser and caches tokens under `Path.home()/.fusionaim`.

The upgrade path is `scripts/check_fscr_upgrade.py <ref>`. It lists reviewed scripts, unclassified scripts and workflow manifests that changed. Every execution approval binds the commit, so moving the pin expires pending approvals.

## Safety model

1. **Two approvals.**
   - Plan approval (`APPROVE_CONFIG_CHANGE`) covers the business change, its scope, and the requirement or recorded decision behind every value.
   - Execution approval (`APPLY_CONFIG_CHANGE`) covers the exact command FSCR prepared. It binds:
     - the command's SHA-256
     - the bytes of every artifact the command references (FSCR's preflight envelope, which binds the source, DAT and ZIP)
     - the environment fingerprint
     - the FSCR commit
     - the Fusion baseline for that department name

     Any change, or 30 minutes passing, moves the request to APPROVAL_EXPIRED.
2. **Segregation of duties.** The requester cannot approve their own plan or execution. `CONFIG_ALLOW_SELF_APPROVAL=true` turns this off for a single-person pilot.
3. **Writes need all of the following:**
   - `ENABLE_CONFIG_EXECUTION=true`
   - a DEV or TEST tier
   - an environment profile approved at L4 and not expired
   - a passed preflight

   PROD can be registered, but only at L2 and only for reads.
4. **No write runs twice.** `execution_attempts.approval_id` is UNIQUE.
   - An uncertain result (timeout, crash, no acceptance text from FSCR) becomes OUTCOME_UNKNOWN.
   - Reconciliation reads Fusion first. If the record is still not there, a person decides (RECONCILIATION_REQUIRED), recording what they checked.
   - On startup, any request still EXECUTING becomes OUTCOME_UNKNOWN.
5. **Success comes only from readback.** A Fusion readback through the router, compared field by field (`configuration_review.compare_target_to_actual`), sets VERIFIED or PARTIAL. A readback PASS is never reported as proof that a process works.
6. **No rollback, and that is shown.** Departments CREATE is *conditionally reversible*: recovery is inactivation through the same skill. The procedure is stored on the request and shown on the execution approval.
7. **Audit.**
   - `config_change_events`, `fscr_session_events`, `design_decisions`, `execution_approvals` and `execution_attempts` are append-only, enforced by triggers.
   - Cross-feature `AuditEvent` rows are written for every connection, decision, approval and execution.

## Connection model (pilot)

- Platform administrators (`require_privileged`) register environments, approve them for up to 365 days, connect them, run preflight and disconnect.
- Each environment's FSCR subprocesses run with `HOME=data/fscr_tokens/<env_id>/` (mode 0700). It holds the non-secret `fusionEnv.properties` and FSCR's own token cache.
- QAVA only checks whether a token file exists. It never reads, logs, stores or prompts with a token.
- Preflight runs FSCR diagnostics through the router: environment health, instance capability, and role access for Manage Departments. It requires 26D with the 2026-10-16 maintenance pack or later.
- A passed preflight sets the instance fingerprint: a hash of the pod URL, identity domain, client id, release and maintenance pack.

**Production gates** (not built): a redirect-based OAuth flow instead of a browser on the host, encrypted tenant-isolated token storage, revocation at the identity provider, and per-organisation ownership of connections.

## Document intelligence

- `core/document_parser.parse_document_units()` keeps the page (PDF) and section path for every block.
- The LLM proposes requirements. Deterministic code then decides what is kept:
  - **Provenance** comes from the cited block, not from the LLM.
  - **Quotes** must be verbatim in that block, or the row is rejected.
  - **Status** is never upgraded beyond what the quote's wording supports.
  - **Field names** are canonicalised (`FIELD_ALIASES`).
  - **Conflicts** are only between `config_value` and `decision` rows for the same object and field, with compatible scopes and different values.
  - **Outdated versions** are marked `outdated`.
- **Integrations** merge across documents and lines in two passes: by integration name, then by source system, canonical interface and target. TDD details win over the FDD summary.
- **Evaluation.** `scripts/run_design_extraction_eval.py` scores against `evaluation/fixtures/synthetic_hcm_departments/gold_labels.json`.

  On 2026-11-01, 3 consecutive runs with `groq/openai/gpt-oss-120b` gave:
  - requirement recall 1.0, status accuracy 1.0, value accuracy 1.0
  - the conflict found in every run, with no false conflicts
  - one consolidated integration, with 6/6, 4/6 and 6/6 integration fields matched
  - missing endpoint and authentication correct in every run

  This is a small synthetic set (8 gold requirements, 1 integration). It is evidence that the pipeline works, not a general accuracy figure.

## Traceability

Knowledge-graph additions:
- entity types `DOCUMENT`, `CONFIG_ITEM`, `CONFIG_CHANGE`, `CONFIG_SNAPSHOT`, `ENVIRONMENT`, `VERIFICATION_CHECK`
- relations `DERIVED_FROM`, `SPECIFIES`, `MODIFIES`, `VERIFIED_BY`, `DEPENDS_ON`

`DEPENDS_ON` is written only where an integration's documented name or mapping mentions the object. The platform tables remain the source of truth, and the graph mirror is best-effort.

`core/implementation_readiness.build_report()` answers the traceability questions from stored rows:
- requirements configured, and those without configuration
- changes applied, and those not yet tested
- failed and blocked tests
- pending integrations
- processes that passed testing

## What is verified

**Automated tests** (`tests/test_fscr_session_tools.py`, `test_fscr_session.py`, `test_design_extraction.py`, `test_config_change.py`, `test_config_platform_api.py`) cover:
- the tool boundary
- session outcomes
- extraction rules
- both approvals and every expiry trigger
- self-approval
- PROD refusal
- timeout and restart recovery with no second write
- partial readback
- append-only tables
- tenancy and admin-only Setup
- the write gate
- integration statuses
- the readiness rule

FSCR and model calls are mocked in these tests, and each mock is labelled.

**Live checks on a local dev server** (fresh database, synthetic project), 2026-11-01:
- FSCR installed at the pinned commit
- connection registration, and preflight refused before approval
- FSCR's real enrollment discovery running, and failing against a placeholder host as it should
- real extraction of the three synthetic PDFs
- the conflict shown in the UI
- the assistant answering a PO-approval request as MANUAL and a Department request as automatable, citing pages
- a draft change blocked by the conflict and by the missing Fusion read
- the readiness page

**NOT VERIFIED** (needs a real 26D DEV pod and an IAM public OAuth client):
- PKCE sign-in
- preflight against FSCR diagnostics
- snapshots
- preparation through the Data Loader workflow
- execution
- reconciliation
- readback
- the exact acceptance text FSCR prints after a load (`config_execution._ACCEPTED`), which must be confirmed on the first real run

## Known limitations

- The FSCR session is an LLM following written instructions, so preparation can fail or need a retry. The tool boundary and hash-bound approvals keep that safe, not reliable.
- The assistant and FSCR sessions use Anthropic first, then Groq/OpenRouter/Together/Cerebras. Quality on the fallback models is lower and has not been measured for FSCR sessions.
- Phase 3 selects tests by keyword against the existing library and imports results recorded after the change. It does not generate or run new tests itself. Scenario outlines stay NEEDS_MANUAL_VALIDATION until a real result exists.
- Phase 4's connectivity check is unauthenticated reachability only. Credentials are never stored, so transaction validation is recorded by a person with evidence.
- Only one object and one operation are executable.
- Process mapping (`PROCESS_OF_OBJECT`) covers Departments only.
