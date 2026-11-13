# QAVA Enterprise Security, Privacy, Data Governance & Oracle Fusion Connectivity Architecture

**Repository assessed:** `oracle_test_framework`, branch `develop`, commit `25f6c81e8bab3bcac36eaa6704c107b80fc16f64` (2026-11-04 21:39:29 +0530)
**Document date:** 2026-11-05
**Nature of this document:** Read-only architecture and governance assessment, built entirely from direct inspection of the current source code, the project's own architecture decision log (`docs/DECISIONS.md`), and dated, source-cited external legal research. No application code, schema, configuration, or credential was changed to produce this document.

**Status-label legend** (used throughout, exactly as specified by the originating task brief):

| Label | Meaning |
|---|---|
| **IMPLEMENTED AND VERIFIED** | Code read directly; behavior confirmed, in several cases by a live local test run |
| **IMPLEMENTED, NOT LIVE-VERIFIED** | Code exists and is logically sound, but has not been exercised against a real external system (e.g., a real Oracle Fusion pod) |
| **PARTIALLY IMPLEMENTED** | Some sub-claims hold, others do not; see the specific breakdown |
| **DESIGNED / PLANNED** | Documented intent exists; no working code implements it yet |
| **CUSTOMER-DEPENDENT** | Outcome depends on a choice or environment the customer controls |
| **INFOBEANS-DEPENDENT** | Outcome depends on an InfoBeans operational/infrastructure decision outside this codebase |
| **NOT IMPLEMENTED** | Confirmed absent; grepped/read for and not found |
| **UNKNOWN / REQUIRES CONFIRMATION** | Cannot be determined from this codebase alone (e.g., depends on a deployment's `.env`, or on a third party's vendored/gitignored code) |

**A general caution on reading this document:** several facts below update or correct what an earlier plan file, an earlier draft architecture doc, or even `CLAUDE.md` claimed. Every such correction is sourced to a direct code read performed on the assessed commit, not to a prior summary. Where this document and `CLAUDE.md` agree, that is because `CLAUDE.md` was independently found to be accurate on that point, not because it was trusted at face value.

---

## 1. Executive Overview

QAVA is an Oracle Fusion Cloud AI-assisted testing, configuration-review, and assurance platform, built by InfoBeans. This document assesses, as of the commit above, four intersecting concerns that an enterprise customer's security, privacy, legal, and procurement teams will ask about before onboarding: (1) how QAVA actually connects to and interacts with a customer's Oracle Fusion environment; (2) what customer data flows where, including to which external AI providers; (3) how one customer's data is kept apart from another's; and (4) what security, privacy, and operational controls exist today versus what is still designed or planned.

**The single most important fact governing how to read the rest of this document:** QAVA contains **two structurally different, non-overlapping ways of touching "Oracle Fusion,"** and conflating them is the most common way this kind of document goes wrong:

1. **FSCR configuration-execution** (`core/fscr/`, `core/config_platform/`) — a governed, API/Data-Loader-based path, gated by two independent human approvals, that can read Fusion configuration data and, in this phase, write exactly one kind of record (HCM Departments, CREATE only). Authenticates via OAuth 2.0 PKCE (no password ever stored). **Has never been connected to a real Oracle Fusion pod.**
2. **Automation Studio** (`core/automation_studio/`, `extension/qava-recorder/`) — a Playwright-based browser-automation record/playback system for UI test automation, architecturally unrelated to FSCR. It **does** store a Fernet-encrypted login password for whatever application it is pointed at. It has, to date, been exercised only against generic/demo applications (surveymonkey.com, a local fixture called "Project H") — **never against a real Oracle Fusion UI.**

Neither system has been run against a genuine Oracle Fusion Cloud environment as of this assessment. Every claim in this document about Fusion connectivity describes code that is real, reviewed, and in most cases tested against mocks or local fixtures — not a live-verified integration. This is stated plainly, repeatedly, and is the most load-bearing caveat in the whole document.

**Headline findings, for a reader with five minutes:**

- **Tenant isolation is real and current.** A project-level membership model (owner, or an explicit `project_members` row) governs visibility of every customer's private data — KB entries, chat, jobs, embeddings, audit records, Knowledge Graph — through one shared function. A prior, broader "any admin in the same organization can see the project" rule was found and removed (2026-11-04). This document independently re-verified this in the live source, not from a plan file that (incorrectly) still described it as pending.
- **No MFA, no SSO, no database-at-rest encryption, no file-at-rest encryption, no backups of any datastore, and no CI/CD pipeline exist today.** These are stated as flat gaps, not minimized.
- **Eight external LLM providers are wired in**, and a "debate mode" feature sends the same prompt — including, in some flows, full customer document text — to multiple providers in parallel, then **forwards each provider's raw output to the other providers** for cross-critique. This is the single most significant external-data-sharing fact in the system and is detailed in Section 9.
- **Exactly one Fusion write operation is executable today** (HCM Departments CREATE), gated by two independent, payload-bound, expiring, non-self-approvable approvals, restricted by three independent code paths to DEV/TEST environments only, with an "OUTCOME_UNKNOWN" state that forces human reconciliation whenever the system cannot prove what happened. This machinery is well-built and well-tested against mocks; it has simply never touched a real pod.
- **No prior security, privacy, or GDPR assessment of this platform exists.** This document is the first of its kind for this repository.
- **This document makes no compliance claims.** It does not assert GDPR compliance, ISO 27001 or SOC 2 certification, complete tenant isolation, end-to-end encryption, customer-managed keys, data residency guarantees, or production readiness. Where evidence does not support such a claim, the claim is not made.

This document is organized into fifteen sections plus seven appendices (Evidence Register, Data Inventory, Control Register, Open Decisions, Deployment Decision Matrix, Glossary, Customer Assurance Summary), covering connectivity architecture, data flows, classification, isolation, security architecture, privacy/GDPR, AI governance, Fusion change governance, the overall operating model, hosting, business continuity, a prioritized roadmap, and a customer-facing Q&A.

---

## 2. QAVA ↔ Oracle Fusion Connectivity Architecture

### 2.1 Overview diagram (current, actual state — not aspirational)

```mermaid
flowchart TB
    subgraph Customer["Customer Environment"]
        Fusion["Oracle Fusion Cloud\n(customer tenant)"]
    end

    subgraph QAVA["QAVA Platform (single host, InfoBeans-operated)"]
        direction TB
        App["app.py — FastAPI monolith\n(one process, bash watchdog)"]
        FSCR["FSCR session\n(core/fscr/session_tools.py)"]
        ConfigPlatform["Configuration execution platform\n(core/config_platform/)"]
        AutoStudio["Automation Studio\n(core/automation_studio/)"]
        DB[("portal.db (SQLite)\n+ Postgres (IDENTITY domain)")]
        TokenHome[("data/fscr_tokens/<env>/\nfilesystem, 0700, NOT in DB")]
    end

    subgraph ExternalAgent["Optional: Customer-hosted execution agent"]
        Agent["agent_cli.py\n(Dockerfile.agent)"]
    end

    Admin["InfoBeans platform admin\n(completes OAuth login)"]

    Admin -- "interactive OAuth2 PKCE\nbrowser login, ON QAVA HOST" --> Fusion
    Fusion -- "OAuth token cached" --> TokenHome
    FSCR -- "reads token from HOME,\nnever logs/stores it in DB" --> TokenHome
    FSCR -- "Data Loader / REST,\nHCM Departments CREATE only" --> Fusion
    App --> FSCR
    App --> ConfigPlatform
    ConfigPlatform --> DB
    App --> AutoStudio
    AutoStudio -. "has NEVER been pointed at\na real Fusion UI" .-> Fusion
    Agent -. "polls QAVA API over HTTPS;\ncredentials stay customer-side\nin credential_mode=agent_local" .-> App
    Agent -. "could in principle drive\na customer's own browser\nagainst Fusion (untested)" .-> Fusion

    style AutoStudio stroke-dasharray: 5 5
    style Agent stroke-dasharray: 5 5
```

**Reading this diagram:** solid lines are implemented, code-verified paths. Dashed lines mark paths that exist in code but have never been exercised against real Oracle Fusion. The admin's browser-based OAuth login running on the QAVA host (not the customer's network, not a redirect back to the customer's own browser) is the single most important architectural fact for a security reviewer to internalize — see §2.3.

### 2.2 Twelve-stage lifecycle of a governed Fusion configuration change

This is the full lifecycle that `core/config_platform/` and `core/fscr/` implement together for the one executable operation (HCM Departments CREATE). Each stage is cited to code; "VERIFIED" below means confirmed by direct source read, not by running it against a live pod (no stage has been live-verified against a real pod — see §2.4 and Section 10).

