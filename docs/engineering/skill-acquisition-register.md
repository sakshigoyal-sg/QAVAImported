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
