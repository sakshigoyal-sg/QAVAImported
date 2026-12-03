---
name: context-token-optimization
description: Use when changing CLAUDE.md, .claude/rules, skills, agents or memory, or when a task is consuming too much context: where each kind of instruction belongs, how loading works, and how to measure without inventing savings.
---

# Context and token optimisation (development side)

Claude Code loading (official docs, verified 2026-12-01): `CLAUDE.md` loads whole at launch (target under 200 lines); `.claude/rules/*.md` with `paths:` load when a matching file is read/written/edited; skills list only their description (max 1,536 chars), the body loads on use; subagents get their own context plus `CLAUDE.md`.

## Where content belongs
| Content | Home |
|---|---|
| Rules every task needs (branch, tests, security musts) | `CLAUDE.md`, concise |
| Conventions for one area | `.claude/rules/<area>.md` with `paths:` |
| A procedure for one kind of task | a skill; long detail in its `reference.md` |
| Detailed knowledge, history, tracker entries | `docs/reference/`, loaded on demand |
| Decisions and why | `docs/DECISIONS.md` |
| Current status | one place (execution checkpoint), never duplicated |
| Durable user/project facts | project memory, one line each |
| Session-only detail | nowhere (do not persist) |

## Practice
- Search with targeted greps and `git diff`; do not rescan the repo or reread unchanged files.
- One focused agent per question; concise findings; never two reviewers on the same evidence.
- Do not paste large logs; keep failing lines only.
- Do not add a rule or skill that duplicates `CLAUDE.md`; fix the source.
- Measure with real numbers (file bytes, listed-skill description lengths, `/context` where available). Label estimates as estimates; never quote a saving derived from character counts alone.
- Runtime (QAVA inference) cost is a separate topic: baseline tokens, calls, retries and latency per task before changing prompts or routing, and check quality and security after.
