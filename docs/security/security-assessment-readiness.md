# QAVA — Enterprise Readiness: Final Management Report

> Written 2026-11-08, closing the 2026-11 security/privacy/accessibility/operations remediation
> programme commissioned ahead of an external VAPT and VPAT audit. This is the consolidated report;
> per-workstream detail lives in `security-remediation-tracker.md`,
> `privacy-data-governance-tracker.md`, `../accessibility/vpat-remediation-tracker.md` and
> `../operations/enterprise-readiness-tracker.md`.

## 1. Total findings identified

| Workstream | Findings | Critical | High | Medium | Low |
|---|---|---|---|---|---|
| A — Application security | 40 | 0 | 9 | 15 | 16 |
| B — Privacy & data governance | 28 | 0 | 5 | 13 | 7 (+3 reference/legal) |
| C — Accessibility/VPAT | 14 | 0 | 4 | 8 | 2 |
| D — Operational readiness | 33 | 0 | 1 | 17 | 15 |
| **Total** | **115** | **0** | **19** | **53** | **40** |

No Critical finding was identified in any workstream. The highest-severity open items are detailed in
section 4.

## 2. Findings fixed and independently verified

The coordinator independently re-read the diff and re-ran tests (not just read the agent's own report)
for the following, and they carry **Verified** status:

- DNS-rebinding fix (finding 3) — committed and pushed (`4b6c218c`).
- Job-queue envelope race (finding 4) — merged from a separate session's worktree into this tree,
  cross-checked for overlap with concurrent work, re-tested.
- Dependency vulnerability fixes (finding 6) — applied to the real `.venv`, full suite re-run clean.
- `require_scope()` enforcement + 2 real cross-tenant access gaps in Config Platform (finding 7).
- Agent memory per-project isolation (finding 8).
- Mid-job cost/token enforcement, export data minimisation, KB-upload project scoping, event-booth
  rate limiting (findings 9, 10, 12, 15).
- Request-guard exemption hardening, including an unauthenticated-upload-before-auth gap found and
  closed in the same pass (finding 11).

A combined, coordinator-run test pass across every file touched by this programme: **594 passed, 1
pre-existing failure** (the one named in the original brief as out of scope), plus **5 expected
xfails** marking real hand-offs that intentionally still need `app.py` changes outside any single
agent's file ownership. One full `./dev/verify.py` run after merging everything and updating
dependencies: **2226 passed, 3 failed** (all 3 identical to the 2026-11-07 pre-programme baseline,
confirmed unrelated), **45 skipped, 5 xfailed**.

## 3. Findings still open

See each tracker's "Open" rows for full detail. In brief, by workstream:

- **A (Security):** the Anthropic-key and Fernet-key history exposure (needs your decisions — see
  section 9), the live Postgres default password, two `app.py` hand-offs (a stale chat-session project
  grant, an artifact-read ownership-ordering question), the CSP video-path matching bug, and the
  missing login rate limit.
- **B (Privacy):** the retention-trigger migration for `audit_log`/`event_leads` (built, not applied —
  needs your approval), the event-booth privacy-page legal content, the unfulfilled "email summary"
  consent promise, and a personal-data inventory flagging that customer content reaches up to 6 AI
  providers today with no redaction (the single highest-severity open privacy item).
- **C (Accessibility):** 2 open items (color-only status indicators, clipped text at 200% zoom), no
  confirmed VPAT edition/WCAG level to test against, and no completed screen-reader test (a written
  script exists; needs a human). The post-fix automated axe re-scan also didn't complete (see section
  10) — current contrast fixes are verified by manual relative-luminance arithmetic, not a second
  automated scan.
- **D (Operations):** a corrupted Chroma search index and a 128-day-stuck job found live (both have a
  ready one-line fix, pending your approval), no RPO/RTO defined, nothing scheduled yet, disk at
  94.7%, and this Python runtime past end-of-life.

## 4. Critical and high-risk issues

Nothing rated Critical. The High-severity items that are **not yet fixed** (as opposed to the
High-severity items already fixed and verified in section 2):

1. **Anthropic API key exposed in git history** (`.env.example`, two commits) — your revoke, plus a
   history-purge decision.
2. **Live Postgres password is the committed default**, also hard-coded as a fallback in 5 files.
3. **GitHub repo visibility and whether any real user still holds the leaked historical password** —
   neither was checked (tooling/access gap, not a decision gap).
