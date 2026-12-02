---
name: oracle-upl-library
description: Use when you need Oracle-published skills, setup dependencies, setup task catalog counts, integration sample patterns or agentic app structure, or when asked what was acquired from Oracle's UPL-1.0 GitHub repositories, how it is staged, what is excluded and how to cite it. Covers the 22 eligible repos, the staging area, derived artifacts under data/oracle_knowledge/upl_intelligence and the licence and attribution rules.
---

# Oracle UPL-1.0 repository library

Acquired under owner approval 2026-12-02 and ADR-100 (`oracle_github_upl` is conditional on a verified UPL-1.0 licence per repo). Not legal advice.

## What exists
- **Staging (outside git, never the live store):** `qava-staging/upl-repos/<owner>__<repo>/`, rebuilt by `scripts/acquire_upl_repos.py` (shallow clone, pinned commit, licence text verified at that commit, file-level screen). Delete and re-run to refresh; nothing there is read by the app.
- **Manifest:** `data/oracle_knowledge/upl_staging_manifest.json` (repo, branch, commit, licence file hash, copyright line, kept/excluded counts by reason).
- **Derived artifacts (`scripts/build_upl_intelligence.py`, no network, no LLM):** `skill_index.json` (every SKILL.md frontmatter in the three skill repos, 1,220 skills), `hcm_setup_dependencies.json` (Oracle's 86-node, 281-edge HCM setup-skill graph), `setup_task_catalog_summary.json` (54 offerings, 595 functional-area items, 2,556 setup tasks), `agentic_workflow_patterns.json`, `repo_patterns.json`, `flow_vendor_skill_candidates.json`, `setup_task_hierarchy.json` (825 task skills by pillar, offering and area, with Oracle-declared load mode) and `implementation_guide_order.json` (chapter pointers). Task-level use: `oracle-fusion-setup-tasks`.

## Evidence classes (keep distinct)
`vendor_published_dependency` (an edge Oracle published, between setup skills; not a proven runtime or pod dependency) > `lexical_candidate_requires_sme_confirmation` (name match only) . Neither is SME-reviewed. Do not merge them with corpus-verified quotes, and never treat a co-mention as a dependency.

## Exclusions
Vendored or build directories, binaries and archives, files over 1 MB, any file whose header or SKILL.md frontmatter names a different licence. Two skills in oracle-samples/fusion-ai-skills declare Apache-2.0 in frontmatter and are removed from staging. Repos with THIRD_PARTY notices (several VBCS/OIC samples) are used for structure and patterns only. The community repo with no licence is not acquired.

## Citing and reusing
Every record carries repo, commit, path, licence and copyright. Redistribution of source files needs the UPL text and copyright notice with them. Prefer condensed adaptation with an entry in `.claude/THIRD_PARTY_NOTICES.md`. Writing any of this into the live store or Chroma needs separate owner approval.

## Where to look first
HCM setup order and dependencies: `hcm_setup_dependencies.json`. Skill discovery by pillar or functional area: `skill_index.json`. Agentic app structure: `oracle-ai-studio-agentic`. Release adoption method: `skills/impact-analysis/release-adoption-method.md`. Data extraction choice (BICC vs REST/SOAP vs OTBI): staged `fusion-ai-skills/data-integration/fusion-data-extraction-advisor` read it there before advising.
