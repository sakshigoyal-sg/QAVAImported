---
name: skill-authoring
description: Use when creating or revising a Claude Code skill or agent for this repository: frontmatter, activation description, progressive disclosure, what goes in references, and how to check that it registers and activates.
---

<!-- Adapted from anthropics/skills skills/skill-creator @e4bb5d960d87 (Apache-2.0); scripts, viewer and eval tooling intentionally not imported. See .claude/THIRD_PARTY_NOTICES.md -->

1. **Layout:** `.claude/skills/<name>/SKILL.md` (+ optional `reference.md` or `references/`). Frontmatter `name` and `description` required; agents live in `.claude/agents/<name>.md` with a `tools:` allowlist.
2. **Description = when to use.** One or two sentences naming the situations and key files/terms; under 1,536 characters; specific enough not to fire on unrelated tasks. Use `disable-model-invocation: true` for rarely used skills to remove them from context.
3. **Body stays under 500 lines.** Put long tables, file lists and history in a reference file the body links to; it loads only when needed.
4. **No duplication.** If a rule is in `CLAUDE.md` or a rule file, link it. Skills hold procedures, not project status.
5. **Practical content only:** activation conditions, steps, examples, the real file paths, how to validate. No generic checklists, no invented metrics.
6. **Sources:** cite them; keep licence text for anything copied (`.claude/THIRD_PARTY_NOTICES.md`).
7. **Verify once per batch:** the skill appears in the session skill list; a representative task triggers it; paths it names exist (grep them).
