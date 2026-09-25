"""
Deterministic evidence queries over the knowledge graph + test_execution_records
(Phase 4). Every function here is real SQL against real rows — no invented
score, no LLM. Follows the same bespoke-raw-SQL shape as
KnowledgeGraph.impact_propagation/get_module_coverage (core/knowledge_graph/
graph.py) rather than adding a generic query abstraction — there is no
existing generic filtered-query capability to build these against, and one
isn't warranted for a fixed, known set of evidence questions.

These are read-only functions consumed by core/evidence_engine.py; nothing
here writes to the graph or the execution tables.
"""
import json
import sqlite3
import time
from typing import List, Optional

from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.relations import Relation


def _conn():
    from core.database import DB_PATH
    c = sqlite3.connect(str(DB_PATH))
    c.row_factory = sqlite3.Row
    return c


def _rows_to_entities(rows) -> List[dict]:
    out = []
    for r in rows:
        d = dict(r)
        d["props"] = json.loads(d.pop("props_json") or "{}")
        out.append(d)
    return out


def find_test_cases_for_project(project_id: str) -> List[dict]:
    """Every TEST_CASE entity owned by exactly this project — NOT
    KnowledgeGraph.find_entities(project_id=...), which deliberately
    OR-includes every globally-scoped ("") entity for ANY project filter
    (graph.py) and so cannot be used to answer "how many test cases does
    this project actually have" (Phase 5's Test Repository / Command
    Center / Automation Dashboard all need exactly that)."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM kg_entities WHERE type=? AND project_id=?",
            (EntityType.TEST_CASE.value, project_id),
        ).fetchall()
        return _rows_to_entities(rows)
    finally:
        conn.close()


def find_requirements_without_tests(project_id: str) -> List[dict]:
    """REQUIREMENT entities with no incoming TESTS edge from any TEST_CASE."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT r.* FROM kg_entities r
            WHERE r.type=? AND r.project_id=?
              AND NOT EXISTS (
                  SELECT 1 FROM kg_edges e
                  JOIN kg_entities tc ON tc.id = e.from_id AND tc.type=?
                  WHERE e.to_id = r.id AND e.relation=?
              )
        """, (EntityType.REQUIREMENT.value, project_id, EntityType.TEST_CASE.value, Relation.TESTS.value)).fetchall()
        return _rows_to_entities(rows)
    finally:
        conn.close()


def find_tests_without_requirements(project_id: str) -> List[dict]:
    """TEST_CASE entities with no outgoing TESTS edge to a REQUIREMENT.
    A test case linked directly to a PROCESS (video-discovery producer) still
    counts here — this asks specifically about requirement traceability."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT tc.* FROM kg_entities tc
            WHERE tc.type=? AND tc.project_id=?
              AND NOT EXISTS (
                  SELECT 1 FROM kg_edges e
                  JOIN kg_entities req ON req.id = e.to_id AND req.type=?
                  WHERE e.from_id = tc.id AND e.relation=?
              )
        """, (EntityType.TEST_CASE.value, project_id, EntityType.REQUIREMENT.value, Relation.TESTS.value)).fetchall()
        return _rows_to_entities(rows)
    finally:
        conn.close()


def find_tests_never_executed(project_id: str) -> List[dict]:
    """TEST_CASE entities (any source) with zero rows in test_execution_records,
    matched by (job_id, tc_id) since that's the join key the manual/automated
    recording routes both already use — not the graph entity id."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT tc.* FROM kg_entities tc
            WHERE tc.type=? AND tc.project_id=?
              AND NOT EXISTS (
                  SELECT 1 FROM test_execution_records ter
                  WHERE ter.project_id = CAST(tc.project_id AS INTEGER)
                    AND ter.job_id = json_extract(tc.props_json, '$._meta.source_ref')
                    AND ter.tc_id = json_extract(tc.props_json, '$.tc_id')
              )
        """, (EntityType.TEST_CASE.value, project_id)).fetchall()
        return _rows_to_entities(rows)
    finally:
        conn.close()


def find_requirements_with_no_executed_tests(project_id: str) -> List[dict]:
    """REQUIREMENT entities whose linked test cases (via incoming TESTS) all
    have zero execution records — a requirement can have designed coverage
    but nothing has ever actually been run against it."""
    never_executed_ids = {e["id"] for e in find_tests_never_executed(project_id)}
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT r.id, r.name, r.props_json,
                   GROUP_CONCAT(e.from_id) AS tc_ids
            FROM kg_entities r
            JOIN kg_edges e ON e.to_id = r.id AND e.relation=?
            JOIN kg_entities tc ON tc.id = e.from_id AND tc.type=?
            WHERE r.type=? AND r.project_id=?
            GROUP BY r.id
        """, (Relation.TESTS.value, EntityType.TEST_CASE.value, EntityType.REQUIREMENT.value, project_id)).fetchall()
        result = []
        for r in rows:
            tc_ids = (r["tc_ids"] or "").split(",")
            if tc_ids and all(tid in never_executed_ids for tid in tc_ids if tid):
                d = dict(r)
                d["props"] = json.loads(d.pop("props_json") or "{}")
                d.pop("tc_ids")
                result.append(d)
        return result
    finally:
        conn.close()


