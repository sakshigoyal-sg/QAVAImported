# UPL-1.0 repository acquisition report (2026-12-02)

Owner approval 2026-12-02; ADR-100 `oracle_github_upl` conditional on a verified UPL-1.0 licence. **Staged in isolation** (`qava-staging/upl-repos/`, outside git). **Nothing written to the live knowledge store or Chroma.** Not legal advice: the licence check is a text check of the LICENSE file at the pinned commit plus a file-header and SKILL.md-frontmatter screen.

## Result
22 of 22 eligible repositories cloned at their default-branch tip and pinned; each has a UPL-1.0 LICENSE at that commit. 8,551 files kept after exclusions. The one community repository with no licence was not acquired.

| Repository | Commit | Commit date | Files kept | Excluded | THIRD_PARTY notice file |
|---|---|---|---:|---|---|
| oracle-samples/cloud-asset-fusion-serverless-vbcs-sample | 25f70d630a | 2023-08-24 | 76 | 12 (binary or archive 12) | yes |
| oracle-samples/sample-serverless-saas-erp-dataload | 063670f17a | 2023-08-24 | 41 | 2 (binary or archive 2) | yes |
| oracle-samples/cloud-asset-hcm-dataloading-using-java-samples | 0ddfbc61f8 | 2023-04-27 | 133 | 1 (binary or archive 1) | no |
| oracle-samples/vbcs-oic-fs-identity-propagation-sample | 1313e00020 | 2023-08-24 | 104 | 17 (binary or archive 17) | yes |
| oracle/cloud-asset-integration-oic-parkinglotpattern-sample | 319146ea21 | 2020-08-30 | 136 | 1 (binary or archive 1) | no |
| oracle/cloud-asset-oda-agent-handover | f1492384fa | 2021-11-21 | 59 | 2 (binary or archive 2) | yes |
| oracle/cloud-asset-hcm-dataloading-using-soacs-samples | 5a266ee98d | 2020-03-12 | 38 | 4 (binary or archive 4) | no |
| oracle/cloud-asset-erp-dataloading-using-java | b69d09db5f | 2022-08-26 | 4 | 0 (none) | no |
| oracle/cloud-asset-oda-recruitmentbot | c5e9b00c2b | 2020-01-09 | 38 | 0 (none) | yes |
| oracle/cloud-asset-digital-assistant-smalltalk-bot | bbe41d6135 | 2022-04-11 | 100 | 16 (file header names a different licence 1, binary or archive 15) | yes |
| oracle-samples/fusion-cloudnative-360-sample | 77072eac5d | 2023-08-22 | 48 | 7 (binary or archive 7) | yes |
| oracle/cloud-asset-fusion-jcs-extension-with-idcs | d5525bdf89 | 2019-11-28 | 13 | 0 (none) | no |
| oracle-samples/bicc-extract-logs-server-sample | d4221e7237 | 2024-11-25 | 45 | 3 (binary or archive 3) | no |
| oracle/cloud-asset-oci-msfailovercluster | ba96db269a | 2020-02-25 | 9 | 0 (none) | yes |
| oracle-samples/hcm-onboarding-photo-sample | 85947366bd | 2023-10-13 | 10 | 1 (binary or archive 1) | no |
| oracle-samples/oci-streaming-datasync-sample | 73bf9f6489 | 2023-08-24 | 25 | 2 (binary or archive 2) | no |
| oracle/cloud-asset-fusion-unifiedtasklist-sample | 08d18cb097 | 2020-11-30 | 48 | 260 (binary or archive 258, file header names a different licence 2) | no |
| oracle/cloud-asset-ics-agentkeystore-scripts | f14ca2e6aa | 2018-11-29 | 8 | 0 (none) | no |
| oracle-samples/project-task-risk-with-nlp-sample | 9430cf2f80 | 2023-08-24 | 17 | 2 (binary or archive 2) | no |
| oracle/fusion-ai-studio | d80de9655e | 2026-11-25 | 386 | 4 (oversize 2, file header names a different licence 1, binary or archive 1) | yes |
| oracle/Fusion-Setup-Configuration-Registry | cab75890fc | 2026-11-20 | 6937 | 48 (binary or archive 45, oversize 3) | no |
| oracle-samples/fusion-ai-skills | 308e912e4c | 2026-09-04 | 276 | 17 (binary or archive 15, frontmatter declares a different licence 2) | no |