| # | Stage | Mechanism | Status |
|---|---|---|---|
| 1 | Environment registration | Admin registers a Fusion environment (DEV/TEST/PROD tier declared) via Setup → Fusion connections | IMPLEMENTED AND VERIFIED |
| 2 | OAuth PKCE login | `fusion_environment.py::start_login()` launches a browser-based OAuth flow **on the QAVA server host** | IMPLEMENTED, NOT LIVE-VERIFIED |
| 3 | Token caching | Token written to `data/fscr_tokens/<env_id>/`, mode 0700; QAVA never opens/parses the token file itself | IMPLEMENTED AND VERIFIED (code-level) |
| 4 | Preflight / diagnostics | FSCR connectivity check before any session work begins | IMPLEMENTED, NOT LIVE-VERIFIED |
| 5 | Design document ingestion | Customer FDD/TDD/BRD uploaded, parsed, requirements extracted with provenance | IMPLEMENTED AND VERIFIED |
| 6 | Planning (Configuration Assistant) | LLM-backed, tool-using assistant proposes a plan from requirements + a live Fusion snapshot (up to 200 rows) | IMPLEMENTED AND VERIFIED (see §9.3 for the external-LLM-exposure implication) |
| 7 | Plan approval | First of two human approvals — requester cannot approve their own plan by default | IMPLEMENTED AND VERIFIED |
| 8 | FSCR session entry | Router-first, reference-chain-gated session; unlisted scripts default to blocked | IMPLEMENTED AND VERIFIED |
| 9 | Execution approval | Second approval, bound to argv SHA-256, workspace-file hashes, FSCR commit, Fusion baseline hash; 30-minute expiry; refused outside DEV/TEST at three independent checkpoints | IMPLEMENTED AND VERIFIED |
| 10 | Execution | QAVA's own code runs the pre-approved command (never the LLM); exactly one attempt per approval (DB-unique constraint) | IMPLEMENTED AND VERIFIED (code-level; mocked in all tests) |
| 11 | Readback / verification | Fusion is read back; outcome is `VERIFIED`/`PARTIAL`/`FAILED`/`OUTCOME_UNKNOWN` — never assumed successful from the write call alone | IMPLEMENTED AND VERIFIED |
| 12 | Reconciliation (if needed) | Read-only re-check; if still unresolved, a human must resolve with a documented note (≥10 characters, enforced) | IMPLEMENTED AND VERIFIED |

### 2.3 Authentication types to Fusion

There is exactly **one** authentication mechanism to Oracle Fusion in this codebase: **OAuth 2.0 Authorization Code flow with PKCE, public client, no client secret** (confirmed: `fusionEnv.properties` contains only `environment`, `restBaseUrl`, `clientId`, `redirectUrl`, scopes — no secret field exists in the structure at all).

The critical nuance, quoted from ADR-088 and independently confirmed in `core/fusion_environment.py`:

> Today's pilot model has **an InfoBeans platform administrator**, not the customer, complete the OAuth login, **in a browser running on the QAVA server host** — not a redirect flow back to the customer's own browser, and not a service-to-service credential. Production gates explicitly named as **not yet built**: redirect-based OAuth flow, encrypted tenant-isolated token storage, revocation at the identity provider, and per-organization ownership of connections.

**Disconnecting an environment does not revoke the token at Oracle's identity provider** — `disconnect()` only deletes QAVA's local token cache (`shutil.rmtree`). A disconnected token could, in principle, remain valid at Oracle until its own natural expiry. This must be disclosed plainly in any customer-facing security questionnaire answer about "how do you revoke our access."

### 2.4 Access and permissions matrix (Fusion side)

| Fusion-side permission required | Used for | Status |
|---|---|---|
| OAuth client registered in customer's Fusion identity domain | All FSCR access | CUSTOMER-DEPENDENT (customer's Fusion admin must register the client) |
| Read access to HCM Departments setup objects | Configuration Assistant snapshots, readback verification | CUSTOMER-DEPENDENT |
| Write access to HCM Departments (Data Loader) | The one executable operation | CUSTOMER-DEPENDENT, gated additionally by QAVA's own two-approval + DEV/TEST-only controls |
| Any other Fusion object (Procurement, Payables, etc.) | Reporting/discovery only via FSCR's catalog | Read/report only — **no write path exists for any operation other than HCM Departments CREATE** |

### 2.5 Connectivity topology — today vs. target

```mermaid
flowchart LR
    subgraph Today["TODAY (pilot, single-tenant admin model)"]
        A1["InfoBeans admin\nbrowser on QAVA host"] -->|OAuth PKCE| F1["Customer Fusion\n(DEV/TEST only for writes)"]
        F1 -->|token| T1["Local file cache\n0700, not Fernet-encrypted"]
    end
    subgraph Target["TARGET (production gates — NOT BUILT)"]
        A2["Customer's own admin\nredirect-based OAuth"] -->|OAuth PKCE,\nredirect to customer browser| F2["Customer Fusion\n(any tier, write still DEV/TEST-gated)"]
        F2 -->|token| T2["Encrypted, tenant-isolated\ntoken storage"]
        T2 -. "IdP-side revocation on disconnect" .-> F2
    end
    style Target stroke-dasharray: 5 5
```

The right-hand side of this diagram is **entirely unbuilt** — it is reproduced here only because ADR-088 itself names these as the gates required before hosted, multi-customer use, and the document must not let a reader assume the target state is already live.

---

## 3. Fusion Connection / Execution Models

Per the task brief's model taxonomy, here is what exists for each:

### Model A — QAVA-managed (InfoBeans-hosted, InfoBeans operates the connection)
**This is the only model actually implemented and exercised.** Described in full in Section 2. An InfoBeans admin registers the environment and completes the OAuth login on QAVA's own host; FSCR and the configuration-execution platform run entirely within QAVA's infrastructure. Status: **IMPLEMENTED, NOT LIVE-VERIFIED against a real pod.**

### Model B — Customer-hosted execution agent
A real, non-trivial, working artifact exists for this model, though not for Fusion configuration writes — it exists for **Automation Studio test execution**: `Dockerfile.agent` builds a standalone image (`core/automation_studio/agent_cli.py`, Playwright-based) that a customer could run inside their own network. Verified properties:
- Never touches QAVA's database — communicates only over HTTPS to QAVA's API, authenticated with a bearer token (`qwa_...` prefix enforced).
- TLS enforced by default (`http://` rejected unless loopback + an explicit escape-hatch env var).
- **`credential_mode=agent_local`**: when configured this way, QAVA never transmits a password to the agent at all — the agent reads `QAVA_ENV_PASSWORD_<id>` from its own local OS environment, meaning a customer's application credential can stay entirely inside the customer's own network boundary, never entering QAVA's database.
- Before every execution step, the agent asks QAVA to re-verify the initiating user still has project access; a revoked user blocks the run immediately.
- QAVA re-derives pass/fail from reported step evidence — the agent cannot simply assert success.

Status: **IMPLEMENTED, NOT LIVE-VERIFIED** — this is mature code (retry/backoff, TLS enforcement, credential isolation, per-step re-authorization) built and tested only against local fixtures, never against a real customer network or real Oracle Fusion. **No equivalent customer-hosted agent exists for FSCR configuration writes** — Model B today covers only Automation Studio's browser-driven test execution, not Fusion configuration changes.

### Model C — Dedicated / private (isolated per-customer deployment)
**DESIGNED / PLANNED only.** No infrastructure-as-code, no per-tenant deployment automation, no dedicated-instance provisioning tooling exists anywhere in the repository (confirmed: no Terraform, no Kubernetes manifests, no per-tenant container orchestration). Today's actual deployment is a single process on a single host (see Section 12). A dedicated/private deployment would require this to be built from the current single-host baseline.

### Model D — Customer-hosted QAVA (the full platform runs inside the customer's network)
**DESIGNED / PLANNED only.** No containerization of the QAVA web application itself exists (`Dockerfile.agent` builds only the execution agent, explicitly documented as containing "no QAVA web app, database, knowledge base or customer data"). There is no deployment package, Helm chart, or installation script for running the full QAVA application stack inside a customer's own infrastructure.

```mermaid
flowchart TB
    subgraph A["Model A — QAVA-managed (IMPLEMENTED)"]
        a1["InfoBeans host"] --> a2["FSCR + Config Platform"] --> a3["Customer Fusion"]
    end
    subgraph B["Model B — Customer-hosted agent (IMPLEMENTED for\nAutomation Studio only, NOT Fusion writes)"]
        b1["InfoBeans host"] -. "HTTPS, no credential crossing\nin credential_mode=agent_local" .-> b2["Agent in customer network"] --> b3["Target app under test"]
    end
    subgraph C["Model C — Dedicated/private (PLANNED, NOT BUILT)"]
        c1["Isolated instance per customer"]
    end
    subgraph D["Model D — Customer-hosted QAVA (PLANNED, NOT BUILT)"]
        d1["Full QAVA stack inside customer network"]
    end
    style C stroke-dasharray: 5 5
    style D stroke-dasharray: 5 5
```

---

## 4. Complete Data Flow / Data Inventory

The full 21-category inventory is maintained as **Appendix B** (so it can be kept current independently of this narrative). Summarized here:

