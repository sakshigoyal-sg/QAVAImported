# Access control: static pre-assessment (develop)

Reviewer: access-control (IDOR / privilege escalation / workflow bypass / auth and session).
Scope: `app.py`, `core/automation_studio/routes.py` + `store.py` + `service.py`, `core/config_platform/routes.py`,
`core/config_change.py`, `core/rbac.py`, `core/auth.py`, `core/auth_store.py`, `core/scope_context.py`,
`core/database.py` (visibility and membership), `core/capability_gate.py`, `core/otm_scenario_library.py`,
`core/project_config.py`.

PoCs: `security-assessment/evidence/static-poc/access/`
(shared isolation: `_poc_common.py`; temp SQLite for every domain with identity forced off Postgres; temp
upload, catalog and evidence dirs; LLM, FSCR and background jobs stubbed; no network). Run:

```
P=security-assessment/evidence/static-poc/access
cd <repo>
PYTHONPATH=$P:$(pwd):$(pwd)/tests .venv/bin/python3 -m pytest $P -q -p no:cacheprovider --rootdir=$P -W ignore
```

Result on 2026-11-10: **16 passed** (each pass shows that the vulnerable behaviour exists). `git status` was unchanged
afterwards, and nothing was written under `data/` or `uploads/`.

Known items not reported again: SEC-043, SEC-044, SEC-045, SEC-116 (download token not bound to a path). Variants
of these are listed under AC-08 and in "Variants of known items".

## Summary

| ID | Title | Status | Sev. | CVSS |
|---|---|---|---|---|
| AC-01 | `/api/test-chat/upload` binds a chat session to any project id with no check, which gives cross-tenant KB grounding | CONFIRMED | High | 6.5 |
| AC-02 | Test-data catalog keyed only by a free-text `client_name`, so any user can take over another tenant's catalog | CONFIRMED | Medium | 6.3 |
| AC-03 | Project-membership role is never interpreted: a "viewer" member gets the full powers of their account role | CONFIRMED | Medium | 6.4 |
| AC-04 | Project owner can approve, extend or replace the platform-admin approval on a Fusion (FSCR) connection | CONFIRMED | Medium | 5.5 |
| AC-05 | `org_admin` (a tenant role) holds `MANAGE_INGESTION`, which gates platform-global destructive operations | CONFIRMED | Medium | 5.5 |
| AC-06 | Viewer role not enforced: any account can create projects and LLM jobs (`CREATE_JOB` is never checked) | CONFIRMED | Medium | 5.4 |
| AC-07 | Studio add-member is a cross-tenant email oracle and enrols users without consent | CONFIRMED | Medium | 5.4 |
| AC-08 | SEC-043 write and PII variants: demo accounts set or delete platform LLM keys, export all leads, curate every tenant's KB | CONFIRMED | Medium | 6.0 |
| AC-09 | No segregation of duties in Studio, Flow and config approvals; approval does not gate execution | CONFIRMED (design) | Low | 4.3 |
| AC-10 | Unauthenticated 24 h lockout gives a targeted DoS; logout revokes only one token | CONFIRMED (design) | Medium | 5.3 |
| AC-11 | Machine principals: runner tokens never expire; recorder claim is unthrottled | DESIGN | Low | 3.1 |

---

## AC-01: `/api/test-chat/upload` trusts a client-supplied `project_id` (cross-tenant KB grounding)

- **Status:** CONFIRMED
- **Where:** `app.py:9055-9090` (`test_chat_upload`). On a new session the form's `project_id` goes straight into
  `_db.create_chat_session(user_id=..., project_id=project_id)` at `app.py:9086` with no `resolve_scope` /
  `get_project_for_user` call. The next turn, `/api/test-chat/message` (`app.py:9134-9158`), reads
  `_chat_project_id = session.get("project_id")` and passes it as the tenant scope into
  `generate_for_scope(..., {"project_id": _chat_project_id})` / `generate_without_inventory(caller_project_id=...)`
  (`app.py:9205-9240`). That is the KB few-shot / test-case reuse scope.
- **Affected routes:** `POST /api/test-chat/upload` (entry point), `POST /api/test-chat/message` (consumes the claim),
  `GET /api/test-chat/sessions/{id}/export` (exports what was generated).
- **Attacker → victim:** any signed-in user (any role) → any project. Project ids are sequential integers.
- **Root cause:** G1-1 Step 2 added the `resolve_scope` check to `/api/test-chat/message`'s create-session branch
  (`app.py:9140-9150`) but not to the sibling `/upload` route, which creates the same `session_type="test_gen"`
  session. This is different from SEC-044: the project claim is never verified, not merely stale.
- **PoC:** `test_ac01_test_chat_upload_project_claim.py::test_attacker_binds_chat_session_to_foreign_project`. It
  asserts the upload returns 200, that the attacker-owned session row has `project_id == victim project`, and that
  the next `/message` turn calls `generate_for_scope` with `project_cfg["project_id"] == victim project`. A
  control test shows `/message` without a session returns 404 for the same claim.
