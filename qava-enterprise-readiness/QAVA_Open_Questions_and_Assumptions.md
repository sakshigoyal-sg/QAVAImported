# QAVA Enterprise Architecture & Security — Open Questions and Assumptions

**Prepared:** 11 November 2026  
**Audience:** InfoBeans management and prospective enterprise IT/security reviewers  
**Purpose:** Working basis for a 3–5 month readiness discussion. This is not a security certification, legal opinion, or representation of a specific deployed environment.

## Evidence basis

The presentation uses repository and assessment artifacts, not the Opkey architecture as a source of QAVA features. The Opkey reference informed only the layered visual structure.

- `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md` — architecture, data-flow, provider and hosting assessment. Its baseline predates some November 2026 security work; interpret alongside the newer trackers below.
- `security-assessment/06-remediation-tracker.csv` and `security-assessment/09-local-reverification-2026-11-10.md` — local findings and local-only re-verification. “Fixed on develop” does not mean deployed.
- `security-assessment/stage-c-live/README.md`, `stage-c-executive-summary.md`, and `stage-c-deployment-verification.md` — live Stage C assessment has not been executed; all 49 checks are NOT TESTED; deployed build is unknown.
- `security-assessment/10-deployment-gap-analysis-2026-11-10.md` — branch/deployment gap analysis; no live host was contacted in that phase.
- `docs/security/privacy-data-governance-tracker.md` — open GDPR/privacy, retention, provider-terms and data-rights work.
- `docs/operations/enterprise-readiness-tracker.md` — operational findings including backup scheduling, encryption, recovery targets and monitoring.
- `docs/architecture/data-flows.md` and source modules under `core/`, `agent/`, and `app.py` — product capabilities and data flows.

## Assumptions used in the slides

1. **AWS is not asserted.** The brief describes an InfoBeans-managed AWS secure cloud, but the reviewed repository does not prove the deployed cloud provider, account, region, services or network. The deck says “InfoBeans-operated QAVA host” as the documented operating model and labels the actual hosting details TBD.
2. **The repository is not the deployed system.** Code presence, local tests and security fixes on `develop` are not represented as live deployment evidence. Stage C has not identified the live build or run the live checks.
3. **Fusion connectivity is code-level.** OAuth 2.0 PKCE and a governed configuration path exist in the repository. No real Oracle Fusion pod has been used to verify the integration. Do not imply customer production access is required.
4. **The two Fusion-adjacent execution models are distinct.** The Automation Studio customer-hosted agent is not the FSCR configuration-write path. Neither is represented as a live customer deployment.
5. **Data-flow disclosure is material.** Documents and configuration information can be sent to external AI providers for selected features. Provider choice can vary by configuration/fallback; no technical guarantee of zero retention or no model training was found. No redaction guarantee is claimed.
6. **Security labels describe evidence scope.** Local code/test evidence is labeled local only. Where a control’s operational deployment or independent validation is unknown, the deck says so.
7. **No certification claim is made.** GDPR, ISO 27001, SOC 2 and CERT-In status are not stated as certifications or achieved compliance.
8. **Cummins and DHL are illustrative only.** Their names do not imply an existing QAVA integration or customer approval.

## Decisions and evidence needed before external use

| Priority | Question / evidence request | Suggested owner |
|---|---|---|
| P0 | What cloud provider, AWS account, region, compute, database, document/object storage, vector store, network boundary and TLS termination are used by each target deployment? Provide a reviewed deployment diagram and evidence date. | InfoBeans Cloud / Platform Ops |
| P0 | Which exact build/commit is running in demo and production? Complete Stage C deployment verification and record the deployed version before interpreting any security test. | Release Ops / Security |
| P0 | What external AI providers are enabled per deployment and feature? Confirm current DPAs, retention/training terms, regions, sub-processors, fallback behavior and customer opt-out controls. | AI Platform + Legal + Ops |
| P0 | Which findings in the current remediation tracker are fixed, deployed, and independently verified on the target service? Attach evidence and distinguish each state. | Security lead |
| P0 | What customer data may be uploaded or sent to AI providers? Is redaction/minimization required, and which customer-controlled configuration can enforce it? | Product + Security + Legal |
| P1 | What are the approved retention and deletion periods for uploaded files, generated outputs, chat, KB, embeddings, audit records, telemetry and backups? Is deletion testable across every store? | Privacy + Product + Ops |
| P1 | Are encryption-at-rest controls applied to primary stores, document files, logs and backups? Specify algorithms, key custody, rotation and evidence. | Cloud / Security Ops |
| P1 | Are MFA, SSO/federation, session revocation, role assignment and customer identity integration available in each deployed environment? Provide configuration evidence. | Identity / Platform |
| P1 | What network paths are permitted for Oracle Fusion: public API with OAuth, private network, VPN, IP allowlisting, customer-hosted agent, or another approved pattern? Which paths are actually supported and live-tested? | Fusion Integration + Customer IT |
| P1 | Has OAuth onboarding, read access, write approval gating, token revocation and disconnect been tested against a non-production Oracle Fusion pod? Define the exact supported scopes and object operations. | Fusion Integration |
| P1 | What is the customer/InfoBeans/cloud-provider responsibility split for incident response, breach notice, backups, vulnerability remediation and support access? | Legal + Security + Ops |
| P1 | What RPO/RTO, backup schedule, off-site location, encryption and restore-drill cadence will be committed? | InfoBeans Ops / Management |
| P2 | Which formal certifications or audit reports can InfoBeans provide, with scope, issuer, validity and covered environment? Until evidence is supplied, omit certification claims. | Compliance / Legal |
| P2 | For each customer engagement, who is controller/processor, what lawful basis and transfer mechanism applies, and are RoPA/DPIA/DPA and subprocessor notices approved? | Legal + Customer Privacy |
| P2 | Which product areas should be committed as available within 3–5 months, and what customer-facing dates/acceptance criteria have been approved? | Product / Management |

## Proposed status vocabulary for future updates

- **Implemented and locally verified:** code exists and local tests/evidence support the behavior.
- **Implemented, not independently verified:** code or procedure exists, but independent validation has not occurred.
- **In progress:** work has started and is not complete.
- **Pending confirmation:** evidence depends on deployment, contract, customer environment or an owner decision.
- **Not implemented:** explicitly checked and absent in the assessed baseline.

Every status should include an evidence link, date, assessed commit/build, environment, and accountable owner. Avoid turning “code exists” into “customer-ready.”
