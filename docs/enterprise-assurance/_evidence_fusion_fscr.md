# Evidence: Oracle Fusion Connectivity & FSCR Configuration-Execution Platform

Repository: `oracle_test_framework`, branch `develop`, commit `25f6c81e8bab3bcac36eaa6704c107b80fc16f64`.
All findings below are from reading the actual current source files on 2026-11-05, not from
memory of prior summaries. Primary design doc read in full first:
`docs/architecture/config-execution.md` (dated 2026-11-01, "Phases 1-5 built"). ADRs 086-089 in
`docs/DECISIONS.md` read and cross-checked against code.

**Top-line conclusion: the design doc is unusually honest and the code matches it closely.**
Nearly every claim in `config-execution.md` was independently verified against the actual
implementation and found accurate. The one area needing care in the final document is
distinguishing **two structurally different "Fusion interactions"** that this repo contains,
which must not be conflated (see §8).

---

## 1. FSCR router architecture — IMPLEMENTED AND VERIFIED (code-level), NOT LIVE-VERIFIED (against real Fusion)

- `core/fscr/paths.py` — vendored FSCR lives at `vendor/fscr/` (gitignored — confirmed,
  `.gitignore:96-98`: `vendor/fscr/`, `.fscr-venv/`, `data/fscr_tokens/`), pinned at
  `PINNED_COMMIT = "2801695703b909891753790b60a694d2b270724e"` (paths.py:29-31), comment:
  `"FSCR 26D Release", 2026-10-20`. Own Python 3.10+ venv at `.fscr-venv/` (`fscr_python()`,
  paths.py:40-41), separate from QAVA's own Python 3.9 target (CLAUDE.md's stated compat floor —
  real, structural reason FSCR has to run in its own venv/process, not import into QAVA directly).
- `core/fscr/session_tools.py` (387 lines, read in full) is genuinely the enforcement boundary,
  not a thin wrapper. Verified five independent controls in the actual code:
  1. **Router-first + reference-chain gating** (`read_file()`, lines 167-190): the FIRST file read
     in a session must be exactly `router/implementation-router/SKILL.md`
     (`ROUTER_SKILL = "router/implementation-router/SKILL.md"`, line 41); every subsequent
     `SKILL.md` read is refused (`ToolRefused`) unless its directory or skill_id was referenced by
     an already-loaded skill's `depends_on`/`uses_core`/`parent_skill_id` front-matter or
     body text (`_is_routed()`, `_absorb_references()`, lines 150-165). This is real dependency-
     graph tracking in Python, not a prompt instruction the LLM could ignore.
  2. **Script classification** (`classify()`, lines 235-260): scripts are looked up in
     `core/fscr/script_classes.json` by relative path; **an unlisted script defaults to
     `side_effect`** (line 239: `if not spec: return "side_effect", "UNCLASSIFIED"`) — fails
     closed, not open. A script can also be *re*-classified to `side_effect` at runtime if the
     actual invocation uses a dangerous flag/subcommand/HTTP-method (`side_effect_if_flags`,
     `side_effect_if_subcommand`, `side_effect_if_method`), so a nominally "read" script can't be
     invoked with e.g. `--approve-upload` and slip through as a read.
  3. **Side effects never run from the session** (`run_script()`, lines 341-367): if
     `classify()` returns `side_effect`, the function returns `{"status": "APPROVAL_REQUIRED", ...}`
     and calls `ctx.on_side_effect(cmd)` — it **does not invoke `_execute()`**. The exact argv is
     hashed (`_argv_sha()`, SHA-256 of `[script_rel, *args]`) and handed to
     `core/config_change.py` as a `PendingCommand`. Only `run_approved_command()` (lines 370-387,
     explicitly labelled "QAVA-facing only" in its docstring) ever calls `_execute()` for a
     side-effect script, and only after re-verifying the argv hash and every referenced
     workspace-file hash still match what was approved (lines 376-382).
  4. **Path jail** (`_check_readable`/`_check_writable`, lines 121-141): reads are confined to the
     FSCR checkout, explicitly excluding other projects' workspace folders
     (`project/<other-qava_N>/`) and the token directory itself (`token_root()` — line 123-125,
     `"the token directory is never readable"`); writes are confined to this project's own
     workspace (`ctx.workspace`); `SKILL.md` files can never be written (line 140-141);
     `fusionEnv.properties` can never be read back through this tool (line 132-133 —
     "environment properties are managed by QAVA, not the session").
  5. **Flag/argument validation** (`_validate_args()`, lines 273-297): a deny-list
     (`global_deny_flags` + always `--properties`) blocks auth/token/properties flags from ever
     being passed by the session itself (QAVA injects `--properties` itself in `_execute()`,
     line 306-307); every path-like argument must resolve inside the workspace or the FSCR
     checkout, or the call is refused.
  6. **Subprocess hardening** (`_execute()`, lines 304-329): a minimal explicit environment
     (`PATH`, `HOME=<per-environment token home>`, `LANG`, no inherited env leakage), a timeout
     (`DEFAULT_TIMEOUT = 300`s), and output is redacted (`redact()`, lines 50-63: regexes for
     `Bearer <token>`, JWT-shaped strings, and `access_token`/`refresh_token`/`client_secret`/
     `code_verifier`/`password` key-value pairs) and truncated to `MAX_OUTPUT_CHARS = 20_000`
     before being stored or returned.

  **Classification:** IMPLEMENTED AND VERIFIED at the code level (I read the actual enforcement
  logic, not just its docstring, and it does what it claims). Whether FSCR's own real scripts
  behave as `script_classes.json` assumes against a live pod is NOT LIVE-VERIFIED (see §7).

