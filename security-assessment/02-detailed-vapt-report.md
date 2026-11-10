# Stage B (static) — Detailed VAPT Findings Report

> **DRAFT, pending Checkpoint 2 review.**
>
> **Internal pre-assessment only.** This is not a CERT-In audit, certificate or penetration test. The
> CERT-In report and certificate can only be issued by the empanelled partner named in the VAPT proposal.
>
> Date: 2026-11-10. Target of review: repository branch `develop` at `d27cd210`. Assessor: Claude
> (Opus 5.5) in Claude Code, coordinating five static reviewers. Every finding below was found by reading
> source code and running isolated, in-process proof-of-concept tests. **Nothing was tested against a
> running server, the live site, or any production data.**

## Contents

1. Scope and method
2. Summary by severity
3. Attack chain worth reading first
4. Findings (VAPT-001 to VAPT-041)
5. Previously known items still open (PRE-xxx / SEC-xxx)
6. Dependencies and runtime
7. Secrets
8. SAST tool triage
9. Checked and found sound
10. Open questions for operations
11. Deviations from the reviewers' reports

---

## 1. Scope and method

### 1.1 What was done

| Activity | Method | Result |
|---|---|---|
| Access control, IDOR, privilege escalation, workflow bypass, auth and session | Code review of `app.py`, `core/rbac.py`, `core/auth*.py`, `core/scope_context.py`, `core/database.py`, Automation Studio and config-platform routes; in-process PoCs | 11 reviewer items (AC-01..AC-11) |
| AI / LLM risks | Code review of prompt builders, retrieval, agent tools, model-output sinks, cost controls, LLM logging; in-process PoCs with a network block | 8 items (AI-01..AI-08) |
| Client side | Review of the SPA (`static/portal.js`, `static/pages/*.js`, event booth), CSP, CORS, storage; XSS PoCs in headless Chromium under the portal's real CSP, all network blocked | 7 items (CS-01..CS-07) |
| Configuration, information exposure, SSRF, logging | Review of settings, middleware, seeded accounts, URL validation, logging; in-process PoCs | 10 items (CFG-01..CFG-10) |
| Injection and file handling | Review of every SQL string-built site (79), subprocess sites, parsers, upload/download paths, spreadsheet/CSV sinks; in-process PoCs | 10 items (INJ-01..INJ-10) |
| Dependency analysis | pip-audit, npm audit | Section 6 |
| Secrets | gitleaks and `scripts/scan_secrets.py` (tree and history) | Section 7 |
| SAST | bandit, semgrep (OWASP, Python and JavaScript rulesets) | Section 8 |

The coordinator re-ran every PoC suite independently: access 16/16, AI 13/13, config 15/15, injection
5/5 (49 tests, all demonstrating the vulnerable behaviour), and both client-side XSS PoCs fired in
headless Chromium under the portal CSP. The suites were re-run once more from their redacted copies in
`evidence/static-poc/` and still pass. The coordinator also hand-confirmed in source: CFG-01, AI-08/AC-08,
CS-01, CS-02 and INJ-02/AI-06 (see each finding).

PoCs use temporary SQLite databases (identity backend forced off Postgres), temporary upload/KB
directories, stubbed LLM, FSCR and background jobs, and no network. `git status` was unchanged after
each run and nothing was written under `data/` or `uploads/`.

### 1.2 What was NOT tested

- **No dynamic testing of any running instance.** No live, staging or local server was started or
  probed. All "Confirmed" verdicts mean "confirmed in code with an in-process PoC", not "confirmed on
  the live site".
- **No server or infrastructure testing.** No port scans, OS review, TLS review, Caddy review, CIS
  benchmarks (server inventory still pending, see `05-infrastructure-configuration-report.md`).
- **No production configuration was seen.** Whether production sets `ENV=production`, the `*_PASSWORD`
  variables, `HOST`, `ALLOWED_ORIGINS` and so on is unknown. Several findings depend on it.
- **No credentials were tried anywhere.** In particular, the committed default passwords were not tried
  against production and will not be.
- **No phishing / social engineering.** Out of scope for this internal pass.
- **Runtime RBAC was not validated against a running staging instance.** The role matrix
  (`04-role-access-control-matrix.md`) is built from code.
- **No end-to-end LLM exploitation.** Prompt-injection and XSS-through-model-output findings were proven
  at the sink with a fake model; no real provider was called.
- semgrep timed out on two rules for `app.py` (Section 8): those rules did not cover that file.
- `fusion_test_studio/` (separate app on port 8090) was outside the five reviewers' file scope except
  where noted.

### 1.3 Live site versus reviewed code

The live site `https://oracleai.creatingwow.in` runs `main` at `34174cea` (2026-10-29), about 96,000
lines behind `develop`. All findings are against `develop`. For every High and Medium finding, the
column "Applies to live (main)?" records the result of a read-only `git show 34174cea:<file>` check:

- **"Likely — code present on main"**: the vulnerable code was found on `main`.
- **"No — develop-only code"**: the affected module or route does not exist on `main`.
- **"Partly"**: some of the affected routes exist on `main`, others do not (explained per finding).
- **"Unknown/needs check"**: not checked.

A finding being present on `main` in code does not mean it was exploited or observed live.

### 1.4 Scoring

CVSS v3.1 base scores were re-calculated by the coordinator (calculator script, not copied from the
reviewers). Where the reviewers' vectors were kept, the arithmetic was checked; three reviewer scores
were arithmetically wrong and are corrected (Section 11). Where exploitation depends on a step that
was not demonstrated (a misconfiguration, or a model repeating attacker text), this is reflected as
`AC:H`, not by dropping the finding. Two findings are detective-control or aggregate items with no
meaningful CVSS vector; their severity is a stated judgement.

Status values: **Confirmed** (vulnerable behaviour reproduced in code), **Potential** (code path
present, exploitability depends on something not verified), **Config weakness** (insecure default or
deployment-dependent; exploitable only under a configuration we could not see), **Informational**.

---

## 2. Summary by severity

| Severity | Count | IDs |
|---|---|---|
| Critical | 0 | — |
| High | 4 | VAPT-001 to VAPT-004 |
| Medium | 24 | VAPT-005 to VAPT-028 |
| Low | 7 | VAPT-029 to VAPT-035 |
| Informational | 6 | VAPT-036 to VAPT-041 |
| **Total** | **41** | |

No SQL injection, OS command injection, template injection, unsafe deserialisation, XXE, zip-slip or
download path traversal was found (Section 9).

| ID | Title | Severity | CVSS | Status | Applies to live (main)? |
|---|---|---|---|---|---|
| VAPT-001 | Seeded super_admin/demo accounts get committed default passwords, re-applied on every start, unless `ENV=production` | High | 8.1 | Config weakness | Likely — code present on main (worse: no ENV gate at all on main) |
| VAPT-002 | Stored DOM XSS in Copilot / test-chat markdown renderer (link re-linking breaks out of `href`) | High | 7.7 | Confirmed | Likely — code present on main |
| VAPT-003 | Stored DOM XSS in Knowledge Base grid via unescaped `priority` in a `class` attribute | High | 7.7 | Confirmed | Likely — code present on main |
| VAPT-004 | Demo `project_admin` accounts hold platform-admin writes (LLM provider keys, system prompts, lead export, KB curation) | High | 7.2 | Confirmed | Partly — see entry |
| VAPT-005 | `/api/test-chat/upload` binds a chat session to any project id without a visibility check | Medium | 6.5 | Confirmed | Likely — code present on main |
| VAPT-006 | Unscoped KB test-case helpers serve other tenants' test cases to Flow Builder, test-chat, prompts and `/api/intelligence/compare` | Medium | 6.5 | Confirmed | Likely — code present on main |
| VAPT-007 | Zip-bomb guard missing on several upload routes | Medium | 6.5 | Confirmed | Likely — code present on main (no guard at all) |
| VAPT-008 | Project-membership role ignored: a "viewer" member acts with full account-role powers | Medium | 6.4 | Confirmed | No — develop-only code |
| VAPT-009 | Test-data catalog keyed by free-text `client_name`: cross-tenant read, overwrite, delete | Medium | 6.3 | Confirmed | Likely — code present on main (no check at all) |
| VAPT-010 | uvicorn binds `0.0.0.0` by default behind Caddy | Medium | 5.9 | Config weakness | Likely — code present on main |
| VAPT-011 | Project owner can self-approve the platform-admin Fusion (FSCR) connection for reads | Medium | 5.5 | Confirmed | No — develop-only code |
| VAPT-012 | `org_admin` (tenant role) can run platform-global ingestion and OTM library rollback | Medium | 5.5 | Confirmed | Likely — code present on main |
| VAPT-013 | Viewer role not enforced: any account can create projects and LLM jobs | Medium | 5.4 | Confirmed | Likely — code present on main |
| VAPT-014 | Studio add-member is a cross-tenant account oracle and enrols users without consent | Medium | 5.4 | Confirmed | No — develop-only code |
| VAPT-015 | CSV formula injection in KG test-case export; `neutralize_text()` unused and incomplete | Medium | 5.4 | Confirmed | Likely — code present on main |
| VAPT-016 | Anonymous 24 h account lockout (targeted DoS); logout revokes only one token | Medium | 5.3 | Confirmed | Likely — code present on main (no per-IP limit on main) |
| VAPT-017 | Unauthenticated `/health` discloses LLM provider stack, formats and version | Medium | 5.3 | Confirmed | Likely — observed live (PRE-004) |
| VAPT-018 | Marketing-site build scripts downloadable without login | Medium | 5.3 | Config weakness | Likely — code present on main |
| VAPT-019 | Customer document text and model output kept indefinitely in LLM call traces | Medium | 4.4 | Confirmed | Likely — code present on main |
| VAPT-020 | LLM-reaching routes outside the cost/rate gate; safety-net test cannot see them | Medium | 4.3 | Confirmed | No — develop-only code |
| VAPT-021 | Tool-calling agents and Copilot bypass the per-call daily budget (extends SEC-080) | Medium | 4.3 | Confirmed | Partly — see entry |
| VAPT-022 | Test-chat runs the local Claude Code CLI as the server user, in the repo, with developer settings | Medium | 4.3 | Potential | Likely — code present on main |
| VAPT-023 | No segregation of duties in Studio, Flow and config approvals; approval does not gate execution | Medium | 4.3 | Confirmed | Partly — see entry |
| VAPT-024 | Log forging via CR/LF in development-format logs | Medium | 4.3 | Config weakness | Likely — code present on main |
| VAPT-025 | Uploads buffered fully before size checks; `/api/batch/upload` is an unvalidated, unused sink | Medium | 4.3 | Confirmed | Likely — code present on main |
| VAPT-026 | Automation Studio environment URL allows internal targets (SSRF from the portal host) | Medium | 4.1 | Confirmed | No — develop-only code |
| VAPT-027 | Security events (authorization denials, bad tokens, lockouts, throttling) not logged | Medium | n/a (judgement) | Confirmed | Likely — code present on main |
| VAPT-028 | End-of-life Python 3.9 runtime; 101 known dependency vulnerabilities | Medium | n/a (judgement) | Confirmed | Likely — same runtime |
| VAPT-029 | Job-stat strings rendered without escaping (self-XSS today) | Low | 3.7 | Potential | Not checked in depth (Low); same lines exist on main |
| VAPT-030 | Prompt-injection fencing only on Copilot; other document-to-prompt paths embed raw text | Low | 3.5 | Confirmed | Partly |
| VAPT-031 | Outbound URL validator treats 100.64.0.0/10 (incl. 100.100.100.200) as public | Low | 3.5 | Confirmed | Likely — same `_is_public` logic on main |
| VAPT-032 | Studio runner tokens never expire; recorder claim unthrottled | Low | 3.3 | Confirmed | No — develop-only code |
| VAPT-033 | Outer-middleware responses (401/413/429/500) lack CSP and framing headers | Low | 3.1 | Confirmed | Unknown/needs check |
| VAPT-034 | Release code reaches a filesystem path unvalidated (`/api/intelligence/compare`) | Low | 3.1 | Confirmed | Likely — code present on main |
| VAPT-035 | Notification webhook URL kept in un-scoped `localStorage` | Low | 2.5 | Confirmed | Likely — code present on main |
| VAPT-036 | Hand-quoted JS strings in three inline handlers (rule deviation) | Info | n/a | Informational | Not checked |
| VAPT-037 | CORS `allow_credentials=True` (benign today) | Info | n/a | Informational | Likely — present on main |
| VAPT-038 | Event booth keeps visitor email in `sessionStorage` until lead submit | Info | n/a | Informational | Not checked |
| VAPT-039 | Minor error-message reflection; URL validator gives a small DNS oracle | Info | n/a | Informational | Not checked |
| VAPT-040 | Content-Disposition built from a raw path parameter | Info | n/a | Informational | Not checked |
| VAPT-041 | GET evidence-pack route creates release-cycle state from an unvalidated release string | Info | n/a | Informational | Not checked |

