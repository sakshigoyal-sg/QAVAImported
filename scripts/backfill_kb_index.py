"""
One-time backfill: index every existing KB JSON entry's test cases into the
full-detail SQLite index (kb_tc_index), then rebuild the semantic vector
index over the Knowledge Graph so match-and-reuse can find them.

Run whenever KB JSON files are added outside the normal job pipeline
(e.g. after a manual seed script like scripts/seed_e2e_kb.py).

Usage: python3 scripts/backfill_kb_index.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.knowledge_base import KnowledgeBase
import core.database as db


def _normalize_tc(tc: dict) -> dict:
    """Ensure a top-level expected_result exists (index quality gate requires it).
    Manually-authored KB entries sometimes only nest expected_result per step."""
    if tc.get("expected_result") or tc.get("expected_final_outcome"):
        return tc
    steps = tc.get("steps", [])
    if isinstance(steps, list) and steps:
        last = steps[-1]
        if isinstance(last, dict) and last.get("expected_result"):
            tc = {**tc, "expected_result": last["expected_result"]}
    return tc


def backfill_tc_index():
    kb = KnowledgeBase()
    db.init_kb_index()
    already = db.get_indexed_entry_ids()
    entries = kb._load_all("test_generation")
    total_indexed = 0
    total_entries = 0
    for entry in entries:
        kb_id = entry.get("kb_id", "")
        if not kb_id or kb_id in already:
            continue
        meta = entry.get("meta", {})
        module = meta.get("module", "")
        release = meta.get("oracle_release", "")
        process_name = meta.get("process_name", "")
        filename = meta.get("source_filename", "")
        tcs = [_normalize_tc(tc) for tc in entry.get("test_cases", [])]
        # G1-1 Step 1: thread the KB entry's own tenant-scope fields through
        # to the index row instead of relying on index_test_cases_sync's
        # fail-closed default (quarantined) — an entry already marked
        # "resolved" by the legacy-quarantine migration (or a fresh save)
        # must re-index as resolved, not get silently re-quarantined by a
        # backfill run; an entry never migrated/stamped (no provenance_status
        # key at all) correctly inherits the quarantined default instead.
        count = db.index_test_cases_sync(
            kb_id, module, release, process_name, tcs, filename,
            project_id=entry.get("project_id"),
            scope_level=entry.get("scope_level", "project"),
            provenance_status=entry.get("provenance_status", "quarantined"),
        )
        if count:
            total_indexed += count
            total_entries += 1
            print(f"  Indexed {count} TCs from {module} ({kb_id[:8]})")
    print(f"\nBackfilled {total_indexed} test cases from {total_entries} KB entries into kb_tc_index")
    return total_indexed


def rebuild_semantic_index():
    from core.tc_semantic_index import reindex_kg_test_cases
    from core.database import DB_PATH
    count = reindex_kg_test_cases(str(DB_PATH))
    print(f"Rebuilt semantic vector index: {count} test cases embedded from the Knowledge Graph")
    return count


if __name__ == "__main__":
    print("Step 1: Backfilling kb_tc_index (full-detail SQLite index)...")
    backfill_tc_index()
    print("\nStep 2: Rebuilding semantic vector index over the Knowledge Graph...")
    rebuild_semantic_index()
    print("\nDone.")
