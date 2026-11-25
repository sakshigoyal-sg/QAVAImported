# QAVA security, privacy, accessibility and assurance: initial read-through

**Read-through date:** 13 November 2026  
**Repository snapshot observed:** branch `develop`, HEAD `5d8e2c65649b74dd0f3742ad357fc5e3ff88f601`  
**Purpose:** Give the audit team a grounded starting point and explain how the vendor questionnaire was used. This is not a completed audit or a claim about the current public deployment.

## What the vendor document is good for

The vendor’s “Application Security & Compliance Assessment — Scoping Questionnaire” is a useful engagement intake form. Sections A–I gather organisation/app context, architecture and hosting, asset and test scope, user geographies and personal data, AI use, requested frameworks, subprocessors, logistics, and supporting documents. It correctly cautions against putting credentials or real personal data in the form and says framework selection is not legal advice.

A completed form does not establish control effectiveness. It does not itself prove who is deployed, test authorization, RBAC enforcement, cross-tenant isolation, secure data flows, compliance applicability, successful restoration/deletion, accessibility conformance, or remediation. The Claude prompt turns it into an intake phase plus an evidence-based execution method.

## Existing QAVA assessment work found in the repository

The repository contains a substantial internal assurance programme, not a blank slate:

- `security-assessment/00-discovery-and-scope.md` and related Stage A/B documents record a repository inspection, local tests and passive observation of public paths. The report says it did not perform active testing, authenticated requests, credential use, fuzzing, or a server/infrastructure review.
- `security-assessment/stage-c-live/README.md` calls the live test pack a **template / not yet executed**. Its 49 checks are `NOT TESTED`. The name `stage-c-live` does not mean an active live penetration test took place.
- `security-assessment/08-external-audit-readiness-checklist.md` records a **NOT READY** assessment as of 10 November, citing open high findings, deployment uncertainty, no dynamic test, no runtime RBAC validation and no infrastructure review.
- `security-assessment/10-deployment-gap-analysis-2026-11-10.md` explicitly says the live build/deployment and even some “main-like” observations were not re-verified in that pass. It advises proving the exact deployed build before applying branch findings to the live site.
- `docs/security/security-remediation-tracker.md` and `docs/security/privacy-data-governance-tracker.md` both have 13 November updates. They describe engineering changes on `develop`; the security tracker says its overall status counts were not recomputed. “Fixed on develop” and targeted tests do not prove deployment or customer-environment behavior.
- The current accessibility assessment is an engineering evaluation, not a VPAT or ACR. It describes an automated baseline and keyboard probe, but the post-fix axe scan did not complete and a real VoiceOver/NVDA/JAWS screen-reader pass remains outstanding. The VPAT edition/product scope is unresolved in the assessment. The 13 November remediation entries are source-branch status, not proof of a deployed accessible product.
- `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md` remains useful architecture evidence, but it is dated 5 November and must be reconciled against later code and trackers before reuse.

## Current-state statements that require fresh verification

1. **Deployment identity:** Older assessment files say `oracleai.creatingwow.in` used `main` and differed substantially from `develop`. Other files later call the live state unknown. I did not connect to the public host. Verify DNS/host ownership, deployment pipeline, environment, artifact/image and commit SHA with the deployment owner before making a production claim.
2. **Authorization and RBAC:** There is a defined application role/permission system, project scoping, route inventory, audit hooks and regression tests. This supports code and local-test evidence only. Verify all included routers and routes, data-object scope, role combinations, revoked sessions, background work, exports/downloads and runtime behavior.
3. **Privacy and AI:** The 13 November tracker records engineering-side allowlisting for customer-content providers and debate routing, plus mechanisms for export/deletion and configurable retention. It also leaves legal/contractual and operational work open, including lawful-basis/RoPA/DPIA decisions, AI-provider DPAs/terms, retention approval, residency/transfers and DSAR process. Re-test actual code, enabled flags, provider calls and deployed configuration; do not repeat an older “six providers/no redaction” claim as current without verification.
4. **Data at rest and deletion:** The repo and reports describe several stores and mechanisms. Prove where the customer deployment stores data, what encryption/key controls operate there, which retention settings run, how deletion reaches vectors/logs/backups/vendors, and whether restore/deletion schedules have been tested in the current environment.
5. **Fusion and automation:** QAVA has distinct configuration-execution and browser automation paths. Keep their permissions, credentials, test target and maturity separate. Require non-production, owner-approved Fusion access for any future live validation; code/mock evidence is not a live Fusion integration proof.
6. **Accessibility:** Agree the product boundary and current template edition with the customer. A scanner result does not replace human assistive-technology testing. Current internal docs do not support a completed ACR or conformance claim.
7. **External assurance:** Internal static review, local tests and Claude synthesis cannot issue a CERT-In report/certificate, ISO certificate, SOC 2 report, legal opinion or independent ACR. The relevant qualified external assessor/auditor and counsel/DPO must own those deliverables where requested.

