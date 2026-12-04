# Oracle functional evaluation (Package C, offline)

Method only. The task files, split manifest and results quote or derive from restricted Oracle text (ADR-096) and live in the external knowledge bundle under `evaluation/oracle_functional_data/` (controlled; never committed). Registered as `functional_eval` in the knowledge manifest.

## Four measures, never merged
| Measure | What it answers | Where |
|---|---|---|
| Retrieval accuracy | does the expected chapter rank in the top k (lexical baseline, local corpus, no Chroma) | `evaluation/oracle_functional/checks.retrieval_metrics` |
| Evidence coverage | do the cited local sources contain every expected fact verbatim; do retrieved chapters contain the expected terms | `dataset_integrity`, `evidence_reach` |
| Functional correctness | is the Oracle behaviour right | needs an SME or a judged model run; not measured, never inferred from the rows above |
| End-to-end answer accuracy | do generated answers state the facts, cite correctly, avoid unsupported claims | `score_answer` scores answers it is given; a paid generation run is deferred (D6) |

## Tasks and split
`scripts/build_functional_eval.py` derives tasks by rule (no model) from the controlled packs for the six pillars. A task names a module, a chapter title and a facet; expected facts are verbatim quotes with source URLs; the quote never appears in the question. The split is by source chapter (`sha256(url) mod 100 < 30` is dev), a quote used once is never reused, and `dataset_integrity` fails the build if any chapter or quote sits in both splits. Held-out is sealed: `scripts/run_functional_eval_offline.py --heldout --purpose ...` is the only reader and logs each access.

## Deterministic checks
Citation correctness (cited URLs against expected sources and the local corpus), release awareness (a cited URL of another release is flagged; the local corpus holds one edition, so retrieval cannot yet show edition separation), unsupported claims (cross-pillar contamination terms and cited sources that are not in the corpus), completeness (expected-fact terms present).

## Limits
Questions carry the chapter title, so retrieval is an easy, title-anchored baseline. Terms are lexical, so a correct paraphrase can score low and a keyword dump can score high; that is why correctness stays with an SME. Every task is `sme_review: pending`.
