---
name: demo-account-setup
description: Use when preparing a demo or client account and its data: assigning a project to a user, exporting or importing a project bundle, resetting demo presentation data, linking repository test cases, seeding reference modules, and checking counts, statuses and module links agree across pages.
---

# Demo account and data setup

All scripts are dry-run by default; `--execute` writes. Run one script, check, then the next. Never commit `data/.fernet_key` or `.env`.

| Need | Script |
|---|---|
| Move a project to another existing user (owner, organisation, their job history) | `scripts/assign_project_to_user.py --project-id N --email E [--execute]` |
| Export one project to a portable bundle (natural keys only, no integer ids) | `scripts/export_project.py` -> `data/project_exports/` |
| Import a bundle into this environment (idempotent; the owner email must already exist) | `scripts/import_project.py` |
| Reset demo presentation data | `scripts/reset_demo_presentation.py` |
| Link repository test cases to a demo project | `scripts/link_demo1_repo_test_cases.py`, `link_demo2_repo_test_cases.py` |
| Add every module of a pillar to the graph as shared reference entities (Process Map gaps) | `scripts/seed_reference_modules.py --pillars HCM,Finance [--execute]` |
| Accounts | `scripts/seed_users.py`; dev passwords only when `ENV=development` |

## Checks before calling a demo ready
1. The user sees the project (visibility is owner or explicit membership; after assigning, the previous owner loses access).
2. Counts agree across pages: dashboard, test library, Process Map, Release Assurance, FDD start screen. Statuses and module links come from one source (the graph), not per-page copies.
3. No dangling graph edges (every `BELONGS_TO` target exists); modules are not duplicated under two names.
4. Release shown is the verified release (`current_verified_release()`), not an upcoming one.
5. The Release Cycle feature is only visible to projects in `RELEASE_CYCLE_PILOT_PROJECT_IDS`.

Tests: `tests/test_demo1_hcm_setup.py`, `tests/test_project_membership.py`, `tests/test_knowledge_review_fixes.py`. Deployed hosts need a restart to pick up changes; there is no scripted procedure here.
