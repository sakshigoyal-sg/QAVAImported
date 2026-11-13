# Speaker notes: QAVA quarterly release integration architecture

## Slide 1: QAVA and Oracle Fusion system interaction

Use this slide to establish system boundaries and the information exchange. Oracle Fusion production is shown to clarify the customer's landscape, not as a regression execution target. The customer chooses the non-production target and authorizes the test scope. QAVA receives release and customer context, prepares impact and regression plans, orchestrates approved runs, and returns status and evidence.

The target-state picture includes an approved exchange layer between customer systems and QAVA. A customer-hosted browser agent is a real code path in QAVA, but it still needs live Fusion and customer-network validation. Do not describe Jenkins, Allure, AWS, or a particular cloud region as current integrations or deployment facts.

Evidence: `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md`, `docs/architecture/api-routes.md`, `core/release_evidence_pack.py`, and `Dockerfile.agent`.

## Slide 2: Quarterly release validation flow

Walk through the release cycle from Oracle's quarterly update to customer sign-off. QAVA can ingest structured release information when a catalog is available, analyze impact against customer context, and propose regression candidates. Functional and test owners review and approve the scope before execution. Approved tests run in the customer's designated non-production environment. QAVA collects outcomes and evidence for triage and customer sign-off.

The scope includes more than script execution: release analysis, change-to-process assessment, regression planning, review gates, execution, and an auditable outcome. Automation readiness varies; do not imply that every proposed case is executable or that the platform deploys Oracle updates.

The current release evidence pack is an Excel workbook with Cycle, Findings, Opt-in Decisions, Suite Lineage, Runs, Triage, and Sign-off History sheets.

Evidence: `docs/architecture/api-routes.md`, `core/release_cycle.py`, and `core/release_evidence_pack.py`.

## Slide 3: Data exchange and security boundaries

Customer-to-QAVA inputs include release context, customer landscape and process details, test assets, and approved test data. QAVA returns impact findings, a candidate regression plan, run outcomes, defects/evidence, and readiness evidence.

The implementation contains role and project checks, audit events, and approval gates. The deck does not claim that a specific customer deployment has encryption-at-rest, a verified network perimeter, a retention schedule, data residency, or a particular provider's zero-retention/no-training terms. Those need deployment and contract evidence. Selected analysis tasks may send customer text to an external AI provider depending on configuration.

OAuth-based configuration access and browser-driven test execution are separate paths. Do not imply that configuration write privileges are required for quarterly regression validation.

Evidence: `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md` and `docs/enterprise-assurance/_evidence_auth_security.md`.

## Slide 4: Execution placement options

Use this as a design discussion. Option A places orchestration and test execution with QAVA, subject to approved connectivity and a confirmed hosting model. Option B keeps browser execution in the customer's network using the Automation Studio agent while QAVA handles planning and orchestration. In local-credential mode, the agent can read its application credential locally rather than receiving it from QAVA.

The customer-hosted agent is implemented in code but not live-verified against a customer Fusion tenant or network. The current repository describes a single-host FastAPI application; AWS and region are not verified. Jenkins and Allure are not evidenced as present integrations. Agree on execution location, network rules, credentials, evidence destination, and support responsibilities before finalizing the deployment design.

Evidence: `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md`, `Dockerfile.agent`, and `docs/architecture/automation-studio/02-competitive-matrix.md`.