---

## 3. Attack chain worth reading first

**VAPT-001 + VAPT-004 (and PRE-001).** If production does not set `ENV=production` *and* does not set
`SUPERADMIN_PASSWORD`, `ORACLEADMIN_PASSWORD`, `DEMO1_PASSWORD`, `DEMO2_PASSWORD`, then on every start
the four seeded accounts are reset to passwords committed in `core/seed_accounts.py`. Two of those are
`super_admin` (full platform control). The other two are the demo accounts, which VAPT-004 shows can
replace or delete the platform LLM provider keys (on `develop`) — redirecting every tenant's prompts,
including customer FDD and KB text, to a provider account the attacker controls.

- On **live `main`** the seeding code has **no `ENV` gate at all**: the default is used whenever the
  `*_PASSWORD` variable is unset, regardless of `ENV`. `main` also serves `/api/docs` unconditionally
  (PRE-001), and allows any `project_admin` to write system prompts.
- Mitigating facts: tracker row SEC-004 records the demo passwords as rotated, and SEC-013 found no
  default-password matches — but SEC-013 checked the **local development database**, not production
  (00-discovery §0.4). Whether production sets the env variables is **unknown**.
- We did not and will not test default passwords against production. Ops must answer Section 10 Q1–Q2.
- Even with strong passwords set, VAPT-004 remains: demo credentials are shared in client demos, and
  whoever holds them is a platform-key administrator.

---

## 4. Findings

Reproduction paths are relative to `security-assessment/evidence/static-poc/`. Reviewer reports (with
full detail) are in `security-assessment/evidence/static/`.

### VAPT-001 — Seeded super_admin and demo accounts get committed default passwords, re-applied on every start, unless `ENV=production`

- **Sources:** CFG-01 (coordinator hand-confirmed). Related: SEC-004, SEC-013, PRE-001, PRE-009.
- **Severity / CVSS:** High — 8.1 — `AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:H/A:H`.
  Justification: login is network-reachable with no prior privilege; the affected accounts include two
  `super_admin` accounts, so full C/I/A. `AC:H` because it only applies when the operator has left `ENV`
  unset and the `*_PASSWORD` variables unset — a condition outside the attacker's control.
- **CWE:** CWE-1188, CWE-798, CWE-1392. **OWASP 2021:** A05 Security Misconfiguration, A07
  Identification and Authentication Failures.
- **Status:** Config weakness.
- **Affected:** `core/seed_accounts.py:150-160` (production gate; committed `default_password` values at
  `:84,96,112,128`), `core/database.py:2342-2347` (`create_user_with_role` updates `hashed_pw` on every
  call), `app.py` lifespan (calls `ensure_core_accounts()` at every start). Same fail-open default also
  controls: ephemeral JWT secret (`core/auth.py:17-29`), auto-generated Fernet key
  (`core/database.py:45`), API docs on (`core/settings.py:259-267`), plain-text logs
  (`core/logging_config.py:115-131`). `.env.example` lists none of `ENV`, `PORTAL_JWT_SECRET`,
  `PORTAL_FERNET_KEY` or the `*_PASSWORD` variables; `start_server.sh:24` sets no `ENV`.
- **Role required:** none (anonymous login with a publicly committed password; the repository's
  visibility is itself unconfirmed, SEC-012).
- **Impact:** full platform takeover through a `super_admin` account. Also, any password an admin
  changes by another route silently reverts on restart.
- **Reproduction:** `config/test_config_exposure_poc.py::test_seeded_super_admin_gets_committed_default_when_env_not_production`
  (default password verifies against the stored hash for both super_admins) and
  `::test_seeded_password_is_reset_on_every_start` (a rotated hash is reverted after a second
  `ensure_core_accounts()`).
- **Recommended fix:** (1) treat the environment as production unless `ENV` is explicitly
  `development` or `test`; refuse to boot with `ENV` unset on a non-loopback host. (2) Never fall back to
  `default_password`: provision a seeded account only when its variable is set, or generate a one-time
  random password and force a change. (3) Make `ensure_core_accounts` insert-only for `hashed_pw`.
  (4) Add `ENV`, `PORTAL_JWT_SECRET`, `PORTAL_FERNET_KEY`, `HOST` and the `*_PASSWORD` variables to
  `.env.example` as required. (5) Log one startup warning listing every production protection that is off.
  (6) Remove the committed default values from the source after rotation.
- **Regression test:** with `ENV` unset and no `*_PASSWORD`, no core account hash verifies against any
  committed default; two calls to `ensure_core_accounts()` keep an admin-changed hash.
- **Applies to live (main)?** Likely — code present on main. On `34174cea`, `ensure_core_accounts` uses
  the committed default whenever the variable is unset, with **no** `ENV` check, and
  `create_user_with_role` performs the same UPDATE. Whether production sets the variables is unknown.

### VAPT-002 — Stored DOM XSS in Copilot / test-chat markdown renderer

- **Sources:** CS-01 (coordinator hand-confirmed at `static/portal.js:7757-7762`; PoC fired in Chromium).
- **Severity / CVSS:** High — 7.7 — `AV:N/AC:H/PR:L/UI:R/S:C/C:H/I:H/A:N`.
  Justification: the payload must arrive in a model answer (by indirect prompt injection through a
  retrieved document, or by persuading the model to repeat a link) — not demonstrated end to end, hence
  `AC:H`. The victim must open and hover the answer (`UI:R`). Script runs in the portal origin, which holds
  the 12 h session token in `sessionStorage` → account takeover of the reader, possibly a privileged user
  (`S:C`, `C:H`, `I:H`). Reviewer's 7.5 was an arithmetic slip for this vector.
- **CWE:** CWE-79, CWE-116. **OWASP 2021:** A03 Injection. **OWASP LLM 2025:** LLM05 Improper Output
  Handling, LLM01 Prompt Injection (delivery).
- **Status:** Confirmed (sink); end-to-end delivery through a real model not demonstrated.
- **Affected:** `static/portal.js:7727-7776` (`_cpRenderMarkdown`), specifically `:7757-7762`: the
  markdown-link regex accepts spaces in URLs and the following plain-URL auto-linker re-links a second
  `https://` inside the already-built `href`, closing the attribute. Rendered via `innerHTML` at
  `portal.js:7292` (Copilot) and `:7655` (test-case chat); replayed from stored sessions at `:7090`.
- **Role required:** any signed-in user who can influence content the copilot retrieves (e.g. a member of
  a shared project uploading a client document), or social engineering of the victim.
- **Impact:** session token theft and full account takeover of whoever reads the answer, every time the
  session is reopened.
- **Reproduction:** `client/extract_md.js` (extracts the real functions from `portal.js`) and
  `client/run_md_poc.py` (renders in headless Chromium with the portal CSP and hovers the link; document
  title changes to the marker). Output sample: `client/md_out.html`.
- **Recommended fix:** do not re-scan generated HTML. Linkify plain URLs only in text segments (or before
  markdown links, with placeholders); reject whitespace in markdown-link URLs (`[^)\s]+`); route every
  href through `safeHref()`; preferably sanitise the final HTML with a vendored DOMPurify.
- **Regression test:** node test running `_cpRenderMarkdown` on the PoC payload and variants; parse with a
  DOM and assert no `on*` attributes and every `a[href]` is one valid http(s) URL.
- **Applies to live (main)?** Likely — code present on main (`_cpRenderMarkdown` with the same two regexes
  at `portal.js:7689-7692` on `34174cea`).

### VAPT-003 — Stored DOM XSS in Knowledge Base grid via unescaped `priority`

- **Sources:** CS-02 (coordinator hand-confirmed at `static/portal.js:4462`; PoC fired in Chromium).
- **Severity / CVSS:** High — 7.7 — `AV:N/AC:H/PR:L/UI:R/S:C/C:H/I:H/A:N`. Same reasoning as VAPT-002:
  the value is model output (`recommended_actions[].priority`) steered by injected document text, not
  proven end to end (`AC:H`); fires for other project members and privileged users who view the KB.
- **CWE:** CWE-79. **OWASP 2021:** A03. **OWASP LLM 2025:** LLM05.
- **Status:** Confirmed (sink); model step not demonstrated.
- **Affected:** `static/portal.js:4462` — `kb-priority-${(a.priority||'').replace(/\s+/g,'-')}` inside a
  `class="…"` attribute; only whitespace is replaced. The sibling at `:4471` escapes correctly. Data path:
  `core/impact_analyzer.py:2601` (schema, no enum) → `core/knowledge_base.py:535` (auto-save) →
  `GET /kb/entries` → `kbRenderList`. Second, privileged path: admin JSON KB import (`app.py:4541+`).
- **Role required:** analyst who runs an impact analysis on a crafted upload; victims are other members of
  the project and privileged users.
- **Impact:** script execution in other users' sessions → token theft, account takeover.
- **Reproduction:** `client/run_kb_poc.py` (loads the real `portal.js`, renders a quote-bearing priority,
  hover sets the document title).
- **Recommended fix:** `escapeHtml(String(a.priority||'').replace(/[^A-Za-z0-9_-]/g,'-'))`; normalise
  `priority` server-side to the allowed set before saving to the KB.
