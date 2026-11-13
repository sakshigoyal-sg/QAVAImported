# Configuration execution platform: phase report

Date: 2026-11-01. Branch `config-execution-platform`, cut from `develop`. Not committed.

Design and safety model: [architecture/config-execution.md](architecture/config-execution.md). Decisions: ADR-086 to ADR-089 in [DECISIONS.md](DECISIONS.md).

## Status at a glance

The platform is built end to end. Everything that runs without a Fusion pod has been tested and checked live. **Nothing that needs a real Fusion pod has run yet**, because no authorised 26D DEV pod was connected. Those steps are marked NOT VERIFIED below and in the product. They are never simulated.

## Phase 1: Foundation

**Implemented**
- Admin-only Setup page for Fusion connections: register, approve, connect, preflight, disconnect.
- Environment identity and fingerprint.
- Per-environment FSCR token home.
- FSCR vendored at a pinned commit with its own Python 3.13 venv (`scripts/setup_fscr.py`).
- Skill registry (1,126 skills parsed).
- Router-first session with a tool boundary.
- Reviewed script classes.
- Upgrade check (`scripts/check_fscr_upgrade.py`).
- Read-only Departments snapshot.
- Design-document intelligence with page and section provenance, verbatim-quote validation, status rules, cross-document conflicts and outdated versions.
- Integration dependency model.
- Shared verification-status contract.
- Knowledge-graph traceability types.
- Synthetic HCM design set with gold labels.

**Working and tested**
- Boundary: 13 tests.
- Session loop: 5 tests.
- Extraction: 6 tests.
- Real extraction evaluation, 3 runs with `groq/openai/gpt-oss-120b`:
  - requirement recall, status accuracy and value accuracy all 1.0
  - the conflict found in every run, with no false conflicts
  - one consolidated integration, with 6/6, 4/6 and 6/6 integration fields matched
  - the missing endpoint and authentication flagged correctly every time

  Result files: `evaluation/results/design_extraction_20261101_*.json`. This is a small synthetic set (8 requirements, 1 integration), not a general accuracy figure.

**Live-checked on a local dev server**
- FSCR shows as installed.
- Registration works.
- Preflight is refused before approval.
- FSCR's real enrollment discovery runs and fails against a placeholder host, as it should.
- The three PDFs are extracted, and the conflict shows in the UI.

**NOT VERIFIED (needs a pod):** PKCE sign-in, FSCR diagnostics preflight, the 26D maintenance-pack gate against a real pod, and snapshot reads.

## Phase 2: Conversational configuration and one live operation

**Implemented**
- Configuration Assistant, planning only, using Anthropic first with OpenAI-compatible fallback.
- Deterministic plan validation: sources, conflicts, duplicates, mandatory fields, executable operations.
- Change requests with plan approval and a separate payload-bound execution approval, which expires on any change or after 30 minutes.
- No self-approval.
- PROD refused.
- Preparation through FSCR's Manage Departments and Data Loader workflow, stopping at its approval point.
- QAVA runs the exact approved command once (idempotency marker).
- OUTCOME_UNKNOWN, reconciliation, and restart recovery.
- Fusion readback compared field by field.
- Reversibility and recovery shown on the approval.
- An execution timeline UI built from real events.

**Working and tested**
- 13 change and execution tests: both approvals, all five expiry triggers, timeout with no second write, restart recovery, partial readback, append-only events.
- 9 API tests: tenancy, admin-only Setup, the write gate, decisions.

**Live-checked**
- The assistant answered a ₹10 lakh PO approval request as **MANUAL**: no FSCR skill covers it, and no design requirement exists.
- It answered a Department request as **automatable**, citing FDD p.2 and KDD p.1, flagging the SetCode conflict and the open manager question, and saying that Fusion had not been read.
- A draft change was blocked for exactly those reasons.

**NOT VERIFIED (needs a pod)**
- preparation, execution, reconciliation and readback
- the exact acceptance text FSCR prints after a successful load
- Run Book creation

## Phase 3: Testing after configuration

**Implemented**
- After a change is applied, related tests are selected from the existing test library (keyword match, with the reason recorded).
- Four scenario outlines are added (positive, duplicate, boundary, role), held as NEEDS_MANUAL_VALIDATION.
- Real results recorded after the change are imported from manual records and automated runs. A mock-adapter run maps to NOT_EXECUTED, never PASS.

**Tested:** the readiness rule (a readback PASS alone gives "configured, not process-tested").

**Incomplete**
- No new test generation or execution from this flow. It reuses the library and existing runners.
- Selection quality on a real project library has not been measured.

## Phase 4: Integration intelligence

**Implemented**
- Readiness per integration from documented fields, with statuses including MISSING_ENDPOINT, MAPPING_INCOMPLETE, EXTERNAL_SYSTEM_UNAVAILABLE and CONFIGURED_AND_VERIFIED.
- A reachability check of documented HTTPS endpoints through `url_safety`.
- Transaction results recorded by a person, with mandatory evidence.

**Tested:** connectivity PASS never implies a transaction PASS, and a missing endpoint is never probed.

**Incomplete:** no authenticated or payload-level integration tests, because QAVA never stores integration credentials.

## Phase 5: Implementation readiness

**Implemented**
- Report with overall counts, a process-level table, traceability answers and outstanding actions.
- Markdown and Excel export.
- Readiness tab.
- Sample output from the synthetic project: `evaluation/results/readiness_synthetic_hcm_departments.{md,xlsx}`.

## Full system check

`dev/verify.py` was run on the worktree on 2026-11-01 and the overall result is **PASS**.

- `pytest tests/` passed. It covers every existing test plus the 46 new ones, and ran in 785 s.
- `tests/sample_run.py`, the mock pipeline smoke test, passed.
- `tests/live` skipped itself as designed, because no Fusion environment variables are set.

## What is needed to finish live verification

1. An authorised Oracle Fusion **26D DEV pod with the 16 October 2026 maintenance pack**.
2. A **public OAuth client** (Mobile Application, PKCE) in its IAM identity domain, with the FSCR scopes.
3. A **least-privilege implementation user** who can run Manage Departments and Data Loader.
4. A platform administrator registers the pod in Setup › Fusion connections, approves it, signs in on the server host and runs preflight.
5. `ENABLE_CONFIG_EXECUTION=true` set on the server.
6. A second person, the approver, with org_admin or above.

## Known limitations

- **FSCR maturity.** FSCR is early sample code that Oracle doesn't support. The pin and the upgrade check contain that risk.
- **LLM-driven sessions.** FSCR sessions are an LLM following written instructions, so they are safe because of the tool boundary but not guaranteed to complete.
- **Fallback quality.** Agent quality on the fallback models has not been measured. Anthropic was at its usage cap during this build.
- **Pilot connection model.** It is not a hosted multi-customer model. The production gates are listed in the architecture doc.
- **No rollback.** Recovery for a created Department is inactivation only.

## Recommended next step

Connect one authorised DEV pod. Run the full Departments CREATE path once with two people:
1. preflight
2. snapshot
3. plan approval
4. execution approval
5. execution
6. readback

Confirm FSCR's acceptance text, and record the evidence. Only after that, extend to a second object.
