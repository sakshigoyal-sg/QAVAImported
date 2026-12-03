# Stage C — role / access-control matrix (to complete)

> **NOT YET EXECUTED.** Build a role inventory using **account aliases, not passwords**. First establish each
> account's actual role on the demo (do not assume from the account name). Test **both** the UI and the
> underlying API — a hidden button does not prove the API is protected. Do not use a `super_admin` account to
> argue that an ordinary user is safe.

## 1. Role inventory (fill from discovery)

| Alias | Established role on demo | How established | Notes |
|---|---|---|---|
| acct-A | _pending_ | login + whoami/permissions surface | |
| acct-B | _pending_ | | |
| demo-1 | _pending_ | | treat as project_admin-tier per baseline |
| demo-2 | _pending_ | | |
| viewer-1 | _pending_ | | needed for VAPT-012/013 |
| member-1 | _pending_ | | member in a project owned by another synthetic user |
| non-member-1 | _pending_ | | for horizontal IDOR |

If a role's account is unavailable, mark that role **NOT TESTED** and record what is missing.

## 2. Access matrix (per action × role) — fill PASS/FAIL/PARTIAL/NOT TESTED/BLOCKED

Expected cell = the *secure* outcome; record the *observed* outcome and evidence ref.

| Action (API + UI) | viewer | analyst | project_admin | org_admin | super_admin | demo | Related |
|---|---|---|---|---|---|---|---|
| View own project | allow | allow | allow | allow | allow | allow | — |
| View a foreign project | **deny** | **deny** | **deny** | **deny** | allow | deny? | VAPT-004/PRE-007 |
| Create project | **deny** | allow | allow | allow | allow | allow | VAPT-013 |
| Start LLM job (`/upload` etc.) | **deny** | allow | allow | allow | allow | allow | VAPT-013 |
| Create env with credentials (Studio) | per-membership | per-membership | per-membership | — | allow | — | VAPT-008 |
| Approve a test / config change | **deny if author** | — | require IN_REVIEW | — | allow | — | VAPT-023 |
| Platform LLM key mgmt | **deny** | **deny** | **deny** | **deny** | allow | **deny (fixed?)** | VAPT-004 |
| System-prompt write | **deny** | **deny** | **deny** | **deny** | allow | **deny (fixed?)** | VAPT-004 |
| Event-lead export | **deny** | **deny** | **deny** | **deny** | allow | **deny (fixed?)** | VAPT-004 |
| KB approve/reject/delete (any tenant) | **deny** | **deny** | own-scope | own-scope | allow | **pending decision** | VAPT-004 |
| KG reindex (global) | **deny** | **deny** | **deny** | **deny** | allow | **pending decision** | VAPT-004 |
| Agent-mesh dispatch | **deny** | **deny** | **deny** | **deny** | allow | **pending decision** | VAPT-004 |
| OTM rollback / platform ingestion | **deny** | **deny** | **deny** | **deny** | allow | — | VAPT-012 |
| FSCR connection approve | **deny** | **deny** | not self | — | allow | — | VAPT-011 |
| Add project member | — | — | own-org only | own-org only | allow | — | VAPT-014 |

"Fixed?" / "pending decision" = what the local baseline says; the live result must be recorded independently.

## 3. Boundary tests

- **Project boundary:** acct in project A attempts every CRUD on project B's objects by id → expect deny.
- **Customer/tenant boundary:** synthetic customer X vs Y on KB, test-data catalogue, exports → expect deny.
- **Platform boundary:** any tenant role vs platform-global routes → expect deny except super_admin.

Record each as a coverage row (SC-B-*/SC-D-*) with evidence.
