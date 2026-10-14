# Portal Oracle Fusion evaluation framework — proposed, not run

No benchmark has been executed as part of this assessment. This document defines categories and a golden-dataset structure only. **No ">80%" or any other performance claim is made here.**

## Benchmark categories

- **Navigation** — exact-match accuracy of work_area/task/page/action against Oracle's actual navigator, once `NavigationPath` data exists (assessment §6). Until then, this category can only measure "did the system correctly abstain" (the no-evidence rule), not path accuracy.
- **Feature understanding** — given a query, correct identification of the Oracle feature id(s) it refers to, measured against `change_register.json`'s 643 rows as ground truth where a release-feature table exists.
- **Configuration** — correct setup/enablement classification recall against the register's `oracle_enablement_classification`/`configuration_setup_required` fields.
- **Impact analysis** — correct identification of impacted business processes/modules/integrations, measured against the relationships file's edges once ingested.
- **Test generation** — functional correctness, completeness, atomicity, negative-scenario coverage, security-scenario coverage, prerequisite accuracy — scored against existing `knowledge_base/test_generation/` entries as a seed set (`evaluation/` fixtures already exist in this repo; reuse, don't duplicate).
- **Release analysis** — correct feature identification, customer impact classification, regression-impact recommendation, measured against the register plus a project's real KG test-case links (the demo1 pilot's 500 linked cases are a plausible real seed).
- **Evidence** — source grounding rate (did the answer cite a real Tier 1/2 source), citation accuracy (does the citation actually support the claim), hallucination rate (claims with no traceable source) — directly measurable using the register's own `evidence_verified_in_source` field as a model for what "verified" means.
- **AI/agent** — capability identification, permission/security-kind identification, triggerability understanding, testability — scored against the register's `ai_*` fields.

## Golden dataset recommendation

- **Source:** derive from `change_register.json`'s 643 already-QC'd, human-reviewed rows rather than hand-authoring a new golden set from scratch — this reuses validated ground truth instead of creating a second, unverified one.
- **Structure:** one golden example per category per a stratified sample (e.g. 30–50 features spanning AI/non-AI, Redwood/non-Redwood, each impact-classification tier) — not all 643, to keep the benchmark cheap to re-run per model/prompt change.
- **Held-out discipline:** the golden set must be held out from whatever few-shot KB (`core/knowledge_base.py`) or RAG corpus feeds generation, otherwise the benchmark measures memorization, not grounding.
- **Scoring:** reuse the prior audit's own blind-review-agreement methodology (independent re-classification, compare field-by-field) rather than inventing a new scoring rubric — it's already proven at this exact kind of task (45-feature blind QC, documented in `quality_control.md`).

## Current >80% claim

**DO NOT CLAIM WITHOUT EVIDENCE.** No run of this framework has occurred. The architectural lever most likely to move a real score — closing the Must-Have-Now gaps in `portal_knowledge_architecture_assessment.md` §14 — should be implemented and then measured against this framework before any performance claim is made in either direction.
