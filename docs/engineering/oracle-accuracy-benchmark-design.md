# Oracle accuracy benchmark: design (T-010, draft 2026-12-01)

Status 2026-12-02: the 60-item pilot, scorer, baseline and 20/40 dev/held-out split are built and preserved; **paid runtime runs are deferred by owner decision** (no API key, no spend). The deferral is not a blocker for the wider initiative. No accuracy figure exists. Local, free retrieval-only checks run meanwhile (`evaluation/oracle_benchmark/retrieval_eval.py`, dev split only, results labelled retrieval-only). Original status: design only. No questions are written, nothing has been run, no paid model call has been made. Oracle functional answers stay
`sme_review: pending` until an SME confirms them. Target to measure against: above 80% on the scored set. The target is a
threshold to report against, never something to tune toward.

## Question
Does QAVA's Oracle grounding (knowledge pack + retrieval) answer Oracle Fusion Core HR questions more accurately than the same
model without it, and does a change we make improve that without hurting anything else?

## Three arms, same model, same prompts, same scoring
1. **Generic**: the model alone (no retrieval, no pack).
2. **Current QAVA**: as the product runs today (retrieval over the existing KB, Core HR pack).
3. **Improved QAVA**: after a change. Defined only after arms 1 and 2 are frozen; never run before baselines exist.

## Item design (30 Core HR topics in `data/oracle_knowledge/core_hr_functional.json` give the topic list)
- 5 types per topic family: definition/purpose, configuration prerequisite, sequence of steps, negative scenario/exception, "not covered" (the
  right answer is "the source does not say" or "unknown").
- Each item: question, expected key facts (2-5 atomic statements), the source URL + short quote that supports each fact, the release,
  difficulty, and `sme_review: pending`. An item with no supporting source is not allowed in the scored set.
- Write items from the cited source text, never from model memory; questions must not copy sentences the retriever will find verbatim
  (tests grounding, not string match).

## No leakage, no tuning
- Split once, by topic family, into **dev** (for building the scorer) and **held-out test** (scored once per arm). Held-out items are
  not shown to anyone who edits prompts, retrieval or the pack. Any change after seeing held-out results makes that set dev.
- Record the knowledge-base commit, pack hash, model id, prompts hash and seed with every run.
- Duplicates in the KB (4,467 exact copies) bias retrieval; run arm 2 on the deduplicated isolated copy and on the live corpus and report both.

## Scoring (deterministic first)
1. Atomic key-fact coverage: each expected fact matched by normalised phrase/entity rules (no LLM).
2. Forbidden claims: invented navigation paths, setup steps or names not in the source => hallucination count (deterministic list per item).
3. "Not covered" items: correct only if the answer declines or states uncertainty.
4. Citation check: cited URL must be one of the item's sources.
5. Optional LLM judge only for items the rules cannot decide, recorded separately, never mixed silently into the headline number.
Headline = share of items with all expected facts and zero forbidden claims; also report per-fact recall, hallucination rate, citation
validity, tokens and cost per answered item.

## Budget and order
Build the item set and scorer (no model cost) -> run arm 1 and 2 on dev with a small agreed budget -> freeze -> held-out once per arm.
No paid run before the owner agrees a budget. Codex reviews scorer determinism (T-010 reviewer); an SME reviews expected facts.

## Open decisions for the owner
Item count (suggested 150: 30 topics x 5 types, 100 held-out), the budget, the model(s), and whether SME review of expected facts must
precede the first scored run (recommended yes for the held-out set).
