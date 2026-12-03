---
name: differential-review
description: Use to review a diff before commit or merge: what changed, who depends on it, what could break, which tests prove it. QAVA-specific procedure, independent of any third-party text; for security-sensitive diffs pair with the security-reviewer agent.
---

# Differential review (QAVA)

1. **Scope the diff.** `git diff --stat`, then read only changed hunks. Separate behaviour changes from formatting; flag mixed diffs.
2. **Blast radius.** For each changed public function, route, table or JS global: grep its callers and importers; list API consumers, scheduled jobs and tests naming it.
3. **Trust boundaries.** Did the change touch auth, project scoping, uploads, outbound URLs, secrets, prompts or `call_ai`? If yes run `security-reviewer` with the exact files.
4. **Data.** Schema or migration change: is it a `core/schema` step, additive, snapshot regenerated, IDENTITY-on-Postgres handled?
5. **Honest failure.** New error paths report failure; no swallowed exceptions; no invented defaults.
6. **Compatibility.** Old addresses, response fields and stored files still work, or the break is stated.
7. **Evidence.** Name the smallest test set (`dev/select_tests.py`), run it once, report pass/fail and pre-existing failures separately.
8. **Report** each finding as severity, file:line, evidence, impact, remediation, certainty. Keep low-certainty security findings, labelled possible.

Sources are general engineering practice and this repository's own rules; no copied third-party review text.
