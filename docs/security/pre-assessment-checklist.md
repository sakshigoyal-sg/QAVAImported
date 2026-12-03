# QAVA — Pre-Assessment Checklist (external VAPT)

> Written 2026-11-08. What to do, in order, before the external security assessment starts. Each
> item links to its full detail in `security-remediation-tracker.md` or the named agent doc.

> **Read [`production-deployment-gap.md`](production-deployment-gap.md) first.** The VAPT target
> (`oracleai.creatingwow.in`) deploys from `main`, which is ~96,000 lines behind `develop` — every
> fix below exists and is tested on `develop`, but is **not live** until that merge happens
> (deliberately deferred, as of 2026-11-09). Everything in this checklist is still worth doing —
> it governs what's true of the codebase and of your accounts/keys regardless of which commit is
> deployed — but don't read a checked box here as "closed on the live site."

## Must happen before the assessment starts

- [x] **Decide and act on the Anthropic key found in history** (SEC-001). **Revoked by Shailesh,
      confirmed 2026-11-09.**
- [x] **Check whether the GitHub repo is public** (SEC-012) — `gh` still isn't installed, but
      unauthenticated `curl` to the repo API and HTML page both returned 404 on 2026-11-09, which is
      what GitHub shows for a private repo (same as nonexistent, to an anonymous caller) — consistent
      with private, not a certainty. Confirm with `gh repo view` or the UI once convenient; if it
      turns out to be public, treat the history-purge decision below as urgent.
- [ ] **Check whether any real user still has the historical leaked password** (SEC-013) — local
      development database done 2026-11-09 (2,411 users, 0 matches). **Production's user table is not yet
      checked** (corrected 2026-11-10: the local `.env` points at localhost, not the production server).
      Needs someone with production DB access to run the same read-only check there.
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
- [x] **Run `npm install`/`npm ci` in `tests/playwright/`** — done 2026-11-09, picks up the Playwright
      version bump (fixes GHSA-7mvr-c777-76hp): 6 packages added, 0 vulnerabilities.
- [x] **Login rate-limiting (SEC-114)** — the purely-additive per-IP limit is applied (10/min default,
      `LOGIN_RATE_LIMIT_PER_IP_PER_MIN`); the 24-hour per-account lockout policy itself is unchanged,
      exactly as scoped. See `security-remediation-tracker.md`.

## Should happen before the assessment, lower urgency

- [x] Fix SEC-111 (the CSP video-exemption path-matching bug) — fixed 2026-11-09.
- [x] Fix SEC-044 (a removed project member keeps a live chat session grounded against that project's
      KB) and SEC-045 (an artifact-read ownership rule that may or may not be intentional) — both
      fixed in `app.py` (SEC-045 on 2026-11-13; SEC-044 confirmed fixed 2026-11-23 — this checklist
      had not been updated when the fix landed). See `security-remediation-tracker.md`.
- [x] Fix SEC-006 (rotate script missing Automation Studio's encrypted columns) — fixed 2026-11-13,
      `scripts/rotate_fernet_key.py` now re-encrypts both columns. Approval Package B (deleting the
      retired Fernet key) still needs running it for real against the live key, not just the code fix.
- [x] Clean up `.env` — leftover agent password, unused `SECRET_KEY` (SEC-005, SEC-009) — removed
      from the live `.env` 2026-11-13.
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
