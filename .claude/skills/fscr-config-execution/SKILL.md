---
name: fscr-config-execution
description: Use when working on Oracle FSCR integration or the configuration execution platform: core/fscr, core/config_platform, config_change/config_execution, approvals, DEV/TEST Fusion writes, readback verification. Not for config workbook review (use config-workbook).
---

# FSCR and the configuration execution platform

FSCR is an external Oracle Fusion configuration skill set (`vendor/fscr/`, gitignored, pinned by `core/fscr/paths.py::PINNED_COMMIT`, own `.fscr-venv`).
QAVA runs it only inside a bounded session. Design and safety model: `docs/architecture/config-execution.md` (ADRs 086-089).

## Implementation map (verified by reading the code)
| Piece | File | Responsibility |
|---|---|---|
| Catalog | `core/fscr/registry.py` | Read-only parse of each FSCR `SKILL.md` front matter. Never an execution route. `EXECUTABLE_OPERATIONS` = `{("PER_MANAGE_DEPARTMENT","CREATE")}`; everything else is planned as MANUAL. |
| Session loop | `core/fscr/session.py` | LLM turn loop, `FSCR_SESSION_MAX_TURNS` (default 40), four tools, QAVA rules in the system prompt. Ends FAILED past the cap. |
| Enforcement boundary | `core/fscr/session_tools.py` | All safety checks are deterministic code, not prompt text (below). |
| Paths | `core/fscr/paths.py` | FSCR root, python, token root, per-project workspace key `qava_<id>`. |
| Consumers | `core/config_platform/` (routes, store, tool_llm, kg_sync), `core/config_change.py`, `config_execution.py`, `verification_status.py` | Change requests, two approvals, execute, readback, reconcile. |

## Enforcement rules in `session_tools.py` (never weaken)
1. Router first: no `SKILL.md` loads before `router/implementation-router/SKILL.md`; afterwards only skills referenced by an already-loaded one.
2. A script runs only if its owning skill was loaded and it is classified in `core/fscr/script_classes.json`; unlisted scripts count as `side_effect`.
3. `side_effect` calls never run in the session: they become a `PendingCommand` (exact argv, hashed). QAVA runs that argv later via `run_approved_command()` only with a matching human execution approval.
4. Path jail: reads inside the FSCR checkout except other projects' workspaces; writes only in this project's workspace; the token root is never readable; auth and token flags are refused; `--properties` is injected by QAVA.
5. Subprocess: minimal environment (HOME = that environment's token home), timeout 300 s, stdin closed, output redacted and capped (20,000 chars; reads 200 KB; writes 2 MB).
6. Evasive arguments (short options, falsy flags) are refused by `_refuse_evasive_arguments`.

## Approvals, retries and evidence
- Two approvals (plan, execution), payload-bound and expiring (`CONFIG_EXECUTION_APPROVAL_TTL_SECONDS`, 1800); no self-approval unless `CONFIG_ALLOW_SELF_APPROVAL`.
- A write is never retried. Uncertain outcomes become `OUTCOME_UNKNOWN` and need reconciliation. Success comes only from Fusion readback; a readback PASS is not process proof (`core/verification_status.py`).
- Writes require `ENABLE_CONFIG_EXECUTION` and a DEV/TEST environment approved by a platform admin; connections are set up on the admin-only Setup page.

## Known limits (state them, do not hide them)
- Only HCM Departments CREATE is executable. Procurement approval rules are MANUAL.
- Not verified against a real pod: every pod-dependent step reports NOT VERIFIED until one is connected.
- Pilot model: server-host PKCE login and a per-environment token HOME; not a hosted multi-customer design.
- Do not call FSCR pillar scripts directly. Bump the pin only after `scripts/check_fscr_upgrade.py`.

## Tests
`tests/test_fscr_session_tools.py`, `test_fscr_session.py`, `test_config_change.py`, `test_config_platform_api.py`, `test_design_extraction.py`.
Run these once per FSCR change batch; they need no Fusion pod.

## Upstream comparison (2026-12-01, text-only; nothing upgraded)
- FSCR (oracle/Fusion-Setup-Configuration-Registry, UPL-1.0) is **separately released sample/reference material, not a supported Fusion Cloud product feature**; no tags or releases. Local pin `2801695`; upstream `main` HEAD `cab75890` (2026-11-20): 8 commits, 912 files added, 696 modified, 14 removed; skill manifests 1,124 -> 1,205.
- Notable upstream changes: a validation framework (prevalidation, transactional-validation coordinator, evidence summary), router 0.1.0 -> 0.1.3 requiring prevalidation before Run Book creation (can change session flow), error-handling governance, larger ERP (Payables, Payments, Expenses), SCM and CX coverage, new OAuth onboarding docs.
- Risk if the pin is bumped: all 183 changed `SKILL.md` files parse and keep unique `skill_id`s (extra front-matter fields are ignored); all 15 classified scripts still exist (4 modified, not fully diffed); the 154 new scripts are unclassified so they default to `side_effect` and are blocked (fail-safe, but read-only reporting scripts would be blocked too); every approval is invalidated by a pin change; the data-loader execution path changed. `vendor/fscr` is absent locally, so no checkout was diffed.
- Upstream issues are **unverified leads** unless noted: confirmed by a maintainer: #3 (Workforce Deployment disabled by design); #15 (same-name tasks can be legitimate). Unverified: #9, #16 (Data Loader objects not registered), #5 (Payables lookups, flexfields, profile options go to manual tasks), #4, #13 (hardcoded 60/120 s REST timeouts), #18-#20, #7 (no segregation-of-duties validation skill), #8 (Run Book 404 on 26D).
- Do not upgrade automatically. If upgraded: check out upstream in a scratch directory, run `scripts/check_fscr_upgrade.py`, read and classify the new scripts by hand, re-read the four modified scripts, re-run the FSCR tests, then re-collect approvals.
- `oracle/skills` has a Fusion folder containing only a placeholder `SKILL.md`; nothing to adopt.
