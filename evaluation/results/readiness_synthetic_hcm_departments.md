# Implementation readiness: Northwind Meridian HCM (synthetic)

Generated 2026-10-31 19:21 UTC

Counts and statuses come from stored requirements, change requests, Fusion readbacks and recorded test and integration results. A configuration readback PASS is not treated as proof that a process works.

## Overall

- Requirements identified: 18
- Requirements with config values: 7
- Requirements configured and verified: 0
- Requirements open: 6
- Changes verified: 0
- Changes failed or partial: 0
- Changes outcome unknown: 0
- Tests passed: 0
- Tests failed: 0
- Tests blocked or not executed: 0
- Integrations identified: 1
- Integrations verified: 0
- Integrations pending: 1
- Changes by state: DRAFT 1

## Processes

### Hire to Retire: organisation structures (HCM)

| Area | Status |
|---|---|
| Configuration | In progress |
| Functional testing | Not executed |
| Integration | Blocked |
| Security | Pending |
| End to end | Not started |

## Outstanding actions

1. Resolve conflict on Department.SetCode (FDD-HCM-ORG-01 Organisation Structures p.2): record an authorised decision
2. Confirm assumption: Pune Campus location already exists in Oracle Fusion. (FDD-HCM-ORG-01 Organisation Structures p.2)
3. Confirm open question: Determine whether the department manager is assigned at creation or later. (FDD-HCM-ORG-01 Organisation Structures p.2)
4. Confirm open question: Endpoint has not yet been provided by the HRIS team. (TDD-HCM-INT-03 HRIS Department Feed p.2)
5. Confirm open question: Authentication method to be confirmed with Northwind IT security. (TDD-HCM-INT-03 HRIS Department Feed p.2)
6. Resolve conflict on Department.SetCode (KDD-HCM-07 Organisation Design Decisions p.1): record an authorised decision
7. Unnamed integration: document the endpoint
8. Unnamed integration: document the auth method
9. Unnamed integration: verify connectivity
10. Unnamed integration: run an end-to-end integration test
