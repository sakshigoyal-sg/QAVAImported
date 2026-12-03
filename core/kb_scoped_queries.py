"""
Tenant-scoped lookups over the ``kb_tc_index`` table.

Why this module exists (review fix, tenant isolation + recall):

``core.database.search_test_cases_sync`` and ``get_full_tc_by_name_sync`` know
nothing about tenancy. Callers applied ``KnowledgeBase._row_in_scope`` to the
result *afterwards*, which is wrong in two ways:

  * ``get_full_tc_by_name_sync`` returns the NEWEST row with a given name from
    any tenant. Generic Oracle test-case names ("Create Standard Purchase
    Order") are produced by every tenant, so a caller's own semantic hit was
    routinely resolved to another tenant's newer row, rejected by the
    post-filter, and the match engine silently fell back to "generate".
  * ``search_test_cases_sync`` scores the newest 2,000 rows of the whole table
    and only then is the caller's scope applied, so other tenants' rows (and
    quarantined legacy rows) consume candidate slots before the caller sees
    any result.

Here the scope predicate is part of the SQL ``WHERE`` clause, i.e. it is applied
before ``ORDER BY ... LIMIT``. The eligibility filter and the design-reference
exclusion are the same fragments the unscoped functions use, so the three gates
(eligibility, design-reference exclusion, tenant scope) stay independent.

Two scope modes:

``STRICT``  exactly ``KnowledgeBase._row_in_scope``: quarantined rows are
            hidden, ``global``/``infobeans`` rows are visible, anything else
            must belong to ``project_id``. Used by the KB match engine.
``TENANT``  only blocks rows that belong to a DIFFERENT project; legacy rows
            with no owner stay visible exactly as before. Used by callers
            whose pre-existing behaviour intentionally draws on the shared
            starter library (Scenario-to-Flow) and that must not regress while
            still never receiving another tenant's content.

``search_test_cases`` mirrors the scoring of
``core.database.search_test_cases_sync``; ``tests/test_knowledge_review_fixes.py``
asserts the two return the same ranking on an unscoped corpus so they cannot
drift apart silently.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

import core.database as _db
from core.kb_eligibility import eligibility_sql_filter

logger = logging.getLogger(__name__)

STRICT = "strict"
TENANT = "tenant"

_STOP = {"the", "and", "for", "are", "that", "this", "with", "from", "have", "been",
         "will", "when", "then", "into", "onto", "upon"}

_CANDIDATE_WINDOW = 2000   # same window search_test_cases_sync scores


def scope_clause(project_id: Optional[object], mode: str = STRICT) -> Tuple[str, list]:
    """(sql_fragment, params) for the tenant predicate. The fragment starts
    with ' AND ' and is appended to an existing WHERE clause."""
    pid = str(project_id).strip() if project_id not in (None, "") else ""
    if mode == TENANT:
        if pid:
            return " AND (kb_project_id IS NULL OR kb_project_id = '' OR kb_project_id = ?)", [pid]
        return " AND (kb_project_id IS NULL OR kb_project_id = '')", []
    # STRICT — mirrors KnowledgeBase._row_in_scope
    base = " AND kb_provenance_status <> 'quarantined'"
    if pid:
        return base + " AND (kb_scope_level IN ('global','infobeans') OR kb_project_id = ?)", [pid]
    return base + " AND kb_scope_level IN ('global','infobeans')", []


def get_full_tc_by_name(tc_name: str, module: str = "",
                        project_id: Optional[object] = None,
                        mode: str = STRICT) -> Optional[dict]:
    """Scope-aware sibling of ``core.database.get_full_tc_by_name_sync``:
    the newest row named ``tc_name`` that the caller may see. Module-qualified
    first (when given), then any module — the same order as the original."""
    if not tc_name:
        return None
    elig, elig_params = eligibility_sql_filter()
    scope, scope_params = scope_clause(project_id, mode)
    conn = _db._kb_sync_conn()
    try:
        if module:
            row = conn.execute(
                f"SELECT * FROM kb_tc_index WHERE tc_name=? AND module=?{elig}{_db._DESIGN_REF_EXCLUSION}{scope} "
                f"ORDER BY created_at DESC LIMIT 1",
                [tc_name, module] + elig_params + scope_params,
            ).fetchone()
            if row:
                return dict(row)
        row = conn.execute(
            f"SELECT * FROM kb_tc_index WHERE tc_name=?{elig}{_db._DESIGN_REF_EXCLUSION}{scope} "
            f"ORDER BY created_at DESC LIMIT 1",
            [tc_name] + elig_params + scope_params,
        ).fetchone()
        return dict(row) if row else None
    except Exception as e:
        logger.debug("get_full_tc_by_name (scoped) failed: %s", e)
        return None
    finally:
        conn.close()


def search_test_cases(query_text: str, module: str = "", limit: int = 10,
                      project_id: Optional[object] = None,
                      mode: str = STRICT) -> List[dict]:
    """Scope-aware sibling of ``core.database.search_test_cases_sync`` (same
    word-overlap scoring, same widen-to-all-modules fallback when a module has
    fewer than 5 visible rows)."""
    if not query_text or not query_text.strip():
        return []
    words = {w.lower().strip('.,;:()"\' ') for w in query_text.split()
             if len(w.strip('.,;:()"\' ')) > 3 and w.lower() not in _STOP}
    if not words:
        return []

    elig, elig_params = eligibility_sql_filter()
    scope, scope_params = scope_clause(project_id, mode)
    tail = f"{elig}{_db._DESIGN_REF_EXCLUSION}{scope}"
    params_tail = elig_params + scope_params

    conn = _db._kb_sync_conn()
    try:
        rows = []
        if module and module not in ("AUTO", "All", "Other", ""):
            rows = conn.execute(
                f"SELECT * FROM kb_tc_index WHERE module=?{tail} "
                f"ORDER BY created_at DESC LIMIT {_CANDIDATE_WINDOW}",
                [module] + params_tail,
            ).fetchall()
        if len(rows) < 5:
            rows = conn.execute(
                f"SELECT * FROM kb_tc_index WHERE 1=1{tail} "
                f"ORDER BY created_at DESC LIMIT {_CANDIDATE_WINDOW}",
                params_tail,
            ).fetchall()
    except Exception as e:
        logger.warning("KB index search (scoped) failed: %s", e)
        return []
    finally:
        conn.close()

    scored = []
    for r in rows:
        tc_name_l = (r["tc_name"] or "").lower()
        proc_l = (r["process_name"] or "").lower()
        blob_l = (r["search_blob"] or "").lower()
        score = 0
        for w in words:
            if w in tc_name_l:
                score += 4
            elif w in proc_l:
                score += 3
            elif w in blob_l:
                score += 1
        if score > 0:
            scored.append((score, dict(r)))
    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:limit]]


def scope_clause_for_projects(project_ids: Optional[object]) -> Tuple[str, list]:
    """STRICT predicate for a caller who may see SEVERAL projects (VAPT-006).

    ``project_ids`` follows ``core.scope_context.visible_project_ids``: ``None``
    = unrestricted (privileged caller) — still never quarantined rows; a list
    (possibly empty) = only ``global``/``infobeans`` rows plus rows owned by one
    of those projects. Same rule as ``KnowledgeBase._entry_visible_to``."""
    base = " AND kb_provenance_status <> 'quarantined'"
    if project_ids is None:
        return base, []
    pids = sorted({str(p).strip() for p in project_ids if str(p).strip()})
    if not pids:
        return base + " AND kb_scope_level IN ('global','infobeans')", []
    marks = ",".join("?" * len(pids))
    return base + f" AND (kb_scope_level IN ('global','infobeans') OR kb_project_id IN ({marks}))", pids


def find_tests_by_feature_tags(module: str, feature_ids: list, limit: int = 20,
                               project_ids: Optional[object] = ()) -> List[dict]:
    """Scope-aware sibling of ``core.database.find_tests_by_feature_tags_sync``
    (VAPT-006): same tag match, eligibility filter and design-reference
    exclusion, plus :func:`scope_clause_for_projects` in the SQL ``WHERE``.
    The default ``project_ids=()`` fails closed to shared (global/infobeans)
    rows only; pass ``None`` explicitly for a privileged caller."""
    feature_ids = [f for f in (feature_ids or []) if f]
    if not feature_ids:
        return []
    elig, elig_params = eligibility_sql_filter()
    scope, scope_params = scope_clause_for_projects(project_ids)
    conn = _db._kb_sync_conn()
    try:
        clauses = " OR ".join(["feature_tags LIKE ?"] * len(feature_ids))
        params = [f'%"{fid}"%' for fid in feature_ids] + elig_params + scope_params
        query = f"SELECT * FROM kb_tc_index WHERE ({clauses}){elig}{_db._DESIGN_REF_EXCLUSION}{scope}"
        if module and module not in ("AUTO", "All", "Other", ""):
            query += " AND module=?"
            params.append(module)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(query, params).fetchall()]
    except Exception as e:
        logger.debug("find_tests_by_feature_tags (scoped) failed: %s", e)
        return []
    finally:
        conn.close()
