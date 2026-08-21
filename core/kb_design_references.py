"""
OTM 500-Case Source-Grounded Design Library — dedicated design-reference
repository. Deliberately SEPARATE from:

  - core/database.py's three canonical gated retrieval functions
    (search_test_cases_sync / get_full_tc_by_name_sync /
    find_tests_by_feature_tags_sync) and core/kb_eligibility.py's
    eligibility_sql_filter() — none of those are touched by this module.
    Normal retrieval, test generation reuse, Scenario-to-Flow, Flow
    Builder, and client-ready exports are completely unaffected: every
    design-reference row is eligibility_status='PENDING_REVIEW', so it is
    already excluded from all of them by the existing fail-closed filter,
    with zero code changes to those call sites.
  - core/kb_quarantine_inspection.py — quarantine means rejected/unsafe
    content; these rows are intentionally retained references, so they get
    their own dedicated, read-only admin surface instead.

The ONLY way this content is ever returned is:
  1. core/kb_quarantine_inspection.py's existing admin route (unchanged) —
     picks these rows up incidentally since they're PENDING_REVIEW, same as
     any other unreviewed content.
  2. list_design_references_admin() — a dedicated admin "Design References"
     browse view (app.py: GET /api/admin/kb/design-references).
  3. search_design_references() — called ONLY from the dedicated,
     project-ownership-checked KB-search route
     (GET /api/copilot/projects/{project_id}/kb/design-references), which
     always attaches the required warning text.
"""
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Optional

from core.repository import DatabaseDomain, router as _repo

KB_DIR = Path(__file__).parent.parent / "knowledge_base"
SUBDIR_DR = KB_DIR / "design_references"

WARNING_TEXT = "Oracle-doc-grounded design case — not executed or validated in a live OTM environment."

MAX_PAGE_SIZE = 100


def _conn():
    c = _repo.connection_sync(DatabaseDomain.KNOWLEDGE)
    c.row_factory = sqlite3.Row
    return c


def ensure_dirs() -> None:
    SUBDIR_DR.mkdir(parents=True, exist_ok=True)


# ── Source document identity / idempotency ───────────────────────────────

def compute_document_hash(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_ingestion_status(source_hash: str) -> Optional[dict]:
    """Returns the completed ingestion run for this exact document hash, if
    one exists — the idempotency check. Re-running ingest_document() with
    the same file must be a no-op, never a second set of 500 rows."""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM kb_design_reference_ingestions WHERE source_hash=? AND status='completed'",
            (source_hash,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_ingestion_run_by_hash(source_hash: str) -> Optional[dict]:
    """Returns the ingestion ledger row for this hash regardless of status —
    used for diagnostics/recovery (e.g. distinguishing 'completed elsewhere'
    from 'stuck in_progress from a crashed prior attempt')."""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM kb_design_reference_ingestions WHERE source_hash=? "
            "ORDER BY id DESC LIMIT 1",
            (source_hash,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def reserve_ingestion_run(run_id: str, source_filename: str, source_hash: str,
                           source_version: str, supersedes: str) -> bool:
    """Concurrent-apply guard. Inserts a status='in_progress' ledger row
    BEFORE any kb_tc_index writes happen. kb_design_reference_ingestions.
    source_hash carries a UNIQUE index (core/database.py::init_kb_index) —
    if a row for this hash already exists (in_progress OR completed, from
    this run or a concurrent one), this INSERT raises sqlite3.IntegrityError,
    which is caught here and turned into a `False` return rather than
    propagating. The caller MUST NOT write any kb_tc_index rows unless this
    returns True, so at most one process ever gets past this point for a
    given document hash — the loser exits cleanly with zero writes, never a
    duplicate set of 500 rows."""
    import sqlite3 as _sqlite3
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO kb_design_reference_ingestions "
            "(run_id, source_filename, source_hash, source_version, supersedes, status) "
            "VALUES (?,?,?,?,?,'in_progress')",
            (run_id, source_filename, source_hash, source_version, supersedes),
        )
        conn.commit()
        return True
    except _sqlite3.IntegrityError:
        conn.rollback()
        return False
    finally:
        conn.close()


def record_ingestion_run(run_id: str, source_filename: str, source_hash: str, source_version: str,
                          supersedes: str, scenario_count: int, case_count: int, step_count: int) -> None:
    """Legacy single-step convenience wrapper (reserve + immediately
    finalize as 'completed') — kept for tests/direct-use that don't need
    the two-phase concurrent-apply guard. The real ingestion script
    (scripts/ingest_otm_design_reference_library.py) uses
    reserve_ingestion_run() before writing data and finalize_ingestion_run()
    only after every row/file succeeds, so a mid-ingestion crash can be
    detected (status stays 'in_progress') and rolled back."""
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO kb_design_reference_ingestions "
            "(run_id, source_filename, source_hash, source_version, supersedes, "
            " scenario_count, case_count, step_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,'completed')",
            (run_id, source_filename, source_hash, source_version, supersedes,
             scenario_count, case_count, step_count),
        )
        conn.commit()
    finally:
        conn.close()


def finalize_ingestion_run(run_id: str, scenario_count: int, case_count: int, step_count: int) -> None:
    """Marks a reserved run 'completed' once all 500 kb_tc_index rows and
    domain KB JSON files have been written successfully. Only a run in this
    'completed' state satisfies get_ingestion_status()'s idempotency check."""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE kb_design_reference_ingestions "
            "SET status='completed', scenario_count=?, case_count=?, step_count=? "
            "WHERE run_id=?",
            (scenario_count, case_count, step_count, run_id),
        )
        conn.commit()
    finally:
        conn.close()


