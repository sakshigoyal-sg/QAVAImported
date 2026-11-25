# Internal review log: Claude audit prompt

**Date:** 13 November 2026  
**Prompt reviewed:** `QAVA_Claude_Security_Compliance_Audit_Prompt.md`  
**Purpose:** Record how the six requested internal perspectives challenged and revised the prompt. This is not an external audit, certification, or legal review.

## Review panel and findings

The internal team had six members: one coordinator/system-architecture integrator and five specialist reviewers. The privacy/data protection reviewer also challenged accessibility/VPAT requirements, providing both of those subject-matter perspectives. These were internal AI-assisted reviews, not claims of professional certification or legal authority.

| Reviewer perspective | First-pass challenge | Prompt revisions incorporated | Second-pass status |
|---|---|---|---|
| Security Architect | Separate questionnaire intake from method; reconcile source dates and current deployment; cover tenant isolation, secrets, auth/session lifecycle, AI exposure, testing gates and evidence provenance. | Added source freshness and deployment reconciliation, explicit evidence states, cross-tenant and secret tests, constrained active testing, framework/legal boundaries. | Reviewed revised draft. Asked to distinguish actual subagents from simulated roles, name ISO/SOC readiness, and tighten production rules; incorporated. |
| Web Application Architect | Inventory all app and included-router routes; verify auth/permission/project scope per object; test IDOR, revoked members, downloads, uploads, XSS, SSRF, CORS/CSP, background jobs, cost gates and logs. | Added route matrix, role × action × project/resource tests, SPA/API/file/job scenarios, and current authorization checks at side effects. | Reviewed revised prompt in the final challenge. Added browser storage and token leakage checks; logout/account lifecycle, query-download token constraints, rate-limit behavior and all QAVA integration/agent surfaces; made restore/deletion operations conditional on a disposable authorized environment. Incorporated. |
| Cloud and Platform Architect | Do not infer AWS/TLS/regions/CI/storage from repo; inspect real runtime, proxy, IAM, data stores, backups, support access and customer-hosted agent. | Added per-environment topology/region evidence, cloud IAM, runtime and external CI/CD proof, key/offboarding controls, restore/deletion testing, agent credential/egress/update verification. | Reviewed revised draft. Six specific deployment, backup, IAM, CI, runtime and agent refinements incorporated. |
| Security Testing and Assurance Lead | Require signed scope/ROE, safe staging, synthetic data, stop rules, reproducible evidence, independent retest and external assessor boundaries. | Added authorization gate, safe test scenarios, evidence register, finding lifecycle, report deliverables and external VAPT/certification boundary. | Reviewed revised draft. Added explicit local-only test permission, status enum separation, evidence chain-of-custody, engagement-selected CVSS version, production verification bar, and renamed internal report to avoid implying external VAPT. |
| Privacy and Data Protection Lead | Map data flows/subprocessors and controller/processor roles; test AI fallback/debate routes, rights/deletion, retention, transfers and counsel decisions. | Added jurisdiction applicability matrix, AI/provider register, DPIA/RoPA/DSAR questions and end-to-end deletion testing across stores/backups/vendors. | Reviewed revised draft. Added exact legal-source register, provider/model/upstream routing proof, synthetic rights-request test and distinction between account deletion and erasure. |
| Accessibility and VPAT Lead | Agree product boundary, edition and WCAG level; perform human AT tests; treat existing report as engineering input rather than an ACR. | Added surface inventory, current template checks, human NVDA/JAWS/VoiceOver task scripts, post-fix retests and no-conformance-claim boundary. | Reviewed revised draft. Corrected dispositions to the four ITI labels only, with untested criteria held as internal gaps; added template hash and AT evidence requirements. |

## Review passes

1. **Pass 1: independent role analysis.** Each perspective reviewed the vendor questionnaire and current QAVA security/privacy/accessibility architecture and assessment materials. Findings identified the questionnaire as a scoping form, not proof; highlighted deployment/build drift; and expanded test, evidence, privacy, AI, accessibility and operational coverage.
2. **Pass 2: cross-review.** The coordinator reconciled overlapping issues across the roles. Key challenge: internal reports and trackers have different dates and status vocabularies, and local/develop findings do not establish live behavior.
3. **Pass 3: prompt revision.** Added phases, scope gates, scenario families, evidence/finding schemas, outputs, framework and jurisdiction handling, and specific rules against false compliance/certification claims.
4. **Pass 4: revised-draft challenge.** All five specialist perspectives reviewed the actual prompt. The coordinator checked it against first-pass evidence and this review log. Recommendations were incorporated or recorded as bounded limitations. A final scope correction then made the prompt explicitly require code remediation, regression tests, repository verification and a finding-to-fix ledger rather than ending at assessment.

## Unresolved or bounded issues

- This was an internal multi-agent/role review, not an external audit. Reviewers do not assert professional certifications or legal authority.
- All five specialist reviewers completed a second-pass review, including the combined privacy/accessibility reviewer. The final coordinator pass reconciled their recommendations and checked the deliverable/log against the source evidence.
- The final prompt describes the future Claude audit process; it does not execute dynamic tests, access production, or authorize any live testing.
- Current public deployment/build status remains an evidence requirement for the future audit, not a settled fact in this log.