- **CVSS v3.1:** `AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:N/A:N`, 6.5. Business severity is High: it bypasses the tenant gate
  that G1-1 was built for, and the victim's validated test cases come back as "kb_reuse" output.
- **CWE:** CWE-639 (Authorization Bypass Through User-Controlled Key), CWE-862.
- **OWASP 2021:** A01 Broken Access Control.
- **Fix:** in `test_chat_upload`, before `create_chat_session`:
  `if project_id: try: await resolve_scope(current_user, project_id) except ScopeDeniedError: raise HTTPException(404, "Project not found.")`.
  Also apply the SEC-044 `revalidate_or_raise(current_user, session["project_id"])` on every reuse of a stored
  session. That closes both entry points at the consumer.
- **Regression test:** add to `tests/test_cross_project_idor.py`: A uploads with `project_id=B` and gets 404. No
  `copilot_chat_sessions` row for A carries B's id.

## AC-02: Per-client test-data catalog keyed by free-text `client_name`

- **Status:** CONFIRMED
- **Where:**
  - `app.py:5308-5320` (`_require_client_name_access`): access is granted if *any* visible project has that
    `client_name`.
  - `app.py:6359-6373` (`POST /api/copilot/projects`): any user can create a project with any `client_name`, and
    there is no role check.
  - `core/project_config.py:206-241`: the storage key is a sanitised `client_name`, so "Acme.Pharma", "Acme Pharma"
    and "Acme_Pharma" all map to one file.
  - `app.py:2981,3032` → `app.py:828-835`: `/upload` (and `/enterprise/generate`, `app.py:3300,3330`) take
    `client_name` from the form and `build_client_config()` loads that catalog into the job with **no check at
    all**.
- **Affected routes:** `GET/POST/DELETE /api/project-config/test-data-catalog`, `POST /upload`,
  `POST /enterprise/generate` (read via generation).
- **Attacker → victim:** any user, including `viewer`, → any tenant whose client name is known (customer company
  names are not secret).
- **Root cause:** the authorization rule binds a tenant asset to an attacker-writable attribute
  (`copilot_projects.client_name`) instead of to a project id or an org.
- **PoC:** `test_ac02_test_data_catalog_client_name.py`:
  - `test_viewer_takes_over_another_tenants_catalog`: the attacker gets 404, creates a project named after the
    victim's client, then reads (exact catalog), overwrites and deletes it. The victim then sees the attacker's
    values.
  - `test_filename_normalisation_collides_distinct_client_names`.
  - `test_upload_client_name_pulls_victim_catalog_into_a_job`: an analyst with no project gets the victim's catalog
    in `build_client_config` for their own job.
- **CVSS v3.1:** `AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:L/A:L`, 6.3. Raise C to H if the catalogs hold real employee or
  supplier identifiers, which the feature invites (`app.py:5301-5304`).
- **CWE:** CWE-639, CWE-706 (use of an incorrectly-resolved name).
- **OWASP 2021:** A01.
- **Fix:** key catalogs by `project_id` (or `org_id`), stored per project, authorised with
  `get_project_for_user` for reads and `get_project` (owner) or a project-admin membership for writes. In the job
  routes, derive `client_name` from the verified project, never from the form. Until then, reject `client_name` in
  `/upload`-family routes unless it equals the verified project's `client_name`.
- **Regression test:** two projects with the same `client_name` in different orgs: B cannot read or write A's
  catalog. `/upload` with a foreign `client_name` produces an empty `test_data_catalog`.

## AC-03: Membership role is ignored; account role governs all in-project powers

- **Status:** CONFIRMED
- **Where:**
  - `core/automation_studio/routes.py:58-64`: `_project()` checks `get_project_for_user`, then
    `has_permission(user, perm)` against the **account** role.
  - Same pattern at `core/config_platform/routes.py:72-78`.
  - `core/database.py:3518-3534`: the docstring says "the stored role is not interpreted yet".
  - `MemberIn.role` (`routes.py:2196-2200`) offers `viewer|analyst|project_admin`, which suggests to owners that it
    means something.
- **Affected routes:** every Studio mutation:
  - environments (create, update, state, delete, check)
  - secrets, workers/runners (register returns the runner token, which then receives stored env passwords on
    `/agent/claim`, `routes.py:2050-2054`), schedules
  - `retention/purge`
  - test approve and reject (`routes.py:786-801`)
  - healing decisions, process review
  - every config-platform action (`PLAN`/`APPROVE`/`APPLY_CONFIG_CHANGE`) for a member whose account is `org_admin`.
- **Attacker → victim:** a user the owner added as a `viewer` (or `analyst`) member, whose own account role is
  `project_admin` (the default customer role) or `org_admin` → the owner's project.
