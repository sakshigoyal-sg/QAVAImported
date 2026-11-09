# QAVA — Pre-Assessment Checklist (external VAPT)

> Written 2026-11-08. What to do, in order, before the external security assessment starts. Each
> item links to its full detail in `security-remediation-tracker.md` or the named agent doc.

## Must happen before the assessment starts

- [ ] **Decide and act on the Anthropic key found in history** (SEC-001). Revoke it in the Anthropic
      console. This is yours to do — no session has credentials to do it for you.
- [ ] **Check whether the GitHub repo is public** (SEC-012) — `gh` isn't installed on the dev machine,
      so this wasn't verified. If public, the key exposure above is more urgent, and the history-purge
      decision below becomes higher priority.
- [ ] **Check whether any real user still has the historical leaked password** (SEC-013) — needs a
      privileged query against the live user table; no session ran this.
- [ ] **Decide on the git-history purge** (Approval Package A, `docs/security/secrets-and-key-management.md`).
      If the repo is private and the key is already revoked, this can reasonably wait; if public,
      treat as urgent. Rewriting history breaks every existing clone/fork — plan the coordination
      (team notification, re-clone instructions) regardless of timing.
- [ ] **Change the live/local Postgres password** away from the committed default (SEC-003) — this is
      a real, live credential, not a historical artifact.
- [ ] **Create `portal_test` and approve one real-Postgres test run** (finding 5) — the single
      remaining gap in that fix. Exact command in `security-remediation-tracker.md`'s "Verified"
      section. Low effort, closes a real gap before an assessor would ask about test/prod separation.
- [ ] **`.venv/bin/pip install -r requirements.txt`** has already been applied and the full suite
      re-verified clean (2226 passed). If you deploy from a different environment than this dev
      machine, re-apply there before the assessment.
- [ ] **Run `npm install`/`npm ci` in `tests/playwright/`** to actually pick up the Playwright version
      bump already made in `package.json`/`package-lock.json` (fixes GHSA-7mvr-c777-76hp). Metadata
      changed; the install itself was deferred to avoid disrupting another agent's in-flight test run.
- [ ] **Decide the login rate-limiting question (SEC-114)** — right now, 3 wrong-password attempts
      lock any known account for 24 hours, with no limit on how often an attacker can trigger that
      from a single IP. A per-IP limit is ready and is purely additive (no approval needed); changing
      the lockout policy itself is a separate decision.

## Should happen before the assessment, lower urgency

- [ ] Fix SEC-111 (the CSP video-exemption path-matching bug — confirmed exploitable on the live
      server today, exact regex fix is ready, just needs applying to `app.py`).
- [ ] Fix SEC-044 (a removed project member keeps a live chat session grounded against that project's
      KB) and SEC-045 (an artifact-read ownership rule that may or may not be intentional) — both are
      real, both need `app.py` changes no current agent made, both have exact fix sketches recorded.
- [ ] Fix SEC-006 (rotate script missing Automation Studio's encrypted columns) so Approval Package B
      (deleting the retired Fernet key) becomes safe to execute.
- [ ] Clean up `.env` — leftover agent password, unused `SECRET_KEY` (SEC-005, SEC-009).
- [ ] Repair the corrupted Chroma search index found during the operations drill (`docs/operations/enterprise-readiness-tracker.md`,
      OPS-005) — take a backup first, one-statement FTS5 rebuild, ~2s.
- [ ] Mark the stuck 128-day-old job row as failed (OPS-006) and free up disk space (host is at 94.7%).

## Honest state to disclose to the assessor rather than hide

- This Python runtime (3.9) has been end-of-life since October 2025; several transitive dependency
  fixes are capped by this. A version upgrade is a separate, larger project.
- Self-service LLM-provider API keys were removed in favor of admin-managed platform keys (already
  documented in CLAUDE.md) — mention this proactively if the assessor probes credential handling.
- No TLS termination exists in this repo; it is expected to run behind a reverse proxy. Confirm and
  document the actual production topology before the assessor asks.
- The CSP still allows inline script app-wide (a known, longstanding, documented tradeoff) — not
  closed in this pass; closing it fully requires moving the SPA off inline event handlers.
- Backup/restore tooling is new (built and drilled this pass against a copy of live data) but nothing
  is scheduled yet, and no RPO/RTO has been formally set.
- Accessibility: no VPAT edition or WCAG conformance level is documented anywhere in this repo or its
  history — confirm with whoever commissioned the audit before the assessment, so the right criteria
  are used. WCAG 2.2 A+AA was used as a working baseline in `docs/accessibility/vpat-assessment.md`.

## What does NOT need action before the assessment

Everything in `security-remediation-tracker.md` marked **Verified** is in a demonstrably better state
than before this programme and needs no further pre-assessment action: DNS rebinding, the job-queue
crash-recovery race, dependency CVEs reachable in this codebase, the `require_scope()` enforcement
gap, agent-memory isolation, the cost/export/KB-upload/event-booth runtime fixes, and the
request-guard upload-before-auth gap.
