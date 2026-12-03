# Speaker notes: QAVA quarterly release integration architecture

## Slide 1: QAVA and Oracle Fusion system interaction

Use this slide to establish system boundaries and the information exchange. Oracle Fusion production is shown to clarify the customer's landscape, not as a regression execution target. The customer chooses the non-production target and authorizes the test scope. QAVA receives release and customer context, prepares impact and regression plans, orchestrates approved runs, and returns status and evidence.

The target-state picture includes an approved exchange layer between customer systems and QAVA. Do not describe Jenkins, Allure, AWS, or a particular cloud region as current integrations or deployment facts.

Evidence: `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md`, `docs/architecture/api-routes.md`, `core/release_evidence_pack.py`, and `Dockerfile.agent`.

## Slide 2: Data exchange and security boundaries

Customer-to-QAVA inputs include release context, customer landscape and process details, test assets, and approved test data. QAVA returns impact findings, a candidate regression plan, run outcomes, defects/evidence, and readiness evidence.

The implementation contains role and project checks, audit events, and approval gates. The deck does not claim that a specific customer deployment has encryption-at-rest, a verified network perimeter, a retention schedule, data residency, or a particular provider's zero-retention/no-training terms. Those need deployment and contract evidence. Selected analysis tasks may send customer text to an external AI provider depending on configuration — if asked directly which providers, name the real set (Anthropic, OpenAI, Google, Groq, OpenRouter, Together AI, Cerebras) routed through a policy-based router, and be clear that redaction and per-tenant control are tracked as in-progress work, not shipped.

OAuth-based configuration access and browser-driven test execution are separate paths. Do not imply that configuration write privileges are required for quarterly regression validation.

Evidence: `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md` and `docs/enterprise-assurance/_evidence_auth_security.md`.

## Slide 3: How tests run against your non-production environment

The agreed execution model is QAVA-hosted: orchestration and the test runner both sit in the QAVA environment, and the runner reaches the customer's designated non-production Fusion environment over an allow-listed HTTPS connection. Nothing is installed in the customer's network. Fusion production is shown only to make clear it is not accessed.

Walk the five steps: the customer approves scope and target, the hosted runner opens a session with the access the customer grants, Automation Studio runs the approved suite through the browser, results and evidence land in the customer's QAVA project, and the customer's team reviews and signs off. Automation readiness varies by test case; do not imply every proposed case is executable.

This model has not yet been run end-to-end against a live customer Fusion environment, so present it as the model to validate together before a pilot. Cloud hosting provider and region are not confirmed anywhere in the codebase: say "pending confirmation" if asked, and do not name a provider. The source address for allow-listing, credential custody, evidence destination and support responsibilities are also still to be agreed. Jenkins and Allure are not integrations QAVA has today; say so plainly if asked.

If the customer cannot allow inbound connectivity from QAVA to their test environment, a customer-hosted agent exists in the code as an alternative, but it is deliberately not part of this deck. Raise it only if they ask.

Evidence: `core/automation_studio/` (worker.py, routes.py), `docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md`.

## General Q&A guidance

- If asked for a compliance certification (ISO 27001, SOC 2, CERT-In, GDPR): say none is currently held or claimed, consistent with `docs/security/privacy-data-governance-tracker.md`.
- If asked whether QAVA has worked with Cummins or DHL before: say no existing integration exists; this is a new, illustrative scenario being discussed for the first time.
- If asked whether this touches their production Fusion environment: say no — every execution target discussed is the customer's own designated non-production environment, chosen and authorized by them.
- If pressed on hosting, AI-provider data handling, or data residency beyond what's on the slides: say it's being tracked internally and will be confirmed in writing before any pilot, rather than improvising an answer.
- The slides do not label anything as in progress or pending. Retention periods, which AI providers may process customer content, and hosting location are presented as items agreed during onboarding. If asked for today's position on any of them, answer from section 4 of the open-questions file rather than implying they are already settled.
