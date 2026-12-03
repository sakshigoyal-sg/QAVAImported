# Stage C — API security protocol

> **NOT YET EXECUTED.** Identify endpoints through authorised use of the app and its own API surface
> (`/openapi.json` if exposed). Do **not** enumerate unrelated infrastructure or external endpoints. Pay
> special attention to APIs not reachable from the normal UI.

## Reference
- Local route inventory (develop): `../evidence/route-inventory-develop.csv` (366 operations).
- Public allow-list and gates: `../00-discovery-and-scope.md` §2.
- Remember the deployed build may be `main` (211 ops) — confirm with `stage-c-deployment-verification.md`.

## Checks (each → a coverage row, Result pending)

1. **Authentication required.** Every non-allow-listed route rejects anonymous and garbage-token requests
   (401). The intended public allow-list is in `00-discovery-and-scope.md`; anything else public is a finding.
2. **Role authorisation.** Routes behind `require_*` reject under-privileged roles (403). Cross-check against
   the role matrix. (SC-B-*, VAPT-004/012/013.)
3. **Object-level authz (IDOR).** With two synthetic owners, swap ids on job/artifact/session/file routes →
   expect 403/404, never another owner's data. (PRE-006, SC-D-02/F-03.)
4. **Project-level scoping.** Every `{project_id}` route runs a visibility check → foreign id yields 404/403.
5. **Customer/tenant scoping.** KB, test-data catalogue, intelligence compare scoped to the caller.
   (VAPT-005/006/009.)
6. **HTTP method restrictions.** Unsupported verbs → 405; no silent fallthrough.
7. **Request validation.** Malformed/oversized bodies rejected (422/413) before processing; request-guard
   caps honoured.
8. **Response data exposure.** No more fields than the UI needs; no internal ids/emails/roles leaked to
   non-privileged callers (VAPT-014 governance payload).
9. **Error handling.** Generic messages; no stack traces or `str(e)` of unexpected exceptions (SC-D-04).
10. **Rate limiting.** LLM/cost-gated routes enforce per-user and global limits; login throttling present —
    validate at **low volume only**, never a brute-force/DoS (VAPT-016/021).
11. **File handling.** Upload/download authz, type/size/MIME, traversal (section F of the coverage CSV).
12. **API token security.** Studio recorder/runner tokens: scope, expiry, revocation (VAPT-032, `develop`-only).

## Evidence
Per check: method, request (secrets redacted), response (sensitive data redacted), expected vs actual,
result, related VAPT, evidence file ref. A scanner hit alone is not a confirmation.