- **Regression test:** node test rendering `kbRenderList` with `x"onmouseover="…` asserts no `on*`
  attribute; pytest that impact normalisation maps unknown priorities to a fixed value.
- **Applies to live (main)?** Likely — code present on main (`portal.js:4333` on `34174cea`).

### VAPT-004 — Demo `project_admin` accounts hold platform-admin writes

- **Sources:** AC-08 + AI-08 (merged; coordinator hand-confirmed `app.py:2900-2932` and
  `core/rbac.py:80-90`). **Variant of SEC-043** (SEC-043 covers cross-tenant visibility; this covers writes
  and PII).
- **Severity / CVSS:** High — 7.2 — `AV:N/AC:L/PR:H/UI:N/S:U/C:H/I:H/A:H`.
  Justification: `PR:H` because a demo account is an administrator-tier account in this system (even
  though its role is `project_admin`). `C:H`: replacing a platform provider key routes every tenant's
  prompts through an attacker's provider account, and the lead export returns every booth visitor's PII.
  `I:H`: system prompts and keys are rewritten. `A:H`: deleting keys stops all LLM features for all
  tenants. Scope kept Unchanged (the impacted data and functions are the portal's own). The reviewers
  suggested 9.0–9.1 by treating shared demo credentials as low privilege; we did not, because how widely
  the credentials are shared is not established. If they are shared outside InfoBeans, treat this as
  Critical in practice.
- **CWE:** CWE-269, CWE-250, CWE-284. **OWASP 2021:** A01 Broken Access Control, A04 Insecure Design.
  **OWASP LLM 2025:** LLM02 Sensitive Information Disclosure, LLM03 Supply Chain.
- **Status:** Confirmed (authorization). The exfiltration consequence is not demonstrated.
- **Affected:** `core/rbac.py:80-106` (`is_privileged_user` / `require_privileged()` admit
  `demo1@infobeans.com`, `demo2@infobeans.com`, role `project_admin`, `core/seed_accounts.py:108-126`).
  Routes using it for platform-wide writes:
  - `GET/POST /api/admin/platform-keys`, `DELETE /api/admin/platform-keys/{provider}` (`app.py:2900-2939`)
    — documented in CLAUDE.md and the route docstrings as "super_admin only".
  - `POST /api/prompts/{name}/versions|activate|rollback` (`app.py:~10385-10430`).
  - `GET /api/event/26d-impact/leads/export` (`app.py:6644`).
  - `DELETE /kb/entries/{kb_id}` (`app.py:4505`), `POST /api/kb/{kb_id}/approve|reject`
    (`app.py:12213,12235`) — any tenant's entry by id.
  - `POST /api/knowledge-graph/reindex` (`app.py:10564`), `POST /api/agents/mesh/dispatch` (`app.py:12945`).
  - `/api/config-platform/connections` create, `/connections/{env}/approve|connect|disconnect`.
- **Role required:** holder of demo1/demo2 credentials.
- **Impact:** cross-tenant data exfiltration via key swap; denial of service via key deletion; persistent
  prompt injection via system-prompt versions; export of all event leads; deletion/approval of any
  tenant's KB entries.
- **Reproduction:** `access/test_ac05_07_08_role_gaps.py::test_ac08_demo_account_rotates_platform_llm_key_and_exports_leads`
  (demo1 sets key 200, deletes key 200, exports leads 200; ordinary `project_admin` 403) and
  `ai/test_poc_ai_injection_sinks.py::test_demo_project_admin_is_platform_key_admin`.
- **Recommended fix:** add `require_super_admin()` (role check only) and use it for platform keys,
  prompt-store writes, lead export, KB approve/reject/delete, KG reindex, mesh dispatch and FSCR connection
  setup. Keep `is_privileged_user` only for the read-only demo views SEC-043 is deciding on. Audit key
  changes with a key fingerprint and alert on them.
- **Regression test:** in `tests/test_api_authz_matrix.py`, a demo1 token gets 403 on every route listed;
  a super_admin gets 200.
- **Applies to live (main)?** Partly. `/api/admin/platform-keys` does **not** exist on `34174cea`
  (develop-only). Present on main with the same `require_privileged()` gate: lead export, KB delete, KB
  approve/reject (`is_privileged_user`), KG reindex, mesh dispatch. Prompt-store writes on main are
  **broader**: gated only by `MANAGE_PLUGINS`, i.e. any `project_admin`. Main still has the per-user
  `/auth/save-key` route (PRE-002).

### VAPT-005 — `/api/test-chat/upload` binds a chat session to any project id

- **Sources:** AC-01. **Adjacent to SEC-044** (same consumer, different, never-checked producer).
- **Severity / CVSS:** Medium — 6.5 — `AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:N/A:N`. Any signed-in user; project
  ids are sequential; the attacker can repeatedly query the victim tenant's validated test cases (steps,
  test data) through the chat, so `C:H`. Business priority: High, because it bypasses the G1-1 tenant gate.
- **CWE:** CWE-639, CWE-862. **OWASP 2021:** A01. **OWASP LLM 2025:** LLM02.
- **Status:** Confirmed.
- **Affected:** `app.py:9055-9090` (`test_chat_upload`; `create_chat_session(..., project_id=project_id)` at
  `:9086` with no `resolve_scope`); consumed by `/api/test-chat/message` (`app.py:9134-9158`,
  `generate_for_scope` at `:9205-9240`); exported by `GET /api/test-chat/sessions/{id}/export`.
- **Role required:** any authenticated user (viewer upward).
- **Impact:** cross-tenant disclosure of KB test cases and use of the victim's data as few-shot grounding.
- **Reproduction:** `access/test_ac01_test_chat_upload_project_claim.py::test_attacker_binds_chat_session_to_foreign_project`
  (control: `::test_control_message_route_does_check`).
- **Recommended fix:** call `resolve_scope(current_user, project_id)` before `create_chat_session` (404 on
  denial); also fix SEC-044 at the consumer (`revalidate_or_raise` on every reuse of a stored session).
- **Regression test:** in `tests/test_cross_project_idor.py`, user A uploading with project B's id gets 404
  and no session row carries B's id.
- **Applies to live (main)?** Likely — code present on main (`/api/test-chat/upload` at `app.py:8140` on
  `34174cea` passes the form `project_id` straight to `create_chat_session`; `main` has no
  `core/scope_context.py` at all).

### VAPT-006 — Unscoped KB test-case helpers serve other tenants' test cases