- **Root cause:** authorization is global role plus project visibility. The per-project grant is binary.
- **PoC:** `test_ac03_member_role_ignored.py::test_viewer_member_with_project_admin_account_acts_as_admin`. Owner adds
  the member with `role=viewer` (201, stored as viewer). The member then gets 201 creating a credential-bearing
  environment, stores a secret, registers a runner and receives a `qwa_` token, and purges evidence (200).
  `test_config_platform_also_uses_account_role` covers the same pattern in the config platform.
- **CVSS v3.1:** `AV:N/AC:H/PR:L/UI:N/S:U/C:L/I:H/A:L`, 6.4.
- **CWE:** CWE-269 (Improper Privilege Management), CWE-863.
- **OWASP 2021:** A01.
- **Fix:** compute an effective role:
  - owner → the account role
  - member → `min(account role, membership role)`
  - super_admin → admin

  Implement this as `effective_permission(user, project_id, perm)` in `core/rbac.py`. Use it in both `_project()`
  helpers and in the app.py project routes. Until membership roles are honoured, remove the `role` field from the
  add-member API, or restrict it to `analyst`.
- **Regression test:** a parametrised matrix (membership role × account role × Studio/config action) asserting
  `effective = min(...)`.

## AC-04: Project owner can self-approve a platform-admin Fusion connection

- **Status:** CONFIRMED
- **Where:**
  - `app.py:7878-7898` (`POST /api/copilot/projects/{id}/environments/{profile_id}/approve`, needs
    `APPROVE_AUTOMATION` and ownership). It writes `approval_owner_id` and an arbitrary `approval_expires_at` from
    the body (None = never lapses, `core/capability_gate.py:57-67`) into the **same** `environment_profiles` row
    that the Setup page creates for an FSCR connection (`core/config_platform/routes.py:166-197`).
  - `app.py:7901-7920` (deactivate) has the same issue.
  - `core/config_platform/routes.py:81-104` (`write_approval_problem`) re-checks approver privilege and expiry for
    **writes only**. `config_read` actions go through `authorize_config_action` alone
    (`core/capability_gate.py:154-161`).
- **Affected routes:**
  - `POST /api/copilot/projects/{id}/environments/{profile_id}/approve` and `/deactivate` (the escalation).
  - What this unlocks: `POST /api/config-platform/projects/{id}/snapshots`, `/change-requests/{id}/reconcile` and
    `/verify` (live Fusion pod reads through FSCR).
  - Side effects: the admin's bounded approval is silently replaced, which breaks writes until an admin
    re-approves. Deactivate takes the connection offline.
- **Attacker → victim:** project owner with `project_admin` → the platform-admin-controlled Fusion pod connection.
  The docs say "Setup (Fusion connections): platform administrators only".
- **Root cause:** two approval paths share one record. Only the write path re-validates who approved.
- **PoC:** `test_ac04_owner_self_approves_fusion_connection.py`:
  - First test: snapshot returns 403 "not been approved". The owner approves with an empty body (200,
    `approval_expires_at=None`). The snapshot then returns 200 `{"started": true}` (FSCR stubbed).
  - Second test: after a super_admin's 1-day approval, the owner overwrites it with a 50-year expiry.
- **CVSS v3.1:** `AV:N/AC:L/PR:H/UI:N/S:C/C:L/I:L/A:N`, 5.5.
- **CWE:** CWE-863, CWE-284.
- **OWASP 2021:** A01, A04.
- **Fix:**
  - In the copilot approve and deactivate routes, refuse any profile that has a `fusion_connections` row (or
    `allowed_adapter == "fscr"`). Admins must use `/api/config-platform/.../approve`.
  - Validate `approval_expires_at` as a number within 365 days. Refuse `None` for L3+.
  - Move the approver-privilege and expiry checks from `write_approval_problem` into `authorize_config_action` so
    they cover every action class.
- **Regression test:** owner approve on an FSCR profile returns 403 or 409. `config_read` with a non-privileged
  approver returns 403.

## AC-05: `org_admin` can run platform-global destructive and ingestion operations

- **Status:** CONFIRMED
- **Where:**
  - `core/rbac.py:52-54` grants `MANAGE_INGESTION` to `org_admin`.
  - `app.py:9876-9934`: `/api/admin/otm-scenario-library/register`, `/inspect-dependents`, `/rollback`.
  - `core/otm_scenario_library.py:835-838` deletes `otm_scenario_library_project_journey_drafts` and
    `_project_overlays` for **all projects**.
  - Ingestion triggers: `app.py:9503` (`/api/copilot/admin/ingest/trigger`), `:9527` (`/product-docs`), `:9598`
    (`/api/release-ingestion/trigger`).
  - Global reads: `/api/admin/kb/design-references` (`app.py:9814`), `/api/copilot/admin/sources`.
- **Attacker → victim:** a customer `org_admin` of tenant X → all tenants, and the shared reference corpus.
- **Root cause:** the role model has no platform-operator tier between `org_admin` (customer) and `super_admin`.
  Platform-global actions reuse a tenant-admin permission.
