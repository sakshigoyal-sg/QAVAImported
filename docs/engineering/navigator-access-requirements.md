# Navigator and OMBP: access and authorisation requirements

Status: requirements only. Nothing is ingested; `infobeans_internal_ombp_workbooks` stays on hold for every reuse action (ADR-100) and `oracle_ombp` is `not_determined`. This note exists so the owner can grant access in one step when ready.

## What is needed
1. **Read access** to the separately hosted Navigator project: repository URL, an account or token with read scope for the named branch, and the exact branch or tag that holds the Playwright OMBP suites.
2. **Content ownership and storage permission** in writing: who owns the content, and whether InfoBeans may store and process it locally for analysis (the ADR-100 `rights_confirmation` fields: by, date, reference).
3. **Reuse terms** for OMBP names and any Oracle-originated text inside the suites: the Oracle OMBP catalogue site terms are unread and must be read and recorded; Legal confirmation is needed for any customer-facing reuse.
4. **Sensitive content statement**: whether customer data, credentials, environment URLs or evidence files exist in the repository. They must be excluded or tokenised before inspection.
5. **Scope of inspection**: static reading only, no Fusion run, unless a test environment and credentials are separately authorised.

## What will be delivered once granted
- Runner entry points, locator and page-object boundaries, fixtures, test ids and tags, and the executable test count by OMBP id (Package B, framework side).
- A join to the workbook process ids by stable id, keeping executable results separate from workbook claims (Package A, knowledge side).
- Capability `ombp_coverage_map` stays dev-only until a rights confirmation is recorded; it is already enforced by the knowledge manifest (`tests/test_knowledge_assets.py`).

## Until then
No coverage claim derived from workbook counts; no ingestion of held content; the product does not name OMBP coverage (`tests/test_knowledge_claims.py`).