- **Sources:** AI-01 + INJ-10 (`/api/intelligence/compare` reads all tenants' impact KB entries).
- **Severity / CVSS:** Medium — 6.5 — `AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:N/A:N`. Standard Oracle process names
  collide across tenants, so no guessing is needed; returned data includes steps and test data.
- **CWE:** CWE-639, CWE-668. **OWASP 2021:** A01. **OWASP LLM 2025:** LLM02, LLM08 Vector and Embedding
  Weaknesses.
- **Status:** Confirmed (flow draft and test-chat); `/api/intelligence/compare` part confirmed by code read
  only.
- **Affected:** `core/database.py` `search_test_cases_sync` (3075), `get_full_tc_by_name_sync` (3143),
  `find_tests_by_feature_tags_sync` (3180) — no `kb_project_id`/scope/provenance filter. Callers:
  `core/flow_kb_draft.py:186` (from `app.py:8138`), `core/chat_test_generator.py:77`
  (`_hydrate_kb_hits`, used at 304 and 388), `core/oracle_intelligence/release_engine.py:369` and
  `:251-290` (`_load_release_data` globs all of `knowledge_base/impact_analysis/`). The scoped versions
  already exist in `core/kb_scoped_queries.py:108`.
- **Routes:** `POST /api/copilot/projects/{id}/flow-versions/{vid}/generate-draft-steps`,
  `POST /api/test-chat/message`, `GET /api/intelligence/compare` and `/download`.
- **Role required:** any signed-in user who owns a project (flow draft) or uses test-chat; any signed-in
  user for `/api/intelligence/compare`.
- **Impact:** cross-tenant disclosure of test steps/test data (returned directly, and inserted into LLM
  prompts); also serves the 1,372 deliberately quarantined legacy rows.
- **Reproduction:** `ai/test_poc_ai_kb_crosstenant.py::test_flow_draft_returns_other_projects_steps`,
  `::test_flow_draft_returns_quarantined_rows`, `::test_test_chat_reuse_answer_and_prompt_get_other_projects_data`.
- **Recommended fix:** switch the three callers to `kb_scoped_queries` with the verified project id; add a
  scoped impact-entry reader for `release_engine` filtered to `visible_project_ids`; make `project_id` a
  required keyword argument on the old helpers (or rename them `_unscoped_*`); add a test forbidding their
  import outside `core/database.py`, `scripts/` and `tests/`.
- **Regression test:** same-named rows in projects A and B (B newer) plus a quarantined row; A's flow draft
  and `_hydrate_kb_hits` never return B's data; `/api/intelligence/compare` for a non-privileged user lists
  no B entries.
- **Applies to live (main)?** Likely — code present on main (all three helpers exist on `34174cea` with no
  scope filter; `flow_kb_draft.py`, `chat_test_generator.py:77` and `release_engine.py:369` call them).
  Main predates the G1-1 tenant gates, so its exposure is probably wider.

### VAPT-007 — Zip-bomb guard missing on several upload routes

- **Sources:** INJ-01.
- **Severity / CVSS:** Medium — 6.5 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:H`. A low-privilege user can make
  the single uvicorn process inflate gigabytes; KB and config-review routes parse inline in the request.
- **CWE:** CWE-409. **OWASP 2021:** A04 Insecure Design.
- **Status:** Confirmed (routes accept the payload; decompression itself was not executed in the test).
- **Affected:** guard `core/security_utils.py:32` is called only from `app.py:1877-1883`
  (`_write_temp_file`) and `core/config_platform/routes.py:334-338`. Unguarded:
  `POST /api/copilot/projects/{id}/upload` (`app.py:9392-9425`), `POST /batch/upload` inner members
  (`app.py:5033-5110`), `POST /kb/upload` (`app.py:4541-4620`, parse at `:4752`),
  `POST /api/kb/smart-ingest` (`app.py:4642-4700`), Config Review upload (`app.py:5410-5480`),
  `POST /api/studio/projects/{id}/sources` (`core/automation_studio/routes.py:1658-1676`).
- **Role required:** authenticated user (analyst/owner/member depending on route).
- **Impact:** memory exhaustion and portal outage (watchdog restart loop).
- **Reproduction:** `injection/test_poc_injection_files.py::test_f1_guard_itself_rejects_the_payload`,
  `::test_f1_upload_route_rejects_but_copilot_and_batch_routes_accept`.
- **Recommended fix:** call `check_zip_bomb()` in `core/document_parser.py::validate_upload` and at the
  top of every Office parser (`parse_document`, `parse_document_units`, `extract_client_doc_text`,
  `discovery.extract_text`, `_parse_excel_test_cases`, `reviewer.parse_workbook`), and per member in
  `/batch/upload`; ideally one `safe_open_office(path)` helper.
- **Regression test:** parametrise every upload route with the same bomb `.docx`/`.xlsx`; assert 422.
- **Applies to live (main)?** Likely — code present on main. `34174cea` has no `check_zip_bomb` anywhere
  and no `core/security_utils.py`, so every Office upload route on main is unguarded.

### VAPT-008 — Project-membership role ignored; account role governs in-project powers

- **Sources:** AC-03.
- **Severity / CVSS:** Medium — 6.4 — `AV:N/AC:H/PR:L/UI:N/S:U/C:L/I:H/A:L`. `AC:H`: requires the owner to
  have added the attacker as a member whose account role exceeds the membership role. `I:H`: create
  credential-bearing environments, register runners, purge evidence, approve tests.
- **CWE:** CWE-269, CWE-863. **OWASP 2021:** A01.
- **Status:** Confirmed.
- **Affected:** `core/automation_studio/routes.py:58-64` (`_project()`: visibility + account-role
  permission), `core/config_platform/routes.py:72-78` (same), `core/database.py:3518-3534` ("stored role is
  not interpreted yet"), `MemberIn.role` (`routes.py:2196-2200`) offers viewer/analyst/project_admin.
- **Role required:** a project member added as viewer/analyst whose account role is `project_admin` or
  `org_admin`.
- **Impact:** a "viewer" member can create environments with credentials, store secrets, obtain a runner
  token (which later receives stored environment passwords), purge evidence, approve tests and act on
  config changes.
- **Reproduction:** `access/test_ac03_member_role_ignored.py::test_viewer_member_with_project_admin_account_acts_as_admin`,
  `::test_config_platform_also_uses_account_role`.
- **Recommended fix:** `effective_permission(user, project_id, perm)` in `core/rbac.py` = owner → account
  role; member → min(account role, membership role); super_admin → all. Use it in both `_project()` helpers
  and app.py project routes. Until then, remove the `role` field from add-member or restrict it.
- **Regression test:** parametrised matrix (membership role × account role × action) asserting the minimum.
- **Applies to live (main)?** No — develop-only code (`core/automation_studio/` and `core/config_platform/`
  do not exist on `34174cea`).

### VAPT-009 — Test-data catalog keyed by free-text `client_name`

- **Sources:** AC-02. Related to the 2026-11-05 governance fix (`_require_client_name_access`).
- **Severity / CVSS:** Medium — 6.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:L/A:L`. Raise C to H if catalogs
  contain real employee or supplier identifiers (the feature invites this).
- **CWE:** CWE-639, CWE-706. **OWASP 2021:** A01.
- **Status:** Confirmed.
- **Affected:** `app.py:5308-5320` (access granted if any visible project has that `client_name`),
  `app.py:6359-6373` (any user can create a project with any `client_name`), `core/project_config.py:206-241`
  (sanitised name as storage key, so different names collide), `app.py:2981,3032` → `:828-835` and
  `:3300,3330` (`/upload`, `/enterprise/generate` load the catalog by form `client_name` with no check).
- **Role required:** any authenticated user, including `viewer`.
- **Impact:** read, overwrite and delete another tenant's test-data catalog; pull it into one's own jobs.
- **Reproduction:** `access/test_ac02_test_data_catalog_client_name.py` (three tests).
- **Recommended fix:** key catalogs by `project_id` (or `org_id`); authorise reads with
  `get_project_for_user` and writes with owner/project-admin; derive `client_name` in job routes from the
  verified project, never from the form.
- **Regression test:** two projects with the same `client_name` in different orgs cannot read or write each
  other's catalog; `/upload` with a foreign `client_name` yields an empty catalog.
- **Applies to live (main)?** Likely — code present on main, and worse: on `34174cea` the
  `/api/project-config/test-data-catalog` GET/POST/DELETE routes (`app.py:4530-4565`) require only
  authentication, with no `client_name` check at all.

### VAPT-010 — uvicorn binds `0.0.0.0` by default behind Caddy

- **Sources:** CFG-08.
- **Severity / CVSS:** Medium — 5.9 — `AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N`. Only matters if port 8000 is
  reachable from outside (`AC:H`); then credentials and JWTs travel in clear text, bypassing Caddy's TLS
  and HSTS.
- **CWE:** CWE-1327, CWE-319. **OWASP 2021:** A05.
- **Status:** Config weakness.
- **Affected:** `app.py:13180` (`HOST` default `0.0.0.0`); `start_server.sh:24` sets no `HOST`.
- **Role required:** none (network position).
- **Impact:** cleartext credential/token exposure; bypass of any edge controls.
- **Reproduction:** code read only (no network test performed).
- **Recommended fix:** default `HOST` to `127.0.0.1`; set it in `start_server.sh`; confirm with an
  external port scan that :8000 is closed (Stage D).
- **Regression test:** unit test that the default bind host is loopback.
- **Applies to live (main)?** Likely — code present on main (`app.py:12138` on `34174cea`, same default).
  Whether :8000 is reachable is unknown.

### VAPT-011 — Project owner can self-approve the platform-admin Fusion (FSCR) connection

- **Sources:** AC-04.
- **Severity / CVSS:** Medium — 5.5 — `AV:N/AC:L/PR:H/UI:N/S:C/C:L/I:L/A:N`. `PR:H` (project owner with
  `APPROVE_AUTOMATION`); `S:C` because the effect reaches an external Oracle Fusion pod.
- **CWE:** CWE-863, CWE-284. **OWASP 2021:** A01, A04.
- **Status:** Confirmed.
- **Affected:** `app.py:7878-7898` (copilot environment approve writes `approval_owner_id` and any
  `approval_expires_at`, including none, into the same `environment_profiles` row used by FSCR connections),
  `app.py:7901-7920` (deactivate), `core/config_platform/routes.py:81-104` (`write_approval_problem` checks
  approver privilege for writes only), `core/capability_gate.py:154-161`.
- **Role required:** project owner with `project_admin`.
- **Impact:** live Fusion pod reads (snapshots, reconcile, verify) without platform-admin approval;
  replacement of an admin's bounded approval with a 50-year one; taking the connection offline.
- **Reproduction:** `access/test_ac04_owner_self_approves_fusion_connection.py` (two tests).
- **Recommended fix:** refuse copilot approve/deactivate for profiles that have a `fusion_connections` row;
  bound `approval_expires_at` (≤365 days, none refused for L3+); move approver and expiry checks into
  `authorize_config_action` for every action class.
- **Regression test:** owner approve on an FSCR profile → 403/409; `config_read` with a non-privileged
  approver → 403.
- **Applies to live (main)?** No — develop-only code. The copilot approve route exists on `34174cea`
  (`app.py:6984`, accepts any expiry), but FSCR connections and the config platform do not.

### VAPT-012 — `org_admin` can run platform-global ingestion and destructive library operations

- **Sources:** AC-05.
- **Severity / CVSS:** Medium — 5.5 — `AV:N/AC:L/PR:H/UI:N/S:C/C:N/I:L/A:L`. Tenant admin affects all
  tenants (`S:C`).
- **CWE:** CWE-269, CWE-732. **OWASP 2021:** A01.
- **Status:** Confirmed.
- **Affected:** `core/rbac.py:52-54` (`MANAGE_INGESTION` in `_ORG_ADMIN`); `app.py:9876-9934`
  (OTM library register/inspect/rollback); `core/otm_scenario_library.py:835-838` (rollback deletes drafts
  and overlays for all projects); ingestion triggers `app.py:9503, 9527, 9598`; global reads
  `app.py:9814`, `/api/copilot/admin/sources`.
- **Role required:** `org_admin` of any tenant.
- **Impact:** wiping every tenant's OTM overlays; triggering platform ingestion; reading global admin lists.
- **Reproduction:** `access/test_ac06_org_admin_global_rollback.py::test_org_admin_of_other_tenant_wipes_victims_overlay`.
- **Recommended fix:** gate platform-global routes with super_admin only (new `PLATFORM_OPERATOR`
  permission or `require_super_admin()`); drop `MANAGE_INGESTION` from `_ORG_ADMIN`.
- **Regression test:** `org_admin` gets 403 on each listed route; super_admin rollback still works.
- **Applies to live (main)?** Likely — code present on main (`_ORG_ADMIN` includes `MANAGE_INGESTION` and
  `/api/admin/otm-scenario-library/rollback` is gated by it on `34174cea`).

### VAPT-013 — Viewer role not enforced (project creation and LLM jobs)

- **Sources:** AC-06.
- **Severity / CVSS:** Medium — 5.4 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:L`. Global `MAX_DAILY_COST_USD`
  means one viewer can exhaust the shared LLM budget for every tenant.
- **CWE:** CWE-862, CWE-285. **OWASP 2021:** A01. **OWASP LLM 2025:** LLM10 Unbounded Consumption.
- **Status:** Confirmed.
- **Affected:** `core/rbac.py:44` (viewer = view only), but `Permission.CREATE_JOB` is checked only on
  flow-builder routes. Unchecked: `/upload` (`app.py:2970`), `/impact/analyze` (`:3058`), `/video/upload`,
  `/enterprise/*`, `/fdd/generate` (`:3520`), `/scenario/generate` (`:6089`),
  `/nextgen/generate-from-release` (`:6166`), batch routes, `/api/review-config`, `/api/estimation/*`,
  `/api/evaluation/score`, `/api/scenarios/build`, `/api/taxonomy/coverage/close-gaps`,
  `/api/copilot/chat`, `/api/test-chat/*`. `POST /api/copilot/projects` (`app.py:6359`) has no role check,
  and owning a project opens owner-only routes.
- **Role required:** `viewer`.
- **Impact:** role model not enforced; denial of wallet for all tenants.
- **Reproduction:** `access/test_ac05_07_08_role_gaps.py::test_ac05_viewer_creates_project_and_llm_job`.
- **Recommended fix:** `Depends(require_permission(Permission.CREATE_JOB))` on every route above; a
  project-creation permission; a matrix test that every `_LLM_ROUTE_PATTERNS` POST rejects a viewer.
- **Regression test:** viewer gets 403 on each LLM POST and on project creation.
- **Applies to live (main)?** Likely — code present on main (`POST /api/copilot/projects` at `app.py:5535`
  and `/upload` at `:2434` on `34174cea` depend only on `get_current_user`).

### VAPT-014 — Studio add-member is a cross-tenant account oracle and forced enrolment

- **Sources:** AC-07.
- **Severity / CVSS:** Medium — 5.4 — `AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:L/A:N`.
- **CWE:** CWE-204, CWE-203, CWE-863. **OWASP 2021:** A01, A07.
- **Status:** Confirmed.
- **Affected:** `core/automation_studio/routes.py:2207-2215` (unknown email 404, known 201 and membership
  inserted), `:2171-2183` (`/governance` returns members' email and account role).
- **Role required:** any user who owns a project (any user, via VAPT-013).
- **Impact:** enumeration of every registered email and its role across orgs (feeds password guessing and
  VAPT-016 lockouts); unsolicited projects appearing in victims' portals (phishing aid).
- **Reproduction:** `access/test_ac05_07_08_role_gaps.py::test_ac07_any_user_enumerates_and_enrols_accounts_across_tenants`.
- **Recommended fix:** restrict additions to the owner's org; identical "invitation sent" response; pending
  membership until accepted; drop `account_role` from `/governance` for non-privileged callers.
- **Regression test:** identical known/unknown responses; cross-org add → 403; no `account_role` in payload.
- **Applies to live (main)?** No — develop-only code.

### VAPT-015 — CSV formula injection in KG test-case export

- **Sources:** AI-06 + INJ-02 (same sink) + INJ-04 (`neutralize_text()` has zero callers and misses
  digit-led DDE payloads). Coordinator hand-confirmed `core/excel_safety.py:69` has no callers.
- **Severity / CVSS:** Medium — 5.4 — `AV:N/AC:L/PR:L/UI:R/S:C/C:L/I:L/A:N`. Victim must open the CSV in a
  spreadsheet (`UI:R`); impact lands in the victim's desktop application (`S:C`).
- **CWE:** CWE-1236. **OWASP 2021:** A03. **OWASP LLM 2025:** LLM05.
- **Status:** Confirmed.
- **Affected:** `app.py:10606` route; sinks `app.py:10778-10788` and fallback `:10796-10803`
  (`csv.DictWriter.writerows(records)` unneutralised). `core/excel_safety.py:69-79` (`neutralize_text`,
  unused, passes `-2+3+cmd|…`). CLAUDE.md states "CSV sinks use `neutralize_text()`" — not true here.
- **Route:** `GET /api/knowledge-graph/modules/{module}/test-cases/download?fmt=csv` (default format).
- **Role required:** any project member who can create test cases (or an injected source document) plants
  it; any user who can see the module downloads it.
- **Impact:** live formulas (HYPERLINK/WEBSERVICE exfiltration; DDE prompts on unhardened Excel).
- **Reproduction:** `injection/test_poc_injection_files.py::test_f2_kg_module_csv_export_emits_live_formula`,
  `::test_f2b_neutralize_text_misses_dde_payload_starting_with_a_digit`;
  `ai/test_poc_ai_injection_sinks.py::test_kg_csv_export_writes_formula_unneutralised`.
- **Recommended fix:** wrap every cell with `csv_safe` at both sites; make `csv_safe` the single CSV helper
  (delete `neutralize_text` or make it delegate); correct the CLAUDE.md statement.
- **Regression test:** AST test that every `csv.writer`/`DictWriter` call in `app.py`/`core/` sits in a
  function calling `csv_safe`; the PoC as a unit test.
- **Applies to live (main)?** Likely — code present on main (`app.py:9798-9816` on `34174cea`, plain
  `writerows(records)`).

### VAPT-016 — Anonymous 24 h account lockout; logout revokes only one token

- **Sources:** AC-10. Related: SEC-114 (per-IP limit, develop only), SEC-116 (download tokens).
- **Severity / CVSS:** Medium — 5.3 — `AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:L`.
- **CWE:** CWE-645, CWE-613. **OWASP 2021:** A07.
- **Status:** Confirmed.
- **Affected:** `core/auth_store.py:20-21,71-121` (3 failures → 24 h lock, counted for anonymous callers),
  `app.py:2830-2860`; per-IP limit 10/min (`app.py:2800-2826`) still allows each IP to lock ~3 accounts a
  minute. `app.py:2942-2956`: logout revokes only the presented `jti`; no per-user revocation epoch;
  download tokens issued before logout keep working for 5 minutes.
- **Role required:** none.
- **Impact:** targeted denial of service against known accounts (VAPT-014 supplies the list); sessions on
  other devices survive logout.
- **Reproduction:** `access/test_ac10_auth_session.py::test_anonymous_attacker_locks_victim_for_24h`,
  `::test_logout_leaves_other_tokens_of_the_same_user_valid`.
- **Recommended fix:** progressive back-off instead of a hard 24 h lock, with user notification;
  `users.tokens_valid_after` checked in `get_current_user`; bind download tokens to the session `jti`.
- **Regression test:** after an "all sessions" logout both tokens return 401; lock follows the back-off.
- **Applies to live (main)?** Likely — code present on main (same 3/24 h constants in `core/auth_store.py`
  on `34174cea`). Main does not have the SEC-114 per-IP limit, so lockout DoS is easier on live.

### VAPT-017 — Unauthenticated `/health` discloses provider stack, formats and version

- **Sources:** CFG-09 (first bullet). Supersedes PRE-004.
- **Severity / CVSS:** Medium — 5.3 — `AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N`. Arithmetic gives Medium; the
  practical impact is low (fingerprinting). Scanners will report it.
- **CWE:** CWE-200. **OWASP 2021:** A05.
- **Status:** Confirmed.
- **Affected:** `app.py:2656-2673` (returns stale `version` "1.3.0", `supported_providers`,
  `supported_formats`, `current_release`).
- **Role required:** none.
- **Impact:** fingerprinting of the LLM vendor stack and accepted upload types.
- **Reproduction:** `config/test_config_exposure_poc.py::test_health_discloses_providers_and_formats`.
- **Recommended fix:** return `{"status": "ok"}` only; move the rest behind authentication.
- **Regression test:** `/health` response has exactly the `status` key.
- **Applies to live (main)?** Likely — observed on the live site during discovery (PRE-004).

### VAPT-018 — Marketing-site build scripts downloadable without login

- **Sources:** CFG-07 + INJ-09.
- **Severity / CVSS:** Medium — 5.3 — `AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N`. Content read through: copy
  and build logic, no secrets found. Practical impact low; scanners will flag source disclosure.
- **CWE:** CWE-538, CWE-540. **OWASP 2021:** A05.
- **Status:** Config weakness.
- **Affected:** `app.py:13077-13121` (`serve_oracle_ai_site`) and the catch-all `StaticFiles` mount
  (`app.py:13160`) serve `static/marketing/oracle-ai-site/{pages.py,build_site.py,build_variant_c.py}`;
  `static/sample_data/*` is also public (appears fictional; confirm).
- **Role required:** none.
- **Impact:** source-code disclosure (low sensitivity).
- **Reproduction:** `config/test_config_exposure_poc.py::test_marketing_build_scripts_public`.
- **Recommended fix:** move build scripts out of `static/` (e.g. `scripts/marketing/`) or allow-list
  servable suffixes.
- **Regression test:** GET of every `*.py`/`*.md` under `static/` returns 404.
- **Applies to live (main)?** Likely — code present on main (the files exist on `34174cea` and `/` is
  mounted as `StaticFiles` at `app.py:12118`). Not requested from the live site.

### VAPT-019 — Customer document text and model output kept indefinitely in LLM call traces

- **Sources:** AI-07. Counter-example to the PRIV-006 statement that no log writes raw prompt text; fold
  into PRIV-006/PRIV-010.
- **Severity / CVSS:** Medium — 4.4 — `AV:L/AC:L/PR:H/UI:N/S:U/C:H/I:N/A:N`. Requires filesystem, backup or
  DB access.
- **CWE:** CWE-532, CWE-312. **OWASP 2021:** A09. **OWASP LLM 2025:** LLM02.
- **Status:** Confirmed (code path); the 2,069 existing files under `logs/diagnostics/` were counted, not
  opened.
- **Affected:** `core/test_generator.py:677,686` (`prompt_preview`/`response_preview`, about 900 chars of
  customer document per call), `core/test_generator.py:4438`, `core/impact_analyzer.py:~3700`,
  `app.py:436-475` (writes `logs/diagnostics/*.json`), `job_history.stats_json` (`core/database.py:265`).
  No retention policy covers `logs/diagnostics/`.
- **Role required:** server/backup/DB access (or anyone who later gains it).
- **Impact:** long-lived copies of customer FDD and test data outside the governed stores.
- **Reproduction:** `ai/test_poc_ai_injection_sinks.py::test_llm_trace_keeps_prompt_and_response_previews`.
- **Recommended fix:** keep counts, hashes and error type only by default; previews only under an explicit
  non-production flag; strip the trace before `stats_json`; add `logs/diagnostics` to
  `core/data_retention.py` (e.g. 14 days).
- **Regression test:** no trace record contains a document substring; retention policy covers the folder.
- **Applies to live (main)?** Likely — code present on main (`prompt_preview`/`response_preview` at
  `core/test_generator.py:624-634` and `DIAGNOSTICS_DIR` in `app.py` on `34174cea`; no
  `core/data_retention.py` on main).

### VAPT-020 — LLM-reaching routes outside the cost/rate gate

- **Sources:** AI-02.
- **Severity / CVSS:** Medium — 4.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:L`.
- **CWE:** CWE-770, CWE-400. **OWASP 2021:** A04. **OWASP LLM 2025:** LLM10.
- **Status:** Confirmed.
- **Affected:** `app.py:2564-2582` (`_LLM_ROUTE_PATTERNS`); `POST /api/studio/projects/{id}/discovery/run`
  with `mode:"ai"` (`core/automation_studio/routes.py:1690-1708`; no cap on `source_ids`, up to 60,000 chars
  each); `POST /api/config-platform/projects/{id}/snapshots`, `.../change-requests/{rid}/prepare`,
  `.../connections/{env}/preflight` (`core/config_platform/routes.py:251,285,516`; each starts an FSCR agent
  session, up to 40 turns). `tests/test_api_authz_matrix.py:380-390` only follows direct calls, so
  functions passed by reference are missed.
- **Role required:** project member with `AUTHOR_AUTOMATION` or config-plan permissions.
- **Impact:** unmetered model spend and starvation of shared providers.
- **Reproduction:** `ai/test_poc_ai_gate_budget.py::test_llm_routes_outside_gate`,
  `::test_discovery_ai_mode_reaches_model`, `::test_matrix_static_walker_misses_by_reference_calls`.
- **Recommended fix:** add the four routes to the gate; cap `source_ids` and total characters; make the
  matrix walker treat marker functions passed as arguments as hits; put a budget check inside `chat_turn`.
- **Regression test:** extended matrix test fails on by-reference markers; `_is_llm_route()` true for the
  four paths.
- **Applies to live (main)?** No — develop-only code.

### VAPT-021 — Tool-calling agents and Copilot bypass the per-call daily budget

- **Sources:** AI-03. **Extends SEC-080's known gap** (adds the FSCR session agent and Studio AI discovery,
  and notes that usage is not even recorded).
- **Severity / CVSS:** Medium — 4.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:L`.
- **CWE:** CWE-770. **OWASP 2021:** A04. **OWASP LLM 2025:** LLM10.
- **Status:** Confirmed.
- **Affected:** `core/config_platform/tool_llm.py:117-139` (`chat_turn`: no `check_call_budget`, no
  `record_llm_call`); `core/copilot/rag/query_engine.py:295` (`_call_llm`, same).
- **Role required:** authenticated user of Copilot, config assistant or Studio discovery.
- **Impact:** spend invisible to `MAX_DAILY_COST_USD`, before and after the fact.
- **Reproduction:** `ai/test_poc_ai_gate_budget.py::test_tool_llm_bypasses_daily_budget`.
- **Recommended fix:** `check_call_budget` before and `record_llm_call` after each provider attempt in both
  functions.
- **Regression test:** the PoC inverted (`chat_turn` raises `CostLimitError` when over budget).
- **Applies to live (main)?** Partly — `tool_llm.py` is develop-only; Copilot `_call_llm` exists on
  `34174cea` (`query_engine.py:282`) without a budget check.

### VAPT-022 — Test-chat runs the local Claude Code CLI as the server user

- **Sources:** AI-05 + INJ-07 (prompt passed as positional argv with no `--`).
- **Severity / CVSS:** Medium — 4.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:N/A:N` (if the context leak is
  confirmed).
- **CWE:** CWE-200, CWE-214, CWE-88. **OWASP 2021:** A05. **OWASP LLM 2025:** LLM07 System Prompt Leakage,
  LLM02.
- **Status:** Potential. Process facts confirmed in code; leakage of repository instructions/memory not
  executed.
- **Affected:** `core/test_generator.py:448-500` (`_call_claude_code`: `Popen` with no `cwd`, no `env`, no
  settings isolation, prompt in argv); `app.py:8927,8939` (`_TEST_CHAT_PRIMARY_PROVIDER = "claude_code"`).
- **Role required:** any test-chat user.
- **Impact:** if the CLI loads the repository's `CLAUDE.md`, hooks and the operator's memory notes, a user
  could extract internal architecture and security notes through `reply_hint`; project hooks run per
  customer request. Confirmed regardless: customer text is visible in the process list (`ps`), and the call
  runs on the operator's personal subscription outside platform keys, budget and provider policy.
- **Reproduction:** `ai/test_poc_ai_injection_sinks.py::test_claude_code_cli_runs_in_server_cwd_with_project_settings`.
- **Recommended fix:** do not use `claude_code` as a production provider (gate on `ENV`); if kept, run in an
  empty temp `cwd` with a minimal `env`, disable setting sources and MCP, and pass the prompt on stdin.
- **Regression test:** `Popen` kwargs include an empty temp `cwd` and minimal `env`; prompt not in argv.
- **Applies to live (main)?** Likely — code present on main (`_call_claude_code` at
  `core/test_generator.py:408` and `_TEST_CHAT_PRIMARY_PROVIDER = "claude_code"` at `app.py:8010` on
  `34174cea`). Whether the `claude` CLI is installed and logged in on the production host is unknown.

### VAPT-023 — No segregation of duties; approval does not gate execution

- **Sources:** AC-09.
- **Severity / CVSS:** Medium — 4.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:N`. Runs are DEV/TEST only (PROD
  refused), so integrity impact is limited.
- **CWE:** CWE-841, CWE-654. **OWASP 2021:** A04.
- **Status:** Confirmed (design).
- **Affected:** Studio approval `core/automation_studio/routes.py:786-797` (no author ≠ approver check;
  DRAFT → APPROVED allowed); process review `:1731-1740`; runs accept drafts
  (`core/automation_studio/service.py:70-75,126-131,157`, `worker.py:72`, `routes.py:2026-2027`); flow
  version approve `app.py:8393` (owner approves own); config `core/config_change.py:189-224` (same person
  may give plan and execution approval).
- **Role required:** analyst (draft runs) / project_admin (self-approval).
- **Impact:** unreviewed automation runs; "two approvals" can be two clicks by one person.
- **Reproduction:** `access/test_ac09_studio_sod.py::test_draft_runs_without_approval_and_author_self_approves`.
- **Recommended fix:** record submitter; refuse author/submitter approval; require `IN_REVIEW`; default
  `allow_draft=False` for scheduled and suite runs; pin component versions; refuse
  `approver_id == plan_approved_by` unless `CONFIG_ALLOW_SELF_APPROVAL`.
- **Regression test:** self-approval → 409; scheduled DRAFT refused; same user for both config approvals
  refused.
- **Applies to live (main)?** Partly — Studio and config platform are develop-only; flow-version
  approve/reject routes exist on `34174cea` (`app.py:7499,7517`), not analysed in depth.

### VAPT-024 — Log forging via CR/LF in development-format logs

- **Sources:** CFG-06.
- **Severity / CVSS:** Medium — 4.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:N`.
- **CWE:** CWE-117. **OWASP 2021:** A09.
- **Status:** Config weakness (applies when `ENV` is not `production`, which is also how `start_server.sh`
  writes `app.log`).
- **Affected:** `core/logging_config.py:94-103,124-127` (`_DevFormatter` does not escape CR/LF).
- **Role required:** authenticated user supplying a logged value (email, filename, release code).
- **Impact:** forged log lines that mislead incident investigation.
- **Reproduction:** `config/test_config_exposure_poc.py::test_dev_formatter_allows_log_forging`.
- **Recommended fix:** escape `\r`/`\n` in the formatted message; run production with `ENV=production`
  (JSON logs); also mask JWT-shaped strings.
- **Regression test:** formatted output of a CRLF argument has no raw newline before any traceback.
- **Applies to live (main)?** Likely — code present on main (plain `logging.Formatter(_DEV_FORMAT)` in
  non-production mode on `34174cea`).

### VAPT-025 — Uploads buffered before size checks; unused, unvalidated `/api/batch/upload`

- **Sources:** INJ-05 + INJ-06. The batch route was noted in the tracker's SEC-080..109 section as "reported
  but intentionally not fixed".
- **Severity / CVSS:** Medium — 4.3 — `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:L`.
- **CWE:** CWE-770, CWE-434. **OWASP 2021:** A04.
- **Status:** Confirmed (code read).
- **Affected:** `app.py:12871-12911` (`/api/batch/upload`: reads every part, no type allow-list, no per-file
  cap, unverified `project_id`; `core/batch_processor.py:62-97` never runs it); full-body reads before size
  checks at `app.py:3246` (`/video/upload`), `~3500`, `~3551/3609` (FDD), `9417` (copilot upload), `~5443`
  (Config Review). Bounded only by the request guard (1024 MB).
- **Role required:** any authenticated user.
- **Impact:** memory pressure up to ~1 GB per request on a single-process server.
- **Reproduction:** code read; no dedicated PoC.
- **Recommended fix:** remove `/api/batch/upload` or give it the same controls as `/batch/upload`; use
  `_read_upload_limited(file, max_mb)` everywhere.
- **Regression test:** oversize upload to each route is rejected before the full body is read.
- **Applies to live (main)?** Likely — code present on main (`/api/batch/upload` at `app.py:11845` on
  `34174cea`; main also lacks the request guard, so the outer bound is weaker).

### VAPT-026 — Automation Studio environment URL allows internal targets (SSRF)

- **Sources:** CFG-03.
- **Severity / CVSS:** Medium — 4.1 — `AV:N/AC:L/PR:H/UI:N/S:C/C:L/I:N/A:N`. Higher if the local
  Playwright runner screenshots a sensitive internal UI into readable evidence.
- **CWE:** CWE-918. **OWASP 2021:** A10.
- **Status:** Confirmed for the connection check (mocked transport); browser-runner path not executed.
- **Affected:** `core/automation_studio/redaction.py:53-68` (`normalize_base_url` checks scheme and
  characters only), `core/automation_studio/routes.py:296-316` (`_clean_env`), `:470-525` (`check_env`
  follows redirects within user-supplied `allowed_hosts`), `core/automation_studio/playwright_driver.py:99-112,273-278`.
- **Role required:** `project_admin` on one project (demo accounts hold it).
- **Impact:** blind SSRF and port/TLS probing of the portal's network; with the local runner, rendering and
  screenshotting internal HTTPS UIs.
- **Reproduction:** `config/test_config_exposure_poc.py::test_studio_base_url_accepts_internal_targets`,
  `::test_studio_connection_check_requests_internal_url`.
- **Recommended fix:** `validate_outbound_url` on `base_url` and every `allowed_hosts` entry; pinned
  resolution per redirect hop; abort non-public requests in Playwright routing; private targets only via an
  admin-approved flag for the `agent` runner.
- **Regression test:** environment with `https://10.0.0.5` → 422; `check_env` to a 10/8 host makes no
  request.
- **Applies to live (main)?** No — develop-only code.

### VAPT-027 — Security events are not logged

- **Sources:** CFG-05.
- **Severity / CVSS:** Medium — n/a (detective control; severity by judgement against CERT-In logging
  expectations).
- **CWE:** CWE-778. **OWASP 2021:** A09.
- **Status:** Confirmed.
- **Affected:** `core/rbac.py:93-125` (403s not logged or audited), `core/auth.py` `get_current_user` (401s
  not logged), `app.py:2843-2845` (locked-account attempt returns 423 before audit), `app.py:2835-2837`
  (per-IP 429 not logged); cross-tenant 404s are silent. `AuditEvent.PERMISSION_DENIED` is emitted only on
  the capability-gate job path (`app.py:1627,1644`).
- **Role required:** n/a.
- **Impact:** brute force, IDOR probing and privilege-escalation attempts leave no trace; weakens incident
  response and CERT-In reporting.
- **Reproduction:** `config/test_config_exposure_poc.py::test_privileged_route_403_not_audited`.
- **Recommended fix:** one `log_security_event(kind, request, user_id, detail)` helper writing `audit_log`
  plus a WARNING with IP, path, method and user; call it from `require_*` denials, token failures
  (rate-limited), 423/429 on login and `ScopeDeniedError`/project 404s. Record 180-day log retention in ops.
- **Regression test:** one audit event each for a privileged-route denial, an RBAC denial, a revoked token
  and a locked account, with IP and path.
- **Applies to live (main)?** Likely — code present on main (`core/rbac.py` on `34174cea` has no logging in
  its denial paths).

### VAPT-028 — End-of-life Python 3.9 runtime and known-vulnerable dependencies

- **Sources:** pip-audit / npm audit (Section 6). Related: SEC-020..039.
- **Severity / CVSS:** Medium — n/a (aggregate; per-CVE reachability not re-analysed in this stage).
- **CWE:** CWE-1104, CWE-1395. **OWASP 2021:** A06 Vulnerable and Outdated Components.
- **Status:** Confirmed (presence of known-vulnerable versions and an EOL runtime).
- **Affected:** `requirements.txt` on Python 3.9.6 (EOL October 2025).
- **Impact:** 101 published advisories in 18 packages; 97 cannot be fixed without Python ≥ 3.10.
- **Recommended fix:** move to a supported Python (3.12/3.13) and re-pin; until then move `urllib3` to the
  highest version `oci` allows on 3.9 (2.6.3 fixes 4 of 7).
- **Regression test:** CI step running `pip-audit` with a fail threshold; full `./dev/verify.py` on the new
  interpreter.
- **Applies to live (main)?** Likely — same Python 3.9.6 runtime per discovery; main's pins are older.

### VAPT-029 — Job-stat strings rendered without escaping

- **Sources:** CS-03. **Low — 3.7** — `AV:N/AC:H/PR:L/UI:R/S:U/C:L/I:L/A:N`. CWE-79, A03. **Status:**
  Potential (self-only today: `/history` returns the caller's own jobs).
- **Affected:** `static/portal.js:3290` (`s.oracle_module`), `:5317` (`Module: <strong>${module}</strong>`).
- **Fix:** `escapeHtml()` both values. **Regression test:** grep/lint test for unescaped stats
  interpolation. **PoC:** none (code read). **Applies to live:** same lines present on main
  (`portal.js:3168, 5116`).

### VAPT-030 — Prompt-injection fencing only on Copilot

- **Sources:** AI-04. **Low — 3.5** — `AV:N/AC:L/PR:L/UI:R/S:U/C:N/I:L/A:N`. CWE-1427. A03; LLM01.
  **Status:** Confirmed (design weakness; effect bounded — Fusion writes still need `validate_plan` and two
  human approvals).
- **Affected:** `core/test_generator.py:1557-1610`, `core/automation_studio/discovery.py:219`,
  `agent/config_assistant.py:187`, `core/impact_analyzer.py`, `core/video_analyzer.py`,
  `generators/fdd_generator.py`, `core/design_extraction.py`, `core/chat_router.py:121`. Contrast:
  `core/copilot/rag/role_prompts.py:196-270`. CLAUDE.md's "retrieved text is fenced" is true only for
  Copilot.
- **Impact:** a crafted document can steer requirements, test cases, impact severity ("no impact"), FDD
  content and assistant plans; also the delivery vector for VAPT-002/003/015.
- **PoC:** `ai/test_poc_ai_injection_sinks.py::test_discovery_fence_is_forgeable_and_unneutralised`,
  `::test_requirement_extraction_prompt_embeds_raw_document`.
- **Fix:** shared `core/prompt_safety.py` (`fence()`, `UNTRUSTED_RULE`) used by every builder and for tool
  results. **Regression test:** each builder neutralises a forged closing delimiter and includes the rule.
  **Applies to live:** Partly (the test-generation, impact and FDD builders exist on main; Studio and config
  assistant are develop-only).

### VAPT-031 — Outbound URL validator treats 100.64.0.0/10 as public

- **Sources:** CFG-02. **Low — 3.5** — `AV:N/AC:H/PR:L/UI:N/S:C/C:L/I:N/A:N`. CWE-918, A10. **Status:**
  Confirmed (mocked resolver).
- **Affected:** `core/url_safety.py:41-45` (`_is_public` uses a deny-list of address classes; on Python
  3.9.6 `100.64.0.1` is not `is_private`). Reaches webhooks, Slack, Jira, integration probe, plugin config.
- **PoC:** `config/test_config_exposure_poc.py::test_cgnat_range_passes_outbound_validation`.
- **Fix:** `is_global and not is_multicast` after unwrapping mapped/6to4/Teredo; reject `64:ff9b::/96`.
  **Regression test:** parametrise 100.64.0.1, 100.100.100.200, 192.0.0.1, 198.18.0.1, NAT64 and 6to4
  forms → `UnsafeURLError`. **Applies to live:** same deny-list `_is_public` on main.

### VAPT-032 — Studio runner tokens never expire; recorder claim unthrottled

- **Sources:** AC-11. **Low — 3.3** — `AV:N/AC:H/PR:H/UI:N/S:U/C:L/I:L/A:N`. CWE-324, CWE-307. A07.
  **Status:** Confirmed (design).
- **Affected:** `core/automation_studio/store.py:1167-1179` (no expiry/rotation), `routes.py:1989-2055`
  (claim hands stored env passwords to any valid token), `routes.py:1542` (anonymous recorder claim, no
  rate limit; 48-bit codes, 2 h validity).
- **Fix:** token TTL and rotation endpoint; revalidate the registering user's permission on heartbeat and
  claim; per-IP limit on recorder claim. **Regression test:** expired token rejected; claim throttled.
  **PoC:** none (code read). **Applies to live:** No — develop-only code.

### VAPT-033 — Outer-middleware responses lack CSP and framing headers

- **Sources:** CFG-04. **Low — 3.1** — `AV:N/AC:H/PR:N/UI:R/S:U/C:N/I:L/A:N`. CWE-693, CWE-1021. A05.
  **Status:** Confirmed.
- **Affected:** `app.py:2475` (`add_security_headers` registered inside `cost_and_rate_gate` `:2611`,
  `SelectiveGZipMiddleware` `:2647`, `RequestGuardMiddleware` `:2650`); 500s from `ServerErrorMiddleware`.
- **PoC:** `config/test_config_exposure_poc.py::test_request_guard_and_rate_gate_responses_lack_security_headers`.
- **Fix:** pure-ASGI header middleware added last (outermost). **Regression test:** guard 401/413, gate 429,
  forced 500, static 404 and `/health` all carry the four headers. **Applies to live:** Unknown/needs check
  (request guard is develop-only).

### VAPT-034 — Release code reaches a filesystem path unvalidated

- **Sources:** INJ-03. **Low — 3.1** — `AV:N/AC:H/PR:L/UI:N/S:U/C:L/I:N/A:N`. CWE-22. A01. **Status:**
  Confirmed on a case-insensitive filesystem (macOS); on case-sensitive Linux `.upper()` largely neuters it.
  Production OS unknown.
- **Affected:** `core/oracle_intelligence/release_engine.py:303-325` via `GET /api/intelligence/compare`
  (`app.py:11031`) and `/download` (`:11046`).
- **PoC:** `injection/test_poc_injection_files.py::test_f3_release_engine_reads_json_outside_release_features`.
- **Fix:** validate with `^\d{2}[A-D]$` at the route and in the loader; resolve and contain under
  `data/release_features`. **Regression test:** `from_release=../../x` → 422. **Applies to live:** code
  present on main (`release_engine.py:303-312`).

### VAPT-035 — Notification webhook URL kept in un-scoped `localStorage`

- **Sources:** CS-05. **Low — 2.5** — `AV:L/AC:H/PR:N/UI:R/S:U/C:L/I:N/A:N` (reviewer's 2.0 corrected).
  CWE-922, CWE-312. A04. **Status:** Confirmed.
- **Affected:** `static/portal.js:4978-4991` (`localStorage['notify_webhook']`, not per user, not cleared on
  logout).
- **Impact:** on a shared browser, the next user's job notices go to the previous user's webhook.
- **Fix:** key by user id and clear on logout, or store server-side. **Regression test:** node test that
  logout removes the key. **PoC:** none (code read). **Applies to live:** present on main
  (`portal.js:4778-4785`).

### VAPT-036 to VAPT-041 — Informational

| ID | Source | Observation | Where | Suggested action |
|---|---|---|---|---|
| VAPT-036 | CS-04 | Three inline handlers hand-quote a JS string (`iaDetailInit('${jobId}')`) instead of `jsArg`; safe today only because of a regex about 70 lines away | `static/portal.js:9585,9625,9651` (also `:7251`, `:10589` with internal values) | Use `jsArg`; add a lint test for `on\w+="[^"]*'\$\{` |
| VAPT-037 | CS-07 | CORS `allow_credentials=True` with an explicit localhost list; benign because auth is bearer-only, but a future `ALLOWED_ORIGINS=*` would reflect origins with credentials | `app.py:2446-2452`, `core/settings.py:243-248` | `allow_credentials=False`; reject `*` at startup; set the production origin |
| VAPT-038 | CS-06 | Event booth keeps the visitor's work email in `sessionStorage` until the lead saves (documented) | `static/marketing/oracle-ai-site/event-26d-impact/app.js:208-228` | Clear on idle timeout if kiosks are used |
| VAPT-039 | CFG-10 | `str(e)` returned only for controlled exception types; `UnsafeURLError` distinguishes "could not resolve" from "private address" (small DNS oracle, CWE-204) | `app.py:1883, 5244, 10521` etc. | One generic message for both URL errors |
| VAPT-040 | INJ-08 | Content-Disposition filename from a raw path parameter; `"`/`;` alter parameters (CR/LF rejected by the server) | `app.py:10776-10787` | `re.sub(r"[^A-Za-z0-9._-]", "_", …)` |
| VAPT-041 | INJ-10 (related) | `GET …/release-cycles/{release}/evidence-pack` calls `get_or_create_cycle` with an unvalidated release string, so a GET creates DB state (pilot project only) | `app.py:7329-7349` | Validate release code; do not create state on GET |

---

## 5. Previously known items still open

These were reported in `00-discovery-and-scope.md` §7 or the remediation tracker and are not given new
VAPT IDs. Variants found in this stage are attached here.

| ID | Item | Provisional severity | Stage B notes |
|---|---|---|---|
| PRE-001 | `/api/docs` and `/openapi.json` public on **live** | Medium | On `develop` they are off only when `ENV=production` (VAPT-001 dependency). On `main` they are always on. |
| PRE-002 | Retired `/auth/save-key` still live | Medium | Develop removed it; VAPT-004 is the develop-side equivalent concern. |
| PRE-003 | `server: uvicorn` / `via: Caddy` disclosed (SEC-117) | Informational | Unchanged. |
| PRE-004 | `/health` disclosure | — | **Superseded by VAPT-017.** |
| PRE-005 | SEC-044 stale chat-session project grant | High | VAPT-005 is a second, never-checked producer for the same consumer; fixing SEC-044 at the consumer closes both. |
| PRE-006 | SEC-045 job owner keeps reading project-scoped artifacts | Medium–High | Additional variants: `GET /status/{job_id}`, `GET /api/jobs/{job_id}/process-map`, `GET /api/readiness/{job_id}`, `POST /api/fdd/{job_id}/approve`, `DELETE /jobs/{job_id}`. |
| PRE-007 | SEC-043 demo accounts treated as privileged (visibility) | High if used outside InfoBeans | Write and PII variants are VAPT-004. |
| PRE-008 | No MFA, no password change/reset | Low–Medium (design) | Unchanged; admin CLI unlock only. |
| PRE-009 | Production user passwords not checked against defaults/leaked values | Not tested | Now more urgent because of VAPT-001. |
| SEC-003 | Postgres committed default password and code fallback | High (tracker) | Still open per tracker; not re-tested. |
| SEC-116 | Download token not bound to a path | (tracker) | Variant: download tokens also outlive logout (VAPT-016). |

---

## 6. Dependencies and runtime

| Check | Result |
|---|---|
| pip-audit (`requirements.txt`, Python 3.9.6) | **101 vulnerabilities in 18 packages.** 97 of 101 need Python ≥ 3.10 to fix. Only `urllib3` can move on 3.9 (to 2.6.3, fixes 4 of its 7), constrained by `oci`. |
| Python 3.13.1 dry-run resolve | The unchanged `requirements.txt` resolved (137 packages). **Resolution only** — runtime compatibility of the application on 3.13 was not tested. |
| npm audit | 0 vulnerabilities. |
| Runtime | Python 3.9.6, end-of-life since October 2025 (VAPT-028). |
| Known mitigated item | `python-jose` unpatched CVE mitigated by explicit `algorithms=["HS256"]` on every decode (tracker SEC-020..039). |

Per-CVE reachability was analysed in the earlier SEC-020..039 pass (`docs/security/evidence/`); it was not
repeated here. The practical conclusion is unchanged: the runtime upgrade is the fix.

## 7. Secrets

| Check | Result |
|---|---|
| gitleaks (tree and history) and `scripts/scan_secrets.py --history` | The only real secret in history is an Anthropic API key in `.env.example` line 13, introduced in commit `dfd15466`. It is **revoked** (SEC-001, confirmed 2026-11-09). A history purge is prepared but **not executed**. |
| Working-tree hits | Known defaults, test fixtures and false positives. |
| Committed default passwords | `core/seed_accounts.py` carries default passwords for four seeded accounts (VAPT-001). They are not "leaked secrets" in the scanner sense but become live credentials under VAPT-001's conditions. Values are not reproduced in this report. |
| Postgres default password | Still committed as a code fallback (SEC-003, open). |

## 8. SAST tool triage

| Tool | Raw result | Triage |
|---|---|---|
| bandit | 81 medium/high: B608 ×74 (string-built SQL), B324 ×5 (weak hash), B104 (bind all interfaces), B310 (urlopen) | B608: the injection reviewer independently checked all 79 SQL string-built sites — every one binds values or uses allow-lists/constants, **no SQL injection**. B324: SHA-1/MD5 for non-security IDs/ETags. B104: real, reported as VAPT-010. B310: `core/source_catalog.py:192` opens committed catalog URLs only. Prior triage: `docs/security/evidence/bandit-triage.txt`. |
| semgrep (OWASP, Python, JavaScript rulesets; 247 files) | 9 results | All false positives: 5 SHA-1 for non-security IDs/ETags; 2 logger lines that log provider names, not keys; 1 `chmod 0700`; 1 rate-limit key f-string. |
| semgrep coverage gap | 2 rules timed out on `app.py` | **Not covered** for that file. Manual review partly compensates (Section 9) but this is a stated gap. |
| Baseline security tests | 126 passed, 3 xfailed (SEC-043/044/045), 1 xpassed (stale SEC-111 xfail marker — remove it) | In-process, `develop`. |

## 9. Checked and found sound

Consolidated from the five reviewer reports (full detail in `evidence/static/`). "Sound" means no issue
was found in code; none of this was validated against a running instance.

**Authentication and session**
- JWT: HS256 pinned on decode; secret from `PORTAL_JWT_SECRET`, fatal if missing in production; 12 h expiry;
  `jti` on every token, revocation checked per request; user reloaded per request, so demotion or deletion
  is immediate. Download tokens: GET-only, query-string only, refused as bearer.
- Login lockout is atomic (single conditional UPSERT); unknown emails are counted, pay bcrypt cost and get
  identical 401/423 responses — no enumeration via login. Per-IP limiter present on `develop` (SEC-114).
- Self-registration closed (403). No account-role or user-management route exists. Seeded production
  accounts without an env password are not provisioned **when `ENV=production`** (see VAPT-001).
- No cookies are used for auth; CSRF not applicable. Token kept in `sessionStorage`, not `localStorage`.

**Authorization and tenancy**
- Studio store reads/writes filter `project_id=? AND id=?` throughout; referenced objects re-checked against
  the project; evidence names regex- and path-confined.
- Studio agent and recorder tokens cannot reach other projects' runs; requester access revalidated at
  claim/check/finish; agent cannot self-assign environments; server re-derives verdicts.
- Config platform: records fetched by `(project_id, id)`; state machine with compare-and-set; plan
  hash-bound; execution approval bound to argv hash, workspace files, FSCR commit, baseline and instance,
  with TTL; writes need a privileged approver and DEV/TEST tier; requester cannot approve by default.
- Copilot project routes, executions, flows, objects, suites, env profiles take `project_id` in SQL; impact
  jobs go through `_load_authorized_completed_impact_job`.
- Chat sessions user-bound; `/api/copilot/chat` re-verifies `project_id` per call; batch status/download
  owner-only; `/api/v1/workflows/run` and `/api/audit` scoped.
- Copilot RAG: `resolve_scope` before collection selection; per-project collection only; semantic TC index
  pushes `project_id` into the Chroma filter and fails closed.
- Mass assignment: Pydantic models or explicit allow-lists everywhere checked; identity fields always from
  the token or path.

**Execution webhook and integrations**
- HMAC-SHA256 over `timestamp.body`, `compare_digest`, timestamp window, rotation grace, idempotency on
  `(source_id, delivery_id)`; project derived from the source row only.
- Outbound requests: DNS pinning at the four request sites; `follow_redirects=False` on user-influenced
  clients; ingesters follow redirects only for server-configured Oracle URLs; agent tools allow-listed and
  file-jailed. Workflow loader uses `PORTAL_URL` from env only.

**AI controls**
- FSCR boundary (`core/fscr/session_tools.py`): router-first loading, unlisted scripts treated as side
  effects, flag-evasion refused, path jail, side effects recorded not run, approved command re-verified.
  Model output cannot cause a Fusion write without both approvals.
- Configuration Assistant tools are read-only except `submit_plan` (DRAFT only, validated, project-scoped).
- Studio discovery keeps steps only with a verbatim quote; generated flows never contain model-written
  locators or scripts.
- Platform keys listing shows only the last 4 characters; one-off keys not persisted; job params redact
  keys; provider errors not reflected. No anonymous LLM path.

**Injection and files**
- No SQL injection across 79 string-built SQL sites; Postgres shim placeholder translation is literal-aware.
- No `shell=True`, `os.system`, `os.popen`; all subprocess calls use list argv with validated inputs.
- No `eval`/`exec`/`pickle`/`yaml.load`/Jinja2 on user data; prompt store uses `safe_substitute`.
- XXE: `defusedxml` active for openpyxl; python-docx with `resolve_entities=False`; no `xlrd`.
- Every `.xlsx` save preceded by `harden_workbook` (14 sites verified); lead CSV uses `csv_safe`.
- Upload names are UUID-prefixed basenames; no `extractall`; batch ZIP members size-capped; download routes
  serve server-recorded paths or regex-gated, resolve-and-contain paths.

**Client side and headers**
- `escapeHtml`, `jsArg`, `safeHref`, `safeExternalUrl` and per-page escapers are correct for their contexts;
  most renderers use them (list in `evidence/static/client-side.md`).
- No `eval`/`new Function`/string timers/`document.write` in first-party SPA code (the `'unsafe-eval'`
  exemption is limited to the marketing video bundles, SEC-111 fixed on develop).
- No open redirect; client routing maps only to existing page ids.
- `X-Frame-Options: DENY` and `frame-ancestors 'none'` (except the exact video-bundle paths);
  `form-action`, `base-uri`, `connect-src 'self'` restricted; HSTS only over HTTPS; `no-store` on `/auth/*`.
- No `debug=True`, `reload=False`; generic 500 body; `_server_error` helpers; `str(e)` blocked in broad
  handlers by a test.
- Fernet key: env first, then 0600 file, fatal in production when missing.
- Log redaction masks provider key shapes and Authorization headers.

## 10. Open questions for operations

These cannot be answered from the repository and directly change the severity of several findings. Values
should be confirmed by someone with server access, with secrets redacted.

| # | Question | Affects |
|---|---|---|
| Q1 | Does the production process run with `ENV=production`? (Note: `main` does not gate seeding on `ENV` at all.) | VAPT-001, VAPT-024, PRE-001 |
| Q2 | Are `SUPERADMIN_PASSWORD`, `ORACLEADMIN_PASSWORD`, `DEMO1_PASSWORD`, `DEMO2_PASSWORD` set to unique strong values in production's environment? | VAPT-001 |
| Q3 | Who holds the demo1/demo2 credentials, and are they shared with clients or prospects? | VAPT-004, PRE-007 |
| Q4 | Production OS and filesystem (case-sensitive?) | VAPT-034 |
| Q5 | Is port 8000 reachable from the internet, or only from Caddy on loopback? Is `HOST` set? | VAPT-010 |
| Q6 | Caddy configuration: TLS versions/ciphers, headers added or stripped, request-body limits, proxy headers; `FORWARDED_ALLOW_IPS`; is `request.client.host` the real client? | VAPT-010, VAPT-016, SEC-119, Stage D |
| Q7 | `ALLOWED_ORIGINS`, `ENABLE_API_DOCS`, `STUDIO_ALLOW_LOOPBACK_HTTP`, `LOG_LEVEL`, `PORTAL_JWT_SECRET` and Fernet key presence | VAPT-037, PRE-001, VAPT-026 |
| Q8 | Is the `claude` CLI installed and logged in on the production host, and under which account? | VAPT-022 |
| Q9 | How long are `logs/diagnostics/`, `app.log` and backups retained, and who can read them? | VAPT-019, VAPT-027 (CERT-In 180-day log retention) |
| Q10 | Is `fusion_test_studio` (port 8090) deployed anywhere reachable? | Scope |
| Q11 | Which commit will be live during the external VAPT (`main` today, `develop` after merge)? | All "applies to live" verdicts |

## 11. Deviations from the reviewers' reports

- **Merged:** INJ-02 + AI-06 + INJ-04 → VAPT-015; AC-08 + AI-08 → VAPT-004; AI-01 + INJ-10 → VAPT-006;
  AI-05 + INJ-07 → VAPT-022; CFG-07 + INJ-09 → VAPT-018; INJ-05 + INJ-06 → VAPT-025; CFG-09 + PRE-004 →
  VAPT-017.
- **CVSS arithmetic corrected:** CS-01 and CS-02 (`…/S:C/C:H/I:H/A:N` with `AC:H/PR:L/UI:R`) score 7.7,
  not 7.5; AC-11 vector scores 3.3, not 3.1; CS-05 vector scores 2.5, not 2.0.
- **Re-scored:** AC-08/AI-08 reviewers proposed 6.0 (with `C:H/I:L/A:L`) and 9.1 (`S:C`, all High). We
  scored 7.2 (`PR:H/S:U/C:H/I:H/A:H`): key replacement and prompt-version writes are high integrity, key
  deletion is high availability, and scope change is not justified because all impacted assets belong to
  the portal. AC-01 and AI-01 kept at 6.5 (Medium) even though reviewers called them High business impact;
  the business priority is noted in the entries.
- **Severity by judgement (no vector):** VAPT-027 (logging) and VAPT-028 (dependencies).
- **Status mapping:** reviewer "WEAKNESS" items became Confirmed (when the behaviour was shown in code),
  Config weakness (when they depend on deployment settings) or were merged; "DESIGN" items became
  Confirmed with a design note.

---

## Addendum (2026-11-10): local re-verification

The findings above were written against the static review of 2026-11-10 and are unchanged. A later local re-run of VAPT-001 to VAPT-015 (regression tests, the original PoCs and the Chromium XSS PoCs, all in-process) is recorded in [09-local-reverification-2026-11-10.md](09-local-reverification-2026-11-10.md): VAPT-001, 002 and 003 are fixed locally, VAPT-004 is partly fixed locally, and VAPT-005 to 015 still reproduce. It also adds VAPT-042. None of this has been verified on a deployed system.
