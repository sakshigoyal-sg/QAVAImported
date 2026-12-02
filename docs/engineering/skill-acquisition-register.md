# External skill acquisition register

Status: **executed 2026-12-01** (see Outcome). Date: 2026-12-01. Evidence: four read-only research passes that read candidate files as
text (fetch summaries, not clones). Line counts are estimates. Method if approved: copy single files with the source commit pinned,
keep licence notices, add an explicit `tools:` list to any agent without one, never install a plugin whole, never run shipped scripts.

| # | Candidate | Licence | ~Lines | Q | Verdict | Use in QAVA / condition |
|---|---|---|---|---|---|---|
| 1 | obra/superpowers `systematic-debugging` | MIT | 200 | 4 | **adopt** | Debugging method; stops after 3 failed fixes |
| 2 | claude-plugins-official `pr-review-toolkit` `code-reviewer` | Apache-2.0 | 45 | 4 | **adopt** | Base for the architecture/code-quality reviewer; confidence-scored, reads CLAUDE.md |
| 3 | claude-plugins-official `claude-md-management` `claude-md-improver` | per plugin | 180 | 3.5 | **adopt** after reading its `references/` | CLAUDE.md hygiene; exclude `.venv`/vendor/worktrees from its `find` |
| 4 | agamm/claude-code-owasp `owasp-security` | MIT (snippet) | 150-180 | 4 | **adopt** (read-only) | Security/data-isolation reviewer base; read the 4 reference files first |
| 5 | trailofbits `differential-review` | CC-BY-SA-4.0 | 260 | 4 | **adopt, licence decision** | Pre-merge diff review; share-alike applies if text is copied |
| 6 | claude-plugins-official `code-simplifier` | Apache-2.0 | 45 | 3 | adapt | Rewrite rules for Python |
| 7 | pr-review-toolkit `silent-failure-hunter` | Apache-2.0 | 115 | 4 | adapt | Remove Sentry/TS; matches bare-except lint rule |
| 8 | superpowers `receiving-code-review` / `requesting-code-review` | MIT | 190 / 90 | 4 / 3 | adapt | Drop GitHub reply actions |
| 9 | OWASP secure-agent-playbook `prompt-injection-test`, `api-security-review` | CC-BY-4.0 | 65 each | 3 | adapt | Add localhost-only, non-production guard and tenant-isolation cases |
| 10 | anthropics/skills `skill-creator` | not seen | 300+scripts | 4 | adapt | Authoring/eval method for our skills; scripts hardcode macOS paths, review before any use |
| 11 | anthropics/skills `claude-api` | per file | 500+ | 4 | reference-only | Cost/eval/caching method; model table goes stale |
| 12 | anthropics/skills `webapp-testing`, `frontend-design`, `mcp-builder`, `doc-coauthoring` | Apache-2.0 / per file | 90-380 | 2-3 | reference-only (mcp-builder reject) | `with_server.py` runs arbitrary shell; frontend-design is marketing-oriented |
| 13 | claude-plugins-official `architecture-critic`, `hookify`, `code-modernization` | Apache-2.0 / MIT | 67 / n/a / n/a | 4 / 3 | reference-only | code-modernization ships 5 hooks plus telemetry: do not install |
| 14 | Playwright `init-agents`, AccessLint skills, trailofbits `insecure-defaults` | unconfirmed | unread | n/r | reference-only | Not read in full |
| 15 | VoltAgent subagent packs (`python-pro`, `code-reviewer`, `refactoring-specialist`, `api-designer`, `llm-architect`, `context-manager`) | MIT | 100-330 | 2 | **reject** | Generic, broad tools, invented metrics, unaudited |

## Gaps: write internally (no suitable external skill found)
Enterprise architecture, database engineering, technical-debt analysis, enterprise UI/design system, information architecture,
tenant/data isolation (Postgres + SQLite scoping), performance engineering, RAG, token optimisation, LLM evaluation.

## Not verified
Per-skill licences for `anthropics/skills`; unread reference files noted above; no scripts were executed.

## Official loading behaviour (Claude Code docs, code.claude.com/docs/en/memory, /skills, /sub-agents)
- CLAUDE.md loads whole at launch; docs target under 200 lines; `@imports` expand into context; subdirectory CLAUDE.md load on first file access.
- `.claude/rules/*.md` without `paths` load at launch; with `paths` they load when Read/Write/Edit touches a matching file.
- Skills: only the description (capped 1,536 chars) is listed; body loads on invocation. Layout must be `<name>/SKILL.md`; keep under 500 lines.
- Subagents: own context, inherit CLAUDE.md and git status, not auto memory; `tools` is an allowlist.

