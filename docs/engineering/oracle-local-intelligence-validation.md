# Local Oracle intelligence validation (no paid API calls)

Date 2026-12-02. All figures are **retrieval-only or structural**, measured on the 20 development items of the 60-item benchmark (15 have a source chapter to retrieve) against an isolated copy of the Chroma store with the local 384-dim model. **They are not Oracle answer accuracy.** The held-out split was never scored or examined. Thresholds and anchors for the Core HR lookup were tuned on these dev items, so the numbers are optimistic.

## Retrieval (`evaluation/oracle_benchmark/retrieval_eval.py`, results in `results/retrieval_dev.json`)
| Measure | Vector only | Runtime (vector plus Core HR pack) |
|---|---|---|
| Expected chapter in the 5 chunks the model sees | 60% (9 of 15) | 93% (14 of 15) |
| hit@10 | 66.7% | |
| Release-tagged chunks that match the item's release (26B) | 64% (34 of 53) | 64% |
| Chunks with no release in the URL (guides without an edition path) | 29% | 43% |
| Chunks from another product family, for domains that map to one | 43% (16 of 37) | 31% (16 of 52) |

Findings: (1) the Core HR gain is real on dev and comes from supplying content the vector store never indexed; (2) **one in three release-tagged chunks belongs to a different release** than the question asks about: the vector path does not filter by release; (3) a large share of chunks come from another product family. Both (2) and (3) are open problems, not fixed here. The remaining miss is SEC-001. The dev set is too small to say anything about pillars other than Core HR, where vector retrieval already hits every scorable item.

## Contradictions and duplicates (`scripts/detect_knowledge_conflicts.py`, `data/oracle_knowledge/knowledge_conflicts.json`)
4,517 stored sentences scanned (54 packs and the 572 Core HR quotes). 8 conflict candidates, which are sentence pairs of one pack that share most content words but differ in negation. The top ones are two states of one UI option ("is not integrated" and "is integrated") and "including" versus "excluding" in one task list title, so they are not contradictions. They are leads for an SME, not findings. 173 duplicate groups are mostly boilerplate repeated across guides (for example deep-link and search-logic chapters), which is expected, not an error.

## Chroma integrity (`scripts/classify_chroma_integrity.py`, `data/oracle_knowledge/chroma_integrity_classification.json`)
On an isolated copy: 4 collections scanned (global_oracle_knowledge 7,212, kg_test_cases 4,503, global_oracle_redwood 75, client_1528 6). Only `global_oracle_knowledge` has failures: **5 records, all 26C readiness release-notes chunks (Finance), whose stored text and metadata read fine but whose embedding vector cannot be loaded**. Classification: an index/segment defect per record, not content loss; those records cannot be found by vector search. Repair on the copy: re-embedding the stored text with the local model and updating made all 5 readable and retrievable by their own text. Applying that to the live store is a maintenance step that needs approval (app stopped, backup first); not done. The 26 chunk references to held duplicates are resolved by the reconciliation already simulated in `kb_dedup_chroma_validation.json`; applying it also needs approval.

## What this does not show
Answer correctness, the quality of any generated text, or behaviour on pillars with no dev items. The paid runtime benchmark remains deferred by owner decision.

## Applicability re-ranking (2026-12-02, dev split, isolated Chroma copy)

`core/copilot/rag/applicability.py` demotes (never drops) chunks whose release differs from the one the question names or whose product family is unrelated and unconnected by a published module relationship. It is wired into `answer_query` and `answer_query_stream` (3x over-retrieval, then trimmed to the normal count); release-mismatched chunks carry a `release_note` attribute in the model context.

| Measure (15 dev items) | Before | After |
|---|---|---|
| Context hit, vector only / with Core HR pack | 60% / 93% | 60% / 93% (nothing lost or gained) |
| Release match of release-tagged chunks | 64.2% | about 68.6% |
| Off-family chunks | 43% (31% with pack) | unchanged |

Widening the candidate pool to 15 or 30 changed nothing: the store holds no 26B Core HR guides, so those items only retrieve 26C/26D readiness pages or other families. This is a coverage gap, not a ranking problem, so the honest remedy is the caveat in the context, not a claimed fix. These are retrieval measures, not answer accuracy. The held-out split was not touched.

Also fixed: `core.knowledge_service.resolve_module` no longer substring-matches inputs under 4 characters (AR resolved to IoT and Smart Manufacturing, AP to Fiscal Document Capture, GL to Global Trade Management, PO to Local Compliance and Reporting).