def find_tests_with_only_failed_results(project_id: int) -> List[dict]:
    """(job_id, tc_id) pairs where every recorded execution (manual or
    automated) was a fail — never a single pass. project_id here is the
    integer copilot_projects id (test_execution_records' own type), matching
    that table's schema rather than the KG's string project_id."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT job_id, tc_id, tc_name, COUNT(*) AS attempts,
                   MAX(executed_at) AS last_attempt
            FROM test_execution_records
            WHERE project_id=?
            GROUP BY job_id, tc_id
            HAVING SUM(CASE WHEN result='pass' THEN 1 ELSE 0 END) = 0
               AND SUM(CASE WHEN result='fail' THEN 1 ELSE 0 END) > 0
        """, (project_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_regressed_tests(project_id: int) -> List[dict]:
    """(job_id, tc_id) pairs whose MOST RECENT execution failed but at least
    one EARLIER execution passed — a test that used to work and just broke,
    as distinct from find_tests_with_only_failed_results' much narrower
    "never once passed" case. Without this bucket a genuine regression from
    the latest run (passed before, failing now) fell through the attention
    queue entirely unless it happened to have zero passing history ever —
    the two buckets are mutually exclusive by construction (this one
    requires at least one pass; that one requires zero)."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT t1.job_id, t1.tc_id, t1.tc_name, MAX(t1.executed_at) AS last_attempt
            FROM test_execution_records t1
            WHERE t1.project_id=? AND t1.result='fail'
              AND t1.executed_at = (
                  SELECT MAX(t2.executed_at) FROM test_execution_records t2
                  WHERE t2.project_id=t1.project_id AND t2.job_id=t1.job_id AND t2.tc_id=t1.tc_id
              )
              AND EXISTS (
                  SELECT 1 FROM test_execution_records t3
                  WHERE t3.project_id=t1.project_id AND t3.job_id=t1.job_id AND t3.tc_id=t1.tc_id
                    AND t3.result='pass'
              )
            GROUP BY t1.job_id, t1.tc_id
        """, (project_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_stale_evidence(project_id: int, staleness_days: int = 90) -> List[dict]:
    """(job_id, tc_id) pairs whose most recent execution (any source) is
    older than staleness_days — designed and once-verified, but the evidence
    itself has aged past a real, explicit threshold."""
    cutoff = time.time() - (staleness_days * 86400)
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT job_id, tc_id, tc_name, MAX(executed_at) AS last_run
            FROM test_execution_records
            WHERE project_id=?
            GROUP BY job_id, tc_id
            HAVING MAX(executed_at) < ?
        """, (project_id, cutoff)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_manual_only_coverage(project_id: int) -> List[dict]:
    """(job_id, tc_id) pairs with at least one manual execution and zero
    automated ones."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT job_id, tc_id, tc_name, COUNT(*) AS manual_count
            FROM test_execution_records
            WHERE project_id=? AND source='manual'
            GROUP BY job_id, tc_id
            HAVING NOT EXISTS (
                SELECT 1 FROM test_execution_records auto
                WHERE auto.project_id = test_execution_records.project_id
                  AND auto.job_id = test_execution_records.job_id
                  AND auto.tc_id = test_execution_records.tc_id
                  AND auto.source = 'automated'
            )
        """, (project_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_automated_coverage(project_id: int) -> List[dict]:
    """(job_id, tc_id) pairs with at least one automated execution."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT job_id, tc_id, tc_name, COUNT(*) AS automated_count,
                   MAX(executed_at) AS last_automated_run
            FROM test_execution_records
            WHERE project_id=? AND source='automated'
            GROUP BY job_id, tc_id
        """, (project_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_release_impacted_without_evidence(project_id: str, release: str) -> List[dict]:
    """TEST_CASE entities reachable (via AFFECTED_BY, same traversal
    impact_propagation already uses) from a CHANGE entity in the given
    release, that have zero execution records — release exposure with no
    current evidence, the highest-value attention signal."""
    from core.knowledge_graph.graph import KnowledgeGraph
    kg = KnowledgeGraph()
    conn = _conn()
    try:
        change_rows = conn.execute("""
            SELECT id FROM kg_entities
            WHERE type=? AND json_extract(props_json, '$.release') = ?
        """, (EntityType.CHANGE.value, release)).fetchall()
    finally:
        conn.close()

    never_executed_ids = {e["id"] for e in find_tests_never_executed(project_id)}
    at_risk = []
    seen = set()
    for row in change_rows:
        tcs = kg.traverse(row["id"], Relation.AFFECTED_BY, direction="incoming",
                           depth=2, entity_type_filter=EntityType.TEST_CASE)
        for tc in tcs:
            if tc["id"] in never_executed_ids and tc["id"] not in seen:
                seen.add(tc["id"])
                at_risk.append(tc)
    return at_risk


def find_unverified_entities(project_id: str, entity_type: Optional[EntityType] = None) -> List[dict]:
    """Entities whose _meta.verified is not explicitly true — automated
    observations only, never manually confirmed (see graph.py::add_entity's
    docstring on how 'verified' is deliberately sticky once true)."""
    conn = _conn()
    try:
        q = """
            SELECT * FROM kg_entities
            WHERE project_id=?
              AND COALESCE(json_extract(props_json, '$._meta.verified'), 0) != 1
        """
        params: list = [project_id]
        if entity_type:
            q += " AND type=?"
            params.append(entity_type.value)
        rows = conn.execute(q, params).fetchall()
        return _rows_to_entities(rows)
    finally:
        conn.close()


def find_conflicting_observations(project_id: int) -> List[dict]:
    """(job_id, tc_id) pairs whose CURRENT manual and automated evidence
    disagree — compares each source's most recent result only, not "ever
    recorded a pass and ever recorded a fail across all of history." A test
    that failed once and has since passed on every later run (the normal
    shape of "issue found, then fixed" regression evidence) is not a live
    conflict — flagging it as one would mean any test that was ever broken
    and fixed stays permanently in the attention queue, which is neither
    real nor useful evidence."""
    conn = _conn()
    try:
        rows = conn.execute("""
            WITH latest_manual AS (
                SELECT job_id, tc_id, result,
                       ROW_NUMBER() OVER (PARTITION BY job_id, tc_id ORDER BY executed_at DESC) AS rn
                FROM test_execution_records WHERE project_id=? AND source='manual'
            ), latest_auto AS (
                SELECT job_id, tc_id, result, tc_name,
                       ROW_NUMBER() OVER (PARTITION BY job_id, tc_id ORDER BY executed_at DESC) AS rn
                FROM test_execution_records WHERE project_id=? AND source='automated'
            )
            SELECT a.job_id, a.tc_id, a.tc_name
            FROM (SELECT * FROM latest_manual WHERE rn=1) m
            JOIN (SELECT * FROM latest_auto WHERE rn=1) a ON m.job_id=a.job_id AND m.tc_id=a.tc_id
            WHERE m.result != a.result
        """, (project_id, project_id)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_processes_with_failed_children(project_id: str) -> List[dict]:
    """PROCESS entities whose execution_summary (written by
    execution_feedback.py) shows at least one fail — the process-level view
    of "something under this process is currently red"."""
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT * FROM kg_entities
            WHERE type=? AND project_id=?
              AND COALESCE(json_extract(props_json, '$.execution_summary.fail_count'), 0) > 0
        """, (EntityType.PROCESS.value, project_id)).fetchall()
        return _rows_to_entities(rows)
    finally:
        conn.close()
