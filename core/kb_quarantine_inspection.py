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


def list_quarantined_test_cases(module: Optional[str] = None, page: int = 1, page_size: int = 25,
                                visible_project_ids: Optional[list] = None) -> dict:
    """`visible_project_ids` (review fix, tenant isolation): None = unrestricted
    (platform admins). A list = the caller's visible projects; rows owned by a
    DIFFERENT project are then excluded. The route is open to org_admin, a
    tenant-level role, and used to page through EVERY tenant's quarantined test
    cases — names and source document filenames included. Rows with no owner
    (legacy / library content) stay visible, exactly as before."""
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
        if visible_project_ids is not None:
            ids = [str(p) for p in visible_project_ids if str(p).strip()]
            if ids:
                where += (" AND (kb_project_id IS NULL OR kb_project_id = '' OR kb_project_id IN ("
                          + ",".join("?" * len(ids)) + "))")
                params.extend(ids)
            else:
                where += " AND (kb_project_id IS NULL OR kb_project_id = '')"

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