- **PoC:** `test_ac06_org_admin_global_rollback.py::test_org_admin_of_other_tenant_wipes_victims_overlay`. Victim
  (org Y) has overlay `{"currency":"EUR"}`. The org_admin of org X calls the rollback route and gets 200. The
  victim's overlay is now `{}`.
- **CVSS v3.1:** `AV:N/AC:L/PR:H/UI:N/S:C/C:N/I:L/A:L`, 5.5.
- **CWE:** CWE-269, CWE-732.
- **OWASP 2021:** A01.
- **Fix:** gate every platform-global route (OTM register and rollback, ingestion triggers, admin source and
  design-reference listings) with `require_privileged()` or a new `PLATFORM_OPERATOR` permission that only
  `super_admin` holds. Keep `MANAGE_INGESTION` for nothing tenant-facing, or drop it from `_ORG_ADMIN`.
- **Regression test:** `org_admin` gets 403 on each listed route. A super_admin rollback still works.

## AC-06: Viewer role is not enforced (project creation and every LLM job)

- **Status:** CONFIRMED
- **Where:**
  - `core/rbac.py:44` gives viewer `VIEW_JOBS`/`VIEW_KB` only. However, `Permission.CREATE_JOB` is used only on the
    flow-builder routes. None of the job-creating routes check it:
    - `/upload` (`app.py:2970`), `/impact/analyze` (`:3058`), `/video/upload`
    - `/enterprise/generate`, `/enterprise/impact`, `/enterprise/video`
    - `/fdd/generate` (`:3520`), `/enterprise/fdd/generate`
    - `/scenario/generate` (`:6089`), `/enterprise/scenario/generate`, `/nextgen/generate-from-release` (`:6166`),
      `/enterprise/nextgen/...`
    - `/batch/upload`, `/api/batch/upload`
    - `/api/review-config`, `/api/estimation/*`, `/api/evaluation/score`, `/api/scenarios/build`,
      `/api/taxonomy/coverage/close-gaps`, `/api/copilot/chat`, `/api/test-chat/*`
  - `POST /api/copilot/projects` (`app.py:6359`) has no role check. Once a viewer owns a project, every
    owner-only route without a `require_permission` opens up: release-cycle `dates`, `reanalyze` (an LLM job),
    `opt-in-decisions`, `/executions` POST, `/api/copilot/projects/{id}/upload`, and Studio add-member.
- **Attacker → victim:** a `viewer` account → platform LLM budget (`MAX_DAILY_COST_USD` is global, so one viewer
  can exhaust it for every tenant) and role-model integrity.
- **Root cause:** route authorization is "authenticated plus ownership". The permission table is not wired to
  these routes.
- **PoC:** `test_ac05_07_08_role_gaps.py::test_ac05_viewer_creates_project_and_llm_job`. The viewer gets 201 creating
  a project and 202 on `/upload` with that project. The generation task was scheduled (stubbed).
- **CVSS v3.1:** `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:L`, 5.4.
- **CWE:** CWE-862, CWE-285.
- **OWASP 2021:** A01.
- **Fix:** add `Depends(require_permission(Permission.CREATE_JOB))` to every route above. Add a project-creation
  permission (analyst+ or org_admin, per product decision). Add a test in `tests/test_api_authz_matrix.py` that every
  POST in `_LLM_ROUTE_PATTERNS` rejects a viewer.
- **Regression test:** a viewer gets 403 on each LLM POST and on `POST /api/copilot/projects`.

## AC-07: Studio add-member is a cross-tenant account oracle and forced enrolment

- **Status:** CONFIRMED
- **Where:**
  - `core/automation_studio/routes.py:2207-2215`: owner-only, but the target is any QAVA user by email. Unknown
    email returns 404 "No QAVA user with that email"; known email returns 201 and inserts membership.
  - `routes.py:2171-2183`: `/governance` returns each member's `email` and **account role**.
  - AC-06 lets any account become an owner.
