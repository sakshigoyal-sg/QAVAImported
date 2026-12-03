# KB deduplication and ingestion idempotency: closure (2026-12-01)

Status: closed except the maintenance step below. Decision: ADR-097 (identity), ADR-098 (freshness). ADR-096 (Oracle docs licence pause, no push) stays in effect.

## Done
- 4,453 exact-duplicate chapter files moved (not deleted) to `knowledge_base/_quarantine/oracle_docs_dedup_2026-12-01/`; manifest with sha256: `data/oracle_knowledge/kb_dedup_applied_manifest.json`; rollback `scripts/apply_kb_dedup_quarantine.py --rollback`.
- Ingester: identity (release, canonical URL), content hash, skip unchanged, update in place with full previous version archived in `knowledge_base/_history/oracle_docs/<kb_id>/`, `restore_version()`, atomic writes, failed writes not remembered as present. Tests: `tests/test_ingester_idempotency.py`, `tests/test_kb_dedup_quarantine.py`.

## What was and was not shown (keep these apart)
- Embedding retrieval on an isolated Chroma copy (real local model): hit@1 0.607 and hit@5 0.833 before and after. **No retrieval improvement is claimed** for the vector store; the index only held about 1,159 of the records.
- The lexical (BM25) simulation on the file-based corpus showed fewer duplicate result slots (3.89 to 0.12). It is a proxy for file-based text search, not embedding retrieval.
- Rollback exact (files and Chroma copy); live KB and primary Chroma unchanged during validation.

## Open items (not defects of this change)
1. **Held, planned maintenance**: 14 exact duplicates remain in `knowledge_base/oracle_docs/` because 26 live Chroma chunks reference them. Apply only with the app stopped, a verified backup of `chroma_db/`, then `scripts/validate_kb_dedup_chroma.py` reconciliation (remove or re-point the chunks), then move those 14 files. Not done; the primary vector store is not rebuilt.
2. **Existing integrity issue (not caused by this work)**: 5 records in the primary Chroma store have unreadable embeddings (`rel_26c_8bd6e4628f804312_0`, `_1`, `rel_26c_f0e73a9b49f9dbb4_1`, `rel_26c_8f9d85e69875c882_1`, `rel_26c_415c6bd5076669db_0`). Reported only; owner to decide repair (re-embed those chunks from their stored documents) in the same maintenance window.
3. The 82 same-URL content variants and 12 overlaps are held for review; never merged automatically.
4. Limitations of the ingester change: not run end-to-end (fetching is paused by ADR-096); the in-process existing-record index is built once per process (a second process writing concurrently could race); legacy random-id records are matched by URL and content hash, and keep their old ids; `_history/` grows with each changed chapter and has no retention rule yet.
5. Every oracle_docs record is the 26B edition and `unverified` for 26D (ADR-098); nothing refreshes it while ADR-096 holds.