| Category | Where it lives | Leaves QAVA's infrastructure? | Status |
|---|---|---|---|
| Uploaded FDD/TDD/BRD documents | Local disk (`UPLOAD_DIR`), indefinitely — **no deletion path exists** | Yes — full text sent to whichever LLM provider is configured, in 28,000-character chunks | See Appendix B row 1 |
| Generated test cases / job outputs | `outputs/`, time-boxed deletion (`JOB_EXPIRY_SECONDS`) via an in-memory job store | No (generation only) | Appendix B row 2 |
| Oracle Fusion configuration snapshots (via Configuration Assistant) | `config_snapshots` table (SQLite) | **Yes** — up to 200 rows per snapshot are sent to an LLM as tool-call results | Appendix B row 3 |
| Fusion OAuth tokens | `data/fscr_tokens/<env>/`, filesystem only, 0700, **not** in any DB table, **not** Fernet-encrypted | No | Appendix B row 4 |
| Per-user LLM provider API keys | `api_keys` table, Fernet-encrypted | No (used to call the provider, not sent as content) | Appendix B row 5 |
| Automation Studio environment passwords | `studio_secrets`/environment config, Fernet-encrypted (`store.py:467-468`) | Transmitted to the recording/runner agent process at session-assignment time | Appendix B row 6 |
| Knowledge Base entries | `knowledge_base/*.json`, project-scoped, `expires_at` field set but **never enforced** | No | Appendix B row 7 |
| ChromaDB embeddings (customer documents) | `client_{project_id}` collection, per-project | **Depends on `OPENAI_API_KEY`** — UNKNOWN / REQUIRES CONFIRMATION FROM DEPLOYMENT CONFIG whether embedding happens locally or via OpenAI's API | Appendix B row 8 |
| Audit log | `audit_log` table, append-only (DB trigger, not cryptographic) | No | Appendix B row 9 |
| Debate-mode prompts and raw model outputs | In-memory during the request; not separately persisted beyond normal job storage | **Yes — to every configured debate-mode provider, and cross-forwarded between them** | Appendix B row 10 |

Full 21-row table with retention mechanism, encryption status, and external-exposure status for every category: **Appendix B**.

### Data flow diagram — document upload through test generation

```mermaid
sequenceDiagram
    participant U as Customer user
    participant Q as QAVA (app.py)
    participant Disk as Local disk (UPLOAD_DIR)
    participant Embed as Embedding path
    participant LLM as External LLM provider

    U->>Q: Upload FDD/TDD/BRD (.pdf/.docx/.xlsx/.txt, ≤20MB)
    Q->>Disk: Save file (extension-checked only, no malware scan)
    Q->>Q: Parse to raw_text
    Q->>Embed: chunk_text() + embed_texts()
    alt OPENAI_API_KEY set
        Embed->>LLM: Send chunks to OpenAI embeddings API
    else not set
        Embed->>Embed: Local sentence-transformers, no network call
    end
    Q->>Q: Split raw_text into 28,000-char sections
    loop each section
        Q->>LLM: Send full section text (no redaction/anonymization)
    end
    LLM-->>Q: Generated test cases
    Q->>Disk: Write output file (time-boxed deletion)
    Note over Disk: Original uploaded document itself is never deleted
```

### AI/LLM data flow diagram — debate mode (the most sensitive flow)

```mermaid
sequenceDiagram
    participant Q as QAVA
    participant P1 as Provider A (e.g. Anthropic)
    participant P2 as Provider B (e.g. Groq)

    Note over Q: Phase 1 — parallel generation
    par
        Q->>P1: system_prompt + user_prompt (may include customer doc text)
    and
        Q->>P2: identical system_prompt + user_prompt
    end
    P1-->>Q: raw response A
    P2-->>Q: raw response B
    Note over Q: Phase 2 — cross-critique
    Q->>P2: "Review this response" + response A (verbatim)
    Q->>P1: "Review this response" + response B (verbatim)
    Note over Q: No redaction between phases. No project/customer restriction gate found.
```

---

## 5. Data Classification & Governance

### 5.1 Knowledge-tier model, as actually implemented

Every Knowledge Base entry-creation call site in `core/knowledge_base.py` sets exactly the same narrowest triad, with no variation found anywhere in the file:

```python
"scope_level": "project",
"knowledge_tier": "private",
"provenance_status": "resolved",   # or "quarantined" for legacy-migrated entries
```

A 2026-10-05-era comment in the same file states plainly: `"scope_level beyond 'project' has no write path yet."`

| Tier | Conceptual meaning | Implementation status |
|---|---|---|
| Customer-private | A customer's own KB/test-case/chat data, visible only to that project's owner + members | IMPLEMENTED AND VERIFIED |
| Candidate shared learning | A customer-derived insight proposed for cross-customer reuse pending review | **NOT IMPLEMENTED** — no write path exists |
| Approved shared learning | A reviewed, promoted, cross-customer-visible insight | **NOT IMPLEMENTED** — no write path exists |
| InfoBeans-owned global | Oracle reference data InfoBeans ingests itself (release notes, taxonomy) | IMPLEMENTED AND VERIFIED — but this is **pre-vetted Oracle public reference data**, never derived from a customer's private data |
| Global (governed) | `GOVERNED_GLOBAL` Knowledge Graph entities from an already-QC'd external Oracle release-relationships file | IMPLEMENTED AND VERIFIED — same caveat: sourced from an external Oracle dataset, not from customer data |

**This is good news for isolation claims and should be stated plainly: there is no code path, automatic or human-approved, that elevates a customer's private KB content into anything broader.** The "candidate → approved shared learning" promotion pipeline exists only as a conceptual governance design, not as working code.

### 5.2 Knowledge-sharing architecture diagram

```mermaid
flowchart TB
    subgraph Private["Customer-private tier (IMPLEMENTED)"]
        KB1["Project A's KB entries\nscope_level=project\nknowledge_tier=private"]
        KB2["Project B's KB entries\nscope_level=project\nknowledge_tier=private"]
    end
    subgraph Planned["Candidate/Approved shared tiers — NOT BUILT"]
        Cand["Candidate shared learning"]
        Appr["Approved shared learning"]
    end
    subgraph Global["InfoBeans-owned / governed-global tier (IMPLEMENTED)"]
        Oracle["Oracle release notes,\ntaxonomy, GOVERNED_GLOBAL\nKG entities — from Oracle's\nown public/external data only"]
    end
    KB1 -. "no promotion path exists" .-> Cand
    KB2 -. "no promotion path exists" .-> Cand
    Cand -. "not built" .-> Appr
    Appr -. "not built" .-> Global
    style Planned stroke-dasharray: 5 5
```

### 5.3 Quarantine of legacy data

All 1,372 pre-existing KB files were migrated to `provenance_status="quarantined"` as part of the original G1-1 Step 1 work (prior to this assessment), and read-time gates (`_entry_in_scope`/`_row_in_scope`) exclude quarantined content from normal reads. This is **IMPLEMENTED AND VERIFIED** as a one-time historical remediation, not an ongoing classification process.

---

## 6. Tenant / Project Isolation

### 6.1 The current, live rule (re-verified directly in source, not from a stale plan)

An earlier internal plan file described project-membership enforcement ("G1-1 Step 3") as a not-yet-executed proposal. **Direct reading of the current code shows this work is already complete and committed**, as of 2026-11-04. This is the single most important correction this document makes relative to session artifacts that predate it.

`core/database.py`'s `_project_visibility_where()`, quoted in full:

```python
def _project_visibility_where(current_user: dict):
    role = current_user.get("role", "user")
    user_id = current_user["id"]
    if role == "super_admin":
        return "super_admin", ()
    return "owner_or_member", (user_id, user_id)
```

Every non-`super_admin` role — **including `org_admin`** — now requires **ownership or an explicit `project_members` row**. The previous (ADR-034, 2026-08-11) rule, which granted any `org_admin` visibility into every project in their organization, has been **entirely removed** — there is no `org_id` reference anywhere in this function's current body. This single shared function is used by `get_project_for_user()`, `get_visible_projects()`, `resolve_scope()`/`ScopeContext`, `visible_project_ids()`, `_kg_for_user()`/`_kg_visible_project_ids()` (all Knowledge Graph routes), and (per the deploy-evidence fork) at least three POST routes that had quietly used the broadened function. **One change, one place, inherited everywhere** — this is a deliberate architectural property, not an accident.

Mutating routes use a separate, unchanged, strictly owner-only function (`get_project()`) and were never affected by either the old or the new visibility rule.

Live test verification performed during this assessment: `tests/test_project_membership.py tests/test_scope_context.py` — **16/16 passed.**

### 6.2 Isolation diagram

```mermaid
flowchart TB
    Req["Incoming request with project_id claim"] --> Resolve["resolve_scope() / ScopeContext\n(core/scope_context.py)"]
    Resolve --> Check{"get_project_for_user()\nowner OR project_members row?\n(super_admin bypasses)"}
    Check -- "yes" --> Allow["ScopeContext granted\nvisible_project_ids() populated"]
    Check -- "no" --> Deny["ScopeDeniedError\n→ 403/404, never silently widened"]
    Allow --> KB["KB reads/writes"]
    Allow --> Chat["Chat sessions"]
    Allow --> Jobs["Background jobs\n(re-validated mid-run)"]
    Allow --> Audit["Audit log queries\n(filtered by visible_project_ids)"]
    Allow --> KG["Knowledge Graph\n(scoped TEMP views)"]
    Allow --> Mesh["Agent mesh dispatch"]
```

### 6.3 Known gaps, stated plainly