## How I shaped the Claude prompt

The six-member internal review team comprised the coordinator/system-architecture integrator and five specialist reviewers: Security Architect, Web Application Architect, Cloud/Platform Architect, Security Testing and Assurance Lead, and a Privacy/Data Protection reviewer who also challenged Accessibility/VPAT requirements. They called out that the vendor questionnaire is intake rather than a method; QAVA needs exact-build/deployment reconciliation; local and production results must not be conflated; tests need written scope and safe stop conditions; data and AI flows require an end-to-end register; and the VPAT/legal conclusions need qualified human decisions.

I revised the prompt through an initial six-perspective review and subsequent challenge passes. Those passes added separate evidence/test/finding status fields, restrictions on production testing, explicit local synthetic test rules, evidence hashes and chain of custody, CVSS version selection, ISO/SOC readiness versus certification, AI fallback/subprocessor tracing, subject-request deletion testing, current legal-source registration, and ITI’s exact four VPAT disposition labels. See `QAVA_Prompt_Internal_Review_Log.md` for the review history and limitations.

## Regional and standards source check

The prompt requires the future auditor to re-check official sources at audit time rather than rely on this snapshot. On 13 November 2026, I checked these primary references as a starting point:

- The European Commission’s GDPR page links the consolidated Regulation and identifies subsequent amendments; applicability depends on actual processing and customer facts. [EUR-Lex GDPR Regulation 2016/679](https://eur-lex.europa.eu/legal-content/ENG/LSU/?uri=celex%3A32016R0679)
- MeitY lists the notified DPDP Rules 2025 and commencement timeline; provisions have phased commencement dates, so check the exact relevant provision and date rather than treating all obligations as having one start date. [MeitY DPDP Rules 2025](https://www.meity.gov.in/documents/act-and-policies/digital-personal-data-protection-rules-2025-gDOxUjMtQWa?pageTitle=Digital-Personal-Data-Protection-Rules-2025)
- The European Commission’s current AI Act pages include phased application dates and later amendments. Product/provider/deployer role and actual use determine what applies. [AI Act timeline/FAQ](https://digital-strategy.ec.europa.eu/en/faqs/navigating-ai-act)
- ITI currently lists VPAT 2.5Rev editions for 508, EU, WCAG and INT (April 2025). The template itself names four dispositions: Supports, Partially Supports, Does Not Support and Not Applicable. [ITI VPAT guidance](https://www.itic.org/policy/accessibility/vpat%E2%81%A0)
- W3C publishes WCAG 2.2 as a Recommendation and advises using the current version when updating policies; the customer’s procurement terms still determine the required VPAT edition and criteria. [W3C WCAG 2.2](https://www.w3.org/TR/WCAG22/)

This quick source check does not determine QAVA’s legal applicability in any region. Claude should create a dated legal-source register, and counsel/DPO should approve conclusions for EU/UK, US states, India, Japan/APAC, Middle East/GCC and sector-specific regimes.

## Recommended next use

Give Claude Code both this repository and `QAVA_Claude_Security_Compliance_Audit_Prompt.md`. Before any external testing, complete the prompt’s authorization gate and reconcile the exact target build. Use synthetic, isolated local tests first. Send legal applicability decisions to counsel/DPO and accessibility/ACR decisions to a qualified accessibility reviewer. Treat the resulting internal pack as preparation for external assurance, not a substitute for it.
