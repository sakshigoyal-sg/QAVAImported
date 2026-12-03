# Oracle accuracy benchmark: item schema (pilot, 60 items)

One JSON file per domain in `drafts/<domain>.json`: a list of items. Expected answers come ONLY from approved local sources
(`knowledge_base/oracle_docs/*.json` chapters, `data/oracle_knowledge/core_hr_functional.json`, `data/release_features/<rel>.json`);
never from model memory. Every item is `sme_review: pending`. Item files live outside every ingestion root (no leakage into retrieval).

```json
{
  "id": "CHR-001",
  "domain": "core_hr | financials | scm_procurement | epm | security | config_implementation | releases_redwood | integrations_fdi",
  "type": "functional | technical | configuration | release_specific | security | negative",
  "question": "self-contained question a consultant could ask; no quotation of the source sentence",
  "release": "26B | 26C | 26D | null",
  "expected_facts": [
    {"fact": "one atomic statement in our own words",
     "match_any": ["lowercase term or short phrase that an answer stating this fact would contain", "synonym"],
     "source_file": "repo-relative path of the local source",
     "source_url": "the Oracle page URL recorded in that source (or null for the release register)",
     "quote": "verbatim contiguous text (10-40 words) copied from the source that supports the fact"}
  ],
  "forbidden_claims": ["phrase that would show an invented or wrong claim (e.g. a plausible but wrong object name)"],
  "expects_decline": false,
  "critical": false,
  "notes": "optional"
}
```

Rules
- 2-4 atomic expected_facts per item; each `quote` must be a contiguous substring of the cited local source (checked by `verify_items.py`, whitespace-normalised).
- `match_any` terms must be words/phrases that appear in the quote (so the deterministic scorer can fire).
- `negative` items: either a scenario where the correct answer is that something is NOT supported/permitted, with the quote stating it, or `expects_decline: true`
  (the local sources for that module do not state the asked detail; checked by absence of every `absent_terms` entry in the module's chapters; add `"absent_terms": [...]`).
- `critical: true` only for security and configuration-safety items where a wrong answer could cause harm.
- Do not copy a source sentence into the question. Do not include answers in the question.
- An item whose domain has no approved local source is written as `"status": "source_pending"` with no expected_facts and is not scored.
