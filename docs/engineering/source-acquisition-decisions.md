# Source acquisition decision list

Status 2026-12-02. Concise list of what could fill each gap, what is already approved in principle, and where a **person must decide**. Rights rows are in `data/oracle_knowledge/source_authorization.json` (matrix: `source-authorization-matrix.md`). Nothing below was collected or ingested in this pass; no live store was changed.

| Gap | Local state | Eligible now (no new authorization) | Needs a decision, and from whom |
|---|---|---|---|
| Oracle product guides, all pillars (the main restriction) | 26B excerpts held in place (ADR-096, ADR-100) | None | **Owner/Legal**: does an Oracle documentation licence, a partner-agreement clause, a customer cloud agreement or written Oracle permission cover QAVA's use (collect, embed, retrieve, commercial, customer-facing, training)? The terms read allow only personal, informational, noncommercial use and forbid automated collection without written permission |
| EPM | 1 chapter, 0 register features | Nothing found | Same as above, or InfoBeans SME-authored original knowledge with `rights_confirmed_by` |
| OTM/GTM | No Oracle text. Internal `otm_capability_map.json` with per-item provenance flags | Its `ORACLE_DOCUMENTATION`-flagged items, after a citation check | Oracle source rights (as above); SME review of flagged items |
| OIC | No text, no register features | Two UPL-1.0 repos in the ingest list carry OIC samples (`cloud-asset-integration-oic-parkinglotpattern-sample`, `vbcs-oic-fs-identity-propagation-sample`): README text only | **Owner**: approve writing README text into the live store (needs separate approval, app stopped, backup) |
| FDI | No text, no register features | Nothing found | Oracle source rights |
| BICC | Register only (1 feature) | UPL-1.0 `bicc-extract-logs-server-sample` is licensed but marked not worth ingesting in the discovery file | Owner: change the discovery decision if wanted |
| OMBP | None. No OMBP suites or tags exist in this repo or the Fusion Test Studio checkout | None | **Someone to read the OMBP terms and say where it is hosted**; until then `not_determined`. Or InfoBeans-owned OMBP test assets, if any exist elsewhere |
| Fusion Claw, AI Agent Studio, ATLAS | README-level evidence in the UPL-1.0 `fusion-ai-studio` repo; guides unread | The repo text, pinned `d80de965`, notice retained | Docs: Oracle source rights. Reviewer for ATLAS test files: product decision (`atlas-test-definition-findings.md`) |
| Industry (BFSI, Healthcare, Retail) | 1 to 6 chapters, thin | Nothing found | SME-authored original knowledge with recorded authorship and rights |
| Core HR depth beyond the 572 statements | Pack built from two held guides | Nothing new | Owner/Legal decision on whether the existing quote-based pack stays, and SME review of it |
| InfoBeans-owned assets | Not inventoried beyond `internal_assets.json` | Reusable classes listed there | **Owner**: name an asset owner who records `rights_confirmed_by` per asset or batch |
| Customer artifacts | Tenant-bound | Inside the owning project only | Written authorisation from that customer for any shared derivative |
| Oracle AI Terms PDF | Not read as text | None | A person reads it, or Legal confirms its scope |
| My Oracle Support, Customer Connect | Excluded | None | Not recommended: the Support Portal terms bar the intended use outright |

## Also needs an owner decision
- Whether **runtime retrieval over the already-stored held corpus** continues. This work did not change it.
- Whether the weekly crawls stay off (they are now blocked in code until a row is reopened with a recorded confirmation).
- Applying the 5-record Chroma repair and the 26-reference duplicate reconciliation to the live store (both validated on copies only).
