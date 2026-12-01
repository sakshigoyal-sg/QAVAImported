# Core HR SME review package

Status: **sme_review: pending**. Nothing here is SME-approved. Source: `data/oracle_knowledge/core_hr_functional.json` (official guides fawhr and faigh on docs.oracle.com, 513 chapters indexed; generated 2026-12-01). Release pack (separate, quarterly changes): `data/oracle_knowledge/core_hr.json`.

## What was extracted and how it was checked
- 572 statements across 30 topics, each a short paraphrase with a **verbatim quote** and its chapter URL. `scripts/merge_core_hr_extraction.py` re-checked every quote as a substring of the cached chapter text (0 dropped).
- This proves the quote exists in Oracle's text. It does **not** prove the paraphrase is a correct or complete reading: statements are first-pass, some are terse, and a few rest on short or clipped quotes. That is what the SME review is for.
- Chapter text is capped at 8,000 characters per chapter, so long chapters are partly read. Responsible roles are empty for every topic (the corpus gives no role names), and navigation, privileges, role names and API payloads are deliberately absent.

## Topics, evidence and gaps
| Topic | Statements | Chapters matched | Coverage note (from the extraction) |
|---|---|---|---|
| enterprise structures | 27 | 12 | Covers the three structures, Enterprise Structures Configurator flow, rollback, classification and acquisition example. Corpus says nothing on responsible roles, and give |
| legal employers and entities | 38 | 17 | Covers legal employer, PSU, TRU, legal entity creation, association with BU/department/job/location, mass legal employer change. Silent on responsible roles and privilege |
| business units | 26 | 9 | Covers BU definition, creation in the Configurator, reference data set sharing, BU security. Silent on responsible roles by name and on a full BU creation procedure outsi |
| departments | 21 | 8 | Covers department definition, name vs title, classifications, cost centers, legal employer association, spreadsheet upload. Silent on roles and on a step-by-step Manage D |
| workforce structures | 28 | 11 | Covers Workforce Structures work area, enterprise-level options, code generation, flexfields, profile options, uploads, translation. Silent on responsible roles and secur |
| jobs | 34 | 15 | Covers job definition, sets, families, progression, eligible jobs, scheduling group, evaluation criteria, uploads. Silent on roles and on job profile creation detail. |
| positions | 42 | 43 | Covers positions, position synchronization, hierarchy, approvals routing, FTE, incumbents validation. Silent on responsible roles; position costing and Redwood position p |
| grades | 20 | 5 | Thin coverage: the corpus has no chapter describing grade, grade ladder or grade rate setup itself. Only profile options for valid-grade enforcement, position/job grade m |
| locations | 22 | 11 | Covers location purpose, sets, employee location, legal employer association and filtering, inventory organization, upload. Silent on roles and detailed address-field set |
| person records | 17 | 26 | Corpus covers person record concept, creation triggers and duplicate matching options. It does not cover Manage Person pages, person-level corrections, or person number c |
| work relationships | 24 | 16 | Corpus covers worker types, primary relationship, cancel, start-date change rules. Does not cover full Redwood page configuration of the Work Relationship quick action be |
| employment assignments | 21 | 48 | Corpus covers assignment concepts, employment model and position inheritance. Assignment status values and grade/job configuration details are not covered beyond the exce |
| hire and rehire | 19 | 10 | Corpus covers the Hire an Employee guided example, rehire rules and worker numbers. It does not detail Rehire guided steps, Recruiting-to-hire (offer acceptance) end to e |
| transfers | 19 | 12 | Corpus covers transfer actions, global transfer and temporary assignment rules, and a simple transfer example. Data copy options for global transfer and direct reports re |
| promotions | 12 | 5 | Corpus covers promotion examples and the action type. It does not give promotion-specific approval, grade ladder or compensation eligibility rules. |
| manager changes | 15 | 21 | Corpus covers Change Manager vs Direct Reports, manager relationship end behavior and the manager hierarchy process. Approval routing for manager changes is not covered. |
| multiple assignments | 14 | 1 | Corpus covers employment models, Add/Temporary Assignment behavior and primary flags. Related absence/time impacts are not covered in these chapters. |
| contingent workers | 11 | 0 | Corpus covers contingent worker as a worker type, conversion and renewal actions. It has no dedicated contingent worker chapter on placement lengths, contracts or agency/ |
| termination | 25 | 19 | Corpus covers terminations, resignations, V2 versus V3, correcting and reversing. Final pay/offboarding checklists and journeys for termination are not covered here. |
| reinstatement | 16 | 1 | Corpus uses 'reverse termination' wording. There is no separate 'reinstatement' chapter; reinstatement of a temporary assignment (End Temporary Assignment reinstates orig |
| effective dating | 21 | 15 | Corpus covers corrections vs date-effective updates (Employment Processes, Employment Info page), effective date retention, MCPD and start date changes. A generic definit |
| hcm data roles | 15 | 2 | Covers role provisioning/deprovisioning and its date handling. Does not list specific data role names, privileges or how data roles are built. |
| security profiles | 11 | 0 | No chapter dedicated to security profiles; only person types and HCM trees describe their use in profiles. Profile creation steps and securing criteria are not covered. |
| areas of responsibility | 19 | 4 | Good coverage of templates, assignment, work contacts and integrations. Responsibility type setup and scope field lists are not covered. |
| approval workflows | 19 | 6 | Covers position approval routing, delegation, reassignment of pending approvals, workforce modeling and share-information approval rules. A general approval rule engine s |
| journeys | 6 | 1 | Corpus has only the Parameters for Journeys table and document-record constraints for journey tasks; journey templates, allocation and task types are not covered. |
| payroll dependencies | 12 | 3 | Covers PSU/legal employer/TRU relationships, assignment payroll status and payroll attributes on transfer. Payroll element and calculation setup is not covered. |
| absence dependencies | 5 | 0 | Corpus is almost silent: absence appears in schedule identification and as a listed functional area. Absence plan/type setup, accruals and entitlement rules are not cover |
| compensation dependencies | 6 | 3 | Thin: only deletion of compensation/benefits data, matrix manager security and salary copy on mass legal employer change. Compensation plan setup is not covered. |
| multi country variations | 7 | 13 | Covers country-based action defaulting, legislation-driven data copy on transfer and PSU per country. Per-country localisation details are not covered. |

## How an SME should review
For each topic: (1) mark each statement correct, incorrect or incomplete against the quote; (2) say which processes are missing; (3) answer the open questions; (4) record reviewer and date in `sme_reviewed_by`, and only then set `sme_review` to approved. Until then the pack must be described as unreviewed.

## Open questions for the SME
1. Weakest topics: effective dating (no general chapter; drawn from examples), grades (no setup chapter), security profiles, absence, compensation, journeys and multi-country: where does Oracle document each, and is it in another guide?
2. Hire, rehire, transfer, promotion, manager change, termination and reinstatement: are the prerequisites, rules and negative scenarios complete?
3. Which data roles, security profiles and areas of responsibility each process requires (no role or privilege names are recorded here).
4. Which approvals are on by default; multi-country differences by legislation.
5. Supported interfaces (REST Workers API, HDL, atom feeds) are not ingested; see `data/oracle_knowledge/domain_sources.json`.

## Known limits
Release applicability follows the fetched guide edition; topic matching started from chapter-title keywords and was widened to chapter bodies by the extraction; contingent workers and reinstatement rely on related chapters because no chapter bears the name.
