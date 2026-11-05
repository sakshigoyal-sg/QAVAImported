# QAVA Enterprise Assurance — Executive Brief

**For:** Executive, procurement, and security-leadership audiences
**Full technical document:** `QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md` (same folder)
**Repository assessed:** `oracle_test_framework`, branch `develop`, commit `25f6c81e` (2026-11-04)
**Date:** 2026-11-05

## What this is

This is the first formal security, privacy, and data-governance assessment of the QAVA platform. It was built by directly reading the current source code, the project's own architecture decision log, and dated external legal research — not by trusting prior summaries or marketing descriptions. It makes no compliance claims (no GDPR compliance, no SOC 2/ISO 27001 certification, no "production ready" assertion) because the evidence does not support making them yet.

## The one fact to internalize before anything else

QAVA touches "Oracle Fusion" through **two different, unrelated systems**:

1. **FSCR configuration-execution** — a carefully governed path (two independent human approvals, payload-hash binding, DEV/TEST-only writes) that can today make exactly **one** kind of Fusion change: creating an HCM Department record.
2. **Automation Studio** — a browser-automation test-recording and playback system, architecturally unrelated to the above, which stores an encrypted login password for whatever application it targets.

**Neither system has ever been connected to a real Oracle Fusion environment.** Both are well-built and tested against mocks and local fixtures. This is the single most important caveat for every claim that follows.

## What is solid today

- **Tenant isolation is real.** A customer's private data (knowledge base, chat, jobs, audit records) is visible only to the project's owner or an explicitly added member — re-verified directly in source and confirmed with a live, passing test suite (16/16).
- **The Fusion change-governance machinery is genuinely well-engineered**: two independent approvals (no self-approval by default), cryptographic binding of exactly what was approved to exactly what runs, automatic refusal outside test environments enforced three separate ways, and an explicit "I don't know what happened" state that forces human review rather than guessing.
- **Core application security hygiene is solid**: account lockout, token revocation, SSRF protection, security headers, rate limiting, and XSS-safe rendering primitives are all implemented and were independently verified in code, with specific disclosed limitations (not blanket claims).
- **No customer data is promoted to a shared knowledge pool.** Every customer's knowledge-base content stays scoped to that customer's own project — there is no code path today that shares it more broadly.

## What is genuinely missing

- **No multi-factor authentication, no single sign-on.**
- **No backups exist for any datastore.** A host failure today has no documented recovery path.
- **No database or file encryption at rest** (beyond a specific set of secrets — API keys, webhook secrets, Automation Studio passwords — which are encrypted).
- **No CI/CD pipeline, no automated dependency-vulnerability scanning.**
- **Eight external AI providers are used**, and one feature ("debate mode") can send the same customer document content to multiple providers simultaneously and then forward each provider's output to the others — with no customer-level opt-out today.
- **Today's Fusion login must be completed by an InfoBeans administrator**, not the customer's own staff, running in a browser on QAVA's own infrastructure — not yet the customer-controlled, redirect-based flow a production multi-customer model would need.

## Legal/privacy posture

GDPR applicability, controller/processor roles, and international-transfer requirements (including the fact that InfoBeans's India base has no EU adequacy decision, requiring Standard Contractual Clauses plus a documented Transfer Impact Assessment for any EU personal data reaching India) are analyzed in Section 8 of the full document from dated, sourced external research — flagged throughout as requiring confirmation from qualified legal counsel before being relied upon or quoted to a customer. No legal conclusion is reached in this brief or the full document.

## Recommended immediate priorities (P0)

1. Implement backups and a tested recovery procedure for every datastore.
2. Add MFA to QAVA's own login.
3. Close the Fusion-token encryption and IdP-side-revocation gaps the project's own architecture decisions already name as required before broader rollout.
4. Build a self-service UI for project membership (currently requires direct database access to grant or revoke).

## Bottom line

QAVA's foundational tenant-isolation and change-governance engineering is sound and well-tested against mocks. The gaps that remain — backups, MFA, at-rest encryption, CI/CD, and live Fusion validation — are the right next investments before this platform is positioned as enterprise-production-ready, and are prioritized in the full document's Section 14 roadmap.

*Full detail, 10 architecture diagrams, and 7 appendices (evidence register, 21-category data inventory, control register, open decisions, deployment matrix, glossary, and a one-page customer assurance summary): see the main document in this same folder.*
