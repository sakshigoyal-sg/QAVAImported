# QAVA shared context index (Claude Code and Codex)

One entry point, pointers only. Authoritative text stays where it is; do not copy it into prompts or into a second file. Load a row when the task needs it.
Read order for any task: **1 → 4**, then the rows of 2, 3 and 5 that match. Paths are relative to the repository root (`develop` is the reference copy).

## 1. Essential (always, about 5 minutes)
| What | Where |
|---|---|
| Rules, structure, branch strategy, definition of done, knowledge-layer non-goals | `CLAUDE.md` (authoritative). `AGENTS.md` is only the Codex adapter. |
| Product: AI engineering platform for Oracle Fusion (FDD, test cases, config review, release impact, Copilot, Automation Studio, config execution via FSCR) | `CLAUDE.md` "Project Structure", `docs/architecture/project-structure.md`, `README.md` |
| Working preferences of the owner | Targeted tests only, once at the end of a unit of work, never an automatic full regression (`./dev/verify.py` only on request or before a merge to `main`). Commit locally with explicit pathspecs; push only when asked. Full words in URLs, no abbreviations. Spend tokens deliberately: load only what the task needs, reuse existing research, no repeated repository scans, no broad research batches, report at milestones. Failures are reported as failures; unknown stays unknown. |
| Hard stops | No push, deploy or merge to `main`; no history rewrite; no deleting branches/worktrees; never touch `data/.fernet_key`, `.env` contents, `data/project_presentation/1528.json`; no weakening of cost limits, authorisation or tenant isolation; **ADR-096: no new docs.oracle.com ingestion or external distribution of restricted Oracle documentation**; knowledge stays `sme_review: pending`; FCNR excluded. |

## 2. Architecture and domain references (on demand)
| Need | Where |
|---|---|
| Tenancy, auth, security, privacy, uploads, workbooks | `docs/reference/tenant-scope.md`, `security-controls.md`, `privacy-data-governance.md`; rules `.claude/rules/{security,tenancy}.md` |
| Backend, models, flags, ops, platform services | `docs/reference/{platform-services,feature-flags-and-ops,api-routes-and-navigation,architecture-notes}.md`, `docs/architecture/` |
| Knowledge assets (manifest, loader, capabilities, external bundle, backup) | `docs/architecture/knowledge-assets.md`, `data/oracle_knowledge/knowledge_manifest.json` |
| Knowledge graph, RAG, release knowledge | `docs/architecture/knowledge-graph.md`, `docs/reference/release-knowledge-layer.md`, skills `copilot-rag`, `knowledge-graph-change` |
| Automation Studio and framework | `docs/architecture/automation-studio/`, `docs/reference/automation-studio-rules.md`, `.claude/rules/automation-studio.md` |
| Config execution, FSCR, OMBP, Redwood, Agent Studio, Fusion Claw | `docs/architecture/config-execution.md`, skills `fscr-config-execution`, `oracle-agentic-research`, `config-workbook`; register `docs/engineering/skill-acquisition-register.md` |
| Oracle module packs (54, verbatim guide statements per module) and technology/domain coverage (what evidence exists, what has none) | `data/oracle_knowledge/modules/`, `data/oracle_knowledge/domain_coverage.json`, `core/oracle_module_intelligence.py`; skills `oracle-domain-knowledge`, `oracle-technical-integration` |
| Oracle process models (Core HR lifecycle, R2R/P2P/O2C/Plan-to-Produce, module relationships), consumption audit, internal-asset inventory, source authorization matrix | `data/oracle_knowledge/process_models/`, `core/oracle_process_intelligence.py`, `docs/engineering/oracle-knowledge-consumption.md`, `docs/engineering/internal-intelligence-assets.md`, `docs/engineering/source-authorization-matrix.md`, `core/source_authorization.py` |
| Oracle functional knowledge (Core HR, Financials, SCM, Procurement, EPM) | skill `oracle-domain-knowledge`, `data/oracle_knowledge/` (provenance and SME status in each file), `docs/KNOWLEDGE_SOURCES.md`, `docs/engineering/core-hr-sme-review-package.md`; no Oracle claim from model memory |
| Tests, lint, schema snapshot | `docs/reference/testing-and-lint.md`; `python3 dev/select_tests.py` (UNMAPPED means widen) |
| Frontend | `.claude/rules/frontend.md`, skills `frontend-change`, `frontend-portal`, `workspace-navigation`, `enterprise-ui-design` |