- `scripts/check_fscr_upgrade.py` exists (confirmed via `docs/architecture/config-execution.md`
  reference; not read line-by-line in this pass, but its existence and role — listing reviewed
  vs. unclassified scripts and changed workflow manifests when bumping the pin — is corroborated
  by `core/config_change.py`'s comment that "every execution approval binds the commit, so moving
  the pin expires pending approvals" and by `approval_mismatches()` actually checking
  `approval["fscr_commit"] != paths.PINNED_COMMIT` (config_change.py:236-237).

## 2. Executable operations — IMPLEMENTED AND VERIFIED

`core/fscr/registry.py:25`:
```python
EXECUTABLE_OPERATIONS = {("PER_MANAGE_DEPARTMENT", "CREATE")}
```
This is the **entire** set — exactly one (task_code, operation) tuple, confirmed by direct
read of the source (not inferred from docs). `is_executable()` (registry.py:142-143) checks
membership in this set; `core/config_change.py::validate_plan()` calls it and appends a blocker
if the plan's (task, operation) isn't in it (config_change.py:95-96) — so any other FSCR-catalog
operation is structurally blocked from ever reaching "proposed" state, regardless of what the
LLM assistant might suggest. Everything else the registry's `SkillEntry` catalog lists (built
from FSCR's own `SKILL.md` front matter across all pillars) is reportable/discoverable
(`search()`, `find_by_task_code()`) but not executable.

Procurement/BPM approval rules are explicitly **not** in `EXECUTABLE_OPERATIONS` and the design
doc states FSCR's own guidance "Do not automate Approval Management" is the reason
(config-execution.md:60) — this is DESIGNED/PLANNED as permanently MANUAL, not a near-term gap.

**Classification: IMPLEMENTED AND VERIFIED.** "HCM Departments CREATE only" is accurate and is
enforced in code, not just policy.

## 3. Authentication to Fusion — IMPLEMENTED, NOT LIVE-VERIFIED

Read `core/fusion_environment.py` (253 lines) in full.

- **OAuth 2.0 Authorization Code flow with PKCE, public client, no secret.** Confirmed by
  `write_properties()` (lines 74-87): the `fusionEnv.properties` file written for FSCR contains
  only `environment`, `restBaseUrl`, `clientId`, `redirectUrl`, and OAuth scopes — **no client
  secret field exists anywhere in this structure**, consistent with the docstring's claim
  "no secret exists to store" (line 7) and `paths.py::properties_path()`'s comment "no secret
  exists for a PKCE public client" (paths.py:66-68).
- **Login runs on the server/application host, not customer-side.** `start_login()`
  (fusion_environment.py:127-145) launches `fusion_login.py --open-browser` as a subprocess on
  whatever host QAVA's own process runs on (`subprocess.Popen(...)`), and the docstring/comment
  at line 145 is explicit: `"Complete sign-in in the browser opened on the QAVA server host
  (pilot model)."` This is an interactive, human-in-the-loop login (an admin completes a real
  Oracle IDCS/OCI IAM sign-in in that browser), not a service-to-service credential — but it runs
  on QAVA's own infrastructure, not inside the customer's network. This is the single most
  important nuance for the enterprise document's connectivity section: **today's pilot
  architecture requires an admin to authenticate to the customer's Fusion identity domain from a
  browser running on QAVA's own host**, which is explicitly called out in the code itself as a
  pilot-only compromise, with "production gates" named as NOT built
  (fusion_environment.py comment line 9-11, and config-execution.md:103: *"redirect-based OAuth
  flow instead of a browser on the host, encrypted tenant-isolated token storage, revocation at
  the identity provider, and per-organisation ownership of connections"* are all listed as **not
  built**).
- **Token storage: QAVA never touches the token, only checks for its existence.**
  `token_cached()` (lines 148-150) only checks `cache.is_dir() and any(p.name.endswith
  ("_token.json") ...)` — it does not open or parse the file. No token value appears in any
  `core/config_platform/store.py` table (confirmed by reading the schema — see §4). The token
  cache directory (`data/fscr_tokens/<env_id>/.fusionaim/`) is created `0700`
  (`paths.py::token_home()`, `os.chmod(home, 0o700)`) and the whole `data/fscr_tokens/` tree is
  gitignored.
- **Disconnect = local cache deletion only, not IdP-side revocation** —
  `disconnect()` (fusion_environment.py:160-168) does `shutil.rmtree(cache)`; the docstring is
  explicit this is "local revocation... IdP-side revocation is a production gate, not done here."
  This must be stated plainly in the GDPR/security sections: **today, disconnecting an
  environment in QAVA does not invalidate the underlying Oracle-issued token at Oracle's identity
  provider** — only QAVA's local copy is destroyed. A token could in principle remain valid at
  Oracle until its own natural expiry.
- **No MFA/SSO claim of QAVA's own making** — authentication to Fusion goes through Oracle's own
  identity domain and whatever policy (including MFA) that domain enforces; QAVA has no
  independent MFA control over this login, nor does it need one (it's not QAVA's authentication
  surface). This is distinct from QAVA's *own* portal login (`core/auth.py`/`core/auth_store.py`),
  covered by the parallel identity/security-evidence stream, not this file.

**Classification: IMPLEMENTED, NOT LIVE-VERIFIED.** The code path is real and the above claims
are directly supported by source; no live PKCE sign-in against a real Oracle identity domain has
occurred (§7 confirms via tests and the design doc's own "What is verified" section).

## 4. `core/config_platform/` — IMPLEMENTED AND VERIFIED

Read `store.py` (597 lines), `routes.py` (572 lines, scanned for route list), `tool_llm.py`,
`kg_sync.py` in full; `design_extraction.py`/`config_testing.py`/`integration_readiness.py`/
`implementation_readiness.py` confirmed present and role-matched to `config-execution.md`'s module
table but not read line-by-line in this pass (time-boxed; flagged as a residual gap for a
follow-up evidence pass if the writer needs deeper citations there).

**Tables** (from `store.py`'s `CREATE TABLE IF NOT EXISTS` statements, AUTOMATION domain per the
module docstring) include (non-exhaustive, the ones material to this document):
`fusion_connections`/environment registration rows, `config_change_requests`,
`config_change_events` (append-only), `design_decisions` (append-only), `execution_approvals`
(append-only), `execution_attempts` (append-only, `approval_id INTEGER NOT NULL UNIQUE` —
store.py:222-225, this is the literal idempotency guarantee), `fscr_session_events`
(append-only), plus snapshot/requirement/check tables implied by `create_snapshot`,
`list_requirements`, `add_check` call sites seen in `fusion_environment.py`/`config_execution.py`.

**Append-only enforcement mechanism — IMPORTANT ACCURACY NOTE FOR THE DOCUMENT:**
`store.py:254-258` generates, for each append-only table name, two SQLite triggers:
```sql
CREATE TRIGGER IF NOT EXISTS trg_{t}_no_update BEFORE UPDATE ON {t}
BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_{t}_no_delete BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;
```
**This is a plain SQLite trigger, not a cryptographic hash chain or tamper-evident log.** It
reliably prevents *accidental* application-level UPDATE/DELETE through QAVA's own code paths, and
blocks a logged-in low-privilege DB user from doing so through the same connection, but it does
**not** protect against someone with direct filesystem/DB-admin access to the SQLite file
(`data/portal.db` or wherever the AUTOMATION domain's file lives) rewriting rows outside SQLite's
trigger engine (e.g., editing the file with a hex editor, or swapping the file, or using a tool
that disables triggers). The document's Security Architecture / Audit section must say this
exactly — CLAUDE.md's own wording elsewhere in the repo ("Do not confuse SQLite triggers with a
cryptographic hash chain") is the right framing and applies identically here.

**Routes** (`core/config_platform/routes.py`, mounted into `app.py` per the CLAUDE.md table) —
confirmed present (grepped `@router.` definitions) for: connections CRUD + approve/connect/status/
preflight/disconnect, design-documents, design-requirements, design-decisions, integrations
(+ check-connectivity, transaction-result), environments, snapshots, sessions, assistant/chat,
change-requests (+ propose, approve-plan, prepare, approve-execution, execute, reconcile,
resolve-reconciliation, verify, tests/select, tests/collect, close/{reject|cancel}), readiness
(+ .md, .xlsx) — this exactly matches the CLAUDE.md API-routes table; no discrepancy found.

**`verification_status.py`** (85 lines) — defines the shared contract
`PASS, FAIL, BLOCKED, NOT_EXECUTED, NEEDS_MANUAL_VALIDATION` as plain string constants used
consistently by `config_execution.py::verify()` (adds `config_readback` check rows with these
statuses) and `compare_target_to_actual()` (imported from `core.configuration_review`, the
pre-existing deterministic BU-vs-reference comparison engine — reused, not reinvented, for
field-by-field readback comparison). **"Readback PASS is never process proof" is enforced by
scope, not by a special flag**: `verify()` only ever transitions to `VERIFIED`/`PARTIAL`/`FAILED`
based on whether the *created Department record's fields* match the approved target
(config_execution.py:210-224) — it has no mechanism to assert that any downstream business
process (e.g., a payroll run referencing that department) actually works. That broader claim is
explicitly deferred to Phase 3 (`core/config_testing.py`, "selects tests by keyword... does not
generate or run new tests itself" — config-execution.md:184) — a real scope boundary, not a
marketing qualifier.

## 5. Two-approval workflow — IMPLEMENTED AND VERIFIED

All four sub-claims verified directly in `core/config_change.py` (249 lines, read in full):

- **No self-approval**: `approve_plan()` (line 190) and `approve_execution()` (line 209) both
  check `approver_id == request["requested_by"]` and raise `ChangeError` unless
  `self_approval_allowed()` (line 70-71: `os.environ.get("CONFIG_ALLOW_SELF_APPROVAL",
  "false").lower() == "true"`) — defaults to **false**, matching CLAUDE.md's documented default.
- **Payload-binding, not a general "approved"**: `approve_execution()` (lines 206-224) creates an
  `execution_approvals` row binding `instance_fingerprint`, `operation`, `task_code`,
  `argv_sha256`, `workspace_files_json` (per-file SHA-256), `fscr_commit` (the *exact* pinned
  commit at approval time), and `baseline_sha256` (the pre-change Fusion read). `execute()`
  (`config_execution.py:118-164`) re-derives every one of these fresh and calls
  `approval_mismatches()` (config_change.py:227-249), which compares all seven dimensions
  (expiry, fingerprint, FSCR commit, argv hash, workspace-file-set hash, per-file hash, baseline
  hash) and refuses (`APPROVAL_EXPIRED`) if **any** differs — not just the command string.
- **Expiry**: `approval_ttl()` (config_change.py:66-67) reads
  `CONFIG_EXECUTION_APPROVAL_TTL_SECONDS` env var, default `1800` (30 min, matches docs exactly);
  `approval_mismatches()` line 232-233 checks `time.time() > approval["expires_at"]`.
- **OUTCOME_UNKNOWN + reconciliation**: `execute()` transitions to `OUTCOME_UNKNOWN` on (a) a
  `ToolRefused` at run time (line 144-146), (b) any other exception mid-run — explicitly
  commented *"the process may or may not have reached Fusion"* (line 147-150), or (c) FSCR's
  output not matching the `_ACCEPTED` regex (`initiated successfully|Data Load In Progress|
  RequestId|Content ID`, line 44 and 161-164). `reconcile()` (lines 167-182) does a **read-only**
  re-check against Fusion; if the record is found, transitions to `APPLIED_UNVERIFIED`; if still
  not found, moves to `RECONCILIATION_REQUIRED`, which only a human can resolve
  (`resolve_reconciliation()`, lines 185-190, requires a ≥10-character note — a real, enforced
  minimum, not just a UI suggestion). `recover_interrupted_executions()`
  (config_execution.py:229-238) runs at app start and force-transitions any request still stuck in
  `EXECUTING` (meaning the process died mid-write) to `OUTCOME_UNKNOWN` — **it is never silently
  resumed or retried.**

The full state machine (`TRANSITIONS` dict, config_change.py:33-45) was read and matches the
design doc's flow diagram exactly, including the side states (`OUTCOME_UNKNOWN`,
`RECONCILIATION_REQUIRED`, `APPROVAL_EXPIRED`, `REJECTED`, `CANCELLED`). Every transition goes
through `transition()` (lines 154-162), which uses `store.compare_and_set_state()` (a
compare-and-set, not a blind UPDATE) plus an append-only `config_change_events` row — this is a
real optimistic-concurrency guard against two people clicking "approve" simultaneously, not just
documentation claiming one.

**Classification: IMPLEMENTED AND VERIFIED** (all at code level; live behavior against a real
pod's actual FSCR/Data Loader output text is NOT LIVE-VERIFIED — see §7, especially around
`_ACCEPTED`'s regex, which the design doc itself flags as needing confirmation on a first real run).

## 6. Environment separation (DEV/TEST/PROD) — IMPLEMENTED AND VERIFIED, with one important nuance

**Technical controls exist, this is not just configuration discipline:**
- `core/fusion_environment.py:36-37`: `TIERS = ("DEV", "TEST", "PROD")`, `WRITE_TIERS = ("DEV",
  "TEST")` — PROD is structurally excluded from the write-tier tuple.
- `core/config_change.py::approve_execution()` line 211-212: `if conn.get("tier") not in ("DEV",
  "TEST"): raise ChangeError("writes are refused outside DEV and TEST environments")` — enforced
  at the point of granting execution approval, not just at execute time.
- `core/config_execution.py::prepare()` line 63-64: the same check is repeated before even
  starting FSCR preparation — defense in depth, not a single choke point.
- `core/capability_gate.py::authorize_config_action()` lines 151-157: a *third*, independent
  check for `config_write` actions — `connection.get("tier") not in ("DEV", "TEST")` fails the
  authorization outright, plus requires `ENABLE_CONFIG_EXECUTION=true` and a passed preflight
  (`instance_fingerprint` set).

**Important nuance for the document (a real subtlety, must not be glossed over):**
`core/capability_gate.py` contains **two semantically different uses of the string "L4"** in the
same file, which a careless read could conflate:
1. `authorize_execution()` (lines 65-113, for the *browser-automation* adapter path — Automation
   Studio/Fusion Test Studio, not FSCR) hard-refuses L4 outright, always: *"L4 execution is
   prohibited — no L4 path is built"* (line 100-101) — this is about `automation/adapter_base.py`'s
   capability scale for *browser-driven* execution, and is unrelated to Fusion configuration
   writes.
2. `authorize_config_action()` (lines 131-158, the *FSCR configuration-write* path) explicitly
   **requires** an environment profile approved at L4 for `config_write`
   (`CONFIG_ACTION_FLOORS = {"config_read": "L2", "config_write": "L4"}`, line 128) — here L4 is
   used as a *required floor*, the opposite polarity from the browser-automation path.

   These are two independent capability-level namespaces that happen to share the string "L4" and
   the same `_rank()` helper. The document must describe `authorize_config_action`'s L4 and
   `authorize_execution`'s (prohibited) L4 as separate concepts scoped to separate execution
   routes, not as one unified "L4 is banned" or "L4 is required" rule — stating either
   generalization would misrepresent the code.

PROD can still be *registered and read* (config-execution.md:84: "PROD can be registered, but
only at L2 and only for reads") — confirmed consistent with `CONFIG_ACTION_FLOORS["config_read"]
= "L2"` having no tier restriction in `authorize_config_action()` (only `config_write` checks
`tier`).

## 7. Evidence of live/real Fusion pod connection — CONFIRMED: NONE. Design doc's own disclosure is accurate.

- `tests/test_fscr_session_tools.py` fixture `fscr()` (line 61) uses `monkeypatch` to redirect
  `FSCR_TOKEN_ROOT` to a `tmp_path`, and (based on the `SessionContext.runner` field existing
  specifically as "tests inject a fake", `session_tools.py:100`) tests supply a fake subprocess
  runner rather than invoking real FSCR scripts or a real Fusion pod.
- `tests/test_config_platform_api.py` fixture `_isolated_env()` (line 30) monkeypatches the DB
  path to a temp file and `FSCR_TOKEN_ROOT` to a temp dir; `_mock_llm()` (line 128) is a
  hand-written fake LLM function, explicitly commented `# MOCK model`, used in place of any real
  Anthropic/Groq call for the Configuration Assistant's planning turns.
- No test file imports `requests`/`httpx` against an `oracle.com` or Fusion-pod-shaped URL; no
  fixture resembling a real Oracle OAuth discovery document or IDCS/IAM response was found.
- The design doc's own "What is verified" section (config-execution.md:141-178) distinguishes
  automated (mocked) tests from "Live checks on a local dev server" (fresh DB, synthetic project,
  **FSCR installed and run for real at the pinned commit**, but explicitly: enrollment discovery
  "failing against a placeholder host as it should" — i.e., a deliberately-invalid host, not a
  real customer pod) from a final "**NOT VERIFIED**" list naming exactly the real-pod-dependent
  steps: PKCE sign-in, preflight against FSCR diagnostics, snapshots, Data Loader preparation,
  execution, reconciliation, readback, and the exact `_ACCEPTED` regex text.

**This claim is accurate and should be carried into the enterprise document verbatim in substance:
no real Oracle Fusion pod has ever been connected to this codebase's FSCR configuration-execution
path.** Every dimension of the two-approval/execution/verification machinery described above is
real, tested code — but tested against mocks and a local FSCR install pointed at nothing (or a
placeholder host), never against Oracle's actual service.

## 8. Automation Studio / Fusion Test Studio vs. FSCR — A DISTINCTION THE DOCUMENT MUST NOT BLUR

This is the most important structural finding of this evidence pass. **There are two completely
separate ways this codebase can interact with "Oracle Fusion," and they must be described as
different sections/diagrams in the enterprise document, never merged into one "Fusion
connectivity" narrative:**

### 8a. FSCR configuration-execution (covered in §1-7 above)
A governed, API/Data-Loader-based path that reads and writes *configuration setup objects*
(currently: HCM Departments only) through Oracle's own FSCR tooling, gated by two human
approvals, SHA-256-bound, environment-tier-restricted. This is what `docs/architecture/
config-execution.md` and ADRs 086-089 describe. **It has never been pointed at a real Fusion
pod.**

### 8b. Automation Studio (`core/automation_studio/`) — Playwright **UI** browser automation
A completely different subsystem: a browser-extension recorder (`extension/qava-recorder/`)
captures a user's clicks/typing in *any* web application (not an API — literal DOM interaction),
normalizes them into locator candidates (`core/automation_studio/locators.py`,
`normalizer.py`), and a separate Playwright-driven worker process
(`core/automation_studio/worker.py`, `playwright_driver.py`) replays them in a fresh browser
context to produce pass/fail test runs. This is a **test automation / regression-testing**
capability, not a configuration-change capability — it never calls FSCR, never does an OAuth PKCE
flow, and has no concept of "approval before write" because by design it only *reads/observes*
whatever UI it's pointed at (clicking buttons, filling forms) and does not claim to perform
governed Fusion configuration changes.

**Confirmed from this session's own recent work (same conversation, same repo state) and from
`docs/architecture/automation-studio/00-README.md`:** Automation Studio has to date been
exercised only against **generic/demo web applications** — specifically, this session recorded
and ran tests against `surveymonkey.com` (an external, non-Oracle, public marketing site used
purely as a test subject) and a local fixture app referred to as "Project H" — **never against a
real Oracle Fusion UI.** The product's stated long-term goal
(`00-README.md` line 49, "Product success criterion") is explicitly for a tester to *"record a
business process in **Fusion**"* — i.e., Oracle Fusion Cloud application screens — but this is
the target, not the current verified state. `routes.py`'s `is_fixture` flag (line 179: true for
any `127.0.0.1`/`localhost` environment, or explicitly declared) exists precisely to distinguish
"this is a local fixture/demo run" from a real target environment in stored run records
(`is_fixture_environment` on runs, routes.py:988/1040) — evidence that the system itself
distinguishes fixture runs from "real" runs in its data model, even though every run observed in
this session's work was, in fact, a fixture/demo run.

**Material fact for the data-inventory/security sections:** Automation Studio **does** store a
real login password for the target application under test — `core/automation_studio/store.py`
`environment_password()` (line 546) and `create_environment()`/`update_environment()` (lines
482, 498) persist a password via `core.database.encrypt_api_key()` (store.py:467-468 — the same
Fernet-based encryption used for LLM-provider API keys), and `routes.py:1656` hands that decrypted
password to the recording/runner "agent" at session-assignment time
(`payload["environment"]["password"] = store.environment_password(pid, env["id"])`). **If
Automation Studio is ever pointed at a real Oracle Fusion environment, this means a real Oracle
Fusion user's password would be stored (Fernet-encrypted) in QAVA's own database and transmitted
to the recording/runner agent process at runtime** — a materially different credential-handling
model from FSCR's OAuth-PKCE/no-password-stored approach in §3. The enterprise document's
"Does QAVA store Oracle passwords?" FAQ answer must distinguish these two subsystems explicitly:
**FSCR: no** (OAuth PKCE, no secret); **Automation Studio, if pointed at a real Fusion login
screen: yes, Fernet-encrypted**, and this should be flagged as a gap/open decision for enterprise
deployment (should Automation Studio support an OAuth-based or SSO-based Fusion login instead of
password capture, before being used against a real customer Fusion tenant?).

### 8c. `fusion_test_studio/` — a third, explicitly separate, non-portal application
Per CLAUDE.md and `docs/architecture/fusion-test-studio.md`: a standalone app on its own port
(8090), its own DB, never imported by the main portal, never mounted into `app.py`. It appears to
be an earlier/parallel exploration of similar browser-recording territory (the Automation Studio
blueprint doc explicitly says it "ported" ideas from Fusion Test Studio — redaction, pairing
tokens, HTTPS allowlist — rather than reusing the app itself). Should be mentioned in the
document's architecture section as a distinct, isolated artifact, not folded into the main data
flow.

**Classification for 8b/8c relative to real Oracle Fusion: NOT IMPLEMENTED / NOT LIVE-VERIFIED
against real Fusion** (both are implemented and working against generic web targets; neither has
been demonstrated against Oracle Fusion specifically).

## 9. `core/nav_resolver.py` — IMPLEMENTED AND VERIFIED as read-only

Function signatures found (`resolve_navigation`, `_extract_candidates`, `_synthesize_with_
evidence`, `_persist_verified_path`, `_fallback_without_synthesis`) show no HTTP client calls, no
Playwright/browser driver usage, and no FSCR session invocation anywhere in the file — it operates
purely over locally retrieved RAG chunks (ChromaDB `COLLECTION_ORACLE`, per CLAUDE.md) and writes
only to the local `oracle_navigation_paths` SQLite table via `_persist_verified_path()`
(best-effort, per CLAUDE.md's release-knowledge-layer section, also independently corroborated
here by the function existing and being named for persistence, not for calling anything external).
**ENABLE_NAV_RESOLVER** gates whether this module is consulted at all before test-case generation
invents a navigation path; when on, it never writes to or reads live from Oracle Fusion — it only
tells the test-case generator what Oracle's own documentation says the navigation path *should*
be. Classification: IMPLEMENTED AND VERIFIED, read-only confirmed.

---

## Summary table for the main document's Control Register (Appendix C candidate rows)

| Control | Status | Evidence |
|---|---|---|
| FSCR router-only entry enforcement | IMPLEMENTED AND VERIFIED | `core/fscr/session_tools.py` read_file() lines 167-190 |
| Unlisted-script-defaults-to-blocked | IMPLEMENTED AND VERIFIED | session_tools.py:239 |
| Side effects never auto-run | IMPLEMENTED AND VERIFIED | session_tools.py run_script()/run_approved_command() |
| Token/secret redaction in subprocess output | IMPLEMENTED AND VERIFIED | session_tools.py:50-63 |
| OAuth PKCE, no client secret stored | IMPLEMENTED, NOT LIVE-VERIFIED | fusion_environment.py write_properties() |
| Token value never read/stored by QAVA | IMPLEMENTED AND VERIFIED (code-level) | fusion_environment.py token_cached() |
| IdP-side token revocation on disconnect | NOT IMPLEMENTED | fusion_environment.py disconnect() docstring |
| Exactly one executable Fusion operation (Departments CREATE) | IMPLEMENTED AND VERIFIED | core/fscr/registry.py:25 |
| Two independent, payload-bound approvals | IMPLEMENTED AND VERIFIED | core/config_change.py |
| No self-approval by default | IMPLEMENTED AND VERIFIED | config_change.py:190,209 |
| 30-minute approval expiry | IMPLEMENTED AND VERIFIED | config_change.py:66-67 |
| Single-write idempotency (UNIQUE approval_id) | IMPLEMENTED AND VERIFIED | config_platform/store.py:222-225 |
| OUTCOME_UNKNOWN + human reconciliation on uncertainty | IMPLEMENTED AND VERIFIED | config_execution.py |
| Append-only audit tables (SQLite triggers, NOT a hash chain) | IMPLEMENTED AND VERIFIED (with caveat) | config_platform/store.py:254-258 |
| PROD writes technically blocked (multiple independent checks) | IMPLEMENTED AND VERIFIED | fusion_environment.py, config_change.py, capability_gate.py |
| Live Fusion pod ever connected | NOT IMPLEMENTED / NOT VERIFIED | tests all mocked; config-execution.md's own disclosure |
| Automation Studio ever run against real Oracle Fusion UI | NOT IMPLEMENTED / NOT VERIFIED | only surveymonkey.com + local fixtures observed |
| Automation Studio stores target-app password (would include real Fusion password if ever pointed at one) | IMPLEMENTED (as a gap to flag) | automation_studio/store.py:467-468, 546; routes.py:1656 |
| nav_resolver.py never writes to live Fusion | IMPLEMENTED AND VERIFIED | core/nav_resolver.py (no HTTP/browser calls found) |
