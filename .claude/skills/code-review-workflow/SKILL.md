---
name: code-review-workflow
description: Use when requesting a review of your own change or acting on review feedback: scope the request, choose reviewers by risk, verify each comment before acting, push back with evidence. Local and read-only; no GitHub posting unless asked.
---

<!-- Adapted from obra/superpowers skills/requesting-code-review and receiving-code-review @22f0b463e7a5 (MIT, (c) 2025 Jesse Vincent). Removed: GitHub reply commands and tone rules. See .claude/THIRD_PARTY_NOTICES.md -->

## Requesting
1. Review a finished logical unit, not each edit.
2. Give the reviewer the diff scope, the intent, and the risk areas; no broad repository exploration.
3. Pick by risk: `code-reviewer` always for non-trivial changes; add `security-reviewer` for auth, routes, data access, uploads, prompts; `silent-failure-hunter` for error handling; `oracle-accuracy-reviewer`, `ai-agent-reviewer`, `qa-automation-reviewer`, `ux-reviewer` only when their area changes. Never all six by default; never two reviewers on the same evidence.
4. Findings come back as severity, file:line, evidence, impact, remediation, certainty.

## Receiving
1. Read all feedback before acting; clarify anything unclear first.
2. **Verify each finding against the code** before changing anything. A finding is true only if you can point to the line and the failure.
3. Fix in order: blocking and security first, then simple fixes, then larger ones; one change at a time, tested per batch.
4. If a suggestion is wrong, unnecessary for this change, or breaks existing behaviour, say so with the evidence. Do not implement suggestions you have not verified.
5. Do not silently drop a security or data-integrity finding; if you disagree, record why.
6. Record pre-existing issues separately; do not fix them inside this change.