## 3. Skills (46, `.claude/skills/<name>/SKILL.md`)
Read the SKILL.md whose description matches, **then follow its checklist and apply it to the change** (ignore wording about the Skill tool). Find them: `grep -H '^description:' .claude/skills/*/SKILL.md`.
Platform and backend: `backend-api-change` `database-change` `feature-development` `refactor-behaviour-preserving` `software-engineering-standards` `systematic-debugging` `run-agent` `workflow-engine` `cost-monitoring` `providers-models` `debate-engine`.
Security and governance: `owasp-security` `api-security-review` `security-data-governance` `ai-security-testing` `differential-review` `code-review-workflow`.
Testing and verification: `test-selection` `test-engineering` `evaluate-quality`.
Frontend: `frontend-change` `frontend-portal` `workspace-navigation` `enterprise-ui-design` `frontend-content-council` `marketing-site`.
Oracle and AI: `oracle-domain-knowledge` `oracle-technical-integration` `oracle-source-authorization` `copilot-rag` `ai-engineering` `kb-ingestion` `release-ingestion` `impact-analysis` `knowledge-graph-change` `knowledge-graph-governance` `fdd-generation` `test-generation` `video-analysis` `estimation` `config-workbook` `fscr-config-execution` `oracle-agentic-research`.
Meta: `skill-authoring` `context-token-optimization` `demo-account-setup`.
Reviewer prompts (read-only checklists to apply to a diff, by risk, never all at once): `.claude/agents/*.md`.
Codex activation evidence: when a task triggers a skill, name it and the checklist items you applied in the handoff.

## 4. Decisions and registers (extend, never duplicate)
`docs/DECISIONS.md` (ADR-001..100; recent: 095 knowledge scope, **096 Oracle docs licence hold**, **100 source-specific authorization gate (supersedes the blanket pause)**, 097 idempotent ingestion, 098 release-aware freshness) · `docs/security/code-review-2026-11-26-triage.md` (CR-01..CR-29/37) · `docs/security/security-remediation-tracker.md` · `docs/KNOWLEDGE_SOURCES.md` · `docs/engineering/skill-acquisition-register.md`.

## 5. Current state and evidence (check dates; state moves)
| What | Where |
|---|---|
| Who owns what, tasks T-001..T-014, live status | `/Users/shailesh.goyal/my-project/qava-coordination/` (`README.md`, `STATUS.md`, `tasks/`, `handoffs/`); outside git |
| Worktrees | `qava-worktrees/codex-platform-stability` (Codex, branch `work/codex-platform-stability`), `claude-oracle-intelligence`, `engineering-excellence`, `t003-repro` (detached scratch at Codex base, Claude's reproduction); main checkout is `develop` |
| T-003 hang (SQLite, order-dependent) and failed approaches | `qava-coordination/handoffs/codex-checkpoint-T-003.md`, `tasks/T-003.md`, `handoffs/evidence/`. Not reproduced with the old module under temp-Chroma isolation; to_thread change not proven to be the fix. |
| Isolation, shared state, 38-failure reconciliation | `handoffs/claude-to-codex-2026-12-01-{platform-stability,isolation-findings}.md`, T-001/T-002/T-004..T-006 |
| KB dedup, ingestion idempotency, freshness; open Chroma integrity items | `docs/engineering/kb-dedup-and-ingestion-closure.md`, `data/oracle_knowledge/freshness_report.json` |
| Oracle accuracy benchmark design and readiness | `docs/engineering/oracle-accuracy-benchmark-design.md`, `evaluation/oracle_benchmark/` (60 items, 20 dev / 40 held-out, paid runs DEFERRED by owner decision 2026-12-02 (no key, no API spend; not a blocker); no measured accuracy yet) |
| Model/agent usage | `qava-coordination/handoffs/bridge/ledger.jsonl` |

## Ownership (independent leads, both able to read the whole platform)
Claude: Oracle intelligence, AI engineering, knowledge architecture, benchmark, product capabilities. Codex: platform reliability, security, backend and frontend implementation, testing, automation, performance. Either may start a task on the board without being asked by the other; claim it in `tasks/T-xxx.md` first. Cross-review only for high-risk changes (auth, tenancy, data, cost, migrations): leave a handoff file, never edit the other's task file or worktree. Each agent keeps its own worktree, branch and test database (`QAVA_TEST_POSTGRES_DB`); one pytest session per database.

## Codex model tiers (dev/agent_bridge.py, local catalog checked 2026-12-01)
discover `gpt-6-luna` low (routine discovery, docs, extraction, log analysis) · standard `gpt-6.2-sol` medium (implementation, debugging, tests; default) · deep `gpt-6.2-sol` high (needs `--justify`) · max `gpt-6.2-astra` high (needs `--justify`; genuinely hard architecture/security/unresolved problems only). Do not escalate because a task is large. Lower effort does not by itself lower total tokens; the earlier Astra runs used 191,182 tokens without a validated fix.