def inspect_ingestion_run(run_id: str) -> Optional[dict]:
    """Operator-facing crash-recovery inspection for one run — answers 'what
    state is this run actually in, and how much partial data does it have?'
    without guessing. Used to decide between resuming (re-running --apply,
    which is safe because reserve_ingestion_run() only blocks a DIFFERENT
    run from claiming the same hash — the crashed run's own retry path is
    rollback + fresh reserve, since there is no partial-resume write path)
    and rolling back (rollback_ingestion_run(run_id))."""
    conn = _conn()
    try:
        ledger_row = conn.execute(
            "SELECT * FROM kb_design_reference_ingestions WHERE run_id=?", (run_id,)
        ).fetchone()
        if not ledger_row:
            return None
        ledger = dict(ledger_row)
        rows_written = conn.execute(
            "SELECT COUNT(*) c FROM kb_tc_index WHERE ingestion_run_id=? AND content_class='DESIGN_REFERENCE'",
            (run_id,),
        ).fetchone()["c"]
    finally:
        conn.close()

    files_written = 0
    if SUBDIR_DR.exists():
        for f in SUBDIR_DR.glob("*.json"):
            try:
                entry = json.loads(f.read_text())
            except Exception:
                continue
            if entry.get("meta", {}).get("ingestion_run_id") == run_id:
                files_written += 1

    return {
        "run_id": run_id,
        "status": ledger["status"],
        "source_hash": ledger["source_hash"],
        "source_filename": ledger["source_filename"],
        "ingested_at": ledger["ingested_at"],
        "expected_case_count": ledger.get("case_count"),
        "kb_tc_index_rows_written": rows_written,
        "kb_json_files_written": files_written,
        "is_partial": ledger["status"] == "in_progress",
        "recommended_action": (
            "rollback_ingestion_run() then retry --apply — no partial-resume "
            "path exists, resuming in place is unsafe"
            if ledger["status"] == "in_progress" else
            "none — run completed normally"
        ),
    }


