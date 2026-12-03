# Chroma repair and rollback runbook (prepared 2026-12-02; NOT executed against the live store)

Defect: 5 records in `global_oracle_knowledge` (26C readiness, Finance) have intact text and metadata but an unreadable embedding vector, so vector search cannot find them (`data/oracle_knowledge/chroma_integrity_classification.json`). Repair on an isolated copy (re-embed the stored text with the local 384-dim model, update, confirm readable and retrievable) already succeeded. The live store was never opened.

The live store is changed by **directory swap**, not by running a repair script against it, so rollback is one rename. Needs the owner's approval and a short app stop. Do not run while another process holds the store.

## Procedure
1. **Approval and window.** Owner approves; stop the app (`ps aux | grep app.py`; the watchdog in `start_server.sh` supervises it, so stop the watchdog first, do not fight it).
2. **Backup (never deleted):** `cp -Rp chroma_db chroma_db.backup-$(date +%Y%m%d-%H%M%S)`; record `shasum -a 256 chroma_db/chroma.sqlite3` before and after the copy; they must match.
3. **Repair a fresh copy of the backup:** `cp -Rp chroma_db.backup-<ts> /tmp/chroma_repair_candidate && python3 scripts/classify_chroma_integrity.py --copy /tmp/chroma_repair_candidate --repair`. Expected: exactly the same 5 ids as the classification file, all readable and retrievable by their own text afterwards. Any other failing id, or a different count, stops the procedure.
4. **Verify the candidate:** collection counts equal the live counts (global_oracle_knowledge 7,212, kg_test_cases 4,503, global_oracle_redwood 75, client_1528 6); run `CHROMA_PERSIST_DIR=/tmp/chroma_repair_candidate python3 evaluation/oracle_benchmark/retrieval_eval.py --out /tmp/retr_after.json` and compare with the pre-repair dev result: the repair must not lower any context-hit figure.
5. **Swap:** `mv chroma_db chroma_db.pre-repair-<ts> && mv /tmp/chroma_repair_candidate chroma_db`; start the app; check `/health` and one Copilot retrieval for a Finance 26C readiness topic.
6. **Rollback (if anything is off):** stop the app; `mv chroma_db chroma_db.failed-<ts> && mv chroma_db.pre-repair-<ts> chroma_db`; start the app. Keep the failed directory for diagnosis.
7. **Record** the date, the backup path and checksums in `docs/DECISIONS.md`. Delete nothing.

## Not part of this procedure
The 26 chunk references to held duplicates (`kb_dedup_chroma_validation.json`) are a separate, approved reconciliation. Held-corpus evaluation stays isolated until rights are clarified (ADR-100).
