# Role and Access-Control Matrix

> **Internal pre-assessment only — not a CERT-In audit.** Branch `develop` `d27cd210`, 2026-11-10.
>
> **Every row is static (code) — not yet validated against a running staging instance.** "Observed in
> code" means what the route's dependencies and helper functions allow when read and, where a PoC exists,
> when exercised in-process with a temporary database. It does not describe the live site, which runs
> `main` (see `02-detailed-vapt-report.md` §1.3).

Sources: `evidence/static/access-control.md` (role-vs-function matrix), `evidence/static/ai-risks.md`,
`evidence/static/config-exposure.md`, `core/rbac.py`, `core/database.py` visibility helpers.

## 1. Principals

| Principal | Defined in | Notes |
|---|---|---|
| Anonymous | — | Public allow-list only (health, login/logout/register, event-booth catalogue + lead POST, `/api/copilot/roles`, execution webhook, static pages, Studio token routes) |
| `viewer` | `core/rbac.py:44` | Intended: view jobs and KB only |
| `analyst` (legacy `user` → analyst) | `core/rbac.py` | Intended: create jobs, author automation |
| `project_admin` | `core/rbac.py` | Default customer role; approve/manage automation, plugins |
| `org_admin` | `core/rbac.py:52-54` | Customer tenant admin; also holds `VIEW_AUDIT` and `MANAGE_INGESTION` |
| `super_admin` | `core/rbac.py` | Bypasses permission checks; sees all projects |
| Privileged demo accounts (demo1/demo2) | `core/rbac.py:80-90`, `core/seed_accounts.py:108-126` | Role `project_admin`, but `is_privileged_user()` returns true → pass every `require_privileged()` gate (SEC-043, VAPT-004) |
| Project owner | `copilot_projects.owner` | Owner-only routes use `get_project()` |
| Project member (membership role viewer/analyst/project_admin) | `project_members` | Membership is binary: the stored role is **not interpreted** (VAPT-008); the member acts with their account role |
| Non-member | — | Authenticated, project not visible |
| Studio recorder session token | `core/automation_studio/` | Pairing code → token; re-checks the user's project access each call |
| Studio runner (agent) token (`qwa_…`) | `core/automation_studio/store.py:1167-1179` | Per project; no expiry (VAPT-032) |
| Execution webhook source | `app.py:12320-12375` | Per-source HMAC secret, provisioned by script |
| Event-booth visitor | public | Anonymous; lead POST rate-limited |

Legend for the matrix: **own** = must be project owner; **vis** = owner, explicit member or super_admin;
**priv** = super_admin or demo1/demo2; "acct role" = governed by account role, not membership role.

## 2. Matrix: functions × roles

### 2.1 Projects, membership and jobs

| Function (route / check) | Expected | Observed in code | Gap |
|---|---|---|---|
| Create project — `POST /api/copilot/projects` (`app.py:6359`, no role check) | analyst+ (or org_admin) per product decision; not viewer | **Any authenticated role, including viewer** | **Yes — VAPT-013** |
| Add/remove project member — Studio `…/members` (`routes.py:2209-2222`) | Owner or super_admin; same org; invitee consents | Owner (any account role) or super_admin; **any user on the platform by email**, no consent; known/unknown email distinguishable | **Yes — VAPT-014** |
| Membership role (viewer/analyst/project_admin) | Limits the member's powers in that project | Stored, never used; member acts with account role | **Yes — VAPT-008** |
| Change own/other account role; ownership transfer | Super_admin only | No route exists (script only) | No |
| Create/run LLM job — `/upload`, `/impact/analyze`, `/fdd/generate`, `/scenario/generate`, `/api/copilot/chat`, `/api/test-chat/*` … | analyst+ (`CREATE_JOB`); project link only if visible | **Any authenticated role, including viewer** (`CREATE_JOB` checked only on flow-builder routes); project link requires owner | **Yes — VAPT-013** |
| Bind a test-chat session to a project — `POST /api/test-chat/upload` | Only a visible project | **Any project id** | **Yes — VAPT-005** |
| Keep using a chat session after removal from project | No | Session keeps old project grant | **Yes — SEC-044 / PRE-005** |
| Read job results — `_authorize_job_artifact_read` (`app.py:3649`) | Job owner while they still have project access; project members | Job owner always; vis for project jobs; owner never re-checked | **Yes — SEC-045 / PRE-006** (+ variants listed in 02 §5) |
| Batch status / download | Owner only | Owner only | No |
| Test-data catalog CRUD — `/api/project-config/test-data-catalog` | Project/org-scoped; members read, admins write | **Any user who creates a project with the same `client_name`**; `/upload` loads any catalog by name with no check | **Yes — VAPT-009** |

