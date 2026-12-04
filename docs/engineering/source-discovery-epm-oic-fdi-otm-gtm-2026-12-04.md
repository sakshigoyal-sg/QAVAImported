# Source discovery: EPM, OIC, FDI, OTM, GTM (2026-12-04)

Status: discovery only (`discovery_access` is allowed for every source in `data/oracle_knowledge/source_authorization.json`). Nothing was downloaded, cloned, ingested or added to the eligible-repository list. Method: read-only queries of public GitHub repository metadata (`api.github.com`, licence field) for the `oracle` and `oracle-samples` organisations, on 2026-12-04, plus the existing inventory in `source-acquisition-decisions.md` and `data/oracle_knowledge/domain_sources.json`.

| Domain | Authorised source found | Candidate (not yet eligible) | Without permission or a source decision |
|---|---|---|---|
| EPM | None. Three searches (EPM, Planning/Hyperion/Narrative Reporting) returned no repository. | None | docs.oracle.com EPM guides are `hold` (ADR-096, no recorded permission). InfoBeans SME-authored knowledge with `rights_confirmed_by` is the only other route. |
| OIC | Two UPL-1.0 repositories already in the eligible list (`cloud-asset-integration-oic-parkinglotpattern-sample`, archived; `vbcs-oic-fs-identity-propagation-sample`), README-level only. | `oracle-samples/oic-rab-vscode` (UPL-1.0, pushed 2026-10-05, 3.7 MB, OIC Rapid Adapter Builder tooling) | OIC product guides on docs.oracle.com (`hold`). |
| FDI | None eligible. | `oracle-samples/fdi-custom-extractors` (UPL-1.0, pushed 2026-11-13, 37 MB, Fusion Data Intelligence Custom Extractor SDK) | FDI guides on docs.oracle.com (`hold`). |
| OTM | None. No Oracle repository found. | None | OTM documentation (`hold`). Internal `otm_capability_map.json` stays the only OTM asset; its `ORACLE_DOCUMENTATION`-flagged items need a citation check. |
| GTM | None. | None | GTM documentation (`hold`). |

Also seen, outside these five domains: `oracle/extend-scm-workflows-sample` (UPL-1.0, archived; SCM workflow extension example) and `oracle-samples/oracle-functions-samples` (not Fusion functional).

## What this means
- Two repositories are real, licence-clean candidates (OIC adapter tooling, FDI extractor SDK). Both are developer tooling, so they would add integration and data-flow knowledge (interfaces, extraction patterns), not functional setup or process knowledge.
- EPM, OTM and GTM have no authorised public source at all. Their depth stays `source_missing` until the owner decides (D3): written Oracle permission, or SME-authored original knowledge.
- Adding the two candidates is a registry change under ADR-100 (licence recorded from public metadata, `eligible` set, README and docs read as text only, attribution carried). It is a small, reversible decision; it is not made here because it widens the ingest list.

## Next action that needs no one else
Prepare the two candidates for a one-line owner decision: pinned commit, licence text location, file inventory (no content read beyond README), and the exact `github_repositories` rows to add. Execute only after that decision.
