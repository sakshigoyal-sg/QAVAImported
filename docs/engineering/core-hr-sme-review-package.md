# Core HR SME review package

Status: **sme_review: pending**. Nothing here is SME-approved. Generated 2026-12-01 from `data/oracle_knowledge/core_hr_functional.json` (official guides fawhr and faigh on docs.oracle.com, 513 chapters). Release pack: `data/oracle_knowledge/core_hr.json` (26D changes, separate).

## What to confirm
For each topic: (1) are the listed chapters the right sources, (2) what is missing, (3) answer the questions. Process-template fields (objective, prerequisites, configuration dependencies, roles, data, sequence, rules, outcomes, negative/exception/security scenarios, downstream dependencies, release info, integration mechanisms) are **not yet extracted**; extraction happens only from approved chapters after this review.

## Topics, sources and gaps
| Topic | Chapters matched | Top sources (title) | Gap note |
|---|---|---|---|
| enterprise structures | 12 | Considerations for Creating Business Units in th; Design an Enterprise Configuration; Divisions |  |
| legal employers and entities | 17 | Associate Business Unit with Legal Employer; Associate Legal Employers with Locations; Associate Legal Employers with a Department |  |
| business units | 9 | Associate Business Unit with Legal Employer; Business Unit and Position in When and Why; Business Units |  |
| departments | 8 | Associate Legal Employers with a Department; Cost Centers and Departments; Department Classifications |  |
| workforce structures | 11 | Advanced Search in LOVs on Redwood Workforce Str; Configure HCM Search Views for Redwood Workforce; List of Values in Workforce Structures |  |
| jobs | 15 | What's the difference between a job set and a jo; Associate Legal Employers with a Job; Can I use eligible jobs instead of adding an ass |  |
| positions | 43 | Associate Action Reasons in Position with Role; Behavior of Position Override; Business Unit and Position in When and Why |  |
| grades | 5 |  Create Grade Retention Page and Associate With ; Considerations for Enforcing Grades at Assignmen; How You Match Position Valid Grades with Job Gra |  |
| locations | 11 | Associate Legal Employers with Locations; Deliver-to Site and Receivable Materials Attribu; Examples of Overriding Calendar Event Coverage f |  |
| person records | 26 | Apply Name Formats to Person Names, Keywords, an; Areas of Responsibility Integration with Work Co; Considerations for Duplicate Checks When Importi |  |
| work relationships | 16 | Can I end a primary assignment if there are othe; Can I terminate a work relationship if there are; Cancel Work Relationships |  |
| employment assignments | 48 | Assignment Attributes Based on Change Assignment; Assignment Notes in Redwood Update Employment Pr; Assignment Status |  |
| hire and rehire | 10 | Automatic Conversion of Pending Workers; Examples of Start Date Changes for Converted Pen; Examples of Start Date Changes for Employment Wo |  |
| transfers | 12 | Create a Mass Transfer; Data Copy and Display Options for Local and Glob; Does a person automatically move to another payr |  |
| promotions | 5 | Add Additional Content to the Guided Flow for Pr; Example of a Worker Promotion; Example of a Worker Promotion with Position Chan |  |
| manager changes | 21 | What's the difference between the Change Manager; Can I terminate a worker outside the top manager; Considerations for Using Position or Position Hi |  |
| multiple assignments | 1 | Can I end a primary assignment if there are othe | Few matches |
| contingent workers | 0 | none | No chapter title matched: documentation gap or different wording |
| termination | 19 | About Reversing Terminations; Can I terminate a work relationship if there are; Can I terminate a worker outside the top manager |  |
| reinstatement | 1 | About Reversing Terminations | Few matches |
| effective dating | 15 | Can I terminate a work relationship if there are; Change Employment Start Dates; Change Start Dates for Employment Transactions |  |
| hcm data roles | 2 | Role Provisioning and Deprovisioning; User and Role-Provisioning Setup Options | Few matches |
| security profiles | 0 | none | No chapter title matched: documentation gap or different wording |
| areas of responsibility | 4 | Areas of Responsibility Integration with Work Co; Areas of Responsibility Templates; Configure the Areas of Responsibility Page Heade |  |
| approval workflows | 6 | Approval Rules for Share Data Access ; How You Reassign Pending Approvals and Invalid S; How You Route Position Approvals |  |
| journeys | 1 | Parameters for Journeys | Few matches |
| payroll dependencies | 3 | Does a person automatically move to another payr; How Legal Employers Work with Payroll Statutory ; What's a payroll statutory unit? |  |
| absence dependencies | 0 | none | No chapter title matched: documentation gap or different wording |
| compensation dependencies | 3 | Delete a Person's Compensation and Benefits Data; How You Validate a Worker’s Salary when the Hire; Salary Considerations for Request My Assignment  |  |
| multi country variations | 13 | Can I add multiple national identifiers of the s; Data Copy and Display Options for Local and Glob; Default Action Based on Country and Role |  |

## Questions for the SME (per business process)
1. Business objective and prerequisites of hire, rehire, transfer, promotion, manager change, termination and reinstatement as Oracle defines them.
2. Which configuration (enterprise structures, jobs, positions, grades, locations, legal employers, action framework) must exist first, and in what order?
3. Effective dating: which corrections vs updates are allowed, and how future-dated changes interact.
4. Data roles, security profiles and areas of responsibility: which are required for each process; which role and privilege names are official (none are recorded here).
5. Approval workflows and journeys: which transactions are approval-enabled by default.
6. Payroll, absence and compensation dependencies of each process (several topics have no matching chapter).
7. Multi-country variations: which processes differ by legislation and where Oracle documents it.
8. Negative, exception and security scenarios worth testing for each process.
9. Which supported integration mechanisms apply (REST Workers API, HDL, atom feeds): not ingested yet, see `domain_sources.json` candidates.

## Known limits
Release applicability follows the ingested guide edition; navigation, privileges, role names and API payloads are deliberately absent; topic matching is by chapter-title keywords, so a match means related, not answering.