- **Affected routes:** `POST /api/studio/projects/{id}/members`, `GET /api/studio/projects/{id}/governance`.
- **Attacker → victim:** any user (viewer) → every account on the platform, across orgs. The attacker can discover
  registered emails and roles (for example, which emails are `org_admin` or `super_admin`), which feeds password
  guessing and AC-10 lockouts. The victim also sees the attacker's project in their own project list with no
  invite or consent, which is useful for phishing (a "Payroll 2026" project appearing in a CFO's portal).
- **Root cause:** cross-org membership with no org boundary, no invite or accept step, and distinguishable
  responses.
- **PoC:** `test_ac05_07_08_role_gaps.py::test_ac07_any_user_enumerates_and_enrols_accounts_across_tenants`.
  Hit returns 201 and miss returns 404. Governance shows the victim's `account_role == "org_admin"`. The project now
  appears in the victim's `get_visible_projects`.
- **CVSS v3.1:** `AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:L/A:N`, 5.4.
- **CWE:** CWE-204 (Observable Response Discrepancy), CWE-203, CWE-863.
- **OWASP 2021:** A01, A07.
- **Fix:**
  - Restrict member addition to users in the owner's org (or require privileged for cross-org).
  - Return the same 202 "invitation sent" response for unknown and known emails.
  - Make membership pending until the invitee accepts.
  - Drop `account_role` from `/governance` for non-privileged callers.
- **Regression test:** the known/unknown response is identical. A cross-org add gets 403. The governance payload has
  no `account_role`.

## AC-08: SEC-043 write and PII variants (demo accounts hold platform-admin writes)

- **Status:** CONFIRMED. These are related to SEC-043, which covers visibility only. This item covers writes and PII.
- **Where:** `require_privileged()` / `is_privileged_user()` (`core/rbac.py:80-106`) treats
  `demo1@infobeans.com`/`demo2@infobeans.com` (role `project_admin`, `core/seed_accounts.py:108-126`) as platform
  admins on:
  - `GET/POST/DELETE /api/admin/platform-keys` (`app.py:2902-2939`). CLAUDE.md and the route docstrings say
    "super_admin only".
  - `GET /api/event/26d-impact/leads/export` (`app.py:6644`): every booth visitor's name, company, email and consent.
  - `DELETE /kb/entries/{kb_id}` (`app.py:4505`) and `POST /api/kb/{kb_id}/approve|reject` (`app.py:12213,12235`):
    any tenant's KB entry, by id, with no project check.
  - `POST /api/prompts/{name}/versions|activate|rollback`: global system prompts.
  - `POST /api/knowledge-graph/reindex` (`app.py:10564`), `POST /api/agents/mesh/dispatch` (`app.py:12945`).
  - `/api/config-platform/connections` (create) and `/connections/{env}/approve|connect|disconnect`.
- **Attacker → victim:** anyone holding demo-account credentials (shared in client-facing demos, per memory notes)
  → all tenants and all leads. With a platform key replaced or deleted, every tenant's LLM traffic fails or is
  billed to, and visible to, an attacker-chosen provider account.
- **Root cause:** one "privileged" predicate is used for both "may see demo data across tenants" and "is a platform
  operator".
- **PoC:** `test_ac05_07_08_role_gaps.py::test_ac08_demo_account_rotates_platform_llm_key_and_exports_leads`. As demo1
  (project_admin), set key returns 200, delete key returns 200 and lead export returns 200. Control: an ordinary
  project_admin gets 403.
- **CVSS v3.1:** `AV:N/AC:L/PR:H/UI:N/S:U/C:H/I:L/A:L`, 6.0. This becomes S:C (≈9.0) if demo credentials are
  considered low-privilege because they are shared.
- **CWE:** CWE-269, CWE-250.
- **OWASP 2021:** A01, A04.
- **Fix:** split the predicate. `require_super_admin()` for platform keys, lead export, prompt-store writes, KB
  approve/reject/delete, KG reindex, mesh dispatch and FSCR connection setup. Keep `is_privileged_user` only for the
  read-only cross-tenant demo views SEC-043 is deciding on.
- **Regression test:** demo1 gets 403 on each listed route. super_admin gets 200.

## AC-09 (design): No segregation of duties; approval does not gate execution

- **Status:** CONFIRMED (behaviour). This is a design weakness, not an IDOR.
- **Where:**
  - Studio test approval: `core/automation_studio/routes.py:786-797` checks `APPROVE_AUTOMATION` only, with no
    `approver != author/last editor` check. Approval does not require state `IN_REVIEW`: DRAFT can go straight to
    APPROVED.
  - Studio process review: `routes.py:1731-1740` uses `AUTHOR_AUTOMATION`, so authors approve their own discovered
    processes, which gates `generate-flow`.
  - Execution ignores approval:
    - `run_test` passes `body.version` (any version) and `allow_draft=True` by default
      (`core/automation_studio/service.py:70-75,126-131`).
    - Suites fall back to the latest draft (`service.py:157`).
    - Components resolve to the latest version when unapproved (`worker.py:72`, `routes.py:2026-2027`).
  - Flow versions: `app.py:8393` (`approve`) checks `APPROVE_AUTOMATION` and owner only. The author and the approver
    are the same owner (`core/automation_flow_engine.py:275`).
  - Config platform: `core/config_change.py:189-224` excludes only the requester. The same person can give both the
    plan approval and the execution approval ("two approvals" means two clicks).
- **Affected routes:** `POST /api/studio/projects/{id}/tests/{tid}/state`, `/processes/{pid}/review`,
  `/tests/{tid}/run`, `/suites/{sid}/run`, `POST /api/copilot/projects/{id}/flow-versions/{vid}/approve`,
  `/api/config-platform/.../approve-plan` and `/approve-execution`.
- **PoC:** `test_ac09_studio_sod.py::test_draft_runs_without_approval_and_author_self_approves`. An analyst queues
  a never-reviewed DRAFT (201). A project_admin authors and approves their own test (200, `APPROVED`).
- **CVSS v3.1:** `AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:L/A:N`, 4.3. Runs are DEV/TEST only, and PROD is refused at
  `service.py:103-104`.
- **CWE:** CWE-841 (Improper Enforcement of Behavioral Workflow), CWE-654.
- **OWASP 2021:** A04 Insecure Design.
- **Fix:**
  - Record `submitted_by`. Refuse approval by the author or last editor, or by the submitter.
  - Require `IN_REVIEW` before approve.
  - Default `allow_draft=False` for scheduled and suite runs. Make draft runs an explicit, audited choice.
  - Pin component versions at approval.
  - In `approve_execution`, also refuse `approver_id == plan_approved_by` unless `CONFIG_ALLOW_SELF_APPROVAL` is set.
- **Regression test:** an author approving their own item gets 409. A DRAFT on a schedule is refused. The same user
  giving plan and execution approval is refused.

## AC-10 (design): Lockout as targeted DoS; partial session revocation

- **Status:** CONFIRMED (behaviour).
- **Where:**
  - `core/auth_store.py:20-21,71-121` (3 attempts give a 24 h lock, keyed by email, counted for anonymous callers)
    and `app.py:2830-2860`. The per-IP limit is 10/min (`app.py:2800-2826`), so each IP can lock about 3 accounts a
    minute (≈4,300/day). AC-07 supplies the account list.
  - `app.py:2942-2956`: logout revokes only the presented `jti`. There is no "revoke all sessions for user" (no
    `tokens_valid_after` on the user). Download tokens issued before logout keep working for 5 minutes. Role
    changes and deletion do take effect immediately, because `get_current_user` reloads the user (`core/auth.py:156`).
- **PoC:** `test_ac10_auth_session.py`:
  - `test_anonymous_attacker_locks_victim_for_24h`: three bad guesses, then the correct password gets 423.
  - `test_logout_leaves_other_tokens_of_the_same_user_valid`: after logout, a second token returns 200, and a
    download token on `/auth/me?token=` returns 200.
- **CVSS v3.1:** `AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:L`, 5.3.
- **CWE:** CWE-645 (Overly Restrictive Account Lockout), CWE-613 (Insufficient Session Expiration).
- **OWASP 2021:** A07.
- **Fix:**
  - Progressive back-off (for example 1, 5, 15 minute steps) plus a per-email CAPTCHA or delay instead of a hard
    24 h lock.
  - Keep a long lock only after N back-offs, and notify the user.
  - Add `users.tokens_valid_after` (or a per-user revocation epoch) checked in `get_current_user`. Set it on
    password reset and on an "all devices" logout.
  - Revoke outstanding download tokens on logout, or carry the session `jti` as `sid` in the download token and
    check it.
- **Regression test:** after an all-sessions logout, both tokens return 401. Lock behaviour follows the back-off
  schedule.

## AC-11 (design): Machine principals

- **Status:** DESIGN
- **Where:**
  - Runner tokens (`core/automation_studio/store.py:1167-1179`): no expiry and no rotation endpoint. They survive the
    registering admin losing access. Only explicit revoke (`routes.py:1912`) kills them.
  - `/api/studio/agent/claim` (`routes.py:1989-2055`) hands stored env passwords and secrets to any valid token for
    every `runner_provider=agent` environment of the project.
  - `POST /api/studio/recorder/claim` (`routes.py:1542`) is anonymous and unthrottled. Codes are 48-bit
    (`store.py:1266`) and valid for 2 h, so brute force is impractical, but nothing records failed claims.
  - Webhook (`app.py:12320-12375`) is sound; see below.
- **CVSS v3.1:** `AV:N/AC:H/PR:H/UI:N/S:U/C:L/I:L/A:N`, 3.1.
- **CWE:** CWE-324 (Use of a Key Past its Expiration Date), CWE-307.
- **OWASP 2021:** A07.
- **Fix:**
  - Add a token TTL with rotation (`expires_at` on `studio_workers`, plus a `POST /workers/{id}/rotate`).
  - Revalidate that `created_by` still has `MANAGE_AUTOMATION_ENVIRONMENTS` in the project on heartbeat and claim.
  - Rate-limit `/recorder/claim` per IP, the same way as the login limiter.

---

## Variants of known items (no new IDs; attach to the existing rows)

- **SEC-044-adjacent:** AC-01 is the same consumer (`/api/test-chat/message`) reached through a second, never-checked
  producer. Fixing SEC-044 at the consumer (revalidate the stored session project on every turn) closes both.
- **SEC-045 variants:** other owner-only job reads that never re-check project access for a job carrying
  `project_id`:
  - `GET /status/{job_id}`
  - `GET /api/jobs/{job_id}/process-map`
  - `GET /api/readiness/{job_id}` (`_assert_job_owner`)
  - `POST /api/fdd/{job_id}/approve`
  - `DELETE /jobs/{job_id}`

  `retry-failed` and `process-map/generate` do call `resolve_scope`.
- **SEC-116 variant:** download tokens also outlive logout (AC-10).

---

## Role vs function matrix (what the code allows today)

Legend:
- "own" = must be project owner (`core/database.py::get_project`, `:3413`).
- "vis" = owner, explicit member or super_admin (`get_project_for_user`, `:3467`).
- "priv" = super_admin, or the demo1/demo2 emails (`core/rbac.py:80`).
- Permission names refer to `core/rbac.py:44-55`.
- "Member" = explicit `project_members` row. The membership role is not interpreted (AC-03), so a member acts with
  their account role.
- "Non-member" = authenticated, project not visible.

| Function (route / check) | viewer | analyst | project_admin | org_admin | super_admin | Member (any membership role) | Non-member |
|---|---|---|---|---|---|---|---|
| Create project (`POST /api/copilot/projects`, no check `app.py:6359`) | **Yes** (AC-06) | Yes | Yes | Yes | Yes | n/a | n/a |
| Add/remove member (`studio .../members`, owner or super_admin `routes.py:2209-2222`) | if owner | if owner | if owner | if owner | Yes | No (403) | 404 |
| Change member role (re-POST upsert; role stored, never used) | if owner | if owner | if owner | if owner | Yes | No | 404 |
| Change own or other account role / ownership transfer | No route exists | No | No | No | No (script only) | No | No |
| Create/run LLM job (`/upload` etc., no `CREATE_JOB` check; project link needs own) | **Yes** (AC-06) | Yes | Yes | Yes | Yes | job yes, but cannot attach it to the project (own) | job yes, no project link |
| Read job results (`_authorize_job_artifact_read` `app.py:3649`) | job owner, or vis | same | same | same | all project jobs | yes (vis) | own jobs only (SEC-045) |
| KB create (`/kb/upload` `app.py:4511`: project needs `resolve_scope` + `CREATE_KB`; global needs priv) | No (403) | project only | project only | project only | global and project | per account role | 403 |
| KB approve/reject/delete (`is_privileged_user` `app.py:4505,12213,12235`) | No | No | demo1/2 only | No | Yes | per account | No |
| KB review queue view (`APPROVE_KB`, scoped `app.py:12189`) | No | No | own/visible | own/visible | all | per account | No |
| KG reindex (`require_privileged` `app.py:10564`) | No | No | demo only | No | Yes | – | No |
| Studio author (`AUTHOR_AUTOMATION` + vis) | No | Yes | Yes | Yes | Yes | **account role** | 404 |
| Studio approve test (`APPROVE_AUTOMATION` `routes.py:787`) | No | No | Yes (incl. own work, AC-09) | Yes | Yes | **account role** | 404 |
| Studio run (`RUN_AUTOMATION`; drafts allowed) | No | Yes | Yes | Yes | Yes | **account role** | 404 |
| Studio envs/secrets/runners/schedules/purge (`MANAGE_AUTOMATION_ENVIRONMENTS`) | No | No | Yes | Yes | Yes | **account role** (AC-03) | 404 |
| Copilot env profile create/approve/deactivate (`APPROVE_AUTOMATION` + own `app.py:7840-7920`) | No | No | own (incl. FSCR profiles, AC-04) | own | own | No (own) | No |
| Flow version approve/activate (`APPROVE_AUTOMATION` + own) | No | No | own | own | own | No | No |
| Config change plan / propose (`PLAN_CONFIG_CHANGE` + vis) | No | Yes | Yes | Yes | Yes | account role | 404 |
| Config plan approve (`APPROVE_CONFIG_CHANGE`, not requester `config_change.py:190`) | No | No | No | Yes | Yes | account role | 404 |
| Config prepare/approve-exec/execute (`APPLY_CONFIG_CHANGE` + gate; write needs priv approver) | No | No | No | Yes (both approvals, AC-09) | Yes | account role | 404 |
| FSCR connection setup/approve/connect (`require_privileged` + vis) | No | No | demo only | No | Yes | – | 404 |
| Platform API keys (`require_privileged` `app.py:2902-2939`) | No | No | **demo only** (AC-08) | No | Yes | – | – |
| Audit log (`VIEW_AUDIT`, visible projects; priv sees all `app.py:9752`) | No | No | No (demo: all) | visible projects | all | – | – |
| Event-lead export (`require_privileged` `app.py:6644`) | No | No | **demo only** | No | Yes | – | – |
| Mesh dispatch (`require_privileged` + `resolve_scope` per payload) | No | No | demo only | No | Yes | – | – |
| Prompt-store write (`is_privileged_user`); read: any authenticated user | read | read | demo write | read | write | – | – |
| Plugins execute (`MANAGE_PLUGINS`, caller-supplied config, no project) | No | No | Yes | Yes | Yes | – | – |
| Ingestion trigger / OTM library register and rollback (`MANAGE_INGESTION`) | No | No | No | **Yes, global** (AC-05) | Yes | – | – |
| Test-data catalog CRUD (`_require_client_name_access`) | **any name used by a project they create** (AC-02) | same | same | same | all | same | same |

---

## Checked and found sound

- **JWT** (`core/auth.py`):
  - HS256 pinned on decode (`algorithms=[ALGORITHM]`). The secret comes from `PORTAL_JWT_SECRET` and is fatal if
    missing in production.
  - 12 h expiry, `jti` on every token, revocation checked on every request.
  - The user is reloaded per request, so deletion or demotion takes effect immediately.
  - Download tokens are GET-only, query-string only, and refused as a Bearer token.
- **Login lockout atomicity:** `reserve_login_attempt` is a single conditional UPSERT, so concurrency cannot exceed 3
  checks. Unknown emails are counted, pay bcrypt (`burn_password_check`), and get identical 401/423 bodies and
  status codes. There is no enumeration through login. The per-IP limiter is in place (SEC-114).
- **Self-registration** is closed (`app.py:2757`, 403). No account-role or user-management route exists in the API.
  Seeded production accounts without an env password are not provisioned.
- **Studio record binding:** every `core/automation_studio/store.py` read and write filters `project_id=? AND id=?`
  (tests, versions, objects, datasets, suites, schedules, runs, steps, evidence, sources, processes, healing,
  recorder sessions, environments, secrets). Referenced objects, components, datasets and env ids in definitions
  and suites are re-checked against the project (`service.reference_problems`, `_check_suite`, `_check_env_ids`,
  schedule creation). Evidence file names are regex- and path-confined (`routes.py:1265-1272`).
- **Studio agent and recorder tokens:**
  - Runs are looked up with `get_run(w["project_id"], run_id)` and `worker_id == agent:{id}`, so one project's
    token cannot touch another project's runs or evidence.
  - Requester access is revalidated at claim, check and finish.
  - Recorder tokens re-check the user's project access and `AUTHOR_AUTOMATION` on every call, and the session ends
    on revocation.
  - The agent cannot self-assign environments (heartbeat ignores `environment_ids`). The server re-derives the
    verdict on finish.
- **Config platform:**
  - Change requests, sessions, snapshots and connections are all fetched by `(project_id, id)`.
  - The state machine is enforced server-side with compare-and-set (`config_change.transition`).
  - The plan is hash-bound at approve. The execution approval is bound to argv sha, workspace files, FSCR commit,
    baseline sha and instance fingerprint, with TTL expiry, and re-verified before the write (`approval_mismatches`).
  - Writes need a privileged approver with a bounded expiry and a DEV/TEST tier. The requester cannot approve
    (`CONFIG_ALLOW_SELF_APPROVAL` defaults off).
  - Decision subject keys are derived server-side.
- **Copilot project routes (app.py):**
  - executions/{run_id} checks `run.project_id`.
  - flows, flow-versions (incl. compare), objects, automation-suites, test-definitions and env profiles all take
    `project_id` in SQL.
  - test-case detail resolves the entity from the project's own list.
  - Impact jobs go through `_load_authorized_completed_impact_job` with `required_project_id`.
  - Execution recording builds the entity id with the project prefix.
- **Chat:** `_get_session_or_404` is user-bound. `/api/copilot/chat` re-verifies `body.project_id` on every call.
  Message feedback is user-bound in SQL.
- **Batch:** `/batch/status|download` and `/api/batch/{id}/status` are owner-only.
- **Execution webhook:** HMAC-SHA256 over `timestamp.body` with `hmac.compare_digest`, a finite timestamp window,
  and rotation grace. Idempotency is on `(source_id, delivery_id)`. The project comes only from the source row;
  body mismatches are rejected. The KB-confidence update requires the KB entry to be referenced by a TC in that
  project. Sources are provisioned by script only.
- **Plugins:** `execute` operates only on caller-supplied config and payload. It reads no stored tenant data, and
  outbound URLs are validated.
- **Mass assignment:**
  - Pydantic or explicit allow-lists are used everywhere checked: `update_test_meta`, `update_object_meta`,
    `update_process` (field filter), `update_environment` (`ENV_FIELDS`), `MemberIn.role` (pattern-restricted,
    SEC-042), `ConnectionCreate`.
  - `requested_by`, `approved_by`, `approver_id`, `user_id` and `project_id` are always taken from the token or
    path, never from the body.
  - Flow-version PATCH only reaches DRAFT content (SQL `WHERE status='DRAFT'`).
- **Workflow route:** `/api/v1/workflows/run` verifies `context.project_id`.
- **Audit route:** `/api/audit` is filtered to the caller's visible projects.