### 2.2 Knowledge base, knowledge graph and retrieval

| Function | Expected | Observed in code | Gap |
|---|---|---|---|
| KB create — `/kb/upload` (`app.py:4511`) | Project: member with `CREATE_KB`; global: super_admin | Project: `resolve_scope` + `CREATE_KB` (analyst+); global: priv (incl. demo) | Partial — demo accounts write global KB (SEC-043 family) |
| KB approve/reject/delete — `app.py:4505, 12213, 12235` | Super_admin, or project admin for own project's entries | **priv (incl. demo1/demo2), any tenant's entry by id** | **Yes — VAPT-004** |
| KB review queue view (`APPROVE_KB`) | Own/visible projects | Own/visible; super_admin all | No |
| KB/test-case retrieval for Flow Builder, test-chat, `/api/intelligence/compare` | Caller's visible projects only; quarantined rows excluded | **Unscoped helpers return any tenant's rows and quarantined rows** | **Yes — VAPT-006** |
| Copilot RAG retrieval | Caller's project collection only | `resolve_scope` then per-project collection | No |
| KG listings, heatmap, scenario coverage | Visible projects (privileged: all) | `_kg_for_user()` scoped views | Partial — demo accounts get the unscoped graph (SEC-043, open decision) |
| KG reindex — `POST /api/knowledge-graph/reindex` (`app.py:10564`) | Super_admin | priv (incl. demo) | **Yes — VAPT-004** |
| KG test-case CSV export | Visible modules; safe output | Visible modules; **formula injection** | Output-safety gap — VAPT-015 |

### 2.3 Automation Studio and Flow Builder

| Function | Expected | Observed in code | Gap |
|---|---|---|---|
| Author tests (`AUTHOR_AUTOMATION` + vis) | analyst+ member | analyst+ by **account role** | Via VAPT-008 |
| Approve test (`APPROVE_AUTOMATION`, `routes.py:787`) | project_admin+, not the author, from `IN_REVIEW` | project_admin+ by account role; **author can approve own; DRAFT → APPROVED allowed** | **Yes — VAPT-023** |
| Run test/suite (`RUN_AUTOMATION`) | Approved versions only (drafts explicit and audited) | analyst+; **drafts run by default** | **Yes — VAPT-023** |
| Environments, secrets, runners, schedules, retention purge (`MANAGE_AUTOMATION_ENVIRONMENTS`) | project_admin member | project_admin+ by **account role** (a "viewer" member qualifies) | **Yes — VAPT-008** |
| Environment base URL / connection check | Public or explicitly approved private targets | **Any host, incl. 10/8, 169.254.169.254** | **Yes — VAPT-026** |
| AI discovery run (`mode:"ai"`) | Inside cost/rate gate, bounded input | Outside the gate; no cap on sources | **Yes — VAPT-020** |
| Runner token claim (`/api/studio/agent/claim`) | Valid, unexpired token for that project | Valid token for that project; **never expires**; hands stored env passwords | Partial — VAPT-032 |
| Recorder claim (anonymous) | Rate-limited | Not rate-limited (48-bit code, 2 h) | Minor — VAPT-032 |
| Flow version approve/activate (`APPROVE_AUTOMATION` + own) | Approver ≠ author | Owner approves own work | **Yes — VAPT-023** |
| Studio governance view | Member list without account roles for non-privileged callers | Returns email and **account role** | **Yes — VAPT-014** |

### 2.4 Configuration platform (Fusion / FSCR)

| Function | Expected | Observed in code | Gap |
|---|---|---|---|
| Plan / propose change (`PLAN_CONFIG_CHANGE` + vis) | analyst+ member | analyst+ by account role | Via VAPT-008 |
| Approve plan (`APPROVE_CONFIG_CHANGE`, not requester) | org_admin+/admin, not requester | Same; enforced | No |
| Approve execution / execute (`APPLY_CONFIG_CHANGE`) | Different person from plan approver; privileged approver for writes | Privileged approver for writes enforced; **same person may give both approvals** | **Yes — VAPT-023** |
| FSCR connection create/approve/connect/disconnect | Super_admin (docs: "platform administrators only") | priv (incl. demo) + vis | **Yes — VAPT-004** |
| Approve/deactivate an FSCR-linked environment profile via copilot route (`app.py:7878-7920`) | Platform admin only | **Project owner with `APPROVE_AUTOMATION`, any expiry** | **Yes — VAPT-011** |
| Snapshots / prepare / preflight (FSCR agent sessions) | Inside cost gate and daily budget | Outside both | **Yes — VAPT-020, VAPT-021** |