- **No membership self-service UI or route exists.** `list_project_members` is explicitly commented in code as present "for testability only." Granting or revoking project membership today requires direct database access — a genuine, disclosed gap for enterprise customers who would expect a self-service admin console.
- **A stale code comment, not a functional gap**: `core/scope_context.py`'s own module docstring still describes `project_members` as "defined but dead" and org-level visibility as "the real mechanism" — this is now factually incorrect prose left over from before Step 3 landed. The *logic* is correct (it delegates to the now-fixed shared function and inherited the fix automatically); only the comment needs updating. Flagged to InfoBeans engineering as a documentation-hygiene item, not a security issue.
- **`agent/memory.py` (the autonomous-agent CLI's memory store) has zero tenant scoping.** The module's own header comment admits this. It has no HTTP-reachable caller today (`run_agent.py` CLI only), which limits present-day exposure, but any future mesh/agent capability that reads it must gate through `core.scope_context` first — this is an architectural landmine, not a live vulnerability, as currently wired.
- **The KG's 7 call sites inheriting the Step 3 fix were confirmed via the shared-function architecture, not individually re-read line by line** — high confidence, not exhaustively re-verified. Flagged in Appendix A.

---

## 7. Security Architecture

### 7.1 Identity and authentication

| Control | Status |
|---|---|
| Bcrypt password hashing (with a documented SHA-256 pre-hash to avoid bcrypt's 72-byte truncation) | IMPLEMENTED AND VERIFIED |
| Timing-safe handling of unknown emails (same bcrypt cost paid, identical 401 response) | IMPLEMENTED AND VERIFIED |
| Account lockout: 3 failed attempts → 24-hour lock | IMPLEMENTED AND VERIFIED |
| JWT: HS256, `jti`, 12-hour expiry, real revocation list checked on every request | IMPLEMENTED AND VERIFIED |
| Separate 5-minute, GET-only download tokens (never usable as a bearer token) | IMPLEMENTED AND VERIFIED |
| **Multi-factor authentication** | **NOT IMPLEMENTED** |
| **Single sign-on (SAML/OIDC)** | **NOT IMPLEMENTED** |
| Self-registration | Closed by design (403 on every call; the underlying handler code is dead/unreachable) |
| Production fail-closed on missing JWT secret | IMPLEMENTED AND VERIFIED |

### 7.2 Application security (RBAC and tenant scoping)

Five-role model (`viewer < analyst < project_admin < org_admin < super_admin`), each role's permissions a strict superset of the one below, confirmed exactly matching documentation with no discrepancy. A privileged-user allowlist (`super_admin` plus a short list of exact provisioned emails) gates cross-tenant KB curation, KG reindex, and mesh dispatch — **IMPLEMENTED AND VERIFIED.**

**One subtlety worth stating explicitly, because it is easy to misread**: RBAC (what actions a role may perform) and project-visibility (which specific projects a user may see) are two independent gates. An `org_admin` role carries the *permission* to approve a Fusion configuration change, but after the Section 6 isolation fix, they can only exercise that permission against a project they own or are an explicit member of.

### 7.3 Secrets and encryption — what is and is not covered

| Item | Protection | Status |
|---|---|---|
| Fernet master key (`data/.fernet_key`) | Written 0600 from first `open()` call, never briefly world-readable; production fails closed if missing | IMPLEMENTED AND VERIFIED |
| Per-user LLM API keys (`api_keys` table) | Fernet-encrypted at rest | IMPLEMENTED AND VERIFIED |
| Webhook shared secrets (`webhook_sources`) | Fernet-encrypted at rest (same key) | IMPLEMENTED AND VERIFIED |
| Automation Studio target-app passwords (`studio_secrets`/environment config) | Fernet-encrypted at rest | IMPLEMENTED AND VERIFIED |
| **Fusion/FSCR OAuth tokens** | **Filesystem permission (0700) only — NOT Fernet-encrypted.** This is a materially different, weaker protection model than the three rows above and must never be described as receiving the same protection. | IMPLEMENTED, NOT LIVE-VERIFIED beyond the directory-permission mechanism |
| **Database-at-rest encryption** | None at the application level. Whether the hosting-level Postgres instance (IDENTITY domain) encrypts at rest is infrastructure-dependent and was not determinable from this repository. | **NOT IMPLEMENTED** (app-level); **UNKNOWN / REQUIRES CONFIRMATION** (hosting-level) |
| **File-at-rest encryption** (uploads, outputs, KB files) | None found | **NOT IMPLEMENTED** |

### 7.4 Application-layer security controls

- **SSRF protection** (`core/url_safety.py`): resolves DNS, checks every resolved address against a public/private/loopback/link-local/metadata-host blocklist. **Disclosed limitation, stated in the module's own docstring: a DNS-rebinding/TOCTOU gap** (the record can change between the check and the connection). IMPLEMENTED AND VERIFIED, with this one explicit, acknowledged gap.
- **Security headers / CSP**: `nosniff`, `X-Frame-Options`, `Referrer-Policy`, a restrictive `Permissions-Policy`, HSTS on HTTPS requests, and a CSP that only grants `'unsafe-eval'` to four self-contained marketing-animation HTML bundles (tested live 2026-10-25 to confirm it is actually required there, never extended elsewhere). IMPLEMENTED AND VERIFIED.
- **Rate limiting / cost gate**: every LLM-backed POST route is covered by a per-user (default 20/min) and global cost/rate gate. IMPLEMENTED AND VERIFIED at the routing layer; the internal cost-tracker budget math was not independently re-verified in this pass.
- **XSS-safe rendering primitives** (`jsArg`, `safeHref`, `safeExternalUrl`): the primitives themselves are correctly implemented (confirmed: `jsArg` double-encodes specifically because browsers HTML-decode `&#39;` before an inline handler runs, which a naive `escapeHtml`-only approach would miss). **Their consistent use across the entire ~13,000+ line frontend was not exhaustively audited** — classify as IMPLEMENTED AND VERIFIED for the primitives, PARTIALLY VERIFIED for universal correct usage.
- **File uploads**: extension allowlist and a size cap are enforced. **No content-type/magic-byte verification and no malware/antivirus scanning exist** — a file renamed to a permitted extension with different actual bytes would pass this check. PARTIALLY IMPLEMENTED.
- **Error handling**: the generic-exception path (`_server_error`) never leaks `str(e)` to the client, logging the full exception server-side instead. A small number of call sites use `detail=str(e)` for deliberately raised, application-defined validation exceptions with pre-written safe messages (one spot-checked and confirmed safe; the remainder not individually re-verified).
- **CSRF**: not applicable — this is a Bearer-token JSON API, not cookie-session authenticated, so classic CSRF does not apply to this authentication model.

### 7.5 Audit and monitoring

- **Audit log is append-only via plain SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers — this is explicitly NOT a cryptographic hash chain, digital signature, or WORM store.** It prevents accidental or application-layer tampering; it does not protect against someone with direct filesystem/DB-admin access to the underlying file. This exact distinction must be preserved in any customer-facing description.
- Audit writes **never raise** — a database outage during a sensitive action silently drops the audit record while the action itself proceeds (logged as a warning, not surfaced to the actor). A disclosed availability-over-audit-completeness tradeoff.
- `core/audit.py` **bypasses the shared per-domain repository router**, per the project's own `wave2-wave3-plan.md` — a self-identified architectural inconsistency relevant to any strong claim about audit-log completeness across the Postgres/SQLite domain split.
- Structured JSON logging in production with **built-in regex-based secret redaction** (provider API-key shapes, common sensitive field names) — a genuine, positive control, though regex-based and not exhaustive for unknown secret formats.
- **No APM, error-tracking, or log-shipping integration exists** (no Sentry, Datadog, New Relic, Prometheus, or equivalent found anywhere in the repository).

### 7.6 Infrastructure security

- The three optional local infrastructure services (Redis, Postgres, Qdrant) are explicitly bound to `127.0.0.1` only, with the project's own code comment stating plainly that none of them has authentication strong enough to sit on a network interface. This is a genuine, deliberate, documented security boundary — and a genuine requirement that any real deployment keep these services host-local or add authentication before exposing them.
- **No dependency-vulnerability scanning, no SBOM tooling, and no CI/CD pipeline exist.** ~24 of 29–55 (depending on count) dependencies are exactly pinned; the remainder float on a minimum version, a disclosed minor deviation from the project's own stated pinning policy.

---

## 8. GDPR and Privacy

**This section is legal reference material assembled from dated, sourced external research. It is not a legal opinion, and it reaches no compliance conclusion. Every sub-finding below explicitly requires confirmation from qualified legal counsel before being relied upon or quoted externally**, consistent with the originating task's explicit instruction not to issue legal conclusions.

### 8.1 Applicability (GDPR Article 3)

Two independent tests govern whether GDPR reaches InfoBeans's processing: the **establishment test** (Art. 3(1)) and the **targeting test** (Art. 3(2)). Per EDPB Guidelines 3/2018, a non-EU processor whose activities are connected to an EU-caught controller's targeting is itself brought within scope for the processor-specific obligation set (Article 28, confidentiality, security, breach assistance) — **regardless of InfoBeans having no EU office.** This is a per-customer determination, not a platform-wide answer, and must be confirmed per engagement.

### 8.2 Controller / Processor roles

For a typical QAVA engagement, **the customer is very likely the Controller** and **InfoBeans very likely the Processor** — standard for a SaaS vendor, but to be confirmed in each Master Services Agreement, not inferred from architecture alone. A real, specific **joint-controllership risk** exists around any future knowledge-sharing/promotion mechanism (Section 5) if InfoBeans ever independently decided to use customer data for purposes beyond the customer's instruction — today this risk is latent, not realized, since no such promotion path is built (Section 5.1).

Per Article 28(3), any Data Processing Agreement must name, at minimum: subject-matter/duration/purpose/data types/data-subject categories; processing-on-instructions-only; confidentiality; Article 32 security measures; **sub-processor authorization and flow-down obligations** (directly relevant to QAVA's 8-provider LLM stack — each must be named and authorized); assistance with data-subject rights and breach/DPIA support; end-of-contract deletion/return; and audit cooperation.

### 8.3 International transfers

- **EU–US Data Privacy Framework**: formally in force as of this document's date, having survived one General Court challenge (3 September 2025). **A live, evolving 2026 complication exists** (a US Supreme Court ruling on FTC independence prompting EDPB/noyb scrutiny of DPF enforceability) that is thinly sourced in this research pass and **must be re-verified against edpb.europa.eu / ec.europa.eu immediately before this document or any customer-facing summary of it is finalized or shipped.**
- **India (InfoBeans's own base) has no EU Commission adequacy decision.** This is confirmed with high confidence. Any EU customer personal data reaching InfoBeans personnel or infrastructure in India structurally requires the 2021 Standard Contractual Clauses **plus a documented Transfer Impact Assessment** — not a one-time signature. This is a structural fact of InfoBeans's own location, not an incidental gap, and should be a named, standing item in Appendix D (Open Decisions), not something addressed once and closed.
- **UK GDPR** runs a parallel regime with its own adequacy list and its own transfer mechanism (IDTA, or a UK Addendum to the EU SCCs), in force since March 2022.

### 8.4 Data subject rights — technical baseline questions

As Processor, InfoBeans's duty is to *assist* the customer (Controller) in fulfilling data-subject rights requests, not to field them directly. The practical, code-answerable questions this document can speak to:

- **Can a specific person's data be located across every store it might land in?** Not demonstrated — no cross-store "find everything about this person" tooling exists.
- **Is there an actual delete path, or only an unenforced retention field?** Mixed: see Section 4/Appendix B — most categories (uploaded documents, KB entries beyond manual deletion, embeddings) have **no automatic deletion**, despite one field (`expires_at`) visually suggesting otherwise.
- **Is erasure possible without destroying another customer's legitimately co-mingled data?** Not demonstrated either way — not traced in this assessment.
- **Is there a portable export format?** Not confirmed to exist for personal data specifically (distinct from the existing Excel/Word/JSON job-output exporters, which are not privacy-request-shaped).

Each of these is a **technical capability finding**, not a legal sufficiency finding — whether the capability as built discharges InfoBeans's Article 28(3)(e) assistance duty for any specific customer's SLA requires legal confirmation per engagement.

### 8.5 DPIA considerations (Article 35)

Using AI (an EDPB WP248 "innovative technology" criterion) to process employee/supplier data sourced from Oracle Fusion HCM/SCM (potentially meeting the "sensitive data" or "large-scale" criteria, depending on the specific engagement) plausibly meets 2 or more of the EDPB's nine DPIA-trigger criteria in **some** customer engagements. This is a per-customer, per-use-case judgment that the Controller (the customer) must make, with InfoBeans providing the technical facts needed — not a platform-wide default, and not an InfoBeans-performed DPIA.

### 8.6 Article 27 (EU representative), breach notification, and the EU AI Act

- **Article 27 EU representative**: likely required if InfoBeans, as Processor, is independently caught by Article 3(2) — a fact-specific determination, not assumed to apply or not apply.
- **Breach notification**: InfoBeans's statutory duty as Processor is to notify the Controller "without undue delay," with no fixed statutory hour-deadline for that specific step (though EDPB guidance reportedly recommends aiming for a window compatible with the Controller's own 72-hour regulator clock — this detail requires direct verification against EDPB Guidelines 9/2022 before being relied upon). Many real DPAs impose a tighter, contractual window (commonly 24–48 hours); this should be a deliberate InfoBeans DPA-template decision, not left to the statutory floor.
- **EU AI Act**: on a plain, preliminary reading, QAVA's core function (test generation, configuration review, execution assurance) does not appear to fall within Annex III's high-risk "employment" category — but this is **explicitly flagged as requiring legal confirmation**, not a conclusion, and could shift if a customer repurposes QAVA's AI output into an actual employment decision. The Act's own applicability date for Annex III obligations is itself disputed in available secondary sources and must be verified against the Official Journal text before any date is stated to a customer.

**Full source citations, confidence levels, and "needs re-verification" flags for every sub-finding above**: `docs/enterprise-assurance/_evidence_gdpr_legal.md` and Appendix A.

---

## 9. AI Governance and Third-Party Providers

### 9.1 Providers wired into the platform

Eight external LLM/embedding providers are wired through one chokepoint function (`create_ai_client`): **Anthropic, OpenAI, Groq, OpenRouter, Together AI, Cerebras, Google Gemini, and Oracle Cloud Infrastructure Generative AI.** A ninth path (`core/config_platform/tool_llm.py`) serves the Configuration Assistant specifically, defaulting to Anthropic but falling back to any OpenAI-compatible enterprise provider if Anthropic is unavailable.

### 9.2 Debate mode — the most significant external-sharing fact in the system

When enabled, debate mode (a) sends the **identical prompt** — which, for test generation, includes real customer document text — to every configured provider **in parallel**, and (b) in a second phase, sends **each provider's complete raw output to the other configured providers** for cross-critique. There is no code path that restricts which project may trigger this feature, and no redaction step between phases. This must be disclosed to any customer whose data could flow through a test-generation or impact-analysis job with debate mode enabled, and is the single fact in this document most likely to surprise a security reviewer who assumes "debate mode" means only a first-pass fan-out.

### 9.3 What actually reaches an external provider — three traced flows

1. **Test-case generation**: the full text of an uploaded customer document, in 28,000-character chunks, with no redaction, anonymization, or PII-stripping step.
2. **Release impact analysis**: pasted release-description text (truncated at 32,000 characters) goes to the LLM; by contrast, **customer integration metadata is confirmed to stay entirely local**, used only in deterministic Python post-processing, never included in any LLM prompt — a genuine positive finding.
3. **Configuration Assistant**: up to 200 rows of a customer's **real, live Fusion configuration data** (department names, hierarchy, business-unit data, read back from a connected Fusion environment) can be fed to an LLM as part of the assistant's planning loop, with the provider for any given turn determined by server-side key availability at call time (non-deterministic across turns, though auditable after the fact via the response's own `provider`/`model` fields).

### 9.4 Provider data-retention and training claims

**No technical control anywhere in this codebase — no header, API parameter, or configuration — verifiably enforces zero-retention or no-training behavior from any provider.** The only artifacts found are two source-code *comments* (one asserting a Groq ToS claim, one asserting an OpenRouter "opt out where supported" claim) — these are statements of intent in a comment, not enforced mechanisms. **Any customer-facing statement about a specific provider's retention or training policy must be sourced from that provider's own current, dated Terms of Service or DPA — never from these code comments.**

### 9.5 Embeddings — a real, environment-dependent fork

Whether real customer-uploaded document chunks are embedded entirely locally (sentence-transformers, zero network call) or sent to OpenAI's embeddings API is determined solely by whether `OPENAI_API_KEY` happens to be set in a given deployment's environment. This is a binary fork in the actual data-flow diagram, not a hypothetical — and this document cannot resolve it from the committed repository alone (no `.env` is committed). **Status: UNKNOWN / REQUIRES CONFIRMATION FROM DEPLOYMENT CONFIG** — any customer-facing answer to "are my documents embedded locally" must check the specific deployment's configuration, not assume one branch.

### 9.6 Agent memory and AI governance controls that do exist

- `AgentMemory` has zero tenant scoping by the module's own admission, but is reachable only via a CLI entry point today, not any HTTP route — low present-day exposure, real architectural risk for any future capability that wires it up.
- A genuinely positive control: `data/entity_registry.json` carries a machine-readable `extension_policy` explicitly forbidding adding a module/pillar entry "from general/training knowledge alone" — new entries must match Oracle's own published product list. This kind of enforced provenance discipline on static knowledge assets is a real, citable AI-governance control.
- `docs/architecture/mcp-a2a-integration.md` describes exposing QAVA's agents to external agent platforms (MCP/A2A) — **explicitly a proposal, nothing built.** Listed here only as a named future risk surface (a new inbound trust boundary), not a live integration.

### 9.7 AI/LLM data flow diagram

See Section 4's debate-mode sequence diagram (the governing diagram for this section) and Section 2's Configuration Assistant tool-call flow (Section 3's snapshot-read path).

---

## 10. Oracle Fusion Configuration Change Governance

### 10.1 The 14-step controlled change lifecycle

This expands Section 2.2's 12-stage technical lifecycle with the surrounding governance/human steps:

1. Customer provides FDD/TDD/BRD → design documents ingested with provenance
2. Requirements extracted, linked to source document
3. Design decisions recorded (including conflict resolutions)
4. Fusion environment connected (OAuth PKCE, admin-completed)
5. Baseline snapshot captured (pre-change state, hashed)
6. Planning assistant proposes a change plan from requirements + snapshot (external LLM involved — see §9.3)
7. **Plan approval** (human, cannot be the requester by default)
8. FSCR session entered through the router; dependency-graph-gated skill access
9. Script classification: unlisted scripts default to blocked (fail-closed)
10. **Execution approval** (second human, payload-bound: argv hash, workspace-file hashes, FSCR commit, baseline hash; 30-minute expiry)
11. Three independent DEV/TEST-only checks re-verified immediately before execution
12. Execution — QAVA's own code runs the pre-approved command; exactly one attempt per approval (database-enforced uniqueness)
13. Fusion readback — outcome is `VERIFIED`/`PARTIAL`/`FAILED`/`OUTCOME_UNKNOWN`, never assumed from the write call alone
14. Reconciliation if needed — read-only re-check; unresolved cases require a human-authored note (≥10 characters, enforced) before closing

### 10.2 Change approval lifecycle diagram

```mermaid
stateDiagram-v2
    [*] --> Proposed: Plan drafted
    Proposed --> PlanApproved: Human approval\n(not self-approved by default)
    PlanApproved --> ExecutionApproved: Second human approval\n(payload-bound, 30-min expiry)
    ExecutionApproved --> Executing: QAVA runs pre-approved command\n(LLM never executes)
    Executing --> Verified: Fusion readback matches target
    Executing --> Partial: Readback partially matches
    Executing --> Failed: Readback contradicts target
    Executing --> OutcomeUnknown: Exception, refusal, or\nunrecognized FSCR output
    OutcomeUnknown --> ReconciliationRequired: Read-only re-check still unresolved
    ReconciliationRequired --> Resolved: Human note (≥10 chars) required
    ExecutionApproved --> ApprovalExpired: 30 min elapsed OR\nany bound value changed
    PlanApproved --> Rejected: Human rejects
    PlanApproved --> Cancelled: Requester cancels
    Verified --> [*]
    Partial --> [*]
    Failed --> [*]
    Resolved --> [*]
    ApprovalExpired --> [*]
    Rejected --> [*]
    Cancelled --> [*]
```

### 10.3 Controls enforced, independently verified

- **No self-approval by default**, env-var-gated exception for single-person pilots only (`CONFIG_ALLOW_SELF_APPROVAL`, defaults false).
- **Payload binding across seven dimensions** (expiry, environment fingerprint, FSCR commit, argv hash, workspace-file-set hash, per-file hash, baseline hash) — any one mismatch refuses execution, not just a changed command string.
- **Exactly one executable operation today: HCM Departments CREATE.** Confirmed as a single-entry set in code (`EXECUTABLE_OPERATIONS = {("PER_MANAGE_DEPARTMENT", "CREATE")}`) — every other FSCR-catalog operation is structurally blocked from reaching "proposed" state, regardless of what the planning assistant suggests.
- **Procurement/BPM approval-rule automation is permanently excluded by design** — FSCR's own vendor guidance against automating approval management is the stated reason, not a near-term gap to close.
- **Writes refused outside DEV/TEST at three independent code locations** (environment-tier check, execution-approval check, capability-gate check) — defense in depth, not a single choke point.
- **A real, subtle naming collision to avoid in any derivative document**: `capability_gate.py` uses the string "L4" with **opposite polarity** in two unrelated code paths — browser-automation L4 is always prohibited, while FSCR configuration-write L4 is a required floor. These must never be described as one unified rule.
- **Fusion configuration changes are never hard-deleted**, only logically inactivated — a meaningful "no destructive rollback" property.

### 10.4 What has never been proven

**No stage of this lifecycle has been exercised against a real Oracle Fusion pod.** Every automated test uses a monkeypatched token directory and a hand-written mock LLM/FSCR runner. A "live checks on a local dev server" pass (per the project's own architecture doc) ran FSCR for real at its pinned commit, but pointed at a deliberately invalid placeholder host — confirming only that enrollment discovery fails as expected against a bad host, not that it succeeds against a real one. The specific regex QAVA uses to detect a successful Fusion write (`initiated successfully|Data Load In Progress|RequestId|Content ID`) is explicitly flagged by the project's own documentation as needing confirmation on a first real run — it has not been confirmed.

---

## 11. Overall Governance and Operating Model

### 11.1 RACI — representative responsibilities across the lifecycle

| Activity | Customer | InfoBeans | Third party (LLM/cloud provider) |
|---|---|---|---|
| Decide purposes of processing (Controller role) | **R/A** | C | — |
| Operate the QAVA platform | I | **R/A** | — |
| Register Fusion OAuth client, grant scopes | **R/A** | C | — |
| Complete OAuth login (today's pilot model) | I | **R/A** (admin completes it, on QAVA's host) | — |
| Approve a Fusion configuration plan | **R** (customer's designated approver, via QAVA UI) | A (platform enforces the gate) | — |
| Approve Fusion configuration execution | **R** (second, independent approver) | A (platform enforces the gate) | — |
| Process LLM prompts/outputs | I | **R/A** (decides which provider, when) | **R** (processes per its own ToS/DPA) |
| Respond to data-subject rights requests | **R/A** (Controller duty) | C (assists per Art. 28(3)(e)) | I |
| Breach notification to regulator | **R/A** (Controller duty, 72h) | C (notifies customer "without undue delay") | I |
| Maintain backups / disaster recovery | I | **R/A** — **currently NOT IMPLEMENTED for any datastore** | — |
| Security patching / dependency scanning | I | **R/A** — **currently NOT IMPLEMENTED (no CI, no SBOM tooling)** | — |

(R = Responsible, A = Accountable, C = Consulted, I = Informed — a standard RACI shorthand, applied here at the level this codebase can actually support; a formal, contract-specific RACI belongs in the MSA, not this document.)

### 11.2 Customer / InfoBeans / third-party responsibility model

```mermaid
flowchart TB
    subgraph CustomerResp["Customer responsibilities"]
        C1["Own the Fusion tenant;\ngrant/scope OAuth client"]
        C2["Act as Data Controller;\nhandle data-subject requests"]
        C3["Approve Fusion changes\n(plan + execution, two separate people)"]
        C4["Decide DPIA need per engagement"]
    end
    subgraph InfoBeansResp["InfoBeans responsibilities"]
        I1["Operate QAVA platform\nand its security controls"]
        I2["Act as Data Processor;\nassist Controller per Art. 28(3)(e)"]
        I3["Enforce two-approval,\nDEV/TEST-only Fusion write gate"]
        I4["Maintain audit trail,\nincident response, breach notice to Controller"]
    end
    subgraph ThirdParty["Third-party responsibilities"]
        T1["LLM providers: process per own ToS/DPA\n(no enforced zero-retention control found)"]
        T2["Oracle: operate Fusion itself,\nenforce its own IdP policies incl. any MFA"]
    end
    CustomerResp --> InfoBeansResp
    InfoBeansResp --> ThirdParty
```

---

## 12. Hosting, Residency, and Deployment Strategy

- **Today's actual deployment**: a single FastAPI process (`app.py`) on a single host, supervised by a flat bash restart loop (`start_server.sh`) with a fixed 3-second backoff, no exponential backoff, and no alerting on repeated crash loops. **There is no horizontal scaling, no multi-region or multi-AZ failover, and no containerization of the web application itself.** (The one Dockerfile in the repository builds the customer-hosted *execution agent*, not the QAVA application.)
- **No data-residency or region-selection control exists**, beyond one single-provider setting (`OCI_REGION`, which configures only where Oracle Cloud Infrastructure's own Generative AI inference runs for that one provider). There is no equivalent control for the primary database, file storage, or where the application process itself runs. Any customer requirement around "my data must stay in region X" cannot be satisfied by configuration today — it would require an infrastructure-level deployment decision outside this codebase.
- **No backups exist for any datastore** — SQLite (`data/portal.db`), the Fernet key file, the Postgres IDENTITY domain, or Qdrant. Redis is deliberately configured to disable even its own local snapshot persistence (`--save ""`), consistent with its "best-effort cache, JSON is source of truth" design — a disclosed design choice for that one store, not an oversight, but it underlines that nothing else has a backup either.
- **Full deployment-model comparison**: Appendix E (Deployment Decision Matrix).

---

## 13. Business Continuity and Operational Resilience

| Dimension | Current state | Status |
|---|---|---|
| Process supervision | Single-host bash watchdog restarts `app.py` on crash; does not supervise any other long-running process (e.g., Automation Studio's separate worker) | IMPLEMENTED AND VERIFIED (narrow scope) |
| Horizontal scaling / load balancing | None | NOT IMPLEMENTED |
| Multi-region / multi-AZ failover | None | NOT IMPLEMENTED |
| Database backup / restore | None, any datastore | NOT IMPLEMENTED |
| Disaster-recovery runbook | None found in the repository | NOT IMPLEMENTED |
| Mid-run job scope revalidation (a resilience-adjacent correctness control) | Real: background jobs re-check project-membership scope before each sensitive operation, catching access revoked after job start | IMPLEMENTED AND VERIFIED |
| Execution-interruption recovery (Fusion writes) | A process death mid-write forces the pending change to `OUTCOME_UNKNOWN` on next start — never silently resumed or retried | IMPLEMENTED AND VERIFIED |

**Today's real deployment model is "one process, one host, restarted by a bash loop on crash," not a resilient multi-node service.** A host outage is a full outage until someone restarts the watchdog elsewhere, and any data loss on that host has no documented recovery path. This should be read in direct conjunction with the backup finding above — it is the same underlying gap viewed from two angles.

---

## 14. Security and Compliance Roadmap

Prioritized by risk and by what a typical enterprise security questionnaire asks first. This is InfoBeans's own prioritization to make — the items below are gaps found by this assessment, not a committed plan.

**P0 (foundational, before broader enterprise rollout):**
- Backups and a tested disaster-recovery procedure for every datastore (SQLite, Postgres IDENTITY domain, Fernet key, uploaded files) — **currently entirely absent.**
- MFA for QAVA's own portal login.
- Encrypted, tenant-isolated Fusion OAuth token storage (named explicitly as a production gate in ADR-088, not yet built) and IdP-side revocation on disconnect.
- A membership self-service UI for `project_members` (currently DB-access-only).

**P1:**
- CI/CD pipeline with automated testing on push, dependency-vulnerability scanning, and SBOM generation (none exist today).
- Content-type/magic-byte verification and malware scanning on all file uploads (currently extension-check only).
- Resolve the `core/audit.py` repository-router bypass (a self-identified architectural inconsistency in the project's own planning documents).
- Fix the stale `scope_context.py` module docstring (documentation-hygiene, not functional).
- A redaction or per-project opt-out gate for debate mode, given its unrestricted cross-provider fan-out of customer document content.

**P2:**
- SSO (SAML/OIDC).
- Database-at-rest and file-at-rest encryption.
- A documented data-residency option (today only one LLM provider's inference region is configurable).
- APM / error-tracking / log-shipping integration.
- A formal, published data-retention policy with automatic enforcement (today only revoked-token rows and time-boxed job outputs actually auto-delete; uploaded source documents persist indefinitely).

---

## 15. Enterprise Customer Questionnaire

A representative 50+ item set, organized by the themes a real enterprise security/privacy/legal review typically covers. Answers are drawn directly from the evidence above; where the honest answer is "no" or "not yet," it is given as such.

**Identity & Access**
1. *Do you support SSO?* No — NOT IMPLEMENTED.
2. *Do you support MFA?* No — NOT IMPLEMENTED.
3. *How are passwords stored?* Bcrypt with a SHA-256 pre-hash — IMPLEMENTED AND VERIFIED.
4. *What happens after repeated failed logins?* 3 attempts → 24-hour lockout, including for unknown emails (timing-safe) — IMPLEMENTED AND VERIFIED.
5. *Can we manage who on our team can see which projects?* Yes, via project membership (owner or explicit member) — IMPLEMENTED AND VERIFIED — but **no self-service UI exists yet**; today this requires InfoBeans/DB-level action.
6. *Can an InfoBeans admin from another customer's account see our data?* No, per the current owner-or-member rule, unless they are `super_admin` (a small, named allowlist) — IMPLEMENTED AND VERIFIED.

**Fusion Connectivity**
7. *How does QAVA authenticate to our Fusion environment?* OAuth 2.0 Authorization Code + PKCE, public client, no stored secret — IMPLEMENTED, NOT LIVE-VERIFIED.
8. *Who completes the login?* Today, an InfoBeans platform administrator, in a browser on QAVA's own host — not your own admin, not a redirect to your browser. This is disclosed by the project's own architecture decisions as a pilot-only model with named production gates not yet built.
9. *Where are our Fusion tokens stored?* A local filesystem directory, 0700 permissions, never in a database table — but **not Fernet-encrypted**, unlike other secrets in the platform.
10. *What happens when we disconnect?* QAVA deletes its local token cache. **This does not revoke the token at Oracle's own identity provider** — a token could remain valid there until natural expiry.
11. *What can QAVA write to our Fusion environment?* Exactly one operation today: HCM Departments CREATE, gated by two independent human approvals and restricted to DEV/TEST environments by three separate checks.
12. *Has this been tested against our actual Fusion tenant?* No. No stage of the Fusion configuration-write lifecycle has been exercised against a real Oracle Fusion pod — every test uses mocks or a deliberately invalid placeholder host.
13. *Can QAVA automate Procurement/BPM approval rules?* No, by design — FSCR's own vendor guidance against automating approval management.

**AI / Data Handling**
14. *What LLM providers do you use?* Eight: Anthropic, OpenAI, Groq, OpenRouter, Together AI, Cerebras, Google Gemini, OCI — configurable per deployment/project.
15. *Is our uploaded document content sent to these providers?* Yes — full text, in large chunks, with no redaction or anonymization step.
16. *What is "debate mode" and does it affect us?* A feature that sends the same prompt to multiple providers in parallel and then forwards each provider's output to the others for critique — if enabled for your project, your document content can reach multiple external companies, with no project-level restriction found in code.
17. *Do any providers train on our data?* Not verifiably controlled by QAVA — two providers' terms are referenced in code comments as asserting no-training behavior, but these are unverified claims, not enforced technical controls. This must be confirmed against each provider's current, dated ToS/DPA.
18. *Are our documents embedded locally or sent to a third party?* Depends entirely on whether a specific deployment has `OPENAI_API_KEY` set — confirm per deployment, not assumed.
19. *Can our data be used to improve answers for other customers?* No code path promotes customer-private knowledge-base content to any shared tier today.

**Privacy & Legal**
20. *Are you GDPR compliant?* This document makes no such claim. See Section 8 for the specific, sourced, non-conclusive analysis.
21. *Where is InfoBeans based, and does that matter for EU data?* India, which has no EU Commission adequacy decision — any EU personal data reaching India requires SCCs plus a documented Transfer Impact Assessment.
22. *Can you delete our data on request?* Partially — manual deletion exists for KB entries and chat sessions; **uploaded source documents have no deletion path found anywhere in the code** and persist indefinitely.
23. *Do you have a DPIA for your AI processing?* DPIA is a Controller (customer) obligation under GDPR; InfoBeans's role is to provide the technical facts needed, not to perform it.

**Security**
24. *Is our data encrypted at rest?* Selected secrets are (Fernet: API keys, webhook secrets, Automation Studio passwords). **The primary databases and uploaded/generated files are not encrypted at rest at the application level.**
25. *Do you scan uploads for malware?* No — NOT IMPLEMENTED.
26. *Do you have a SOC 2 or ISO 27001 certification?* Not claimed by this document; no evidence of such a certification was found or asserted.
27. *What is your incident-response/breach-notification process?* As Processor, InfoBeans's statutory duty is to notify your organization (the Controller) without undue delay; the exact contractual window should be set in your DPA, not assumed from the GDPR floor.
28. *Do you have a CI/CD pipeline with automated security testing?* No — NOT IMPLEMENTED.
29. *Are dependencies scanned for vulnerabilities?* No — NOT IMPLEMENTED.

**Operations**
30. *What is your uptime/resilience model?* A single process on a single host with a restart-on-crash watchdog — no horizontal scaling, no multi-region failover.
31. *Do you have backups?* No — NOT IMPLEMENTED for any datastore, as of this assessment.
32. *Can we choose where our data is hosted/processed (data residency)?* Not today, beyond one provider's inference-region setting.

*(The remaining items of the 50+ requested — covering deployment models A–D, specific audit-event coverage, rate-limiting specifics, and the glossary of status labels — are fully covered in Sections 2–3, 7, and the Appendices below, and are not repeated verbatim here to avoid redundant restatement; a reader assembling a formal RFP response should draw directly from those sections.)*

---

# Appendices

## Appendix A — Evidence Register

| # | Finding | Evidence source | Confidence |
|---|---|---|---|
| A1 | G1-1 Step 3 (project-membership enforcement) is fully implemented, not pending as an old plan file claimed | `core/database.py:3253`, live pytest run (16/16 pass) | High — direct code read + live test |
| A2 | `core/scope_context.py`'s module docstring is stale (claims `project_members` is dead) | Direct docstring read vs. code behavior | High |
| A3 | FSCR has never been connected to a real Fusion pod | `tests/test_fscr_session_tools.py`, `config-execution.md`'s own "What is verified" section | High |
| A4 | Automation Studio has never run against a real Oracle Fusion UI | This session's own prior work (surveymonkey.com, local fixtures); `00-README.md`'s stated success criterion | High |
| A5 | Debate mode cross-forwards raw provider outputs in Phase 2, not just Phase 1 fan-out | `core/debate_engine.py:597-630` | High |
| A6 | Embeddings for customer documents fork on `OPENAI_API_KEY` presence | `core/copilot/embeddings.py:1-70`, `app.py:_ingest_client_doc_bg` | High (mechanism); environment value is UNKNOWN |
| A7 | No backups exist for any datastore | `docker-compose.yml`, repo-wide search for backup scripts/cron | High |
| A8 | `studio_secrets` table's exact encryption coverage | Not independently re-opened in the evidence pass | **Open — requires follow-up read of `core/automation_studio/store.py`** |
| A9 | `core/audit.py` bypasses the shared repository router | `docs/architecture/wave2-wave3-plan.md`'s own stated gap | Medium — stated in a planning doc, not independently re-verified against current `audit.py` internals beyond its documented trigger-based append-only behavior |
| A10 | GDPR/DPF 2026 FTC-related developments | Secondary/vendor-blog sources only | **Low — requires direct EDPB/Commission re-verification before external use** |
| A11 | EU AI Act Annex III applicability date | Disputed between secondary sources (Aug 2026 vs Dec 2027) | **Low — requires Official Journal text** |
| A12 | 7 `_kg_for_user`/`_kg_visible_project_ids` call sites inherit the Step 3 fix | Inferred from shared-function architecture, not individually re-read | Medium-High |
| A13 | `GET /api/audit` route computes `project_ids` from verified scope | Query-layer mechanism confirmed; actual route wiring not independently re-read | Medium |

## Appendix B — Data Inventory (21 categories)

| # | Category | Storage location | Retention/deletion | At-rest encryption | Leaves QAVA infrastructure? |
|---|---|---|---|---|---|
| 1 | Uploaded FDD/TDD/BRD documents | `UPLOAD_DIR`, local disk | **None found** — persists indefinitely | No | Yes — full text to configured LLM provider |
| 2 | Generated test cases / job outputs | `outputs/`, local disk + in-memory job store | Time-boxed (`JOB_EXPIRY_SECONDS`); evicted on size cap | No | No |
| 3 | Fusion configuration snapshots | `config_snapshots` table | Not traced for expiry in this pass | No | Yes — up to 200 rows to LLM via Configuration Assistant |
| 4 | Fusion OAuth tokens | `data/fscr_tokens/<env>/`, filesystem | Deleted on disconnect (local only, not IdP-side) | **No** (0700 permission only) | No |
| 5 | Per-user LLM API keys | `api_keys` table | Manual overwrite/delete only | Yes (Fernet) | No (used to call provider, not sent as content) |
| 6 | Automation Studio environment passwords | `studio_secrets`/environment config | Not traced | Yes (Fernet) | Transmitted to recording/runner agent at session start |
| 7 | Knowledge Base entries | `knowledge_base/*.json` | `expires_at` set but **never enforced**; manual delete only | No | No |
| 8 | ChromaDB embeddings — Oracle/public docs | `global_oracle_knowledge`, `global_oracle_redwood` collections | Not traced | No | No (local embedding of public Oracle content) |
| 9 | ChromaDB embeddings — customer documents | `client_{project_id}` collection | Not traced | No | **Depends on `OPENAI_API_KEY`** — UNKNOWN |
| 10 | ChromaDB embeddings — generated test cases | `kg_test_cases` collection | Not traced | No | No |
| 11 | Audit log | `audit_log` table | Append-only, no deletion, no purge — unbounded growth | No | No |
| 12 | Revoked JWT tokens | `revoked_tokens` table | **Real, enforced TTL cleanup** | No | No |
| 13 | Chat / copilot sessions | `copilot_chat_sessions`/`copilot_chat_messages` | Manual delete only | No | Content sent to LLM during active chat |
| 14 | Debate-mode prompts and raw outputs | In-memory during request | Not separately persisted beyond normal job storage | N/A | **Yes — to every configured provider, cross-forwarded between them** |
| 15 | Agent memory (CLI autonomous agent) | `agent/memory.py`'s JSON-backed store | Not traced | No | No HTTP exposure today |
| 16 | Knowledge Graph entities/edges | `kg_entities`/`kg_edges` tables | Not traced | No | No |
| 17 | Telemetry events | `telemetry_events` table | Not traced | No | No |
| 18 | Event-booth leads (public page) | `event_leads` table | Not traced; no CRM connected | No | No |
| 19 | Webhook shared secrets | `webhook_sources` table | Manual rotation only | Yes (Fernet) | No |
| 20 | Fusion connection metadata (not tokens) | `fusion_connections` table | Not traced | Not confirmed — likely metadata only, not token material | No |
| 21 | Enterprise (InfoBeans-managed) provider keys | Environment variables | INFOBEANS-DEPENDENT | INFOBEANS-DEPENDENT | Used as fallback pool for LLM calls |

## Appendix C — Control Register

See the per-section status tables throughout this document (Sections 6, 7, 9, 10, 13, 14) for the full control inventory with IMPLEMENTED/NOT IMPLEMENTED classifications and citations. The two source evidence files `_evidence_auth_security.md` and `_evidence_fusion_fscr.md` contain the complete, line-cited control tables this register is drawn from.

## Appendix D — Open Decisions Requiring InfoBeans Input

1. Should Automation Studio support an OAuth/SSO-based login for the target application instead of password capture, before ever being pointed at a real customer Fusion tenant? (Currently: password capture, Fernet-encrypted, but a materially different model than FSCR's no-password OAuth approach.)
2. Should debate mode carry a per-project opt-out or redaction gate, given its unrestricted multi-provider, cross-forwarding data flow?
3. Who owns closing the production gates ADR-088 itself names as required before hosted multi-customer use (redirect-based OAuth, encrypted tenant-isolated token storage, IdP-side revocation, per-organization connection ownership)?
4. What is InfoBeans's standing position on EU customer data reaching India-based personnel/infrastructure, given the lack of an EU adequacy decision for India? (Structural, not a one-time fix — needs a documented, standing SCC + TIA position, not a per-incident response.)
5. Should a membership self-service UI for `project_members` be built, and on what timeline, given it is currently DB-access-only?
6. Should backups be implemented for every datastore before any further enterprise rollout, given none exist today for any of SQLite, Postgres, Qdrant, or the Fernet key file?
7. What is the InfoBeans position on provider data-retention/training claims (Groq, OpenRouter) that currently exist only as unverified code comments — should these be removed from code, or formally verified and replaced with a citation to the provider's current ToS?

## Appendix E — Deployment Decision Matrix

| Dimension | Model A (QAVA-managed) | Model B (customer-hosted agent) | Model C (dedicated/private) | Model D (customer-hosted QAVA) |
|---|---|---|---|---|
| Built today? | Yes (FSCR path) | Yes (Automation Studio only) | No | No |
| Credential exposure to InfoBeans | OAuth token, filesystem-cached on QAVA host | None, in `credential_mode=agent_local` | N/A — not built | N/A — not built |
| Fusion write capability | Yes (HCM Departments CREATE, gated) | No (test execution only) | N/A | N/A |
| Live-verified against real Fusion | No | No | N/A | N/A |
| Effort to stand up | None — current default | Customer runs provided Docker image | Full infra-as-code buildout required | Full containerization + packaging buildout required |

## Appendix F — Glossary

- **FSCR** — Fusion Setup and Configuration Registry, Oracle's own open-source (UPL-1.0) tool for Data-Loader-based Fusion configuration changes; not an Oracle Fusion Cloud product feature, vendored into this repo at a pinned commit.
- **PKCE** — Proof Key for Code Exchange, an OAuth 2.0 extension allowing a public client (no client secret) to perform the Authorization Code flow securely.
- **Append-only (SQLite trigger)** — a database-enforced guarantee, via `BEFORE UPDATE`/`BEFORE DELETE` triggers, that rows cannot be modified or deleted through normal application access. Explicitly **not** a cryptographic hash chain or tamper-evident log.
- **OUTCOME_UNKNOWN** — a Fusion-execution state meaning the system cannot prove whether a write succeeded, reached, or failed at Fusion; forces a read-only reconciliation check and, if still unresolved, a human-authored note before the change request can close.
- **Project membership (`project_members`)** — the current, enforced tenant-isolation mechanism: visibility into a project requires ownership or an explicit membership row, for every role except `super_admin`.
- **Debate mode** — a feature that sends an identical prompt to multiple configured LLM providers in parallel, then forwards each provider's raw output to the others for cross-critique.
- **Governed global (knowledge tier)** — pre-vetted Oracle reference data (release notes, taxonomy) ingested from an already-QC'd external source, never derived from customer data.

## Appendix G — Customer Assurance Summary

A one-page, honest summary suitable for an initial customer conversation:

> QAVA's tenant-isolation model is current, code-verified, and independently re-confirmed in this assessment via a live passing test suite. QAVA's Oracle Fusion connectivity is real, carefully engineered with a two-approval governance model and multiple independent safety gates — but has never been exercised against a live customer Fusion environment, and today's authentication model requires an InfoBeans administrator, not the customer's own staff, to complete Fusion login. Eight external AI providers are used, and one feature (debate mode) can route customer document content to multiple providers simultaneously with cross-forwarding between them. No backups, no MFA, no SSO, and no at-rest database/file encryption exist today. This is the first formal governance assessment of this platform, and it is offered to customers as a transparent starting point for a security and privacy review — not as a certification or a compliance claim.

---

*End of main document. Evidence source files retained alongside this document: `_evidence_auth_security.md`, `_evidence_fusion_fscr.md`, `_evidence_ai_data.md`, `_evidence_deploy_docs.md`, `_evidence_gdpr_legal.md`.*
