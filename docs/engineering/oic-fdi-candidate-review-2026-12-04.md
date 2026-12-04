# OIC and FDI UPL candidate review (2026-12-04)

Review only. Nothing was cloned, downloaded, ingested or added to the eligible list. Evidence: public GitHub metadata, the repository file tree, and the LICENSE, THIRD_PARTY_LICENSES and README text read in place. Not legal advice (see `source_authorization.json` `_meta.not_legal_advice`).

| | `oracle-samples/oic-rab-vscode` | `oracle-samples/fdi-custom-extractors` |
|---|---|---|
| Pinned commit | `859bd2aac89bba49790bcb4294cd0ff00dd7876f` (2026-10-05) | `3aba3a4e338b8baea793e7e2548a3951d568dedd` (2026-11-13) |
| Repository licence | UPL-1.0 (LICENSE.txt, Copyright Oracle) | UPL-1.0 (LICENSE.txt, Copyright Oracle) |
| Contents (files) | 134: TypeScript extension source, JSON schemas, templates, scaffold, snippets, webview, media, lockfile | 40: Java samples, a 12.6 MB SDK zip, READMEs |
| Third-party material | Yes. `THIRD_PARTY_LICENSES.txt` lists MIT, ISC, Apache-2.0, BSD-3-Clause and MPL packages; `webview/` carries bundled third-party JavaScript with its own licence file | Not itemised. The SDK zip is an opaque binary whose contents and licences are unreviewed; the `covid-data-extractor` sample implies a third-party public dataset |
| Relevance to QAVA | Low to medium: adapter-development tooling for Oracle Integration. The schemas and templates describe the adapter definition format; nothing about Fusion functional setup or testing | Low to medium: a developer SDK for Fusion Data Intelligence extractors; the TCF sample README describes extraction and watermark patterns |
| Knowledge it could add | Adapter spec structure, validation rules, lifecycle commands (technical integration depth) | Extractor contract, pipeline stages, deployment steps (technical FDI depth) |

## Findings
1. Both repositories carry the UPL-1.0 grant, which the registry already treats as `conditional` for `oracle_github_upl` (attribution and licence notice carried, no Oracle trademarks as endorsement).
2. UPL-1.0 covers Oracle's own files. Third-party components keep their licences, so they are excluded, not relied on.
3. Neither adds functional Fusion knowledge. They would raise integration and data-flow depth only; the six-pillar functional gaps are unchanged by them.

## Proposed scope if the owner approves (exclusions are part of the decision)
- OIC: `README.md`, `schemas/`, `templates/`, `scaffold/`, `snippets/`, `CHANGELOG.md`. Exclude `webview/`, `webview-helper/`, `package-lock.json`, `media/`, `src/` (extension code, not knowledge), `THIRD_PARTY_LICENSES.txt` content.
- FDI: `README.md`, `samples/tcf-data-extractor/README.md`, Java sources under `samples/` as text for pattern extraction. Exclude `fdi-extractor-sdk-28.2.3-SNAPSHOT.zip` and anything sample-fetched from third-party data.

## Registry rows to add on approval (ADR-100 route; not applied)
```json
{"repo": "oracle-samples/oic-rab-vscode", "spdx": "UPL-1.0", "should_ingest": true, "archived": false, "fork": false, "eligible": true, "pinned_commit": "859bd2aac89bba49790bcb4294cd0ff00dd7876f", "scope": "README, schemas, templates, scaffold, snippets; third-party and media excluded"}
{"repo": "oracle-samples/fdi-custom-extractors", "spdx": "UPL-1.0", "should_ingest": true, "archived": false, "fork": false, "eligible": true, "pinned_commit": "3aba3a4e338b8baea793e7e2548a3951d568dedd", "scope": "READMEs and sample source as text; SDK zip excluded"}
```
Recommendation: approve OIC with the scope above, approve FDI only for the READMEs and the TCF sample, and do not count either toward the Oracle functional pillars. Decision owner: the project owner (D3).