4. **A removed project member can keep using an already-open chat session** against that project's
   knowledge base (`/api/test-chat/message` doesn't re-check membership on reuse).
5. **No rate limit on login attempts** — any known account can be locked for 24 hours with 3 requests
   from anywhere.
6. **Customer content reaches up to 6 AI providers in the LLM fallback chain with no redaction** —
   flagged by the privacy workstream as the single highest-severity open item overall.

## 5. Security assessment readiness: **Ready with documented limitations**

The concrete, testable security posture improved substantially and is backed by real evidence (fixed
code, new tests, a clean full-suite run). It is not "fully green" because items 1–3 above are
disclosure/credential matters outside what a code change can fix, and items 4–5 are real, known gaps
not yet closed. None of the open items are Critical, and the pre-assessment checklist
(`pre-assessment-checklist.md`) gives a short, concrete pre-assessment punch list. Recommend
completing at minimum the "Must happen before the assessment starts" section of that checklist first.

## 6. VPAT accessibility readiness: **Not ready**

Two blockers, independent of the fixes already made: (a) no VPAT edition or WCAG conformance level is
documented anywhere for this audit, so the actual pass/fail bar is unconfirmed, and (b) no real
screen-reader test has been run — only a written test script exists. The fixes made (contrast, focus,
keyboard support for the React Flow canvas, ARIA on the Flow Builder step list, 4 unlabelled form
controls) are real and manually verified, but a second automated axe-core pass to produce clean
before/after evidence did not complete (see section 10) and should be re-run before claiming any
conformance level.

## 7. Privacy and data governance readiness: **Ready with documented limitations**

Technical retention tooling exists (dry-run by default) and a real cross-tenant data-binding bug was
found and fixed (Configuration Review datasets). What is explicitly **not** claimed, and should not
be claimed to an assessor: GDPR compliance, a completed lawful-basis/DPIA/RoPA review, or that the
event-booth consent text matches what the product actually does — all of these are listed as Legal/
Shailesh-owned items in `privacy-data-governance-tracker.md`, not silently assumed fixed.

## 8. Operational readiness: **Ready with documented limitations**

Backup, restore and a health-check tool were built and genuinely drilled against a copy of the live
data (271 MB backed up in under 10s, restored and verified in under 4s, real PostgreSQL dump/restore
proven against a throwaway cluster). Two real live-data problems were found by the drill itself (the
corrupted search index, the stuck job) — both have ready fixes awaiting your approval. What's missing
before calling this "ready" without qualification: a defined RPO/RTO, a backup schedule, and
a decision on this Python version's end-of-life status.

## 9. Items requiring your action or approval

In rough priority order (full detail and exact commands in each tracker):

1. Revoke the Anthropic key; decide on the git-history purge (Package A).
2. Change the live Postgres password; decide on `.env` cleanup.
3. Approve creating `portal_test` so the job-queue fix gets real-Postgres validation.
4. Decide on the retention-trigger migration for `audit_log`/`event_leads` (back up first; rollback
   SQL is prepared).
5. Approve the Chroma index rebuild and marking the stuck job failed (both tiny, both have a backup
   step first).
6. Decide on the login per-IP rate limit (additive, no approval needed) versus the 24-hour lockout
   policy itself (does need your approval if changed).
7. Decide on the event-booth consent wording (fix the text vs. build email sending) and get legal
   input on the privacy-page content list.
8. Decide which LLM providers are acceptable for customer content, so the no-redaction gap can be
   closed with an actual policy to enforce.
9. Confirm the VPAT edition/WCAG level this audit will actually use.
10. Decide on this Python version's upgrade timeline (separate project, not a quick fix).

## 10. Risks that must be formally accepted (not silently absorbed)

- The `oci` dependency bump trades two new `urllib3` advisories for six fixed `cryptography`/
  `pyopenssl` ones, forced by Python 3.9's package ceiling.
- `python-jose` carries an unpatched CVE; mitigated today by explicit algorithm pinning, not a real
  fix.
- Redis-backed agent memory was only tested against a fake client, not a real Redis server.
- The accessibility workstream's post-fix automated scan did not complete in time (two runs hit a
  15-minute timeout on the same step; a third, hardened attempt was still running when the agent was
  told to wrap up and was stopped deliberately rather than left unattended). Contrast fixes are
  verified by manual arithmetic, not a second automated diff — flagged, not hidden.
- chromadb carries 4 unfixed advisories, assessed as non-reachable in this deployment (no
  `trust_remote_code` anywhere, the app's own tenancy gate is independent of chromadb's own).

## 11. Recommended next steps

1. Work through `pre-assessment-checklist.md`'s "must happen" section — most items are quick once you
   make the underlying decision (revoke/rotate/approve).
2. Re-run the accessibility post-fix axe-core scan (`A11Y_SCAN=1 A11Y_LABEL=after npx playwright test
   a11y-scan`, alone, nothing else hitting `:8000`) to get real automated retest evidence instead of
   manual-only.
3. Confirm the VPAT edition/WCAG level before the audit, so the existing criterion-by-criterion
   assessment can be finished against the right bar.
4. Schedule the two `app.py` hand-offs still open (SEC-044 chat-session re-validation, SEC-045
   artifact-read ownership question, SEC-111 CSP path-matching fix) as a short follow-up pass — each
   has an exact fix sketch ready, none require new design work.
5. Once `portal_test` exists, run the real-Postgres validation and update the job-queue fix's status
   to fully Verified.
6. Decide the AI-provider data-handling policy (section 9, item 8) — this is the single highest-value
   remaining privacy action, since it's both the highest-severity open privacy finding and something
   only you can decide (which providers are acceptable for customer content).

**Update, 2026-11-09:** everything described in this report is now committed and pushed to
`origin/develop`. **It is not yet on `main`, which is what `oracleai.creatingwow.in` — the named
VAPT target — actually deploys from.** `main` is ~96,000 lines behind `develop` (entire modules
these fixes depend on don't exist there), so a narrow hotfix isn't practical; the merge is
deliberately deferred per the repo owner's own timing. **Every "Verified"/"Fixed" status above
describes `develop`, not the live production site**, until that merge happens. Full detail,
exactly which findings this leaves exposed on the live target, and the two real options:
[`production-deployment-gap.md`](production-deployment-gap.md).