def list_incomplete_ingestion_runs() -> list:
    """All ledger rows still status='in_progress' — a crashed/interrupted
    process left these behind (a normal run always ends in finalize_ingestion_run()
    setting status='completed', or the caller's except-block calling
    rollback_ingestion_run() which deletes the row entirely). Surfaced for
    an operator to inspect_ingestion_run() each one and decide whether to
    roll it back."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT run_id FROM kb_design_reference_ingestions WHERE status='in_progress' "
            "ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [inspect_ingestion_run(r["run_id"]) for r in rows]


def rollback_ingestion_run(run_id: str) -> dict:
    """Failure-recovery path: deletes every kb_tc_index row and domain KB
    JSON file written under this run_id, then deletes the ledger row
    entirely (freeing the source_hash so a retry's reserve_ingestion_run()
    can succeed). Used both for cleaning up a genuinely failed/interrupted
    --apply and as the explicit rollback path for an already-completed
    ingestion the operator wants reverted."""
    conn = _conn()
    try:
        rows_deleted = conn.execute(
            "DELETE FROM kb_tc_index WHERE ingestion_run_id=? AND content_class='DESIGN_REFERENCE'",
            (run_id,),
        ).rowcount
        conn.commit()
        ledger_row = conn.execute(
            "SELECT * FROM kb_design_reference_ingestions WHERE run_id=?", (run_id,)
        ).fetchone()
        conn.execute("DELETE FROM kb_design_reference_ingestions WHERE run_id=?", (run_id,))
        conn.commit()
    finally:
        conn.close()

    files_deleted = 0
    if SUBDIR_DR.exists():
        for f in SUBDIR_DR.glob("*.json"):
            try:
                entry = json.loads(f.read_text())
            except Exception:
                continue
            if entry.get("meta", {}).get("ingestion_run_id") == run_id:
                f.unlink()
                files_deleted += 1

    return {
        "run_id": run_id,
        "kb_tc_index_rows_deleted": rows_deleted,
        "kb_json_files_deleted": files_deleted,
        "ledger_row_existed": bool(ledger_row),
    }


# ── Indexing (dedicated write path — never touches index_test_cases_sync) ─

def index_design_reference_case(kb_entry_id: str, module: str, release: str, process_name: str,
                                 tc: dict, source_filename: str, run_id: str, source_hash: str,
                                 source_version: str, ingestion_timestamp: str) -> int:
    """Insert one design-reference row directly into kb_tc_index. Separate
    from core/database.py::index_test_cases_sync() by design — the general
    indexing path every other feature relies on is never touched by this
    content class."""
    import time as _time
    steps = tc.get("steps", [])
    steps_text = " | ".join(
        f"{s.get('action', '')} → {s.get('expected_result', '')}" for s in steps if isinstance(s, dict)
    )
    search_blob = " ".join(filter(None, [
        tc.get("tc_name", ""), process_name, steps_text, module,
    ])).lower()

    conn = _conn()
    try:
        conn.execute("""
            INSERT INTO kb_tc_index
            (kb_entry_id, module, release, process_name, tc_name, tc_type, priority,
             preconditions, steps_text, expected_result, test_data_raw, source_filename,
             search_blob, created_at, feature_tags, business_context_values, execution_system,
             eligibility_status, eligibility_reason,
             content_class, maturity, verification_level, source_grounding, ui_profile,
             automation_ready, environment_verified, oracle_source_refs,
             related_verified_case_id, similarity_score, overlap_classification,
             scenario_id, case_id, source_document_hash, source_document_version,
             ingestion_run_id, ingestion_timestamp)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            kb_entry_id, module, release, process_name,
            tc.get("tc_name", ""), tc.get("test_type", ""), tc.get("priority", ""),
            tc.get("preconditions", ""), steps_text, tc.get("expected_result", ""), "",
            source_filename, search_blob, _time.time(),
            json.dumps([]), json.dumps([]), "",
            "PENDING_REVIEW", "design_reference_not_reviewed",
            "DESIGN_REFERENCE", tc.get("maturity", ""), tc.get("verification_level", ""),
            tc.get("source_grounding", ""), tc.get("ui_profile", ""),
            1 if tc.get("automation_ready") else 0, 1 if tc.get("environment_verified") else 0,
            json.dumps(tc.get("oracle_source_refs", [])),
            tc.get("related_verified_case_id"), tc.get("similarity_score"), tc.get("overlap_classification"),
            tc.get("scenario_id"), tc.get("case_id"), source_hash, source_version,
            run_id, ingestion_timestamp,
        ))
        conn.commit()
        return conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
    finally:
        conn.close()