### 2.5 Platform administration and AI configuration

| Function | Expected | Observed in code | Gap |
|---|---|---|---|
| Platform LLM keys — `GET/POST/DELETE /api/admin/platform-keys` | **super_admin only** (CLAUDE.md, docstrings) | **priv: super_admin + demo1/demo2** | **Yes — VAPT-004** |
| Prompt-store write — `POST /api/prompts/{name}/versions|activate|rollback` | Super_admin | priv (incl. demo); read: any authenticated user | **Yes — VAPT-004** |
| Mesh dispatch — `POST /api/agents/mesh/dispatch` | Super_admin; payload project scoped | priv (incl. demo) + `resolve_scope` on payload | Partial — VAPT-004 |
| Plugins execute (`MANAGE_PLUGINS`) | project_admin+, caller config only | Same; no stored tenant data read | No |
| Ingestion triggers; OTM library register/rollback (`MANAGE_INGESTION`) | Platform operator (super_admin) | **org_admin of any tenant; rollback deletes all projects' overlays** | **Yes — VAPT-012** |
| Audit log — `GET /api/audit` (`VIEW_AUDIT`) | Visible projects; super_admin all | Visible projects; priv all | Partial — demo accounts see all (SEC-043) |
| Event-lead export — `GET /api/event/26d-impact/leads/export` | Super_admin / named marketing owner | **priv (incl. demo)** | **Yes — VAPT-004** |
| Telemetry dashboard without `project_id` | Privileged | `is_privileged_user()` | Partial — demo accounts (SEC-043) |

### 2.6 Authentication, session and machine principals

| Function | Expected | Observed in code | Gap |
|---|---|---|---|
| Login | Brute-force resistant without enabling lockout DoS | 3 failures → 24 h lock, counted for anonymous callers; per-IP 10/min | **Yes — VAPT-016** |
| Seeded account passwords | Never default; never reset on restart | **Committed defaults applied and re-applied at every start unless `ENV=production`** (no ENV gate on `main`) | **Yes — VAPT-001** |
| Logout | Ends all of the user's sessions on request; download tokens die with the session | Revokes only the presented `jti`; other tokens and download tokens survive | **Yes — VAPT-016 / SEC-116** |
| Download token | Bound to one path, GET-only, short-lived | GET-only, 5 min, **not path-bound** | **Yes — SEC-116 (known)** |
| Self-registration | Closed | Closed (403) | No |
| Password change / reset / MFA | Present | **Absent** | **Yes — PRE-008** |
| Execution webhook | HMAC, replay-safe, project from source | As expected | No |
| Security-event logging for denials | Every 401/403/423/429 logged with IP | Not logged | **Yes — VAPT-027** |

## 3. Summary of gaps by role

| Role | Main gaps |
|---|---|
| Anonymous | Lockout DoS (VAPT-016); default seeded credentials if misconfigured (VAPT-001); `/health` disclosure (VAPT-017); build scripts (VAPT-018) |
| viewer | Can create projects and run LLM jobs (VAPT-013); then becomes an owner with owner-only powers; test-data catalog takeover (VAPT-009); chat project claim (VAPT-005); account enumeration via add-member (VAPT-014) |
| analyst | As viewer, plus cross-tenant test cases via Flow Builder / test-chat (VAPT-006); draft runs (VAPT-023) |
| project_admin | Self-approval (VAPT-023); FSCR connection approval via copilot route (VAPT-011); Studio env SSRF (VAPT-026) |
| org_admin | Platform-global ingestion and OTM rollback across tenants (VAPT-012) |
| Demo accounts (project_admin + privileged) | Platform keys, prompts, lead export, any tenant's KB curation, FSCR connections (VAPT-004); cross-tenant views (SEC-043) |
| Project member | Acts with account role regardless of membership role (VAPT-008); stale access after removal (SEC-044, SEC-045) |
| super_admin | No gaps found beyond the absence of MFA (PRE-008) |
| Studio runner token | Never expires; receives stored environment passwords (VAPT-032) |

## 4. What runtime validation must add

Before this matrix can be called verified, the following must run against a staging instance of the commit
that will be tested externally, with one test account per role in two separate projects and synthetic data:

1. Every row marked "Gap" re-tested over HTTP with the real middleware stack and proxy.
2. Every "No" row spot-checked (at least one route per section) to confirm the code reading.
3. The production-like configuration (`ENV`, `*_PASSWORD`, `HOST`, origins) applied, because VAPT-001 and
   PRE-001 behave differently without it.