## Outcome (2026-12-01, approved scope executed)
Pinned commits, licences and modifications: `.claude/THIRD_PARTY_NOTICES.md`; licence texts: `.claude/third-party-licenses/`.
- **Adopted (text, pinned):** systematic-debugging (obra/superpowers, MIT), owasp-security (agamm/claude-code-owasp, MIT; two example secret literals replaced by a placeholder).
- **Adapted:** code-reviewer and silent-failure-hunter agents and refactor-behaviour-preserving (Anthropic claude-plugins-official, Apache-2.0); code-review-workflow (superpowers, MIT); ai-security-testing and api-security-review (OWASP secure-agent-playbook, CC BY 4.0, with authorisation and environment guards); skill-authoring (anthropics/skills skill-creator, Apache-2.0, no scripts).
- **Not installed:** claude-md-improver (guidance used on the existing structure only); Trail of Bits differential-review (CC-BY-SA, reference only; `differential-review` is an independent QAVA procedure); code-modernization, VoltAgent packs, mcp-builder, all third-party scripts and hooks.
- **Written internally from official sources** (research notes, gaps listed in each skill): software-engineering-standards, enterprise-ui-design, ai-engineering, security-data-governance, test-engineering.
- Confidence threshold: the 80% reporting filter was **not** adopted; reviewers report severity, evidence, impact and certainty, and keep low-certainty security findings.