## File-level exclusions and findings
- Vendored or build directories, binaries and archives, files over 1 MB were removed from staging.
- **Two skills in oracle-samples/fusion-ai-skills declare `license: Apache-2.0` in frontmatter** (`fusion-resilient-agentic-data-pipeline`, `ateam-fusion-skill-prompt-architect`) while carrying a UPL copyright header. Treated as separately licensed: removed from staging and excluded from adaptation. Their licence status needs a person to read.
- `oracle/fusion-ai-studio` ships a THIRD_PARTY_LICENSES file naming a different licence; that file was excluded and nothing from third-party code is used.
- Nine repositories carry THIRD_PARTY notices for dependencies (VBCS, OIC, ODA, JCS samples). They are used for structure and pattern only; their dependency code is not adapted.
- 10 of the 22 repositories (all under `oracle/cloud-asset-*`) are archived upstream (2018 to 2023 content). Treat as historical patterns, not current guidance.
- Everything is sample or reference material released by Oracle. FSCR's README states it is not an Oracle Fusion product feature and not covered by product support.

## What was extracted (scripts/build_upl_intelligence.py, no network, no LLM)
| Artifact | Content | Evidence class |
|---|---|---|
| skill_index.json | 1,220 skills (frontmatter, path, commit) from FSCR, fusion-ai-skills, fusion-ai-studio | machine-extracted from vendor files |
| hcm_setup_dependencies.json | 86 HCM setup skills, 281 `depends-on` edges, 0 dangling; per-skill ordered setup tasks | vendor_published_dependency |
| core_hr_setup_order.json | the 15 Global Human Resources skills in prerequisite order (one mutual-dependency group: legal entities and locations) | vendor_published_dependency; direction is Oracle's and needs SME confirmation |
| setup_task_catalog_summary.json | 54 offerings, 595 functional-area items, 2,556 setup tasks (counts and offering names) | vendor file |
| agentic_workflow_patterns.json | 144 workflows, 97 business objects, node-type frequencies | counts |
| flow_vendor_skill_candidates.json | stage to skill name candidates for the four business flows | lexical_candidate_requires_sme_confirmation |
| repo_patterns.json | per-repo purpose, file mix, attribution | machine-extracted |

## Honest reading
- **Business-flow stage coverage did not improve materially.** Only 11 of 82 stages have an Oracle skill whose name equals or contains the stage name, and only 1 of those was uncovered by the corpus. The Oracle skills are organised by setup functional area, not by the Oracle business-process taxonomy QAVA uses for the four flows. Stage coverage in `cross_module.json` is unchanged (corpus text only).
- **Where the value is:** (1) HCM setup dependencies: an Oracle-published prerequisite graph, stronger than co-mention, for Core HR and 13 other HCM areas; (2) the agentic app and test-authoring model (see skill `oracle-ai-studio-agentic`); (3) integration and data-extraction patterns (BICC, BOSS, REST/SOAP, OIC design) in `fusion-ai-skills`, `bicc-extract-logs-server-sample`, `oci-streaming-datasync-sample`; (4) FSCR's own validation-rule and Run Book patterns, which overlap QAVA's existing FSCR integration (`core/fscr`, `vendor/fscr`) and are not yet compared with it.
- Outside HCM the dependency graph is absent (`knowledge/dependency-graphs/` holds one file, HCM only).

## Not done
No live-store ingestion; no Chroma writes; no embedding; no SME review; the FSCR skills were not executed; no comparison with `vendor/fscr` yet.
