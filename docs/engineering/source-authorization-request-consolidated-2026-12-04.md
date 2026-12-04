# Consolidated source authorization request (2026-12-04)

For the owner and Legal. One decision covers every domain below. Rights state comes from `data/oracle_knowledge/source_authorization.json` (ADR-100); this request does not change it. Not legal advice.

## What is blocked and why
All Oracle documentation sources (`oracle_help_center_docs`, `oracle_readiness`, `oracle_rest_soap_docs`, `oracle_security_refs`) are `hold` for every action except discovery (the docs.oracle.com terms allow personal, non-commercial, unmodified, non-redistributed use; no written permission is on record). Material already extracted from the local corpus is therefore controlled and cannot be shipped, indexed or shown to customers. OMBP sources are `not_determined` or `hold`. Customer Connect is `prohibited`; My Oracle Support is `prohibited`.

## Gaps by domain and the source each needs
| Domain | Gap | Needed source | Status today |
|---|---|---|---|
| Core HR | `contingent_workers` and `security_profiles` topics have no chapters in the local corpus; other topics are single-chapter (thin) | Oracle HCM guides covering contingent workers and security profiles | docs.oracle.com `hold` |
| Financials | Several functional areas evidenced by one source only; setup and process depth well below Core HR | Financials implementation and process guides (receivables, cash, assets, tax) | `hold` |
| Procurement | One pack module; supplier qualification, sourcing, contracts and approvals thin | Procurement guides | `hold` |
| Order Management, SCM, Manufacturing | Wide module list, thin per-module facets; testing cells inferred rather than documented | Order Management, Inventory, Manufacturing guides | `hold` |
| Projects | Thin on costing, billing and control | Project Financial Management guides | `hold` |
| EPM | No source at all | EPM guides, or SME-authored content | no public repository; docs `hold` |
| OTM and GTM | No source; only an internal capability map | OTM and GTM guides, or SME-authored content | docs `hold` |
| OIC and FDI | Technical only | Two UPL-1.0 repositories (see `oic-fdi-candidate-review-2026-12-04.md`) | candidates, not eligible |
| Release-aware retrieval | Local corpus holds a single edition (26B); release separation cannot be tested | Further editions of the same guides | `hold` |

## Options (the owner chooses per source)
1. **Written permission from Oracle** to store, extract, index and use the named guides inside QAVA. Unlocks every row at once; the only route that allows customer-facing use.
2. **InfoBeans SME-authored knowledge**, original wording, with `rights_confirmed_by` recorded. Fits EPM, OTM and GTM and the Core HR gaps; needs SME time (D4).
3. **UPL-1.0 repositories**: only the two candidates above; adds technical depth, not functional.
4. **Customer-supplied documents** under the customer's own entitlement, tenant-scoped (`customer_project_artifacts`, conditional); never pooled.
5. **Status quo (P0)**: keep local, owner machine only; the product reports unavailable capabilities and makes no depth claim.

## Decisions requested
- D2: storage posture for controlled datasets (P0 now; P1 internal environments; P2 publication) and Legal's view of P1.
- D3: choose among options 1 to 4 per domain, and approve or decline the two candidate repositories.
- D4: SME availability for original content and review of the existing packs.
- Whether derived, non-quoting metadata (depth percentages, counts, identifiers) may be published; until answered it stays controlled.

## What this request does not authorize
No ingestion, crawling, indexing or publication follows from it. Work continues offline on what is already held.
