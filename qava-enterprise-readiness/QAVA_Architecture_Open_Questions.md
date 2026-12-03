# QAVA quarterly release architecture: open questions

This discussion architecture shows how an enterprise automation system can support quarterly Oracle Fusion release validation. It combines QAVA capabilities visible in the current repository with a practical target operating model. Items below need confirmation before the architecture becomes a deployment design.

## Customer environment and connectivity

- Which Fusion non-production pods will QAVA validate, and how will the customer provide network reachability?
- Which interface should the execution path use: a customer-side browser agent, an approved direct connection, or another runner?
- What outbound and inbound network rules, proxy requirements, IP allowlists, certificates, and DNS paths apply?
- Is production strictly excluded from regression execution? What read-only release or configuration metadata, if any, may be gathered from production?
- Which Fusion roles, OAuth scopes, service accounts, and approval gates will the customer allow?

## Hosting and operations

- Where will the QAVA application run for this customer? The repository documents a single-host FastAPI deployment; it does not establish AWS hosting or a cloud region.
- What database, object storage, backup, recovery, monitoring, and support model will the target deployment use?
- Will the customer-hosted Automation Studio agent be selected? Its code exists, but live Oracle Fusion and customer-network validation remains outstanding.
- Should CI orchestration use Jenkins, another CI service, or QAVA's built-in suite-run flow? Current repo evidence does not show a Jenkins integration in the release cycle.
- What report destination and format does the customer require? The release evidence pack currently builds an Excel workbook. An Allure integration is not evidenced.

## Data and AI governance

- Which documents, configuration metadata, process maps, integrations, extensions, existing tests, and test datasets may enter QAVA?
- May production-derived data be used after masking? Who approves masking and test-data refresh?
- Which AI provider(s) may process customer context? What contractual retention, training, region, and subprocessor terms apply to each selected provider?
- What retention and deletion periods apply to source files, generated tests, execution logs, screenshots, traces, evidence packs, and backups?
- What tenant/project separation, encryption-at-rest, encryption-in-transit termination, key management, and data-residency controls must be demonstrated in the chosen deployment?

## Release process and acceptance

- Which quarterly release calendar, opt-in features, modules, and business processes define the validation window?
- Who owns impact review, regression-scope approval, defect triage, evidence review, and final release sign-off?
- Which tests are automated today, which remain manual, and what evidence is required for each control or process?
- What severity model, exit criteria, test coverage threshold, and override authority does the customer require?
- Which downstream systems should receive defects or notifications (for example Jira, ServiceNow, email, or Slack), and what integrations are approved?

## Current evidence versus target design

- Current code supports release catalogs, impact analysis, regression candidate preview and approval, suite execution records, release-cycle sign-off workflow, audit events, and an Excel evidence pack.
- A customer-hosted Automation Studio agent exists in code and can use locally held application credentials by configuration. It has not been live-verified against a real customer Fusion pod or network.
- Jenkins, Allure, AWS provider/region, customer-specific integration, and production Fusion regression access are not established by current repository evidence.
- Security, residency, retention, and AI-provider assurances must be tied to the actual deployment and contract. The diagram therefore marks these as confirmation items rather than guarantees.
