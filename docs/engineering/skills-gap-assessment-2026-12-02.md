# Skills gap assessment (2026-12-02)

Rule applied: a new skill needs a distinct responsibility or workflow, QAVA-specific verified content, and evidence of need. Otherwise expand an existing skill with an on-demand reference. The count (46) is not a target.

## Oracle functional expertise
| Area | Decision | Why |
|---|---|---|
| Core HR | Reference `oracle-domain-knowledge/references/core-hr.md`, generated | Deepest local layer (17 process models); same workflow as the other pillars |
| HCM, Financials, SCM, Procurement, Projects, CX | One generated reference each | Pillar tables (modules, facet counts, flows, thin modules) load on demand instead of enlarging the skill |
| EPM, OTM/GTM, industry | No skill | No or thin local text; a skill would be empty or invented. Revisit after a source decision |
| OMBP | No skill | No local source; terms unread |

## Oracle technical expertise
| Area | Decision | Why |
|---|---|---|
| Security, FBDI/HDL/HSDL/BICC, REST/SOAP, OTBI/BIP/FDI/ESS, FSM, Redwood/OMBP, agentic, OIC | Eight generated references under `oracle-technical-integration` | Evidence differs per family (OIC and FDI none, FSM 182 chapters); one skill with on-demand evidence maps avoids eight near-empty skills |
| FSM and FSCR execution | Already a skill: `fscr-config-execution` | Distinct workflow with approvals |
| ATLAS and agent testing, Fusion Claw | Already `oracle-agentic-research`; ATLAS finding in `atlas-test-definition-findings.md` | Research only, no product work |
| **New skill: `oracle-source-authorization`** | Created | Distinct responsibility (what may enter knowledge), new enforcement code (ADR-100), repeated workflow before any ingestion change |

## Engineering (assessed against Codex's measured baseline, `framework-architecture-baseline.md`)
| Candidate | Decision | Evidence |
|---|---|---|
| Python architecture, framework refactoring | Covered: `software-engineering-standards`, `refactor-behaviour-preserving`, agents `architecture-reviewer`, `silent-failure-hunter` | 802 broad handlers (74 only `pass`) are review candidates for the existing silent-failure agent |
| JavaScript architecture | Expanded `frontend-portal` (page extraction pattern) | `portal.js` 13.5k lines; two pages already extracted |
| Playwright framework engineering | Expanded `test-engineering` (framework direction) | 7 specs, 16 tests, no page objects, zero retries |
| Database, multi-tenant, AI orchestration, RAG, design systems | Covered: `database-change`, `security-data-governance`, `ai-engineering`, `copilot-rag`, `enterprise-ui-design` | No gap shown |
| Prompt and context engineering | Covered: `context-token-optimization` (development context), `ai-engineering` (runtime) | No gap shown |
| Dependency management | **Not created.** Pending Codex's dependency validation (listed open in its baseline) | No verified QAVA-specific workflow yet; would be generic |
| Performance profiling, observability | **Not created.** Pending evidence from Codex's provider-path and runtime audit | Same |

## Validation of skills (what was and was not tested)
- Frontmatter, paths, read-only reviewer tools: `dev/check_skills.py`, `tests/test_skills_integrity.py`.
- Activation proxy: `dev/check_skill_activation.py` with 25 task prompts: first run 21 of 25 in the top three; two skill descriptions reworded; then 25 of 25 (24 top-1), no near-duplicate pairs. It is a lexical proxy, **not** proof that a model selects or follows a skill. Codex discovery proof (T-013) is still pending: Codex reads `.claude/skills` through `AGENTS.md`; no `.agents/skills` mirror is tracked.
- Generated references are checked for drift by `tests/test_skill_activation.py`.
