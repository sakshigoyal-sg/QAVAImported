# Production deployment gap vs. the VAPT audit (2026-11-09)

> Written after confirming `oracleai.creatingwow.in` (the VAPT engagement's named target,
> per the CERT-In VAPT proposal from the service provider dated 2026-11-02) is a real, live
> deployment, and that it deploys from `main` via a GitLab CI/CD pipeline triggered on push
> (confirmed by Shailesh) — not from `develop`. This document is the honest record of what that
> means for audit readiness, superseding any earlier assumption that a quick "security-only
> hotfix" could close the gap before testing starts.

## 1. The gap, in numbers

As of 2026-11-09:

- `origin/main` is at `34174cea` (merged 2026-10-29). `origin/develop` is 35 commits ahead.
- Full diff `origin/main` → `develop`: **1,930 files changed, ~96,000 insertions, ~5,900
  deletions.** `app.py` alone: 1,382 insertions / 340 deletions (12,138 → 13,180 lines).
- Entire modules the security fixes below depend on **do not exist on `main` at all**:
  `core/scope_context.py`, `core/request_guard.py`, `core/config_platform/` (0 occurrences of
  `request_guard` anywhere in `main`'s `app.py`).

**Conclusion: this is not "a few security commits behind." `main` is architecturally behind
`develop` by about two weeks of structural work**, including the request-guard middleware, the
scope-context abstraction, and the configuration-execution platform. A cherry-pick or hand-port of
individual fixes onto `main`'s older code would mean re-implementing pieces of that
infrastructure from scratch against a stale base — real risk of shipping a new bug under time
pressure, which is a worse outcome than the already-identified findings below. **No narrow
hotfix was attempted for this reason.**

## 2. What's still exposed on `oracleai.creatingwow.in` right now

Every item below is **fixed and tested on `develop`**, committed, pushed to `origin/develop`, but
**not deployed** — because deployment happens on push/merge to `main`, which has not received
this work. These map directly onto the VAPT proposal's stated test categories
(`docs/security/` — see the proposal's §4.2 "What We Test & How").

| Finding | VAPT category it maps to | Fixed on `develop` at |
|---|---|---|
| CSP `'unsafe-eval'` exemption matched by substring, not exact path (SEC-111) | Security misconfiguration | `6b223cf9` |
| No per-IP login throttle — any IP can lock unlimited known accounts for 24h (SEC-114) | Broken authentication; weak credential / brute-force resistance (named explicitly in the proposal) | `6b223cf9` |
| Pre-auth multipart upload spooled to disk before the 401 (request-guard gap) | Insecure file upload; broken authentication | `79268eda` |
| Same-org `org_admin` could read another project's private KB/chat/job/embedding data (G1-1 Step 3, reversing ADR-034) | Broken access control (IDOR / privilege escalation) — named explicitly in the proposal | `1542fc72` (2026-11-04, predates this session) |
| Configuration Review datasets had no project binding — cross-tenant data read | Broken access control | `87ca6925` |
| DNS-rebinding: outbound requests could re-resolve between validation and connect | SSRF | `4b6c218c` |
| Durable job-queue crash-recovery race | Availability / data integrity (not a named VAPT category, lower relevance) | `79268eda` |

Every one of these is real, already found, already fixed, already has regression tests — none of
this is "unknown risk." It is specifically **undeployed** risk.

## 3. The only two real options

1. **Merge `develop` → `main` before testing starts.** Closes every item in §2 at once, because
   it's a complete, already-tested snapshot — not a reconstruction. Carries the normal risk of any
   large merge (UX/navigation/Automation-Studio work rides along), but that risk is bounded by the
   full regression suite already run clean against this exact tree (`./dev/verify.py`: 2226 passed,
   3 pre-existing failures, no new ones — see `security-remediation-tracker.md`).
2. **Leave `main` as-is and disclose the gap to the assessor as a known, scheduled remediation.**
   CERT-In / VAPT engagements routinely accept "finding identified, fix already written and tested,
   deployment scheduled for `<date>`" as a mitigating statement — it is standard practice to say
   this rather than pretend the finding doesn't exist. This is weaker than option 1 but honest, and
   is what the existing trackers already lean toward (`security-assessment-readiness.md` §5: "Ready
   with documented limitations").

There is no safe third option that is both fast and narrow — see §1.

## 4. Recommendation

Decide the merge timing against the actual VAPT start date, not against this document's
urgency. If the audit starts before `develop` → `main` happens, the findings in §2 should be
disclosed proactively to the assessor (with commit references and dates) rather than left for them
to discover and report as unknowns — a known, already-remediated, not-yet-deployed finding reads
very differently in a report than an undiscovered one.

## 5. Status

Awaiting Shailesh's decision on timing (as of 2026-11-09: "we will move to main once we are done
with our prep for audit and fixes" — merge intentionally deferred, not forgotten).