# ── Explicit, opt-in retrieval (never the default path) ──────────────────

def search_design_references(query_text: str = "", module: Optional[str] = None,
                              page: int = 1, page_size: int = 25,
                              include_overlapping: bool = False) -> dict:
    """The ONLY function that returns design-reference content to an
    interactive search caller. Always attaches WARNING_TEXT to every item.
    include_overlapping=False (default) suppresses rows whose
    overlap_classification='OVERLAPS_VERIFIED_CASE' — a near-duplicate of
    an already-verified case shouldn't clutter a normal search unless
    explicitly asked for."""
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    offset = (page - 1) * page_size

    where = ["content_class = 'DESIGN_REFERENCE'"]
    params: list = []
    if module:
        where.append("module = ?")
        params.append(module)
    if not include_overlapping:
        where.append("(overlap_classification IS NULL OR overlap_classification <> 'OVERLAPS_VERIFIED_CASE')")
    if query_text and query_text.strip():
        where.append("(tc_name LIKE ? OR search_blob LIKE ?)")
        like = f"%{query_text.strip()}%"
        params += [like, like]

    where_sql = " AND ".join(where)
    conn = _conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) c FROM kb_tc_index WHERE {where_sql}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT * FROM kb_tc_index WHERE {where_sql} ORDER BY scenario_id, case_id LIMIT ? OFFSET ?",
            params + [page_size, offset],
        ).fetchall()
    finally:
        conn.close()

    items = []
    for r in rows:
        d = dict(r)
        d["warning"] = WARNING_TEXT
        try:
            d["oracle_source_refs"] = json.loads(d.get("oracle_source_refs") or "[]")
        except Exception:
            d["oracle_source_refs"] = []
        items.append(d)
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "has_more": offset + len(items) < total}


# ── Dedicated admin browse view (distinct from quarantine inspection) ────

def list_design_references_admin(module: Optional[str] = None, page: int = 1, page_size: int = 25) -> dict:
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    offset = (page - 1) * page_size
    where = ["content_class = 'DESIGN_REFERENCE'"]
    params: list = []
    if module:
        where.append("module = ?")
        params.append(module)
    where_sql = " AND ".join(where)
    conn = _conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) c FROM kb_tc_index WHERE {where_sql}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT id, kb_entry_id, module, tc_name, scenario_id, case_id, maturity, "
            f"verification_level, source_grounding, overlap_classification, related_verified_case_id, "
            f"similarity_score, source_filename, source_document_hash, ingestion_run_id, created_at "
            f"FROM kb_tc_index WHERE {where_sql} ORDER BY scenario_id, case_id LIMIT ? OFFSET ?",
            params + [page_size, offset],
        ).fetchall()
    finally:
        conn.close()
    return {"items": [dict(r) for r in rows], "total": total, "page": page, "page_size": page_size,
            "has_more": offset + len(rows) < total}


def get_ingested_case_count(source_hash: Optional[str] = None) -> int:
    conn = _conn()
    try:
        if source_hash:
            row = conn.execute(
                "SELECT COUNT(*) c FROM kb_tc_index WHERE content_class='DESIGN_REFERENCE' "
                "AND source_document_hash=?", (source_hash,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) c FROM kb_tc_index WHERE content_class='DESIGN_REFERENCE'"
            ).fetchone()
        return row["c"]
    finally:
        conn.close()