## Oracle-authored repositories (inspected 2026-12-01, text only, nothing executed)
| Repo | Pinned commit | Licence | Verdict |
|---|---|---|---|
| oracle-samples/fusion-ai-skills | 308e912e4c7fc2952c3fee0361ab97767e8801cf (main) | UPL-1.0 (root and per-skill LICENSE.txt, (c) 2026 Oracle; two skills' frontmatter says Apache-2.0, a contradiction: do not copy those two) | **Adapted:** fusion-release-adoption-advisor method into `impact-analysis/release-adoption-method.md`. **Candidates, not yet adapted (script review first):** fusion-bicc-schema-drift/data-drift/drift-remediation (offline Python; `allowed-tools` grants `Bash(python:*)` and `Bash(sh:*)`), fusion-integration-design-assistant (OIC design template, 14 references). **Reference:** data-definition-architect (live mode asks for a pod token), data-extraction-advisor, resilient-agentic-data-pipeline, bicc-boss-mapper (needs a DECISIONS entry as knowledge source), supplier-onboarding, ai-skills-companion. **Skip:** boss-extract-automation (password-grant OAuth, writes), ateam-fusion-skill-prompt-architect |
| oracle/fusion-ai-studio | d80de9655e6d9c11d0267982ef305b5cb6ab9677 (release-26D, default and current) | UPL-1.0 (LICENSE.txt) | **Reference:** ATLAS authoring prompts and sample apps feed `oracle-agentic-research`; 4 MB `aistudio.js` and the extension zip unread; no execution or integration |
| oracle/Fusion-Setup-Configuration-Registry | upstream cab75890 vs local pin 2801695 | UPL-1.0 | **Compared, not upgraded:** see `fscr-config-execution` skill |
| oracle/skills | n/a | n/a | **Skip:** Fusion folder is a placeholder |

## Update 2026-12-01 (fusion-ai-skills, files read at the pinned commit, nothing executed)
- Drift skills (schema, data, remediation): **adapted as method only** into `.claude/skills/config-workbook/drift-severity-method.md`; scripts verified offline (stdlib only, no network/subprocess), not ported; `Bash(python:*)`/`Bash(sh:*)` grants and the test-pack `rm -rf` runner rejected.
- fusion-integration-design-assistant: reference-only (authored reference cards, UPL-1.0).

## Update 2026-12-01 (fusion-ai-studio and FSCR; text read, nothing executed; agent-reported, spot-check before relying)
**oracle/fusion-ai-studio @ d80de965 (release-26D), UPL-1.0 confirmed.**
- ATLAS ("Agentic Testing and Lifecycle Automation Suite", per README): a testing framework for AI Studio workflows and apps, run through the `aistudio` CLI (4 MB `aistudio.js`, not read).
  Per the README and authoring prompts it offers structural assertions (required/prohibited node paths, contains/notContains, execution counts), semantic judging (local by default), file replay vs live
  data, recorded-data masking, baseline-vs-candidate runs, per-LLM-node model sweeps and CI reports. It does not claim to test Fusion transactions or business outcomes.
- Evidence classes: (1) documented capability: README and how-to; ATLAS authoring prompts are instructions to an AI coding assistant, not product docs; (2) sample code only: ~330 `.wf/.bo/.app` samples under `aiapps/`;
  (3) change log / announcements; binaries unread. Unverified: whether ATLAS runs outside the CLI.
- QAVA applicability (read-only analysis only): review ATLAS test definitions given to us as data (missing negative/notContains assertions, replay-only suites with no live run); seed release impact from the 26D `aiapps` change log.
  QAVA must not claim to run ATLAS, to validate agent outcomes (replay skips live services), or any Oracle endorsement. No product feature is started.
**oracle/Fusion-Setup-Configuration-Registry** pin 2801695 (2026-10-19) vs upstream cab7589 (2026-11-20): 8 "FSCR 26D" commits; 912 files added, 14 removed, 696 changed; licence file byte-identical (UPL-1.0).
Local `vendor/fscr` is gitignored and absent in this checkout, so the local copy is **unverified**; the comparison is pin-tree vs HEAD. Four scripts that `core/fscr/script_classes.json` classifies changed upstream
(`upload_and_initiate.py` 177 diff lines, `task_hook.py`, `data_loader_metadata.py`, `xlsx_sample_workbook.py`); only part of the first diff was read. Hundreds of new upstream scripts are unclassified and must not be run.
`EXECUTABLE_OPERATIONS` is unchanged. **Recommendation: stay on the pin for execution**; upgrade only after `scripts/check_fscr_upgrade.py` and a re-review of the four classified scripts.
Concrete improvements: (1) an ATLAS test-definition reviewer (read-only); (2) evidence-class labels for ATLAS in KNOWLEDGE_SOURCES.md if ever ingested; (3) run the FSCR upgrade check against cab7589 and record it;
(4) consider the upstream implementation-validation schema idea for the evidence pack; (5) seed 26D release-impact entries from the `aiapps` change log. None is started.
FSCR script review follow-up (agent-reported): `task_hook.py` and `data_loader_metadata.py` diffs are 6 lines each (a REST-Framework-Version header note; the second not identified, small); `upload_and_initiate.py` adds an FBDI filename metadata lookup via POST and is classified write-class, so it needs a class re-review before any upgrade; `xlsx_sample_workbook.py` diff still unread. Recommendation unchanged: stay on the pin; re-review those two scripts before any selective port.

## Reconciliation 2026-12-02: inspected, adapted, implemented, validated (Oracle repositories and agentic research)
"Inspected" is not "acquired". Status per item, from the evidence above and the repository, nothing re-executed:
| Item | Inspected | Adapted | Implemented in QAVA | Validated |
|---|---|---|---|---|
| oracle-samples/fusion-ai-skills @308e912e (UPL-1.0) | Yes: files read as text | Drift-detection **method** only (`.claude/skills/config-workbook/drift-severity-method.md`) | No runtime code | Scripts read and judged offline-safe (stdlib, no network); **not executed**; nothing ported |
| oracle/fusion-ai-studio @d80de965 (release-26D) | Yes: README, ATLAS authoring prompts, samples listed | Principles only (replay data, required/prohibited paths, rubric judge, baselines) recorded as class D in `oracle-agentic-research` | None. An ATLAS test-definition reviewer is **blocked**: no committed ATLAS test schema or sample test JSON was found, so a reviewer would be invented | None; ATLAS was not run |
| oracle/Fusion-Setup-Configuration-Registry (local pin 2801695 vs upstream cab7589) | Yes: pin-tree vs HEAD comparison | Not upgraded (stay on the pin for execution) | Existing FSCR integration unchanged (`core/fscr/`) | `scripts/check_fscr_upgrade.py` **not run**: local `vendor/fscr` is absent in this checkout, so the local copy is unverified; four classified scripts need re-review before any upgrade |
| AI Agent Studio, Fusion Claw, Agentic Applications, Companion, Agentic Home, Enterprise Operating Envelope, Outcome Trust Harness, Outcome Receipt | Only where named in inspected repo files (Claw: configuration surface; others absent) | No | No | Announcements remain class B (unread, Oracle pages returned 403 to research); guide URLs recorded as candidates in `data/oracle_knowledge/domain_sources.json`, not ingested (ADR-096) |
Local corpus view (counts of chapters and register features per technology, with `no_local_source` where nothing exists): `data/oracle_knowledge/domain_coverage.json`. Open items: read the AI Agent Studio guide and the Claw What's New in an authorised way; run the FSCR upgrade check once `vendor/fscr` is restored; obtain an ATLAS test-definition sample before any reviewer is built.

**Update 2026-12-02 (ATLAS):** the row above said an ATLAS reviewer was blocked for want of a committed test schema. Re-inspection of the pinned tree found documented JSON test shapes and written rules in three authoring prompts, and no formal schema file: see `docs/engineering/atlas-test-definition-findings.md`. A rules-only reviewer is feasible and deliberately not built (no QAVA requirement); no schema is invented.
