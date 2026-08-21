"""
Wave 3 Packet 1A (ADR-076) — dedicated, read-only quarantine inspection.

Structurally separate from core/database.py's production retrieval
functions (search_test_cases_sync / get_full_tc_by_name_sync /
find_tests_by_feature_tags_sync) — this module is imported ONLY by the
admin route in app.py, never by generation, Scenario-to-Flow, or Flow
Builder code. Unlike production retrieval (WHERE eligibility_status =
'ELIGIBLE', an explicit allow-list), this query is a broad governance view:
it surfaces PENDING_REVIEW, QUARANTINED, and any null/unrecognized value.
"""
import sqlite3
from typing import Optional

from core.repository import DatabaseDomain, router as _repo

MAX_PAGE_SIZE = 100


def list_quarantined_test_cases(module: Optional[str] = None, page: int = 1, page_size: int = 25) -> dict:
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    offset = (page - 1) * page_size

    conn = _repo.connection_sync(DatabaseDomain.KNOWLEDGE)
    conn.row_factory = sqlite3.Row
    try:
        # Design-reference rows (core/kb_design_references.py) are
        # deliberately excluded here — quarantine means rejected/unsafe
        # content, while design references are intentionally retained,
        # source-grounded reference material with their own dedicated
        # admin surface (list_design_references_admin /
        # GET /api/admin/kb/design-references). Every other PENDING_REVIEW
        # or QUARANTINED row's visibility here is unchanged.
        where = ("WHERE (eligibility_status IS NULL OR eligibility_status <> 'ELIGIBLE') "
                 "AND (content_class IS NULL OR content_class <> 'DESIGN_REFERENCE')")
        params = []
        if module:
            where += " AND module=?"
            params.append(module)

        total = conn.execute(f"SELECT COUNT(*) c FROM kb_tc_index {where}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT id, kb_entry_id, module, release, tc_name, tc_type, "
            f"eligibility_status, eligibility_reason, eligibility_synced_at, "
            f"source_filename, created_at "
            f"FROM kb_tc_index {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params + [page_size, offset],
        ).fetchall()
    finally:
        conn.close()

    items = [dict(r) for r in rows]
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": offset + len(items) < total,
    }
