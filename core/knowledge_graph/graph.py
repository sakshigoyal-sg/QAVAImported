"""
KnowledgeGraph — entity-relationship traversal layer for the Oracle AI Platform.

Entities (nodes) and edges are stored in kg_entities / kg_edges tables
(created in Phase 0 DB migration). ChromaDB remains the semantic search
layer — the graph adds structural traversal on top.

Usage:
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation

    kg = KnowledgeGraph()

    # Add a module entity
    mod_id = kg.add_entity(EntityType.MODULE, "General Ledger", {"pillar": "Financials"})

    # Add a change entity and link it to the module
    chg_id = kg.add_entity(EntityType.CHANGE, "Journal Line Approval Enhancement",
                            {"severity": "High", "release": "26B"})
    kg.add_edge(chg_id, mod_id, Relation.BELONGS_TO)

    # Traverse: find all entities affected by a change
    affected = kg.traverse(chg_id, Relation.AFFECTED_BY, direction="incoming", depth=2)

    # Impact propagation: what's affected if GL changes?
    at_risk = kg.impact_propagation("26B", "General Ledger")
"""
import hashlib
from contextlib import contextmanager
import json
import logging
import re
import sqlite3
import time
import uuid
from typing import List, Optional

from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.relations import Relation

logger = logging.getLogger(__name__)

# A project-scope value that can never be a real project id (real ids are
# numeric strings). Passed as `project_id=` to traverse()/find_entities() it
# means "no project context at all": only GOVERNED_GLOBAL reference data and
# global edges qualify, nothing project-owned. Lets a caller that has no
# verified project (e.g. knowledge_service.get_context, which no feature
# passes a project to yet) stay fail-closed instead of falling back to
# traverse()'s legacy unscoped project_id="" behaviour.
GLOBAL_ONLY_SCOPE = "__governed_global_only__"

# Frontier chunk size for the level-batched BFS in traverse(); stays well
# under SQLite's historical 999 bound-variable limit.
_BFS_CHUNK = 400


class KGWriteError(RuntimeError):
    """Raised by add_entity()/add_edge() when the write genuinely does not
    persist — e.g. SQLite lock contention that outlasts _execute_write()'s
    retries. Never raised for the ordinary upsert-merge path (a conflicting
    id/edge is handled by SQL's ON CONFLICT, not an exception branch), so
    every raise here is a real failure a caller must account for — either by
    propagating it (a caller that needs the write to have happened) or by
    catching it locally and continuing (a best-effort batch producer that can
    tolerate one entity in a batch failing). See docs/architecture/
    knowledge-graph.md's "Atomic upsert" section."""


def _conn():
    from core.database import DB_PATH
    # timeout=10.0 (Python's sqlite3 default is 5.0): this connection is a
    # SYNC sqlite3 connection sharing data/portal.db with the rest of the
    # codebase's ASYNC aiosqlite connections. Under real concurrent write
    # load (confirmed by tests/test_webhook_security.py's concurrent-
    # duplicate-delivery test) SQLite's file lock can outlast the default
    # busy_timeout — more headroom here reduces, but does not eliminate, how
    # often that surfaces as "database is locked". This IS a blocking wait
    # (sqlite3's timeout param maps straight to sqlite3_busy_timeout, which
    # blocks the calling thread) — since add_entity()/add_edge() are called
    # synchronously from an async route handler (app.py::execution_webhook),
    # that wait stalls the whole event loop for its duration, not just this
    # request. That's a pre-existing characteristic of mixing a sync
    # connection into async code (see docs/DECISIONS.md ADR-047's "honestly
    # unsolved" item iii — architectural, not solved here), not something
    # introduced by raising the timeout; deliberately NOT adding a second,
    # manual retry-with-sleep layer on top of it (that would only add more
    # blocking time for no real benefit — if 10s of SQLite's own internal
    # busy-retry already failed, the lock is not about to clear in the next
    # few milliseconds).
    c = sqlite3.connect(str(DB_PATH), timeout=10.0)
    c.row_factory = sqlite3.Row
    return c


def _execute_write(conn, sql: str, params: tuple, *, commit: bool = True) -> None:
    """Thin execute+commit wrapper — exists so add_entity()/add_edge() share
    one call shape, not because it retries (it doesn't; see _conn()'s
    docstring for why not)."""
    conn.execute(sql, params)
    if commit:
        conn.commit()


# Entity types that are shared Oracle reference data rather than any one
# tenant's work product — visible to every signed-in user even when the view
# is scoped to their own projects (see KnowledgeGraph(visible_project_ids=)).
_REFERENCE_ENTITY_TYPES = ("module", "process", "release", "change", "ai_agent",
                           "integration", "pillar")


def _scoped_read_conn(visible_project_ids):
    """A read-only connection whose unqualified `kg_entities` / `kg_edges`
    resolve to TEMP views filtered to what one tenant may see: entities
    owned by one of `visible_project_ids`, plus global (project_id='')
    reference entities. Tenant work product with no project (legacy KB-seeded
    test cases, KB entries, scenarios, unowned runs) is excluded. SQLite
    resolves unqualified names to the temp schema first, so every existing
    read query works unchanged against the filtered data."""
    c = _conn()
    ids = [str(p) for p in visible_project_ids if str(p).strip()]
    in_list = ",".join("?" * len(ids)) or "NULL"
    ref_list = ",".join("?" * len(_REFERENCE_ENTITY_TYPES))
    # Views can't take bound parameters, so materialize the visible id set
    # into a temp table first, then define the views over it.
    c.execute("CREATE TEMP TABLE _kg_visible AS SELECT id FROM main.kg_entities "
              f"WHERE project_id IN ({in_list}) "
              f"OR (project_id='' AND type IN ({ref_list}))",
              (*ids, *_REFERENCE_ENTITY_TYPES))
    c.execute("CREATE INDEX temp._kg_visible_id ON _kg_visible(id)")
    c.execute("CREATE TEMP VIEW kg_entities AS SELECT * FROM main.kg_entities "
              "WHERE id IN (SELECT id FROM temp._kg_visible)")
    c.execute("CREATE TEMP VIEW kg_edges AS SELECT * FROM main.kg_edges "
              "WHERE from_id IN (SELECT id FROM temp._kg_visible) "
              "AND to_id IN (SELECT id FROM temp._kg_visible)")
    return c


class KnowledgeGraph:

    def __init__(self, visible_project_ids=None, scope_pillars=None, *, transaction: Optional[sqlite3.Connection] = None):
        """visible_project_ids=None (the default) is the full, unscoped graph,
        unchanged for every existing caller. A list scopes find_entities(),
        get_module_coverage() and get_stats() to that tenant's projects plus
        shared reference entities — used by the /api/knowledge-graph/* routes
        for non-admin users. A caller may bind an active, unscoped SQLite
        transaction for producer entity/edge writes, entity lookups and
        owned-entity removal. That caller owns commit, rollback and close.
        """
        if transaction is not None and (visible_project_ids is not None or not transaction.in_transaction):
            raise ValueError("Graph transaction must be active and unscoped")
        self._transaction = transaction
        self._visible_project_ids = (None if visible_project_ids is None
                                     else list(visible_project_ids))
        # Pillars the visible projects are in scope for (e.g. HCM, Financials). None = no restriction.
        self._scope_pillars = list(scope_pillars) if scope_pillars else None

    # A tenant's view lists the modules of the pillars its projects are in scope for (all of them: an untested
    # module is a gap), or, when the scope is unknown, only the modules its own test cases belong to. Modules
    # are shared reference entities, so without this a client sees every module any project ever created.
    _HAS_TESTS = ("EXISTS (SELECT 1 FROM kg_edges re JOIN kg_entities rt ON rt.id=re.from_id AND rt.type='test_case' "
                  "WHERE re.to_id=m.id AND re.relation IN ('TESTS','belongs_to','BELONGS_TO'))")

    def _relevant_modules_clause(self) -> str:
        if self._visible_project_ids is None:
            return ""
        if self._scope_pillars:
            # Every module of the pillars the project is in scope for, tested or not (an untested one is a gap).
            quoted = ",".join("'" + str(x).replace("'", "''") + "'" for x in self._scope_pillars)
            return f" AND json_extract(m.props_json,'$.pillar') IN ({quoted})"
        return f" AND {self._HAS_TESTS}"

    def _read_conn(self):
        if self._visible_project_ids is None:
            return _conn()
        return _scoped_read_conn(self._visible_project_ids)

    @contextmanager
    def _write_connection(self):
        if self._transaction is not None:
            yield self._transaction
            return
        conn = _conn()
        try:
            yield conn
        finally:
            conn.close()

    # ── Entity CRUD ────────────────────────────────────────────────────────────

    def add_entity(
        self,
        entity_type: EntityType,
        name: str,
        props: Optional[dict] = None,
        project_id: str = "",
        entity_id: Optional[str] = None,
        governed_global: bool = False,
    ) -> str:
        """
        Upsert an entity node. Returns the entity id.
        If entity_id is provided, uses it (for deterministic ids from KB ingestion).

        On conflict, props are merged (RFC 7396 JSON merge patch via SQLite's json_patch —
        confirmed available, sqlite 3.51) rather than overwritten wholesale, and a `_meta`
        block (observation_count, first/last_observed_at, confidence) is maintained
        atomically inside the same UPDATE — no read-modify-write, safe under concurrent
        writers. `confidence` is taken as the running max, not the latest value, so a
        lower-confidence re-observation (e.g. a routine automated pass after an SME already
        corroborated something) can't silently erode it. `verified` is deliberately NOT
        touched here — see core/knowledge_graph/ingestion.py, which omits that key from the
        patch entirely unless the observation's own origin is "manual_correction", so
        json_patch's merge semantics (absent key = unchanged) keep it sticky once true and
        never let an automated re-observation demote it back to false. Callers that don't
        use the `_meta` convention (existing KB-ingestion callers) are unaffected — this
        bookkeeping is a no-op if `_meta` is never present in props.

        Wave 3 Packet 1G, second follow-up review requirement #1 — every
        entity now also carries an explicit `entity_scope`
        ('PROJECT'/'GOVERNED_GLOBAL'/'UNCLASSIFIED'), computed HERE from
        `project_id` and `governed_global`, never left implicit:
        `project_id` non-blank -> 'PROJECT' (governed_global is ignored in
        this case — a project-scoped entity can never be governed-global,
        regardless of what a caller passes); `project_id` blank AND
        `governed_global=True` -> 'GOVERNED_GLOBAL' (an explicit,
        deliberate declaration — reserved for genuine platform-wide
        reference entities like MODULE/RELEASE, set by their producers);
        `project_id` blank AND `governed_global=False` (the default) ->
        'UNCLASSIFIED' — this is the fail-closed state for a producer that
        simply omitted tenant identity, which is NOT the same thing as a
        deliberate governance decision. Recomputed on every upsert
        (including the conflict/re-observation path), so an entity's
        classification tracks the latest write's intent rather than
        freezing whatever it was on first insert.

        Raises KGWriteError if the write genuinely fails to persist (see that class's
        docstring) — this function never silently returns an id for data that isn't
        actually in the table. Callers that can tolerate one entity failing inside a
        larger batch should catch KGWriteError locally, not let it propagate; callers
        that need the write to have happened should let it propagate.
        """
        eid = entity_id or str(uuid.uuid4())[:16]
        props_json = json.dumps(props or {}, default=str)
        now = time.time()
        if project_id:
            entity_scope = "PROJECT"
        elif governed_global:
            entity_scope = "GOVERNED_GLOBAL"
        else:
            entity_scope = "UNCLASSIFIED"
        with self._write_connection() as conn:
            try:
                _execute_write(conn, """
                    INSERT INTO kg_entities (id, type, name, props_json, project_id, created_at, entity_scope)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        name = excluded.name,
                        entity_scope = excluded.entity_scope,
                        props_json = json_set(
                            json_patch(kg_entities.props_json, excluded.props_json),
                            '$._meta.observation_count',
                            COALESCE(json_extract(kg_entities.props_json, '$._meta.observation_count'), 0) + 1,
                            '$._meta.first_observed_at',
                            COALESCE(json_extract(kg_entities.props_json, '$._meta.first_observed_at'), ?),
                            '$._meta.last_observed_at', ?,
                            '$._meta.confidence',
                            max(
                                COALESCE(json_extract(kg_entities.props_json, '$._meta.confidence'), 0),
                                COALESCE(json_extract(excluded.props_json, '$._meta.confidence'), 0)
                            )
                        )
                """, (eid, entity_type.value, name, props_json, project_id, now, entity_scope, now, now),
                    commit=self._transaction is None)
            except Exception as e:
                raise KGWriteError(f"add_entity failed for {entity_type.value}:{name[:60]!r}: {e}") from e
        return eid

    def get_entity(self, entity_id: str) -> Optional[dict]:
        with self._write_connection() as conn:
            row = conn.execute(
                "SELECT * FROM kg_entities WHERE id=?", (entity_id,)
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["props"] = json.loads(d.get("props_json") or "{}")
            return d

    def remove_entities(self, entity_ids: List[str]) -> int:
        """Hard delete — the ONE deliberate exception to this graph's
        otherwise append-only design (every other write path here is
        add_entity/add_edge, upsert-only, never DELETE). Exists because a
        producer's rollback of its OWN exclusively-created entities is a
        real, user-facing "undo" action (see core/otm_scenario_library.py's
        graph-projection rollback), not a routine ingestion correction —
        and unlike every other entity this graph holds, those entities
        have no other consumer that could be silently orphaned by their
        removal, because the caller is the only thing that ever created
        them. Deletes each entity's own row AND every edge touching it
        (either direction), so no dangling edge can point at a removed
        entity afterward. Callers are responsible for proving the ids
        passed here are exclusively theirs — this method does not and
        cannot verify ownership itself, it has no notion of "which
        producer/collection owns this id." Returns the number of entity
        rows actually deleted (idempotent: an id that's already gone, or
        was never a real entity, is silently a no-op, not an error)."""
        if not entity_ids:
            return 0
        with self._write_connection() as conn:
            try:
                placeholders = ",".join("?" for _ in entity_ids)
                conn.execute(
                    f"DELETE FROM kg_edges WHERE from_id IN ({placeholders}) OR to_id IN ({placeholders})",
                    (*entity_ids, *entity_ids),
                )
                cur = conn.execute(
                    f"DELETE FROM kg_entities WHERE id IN ({placeholders})", tuple(entity_ids)
                )
                if self._transaction is None:
                    conn.commit()
                return cur.rowcount
            except Exception as e:
                if self._transaction is None:
                    conn.rollback()
                raise KGWriteError(f"remove_entities failed for {len(entity_ids)} id(s): {e}") from e

    def remove_kb_entry(self, kb_id: str) -> int:
        """Cascade delete for one KB entry (knowledge_base.py's delete_entry):
        before this, deleting a KB entry's JSON/SQL/vector copies left its
        seed_from_kb_entry() graph nodes behind forever, so the KG kept
        serving a test case's name/module links after the entry itself was
        gone. Only removes entities that seed_from_kb_entry() creates
        EXCLUSIVELY for this one kb_id - the KB_ENTRY node itself
        (id f"kb_{kb_id[:12]}") and its TEST_CASE nodes (id prefix
        f"tc_{kb_id[:8]}_", per _kb_tc_entity_id) - never the shared,
        governed_global MODULE/RELEASE entities it links to, which other
        KB entries and producers still reference."""
        if not kb_id:
            return 0
        kb_eid = f"kb_{kb_id[:12]}"
        tc_prefix = f"tc_{kb_id[:8]}_"
        conn = self._read_conn()
        try:
            rows = conn.execute(
                "SELECT id FROM kg_entities WHERE id = ? OR id LIKE ? ESCAPE '\\'",
                (kb_eid, tc_prefix.replace("_", "\\_") + "%"),
            ).fetchall()
        finally:
            conn.close()
        ids = [r[0] for r in rows]
        return self.remove_entities(ids) if ids else 0

    def find_entities(self, entity_type: EntityType, name_contains: str = "",
                      project_id: str = "", limit: int = 100,
                      pillar: str = "") -> List[dict]:
        conn = self._read_conn()
        try:
            q = "SELECT * FROM kg_entities WHERE type=?"
            params: list = [entity_type.value]
            if name_contains:
                q += " AND name LIKE ?"
                params.append(f"%{name_contains}%")
            if project_id:
                q += " AND (project_id=? OR project_id='')"
                params.append(project_id)
            if pillar:
                # json_extract, not a `LIKE '%"pillar": "X"%'` string match —
                # that older form silently stopped matching any entity whose
                # props_json had ever been rewritten by SQLite's json_set/
                # json_patch (add_entity()'s ON CONFLICT merge path, used by
                # every re-observation), because those functions serialize
                # compactly (`"pillar":"X"`, no space) while the LIKE pattern
                # required Python's spaced json.dumps format. Confirmed live:
                # Transportation Management (pillar SCM) silently vanished
                # from pillar-filtered results the first time its props were
                # merge-updated. json_extract reads the value regardless of
                # serialization spacing.
                q += " AND json_extract(props_json, '$.pillar') = ?"
                params.append(pillar)
            order = "name" if entity_type.value == "module" else "created_at DESC"
            q += f" ORDER BY {order} LIMIT ?"
            params.append(limit)
            rows = conn.execute(q, params).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["props"] = json.loads(d.get("props_json") or "{}")
                result.append(d)
            return result
        finally:
            conn.close()

    def find_entity_by_prop(self, entity_type: EntityType, project_id: str,
                             prop_key: str, prop_value: str) -> Optional[dict]:
        """Exact match on one props_json key, scoped to exactly one project —
        for callers (like app.py's execution_webhook) that need a correct
        single-entity lookup, not the 'traversal, capped, global-or-project'
        shape find_entities() is designed for. Two differences from
        find_entities(project_id=...): (1) no OR project_id='' — a global
        entity is never returned here, since a write path (not a read/
        traversal path) must never cross a tenant boundary implicitly; (2) no
        LIMIT — exact match, so there's nothing to cap. Uses SQLite's JSON1
        json_extract, same mechanism add_entity()'s upsert already relies on.

        ORDER BY created_at DESC makes the choice deterministic (and favors
        the newest row) on the rare occasion two entities share the same
        prop_value within one project — e.g. a regenerated test case whose
        old KG entity was never cleaned up. That underlying duplicate-data
        case isn't fixed here, only made to resolve predictably instead of
        depending on SQLite's unspecified scan order."""
        conn = _conn()
        try:
            row = conn.execute(
                "SELECT * FROM kg_entities WHERE type=? AND project_id=? AND json_extract(props_json, ?)=? "
                "ORDER BY created_at DESC LIMIT 1",
                (entity_type.value, project_id, f"$.{prop_key}", prop_value),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["props"] = json.loads(d.get("props_json") or "{}")
            return d
        finally:
            conn.close()

    def find_entities_by_prop(self, entity_type: EntityType, project_id: str,
                               prop_key: str, prop_value: str, limit: int = 10000) -> List[dict]:
        """Multi-row sibling of find_entity_by_prop() — for aggregation
        callers (e.g. summing pass/fail counts across every test case sharing
        one kb_entry_id) that need every matching entity in one project, not
        a single exact match. limit is a sanity ceiling, not a
        correctness-affecting cap the way find_entities()'s default 100/500
        is — set high enough that no real project's cohort would hit it."""
        conn = _conn()
        try:
            rows = conn.execute(
                "SELECT * FROM kg_entities WHERE type=? AND project_id=? AND json_extract(props_json, ?)=? LIMIT ?",
                (entity_type.value, project_id, f"$.{prop_key}", prop_value, limit),
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["props"] = json.loads(d.get("props_json") or "{}")
                result.append(d)
            return result
        finally:
            conn.close()

    def find_or_create(self, entity_type: EntityType, name: str,
                       props: Optional[dict] = None, project_id: str = "",
                       governed_global: bool = False) -> str:
        """Find an entity by type+name, creating it if it doesn't exist.

        `governed_global` (Wave 3 Packet 1G, second follow-up review
        requirement #1): when a caller passes True and an existing row is
        found but is NOT already classified GOVERNED_GLOBAL, this still
        routes through add_entity()'s upsert path to reclassify it —
        otherwise a legacy row created before this fix (or before a
        producer started declaring governed_global=True) would stay
        UNCLASSIFIED forever, since a bare `return row["id"]` never
        touches entity_scope. A plain re-fetch of an already-correctly-
        classified row (the common case after the first reclassifying
        write) skips the upsert entirely — no unnecessary write per call."""
        with self._write_connection() as conn:
            row = conn.execute(
                "SELECT id, entity_scope FROM kg_entities WHERE type=? AND name=? LIMIT 1",
                (entity_type.value, name)
            ).fetchone()
            if row:
                if governed_global and row["entity_scope"] != "GOVERNED_GLOBAL":
                    return self.add_entity(entity_type, name, props, project_id,
                                            entity_id=row["id"], governed_global=governed_global)
                return row["id"]
        return self.add_entity(entity_type, name, props, project_id, governed_global=governed_global)

    # ── Edge CRUD ─────────────────────────────────────────────────────────────

    def add_edge(self, from_id: str, to_id: str, relation: Relation,
                 weight: float = 1.0) -> None:
        """Upsert an edge. `weight` accumulates atomically on conflict (SQL-level
        `weight = weight + excluded.weight`, no read-modify-write) — callers observing
        a repeated occurrence (e.g. the same PRECEDES pair extracted from a second
        document) should keep passing weight=1.0 per observation, not a running total;
        the running total is computed here, not by the caller.

        Packet 1G follow-up review, requirement #2 — every edge's provenance
        (edge_scope/edge_project_id) is derived HERE, from the two endpoints'
        OWN project_id at write time, never accepted as a caller-supplied
        argument (a caller claiming "this is global" would be exactly the
        kind of unenforced self-report this fix exists to remove). Both
        endpoints must already exist. GOVERNED_GLOBAL only when BOTH
        endpoints are themselves global (project_id==''); PROJECT (owned by
        whichever endpoint is non-blank) when exactly one is; PROJECT
        (owned by the shared value) when both are non-blank and equal;
        endpoints belonging to two DIFFERENT real projects is refused
        outright (KGWriteError) — that would be a genuine cross-tenant
        link, never a legitimate write. Re-derived on every upsert
        (including the weight-accumulate conflict path), so scope tracks
        the endpoints' current classification rather than freezing
        whatever it was on first insert.

        Raises KGWriteError if the write genuinely fails to persist — see
        add_entity()'s docstring for the same contract — or if the
        endpoints don't exist, or belong to two different real projects."""
        with self._write_connection() as conn:
            try:
                scope, owner_project_id = self._derive_edge_scope(conn, from_id, to_id)
                _execute_write(conn, """
                    INSERT INTO kg_edges (from_id, to_id, relation, weight, created_at, edge_scope, edge_project_id)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(from_id, to_id, relation) DO UPDATE SET
                        weight = kg_edges.weight + excluded.weight,
                        edge_scope = excluded.edge_scope,
                        edge_project_id = excluded.edge_project_id
                """, (from_id, to_id, relation.value, weight, time.time(), scope, owner_project_id),
                    commit=self._transaction is None)
            except KGWriteError:
                raise
            except Exception as e:
                raise KGWriteError(f"add_edge failed for {from_id}->{to_id} ({relation.value}): {e}") from e

    @staticmethod
    def _derive_edge_scope(conn, from_id: str, to_id: str):
        """Wave 3 Packet 1G, second follow-up review requirement #1 —
        GOVERNED_GLOBAL is now reachable ONLY when both endpoints are
        THEMSELVES explicitly classified entity_scope='GOVERNED_GLOBAL'.
        Two entities that both merely have a blank project_id (the
        legacy/default value, not a governance decision) no longer qualify
        — that pair now classifies as UNCLASSIFIED, matching this
        function's own pre-existing fail-closed treatment of endpoints
        that don't exist or belong to two different real projects."""
        from_row = conn.execute(
            "SELECT project_id, entity_scope FROM kg_entities WHERE id=?", (from_id,)
        ).fetchone()
        to_row = conn.execute(
            "SELECT project_id, entity_scope FROM kg_entities WHERE id=?", (to_id,)
        ).fetchone()
        if not from_row or not to_row:
            raise KGWriteError(
                f"add_edge refused: endpoint(s) do not exist (from_id={from_id!r} exists="
                f"{bool(from_row)}, to_id={to_id!r} exists={bool(to_row)})"
            )
        fp = from_row["project_id"] or ""
        tp = to_row["project_id"] or ""
        if fp and tp:
            if fp == tp:
                return "PROJECT", fp
            raise KGWriteError(
                f"add_edge refused: endpoints belong to two different projects ({fp!r} vs {tp!r}) — "
                f"a real cross-tenant edge is never a legitimate write."
            )
        if fp:
            return "PROJECT", fp
        if tp:
            return "PROJECT", tp
        # Both endpoints have a blank project_id — GOVERNED_GLOBAL only if
        # BOTH are explicitly, individually classified that way. Anything
        # else (either or both UNCLASSIFIED) fails closed rather than
        # assuming "blank + blank = shared reference data."
        if from_row["entity_scope"] == "GOVERNED_GLOBAL" and to_row["entity_scope"] == "GOVERNED_GLOBAL":
            return "GOVERNED_GLOBAL", ""
        return "UNCLASSIFIED", ""

    def has_edge(self, from_id: str, to_id: str, relation: Relation) -> bool:
        conn = _conn()
        try:
            row = conn.execute(
                "SELECT 1 FROM kg_edges WHERE from_id=? AND to_id=? AND relation=?",
                (from_id, to_id, relation.value)
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def get_edges_for_entities(self, entity_ids: List[str]) -> List[dict]:
        """All edges where either endpoint is in entity_ids — one batch query
        instead of N+1 has_edge/traverse calls, for callers assembling a
        subgraph view (e.g. a project-level process map) over a known node set."""
        if not entity_ids:
            return []
        conn = _conn()
        try:
            placeholders = ",".join("?" * len(entity_ids))
            rows = conn.execute(f"""
                SELECT from_id, to_id, relation, weight FROM kg_edges
                WHERE from_id IN ({placeholders}) OR to_id IN ({placeholders})
            """, list(entity_ids) + list(entity_ids)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # ── Graph Traversal ────────────────────────────────────────────────────────

    def traverse(
        self,
        start_id: str,
        relation: Relation,
        direction: str = "outgoing",   # "outgoing" | "incoming" | "both"
        depth: int = 2,
        entity_type_filter: Optional[EntityType] = None,
        project_id: str = "",
    ) -> List[dict]:
        """
        BFS traversal from start_id following the given relation type.
        Returns list of entity dicts (deduplicated).

        project_id (Packet 1G structural isolation fix): when supplied, this
        is not a post-hoc filter on the final result — every hop's SQL
        (_get_neighbors) excludes any entity that is neither owned by this
        project NOR explicitly classified entity_scope='GOVERNED_GLOBAL'
        (second follow-up review requirement #1 — a blank project_id alone
        is NOT sufficient; that's also the legacy/default value a producer
        gets by simply omitting tenant identity, not proof of deliberate
        governance), so a traversal can never even VISIT another project's
        entity, or an unclassified one, let alone return one. The start
        entity itself is validated first (fail closed) with the identical
        rule: if start_id doesn't resolve, or resolves to an entity that is
        neither this project's nor explicitly GOVERNED_GLOBAL, traversal
        returns [] immediately rather than silently traversing from an
        unscoped/foreign/unclassified node. Passing project_id="" preserves
        the exact prior unscoped behavior for every other existing caller
        (otm_scenario_library's graph projection, impact_propagation(),
        etc.) — this is additive, not a behavior change for callers that
        don't opt in.

        Tenant-scoped graphs (review fix): a KnowledgeGraph built with
        visible_project_ids used to scope only find_entities()/get_stats()/
        get_module_coverage() — traverse() opened its own UNSCOPED connection,
        so any traversal on a scoped graph (impact_propagation(), the E2E
        scenario builder) walked straight into other tenants' test cases. It
        now runs on the same scoped read connection as every other read.

        Each BFS level is ONE query over the whole frontier (was one query
        per node — hundreds for a busy module); results are identical, only
        the order within a level can differ.
        """
        conn = self._read_conn()
        try:
            return self._traverse_on(conn, start_id, relation, direction, depth,
                                     entity_type_filter, project_id)
        finally:
            conn.close()

    def _traverse_on(self, conn, start_id: str, relation: Relation, direction: str,
                     depth: int, entity_type_filter: Optional[EntityType],
                     project_id: str) -> List[dict]:
        """traverse() body on a caller-supplied connection, so a caller that
        traverses repeatedly (impact_propagation) pays the scoped-view setup
        once instead of once per start node."""
        visited = {start_id}
        frontier = [start_id]
        result: List[dict] = []

        if project_id:
            start_row = conn.execute(
                "SELECT project_id, entity_scope FROM kg_entities WHERE id=?", (start_id,)
            ).fetchone()
            if not start_row or (start_row["project_id"] != project_id
                                  and start_row["entity_scope"] != "GOVERNED_GLOBAL"):
                return []

        for _ in range(depth):
            if not frontier:
                break
            next_frontier: List[str] = []
            for nb in self._get_neighbors_batch(conn, frontier, relation, direction, project_id):
                if nb["id"] in visited:
                    continue
                visited.add(nb["id"])
                if entity_type_filter is None or nb["type"] == entity_type_filter.value:
                    nb["props"] = json.loads(nb.get("props_json") or "{}")
                    result.append(nb)
                next_frontier.append(nb["id"])
            frontier = next_frontier

        return result

    def _get_neighbors_batch(self, conn, node_ids: List[str], relation: Relation,
                             direction: str, project_id: str = "") -> list:
        """Level-batched sibling of _get_neighbors(): the same entity-scope and
        edge-scope clauses, applied once to a whole BFS frontier via IN (...).
        _get_neighbors() is kept unchanged for direct callers/tests."""
        rel = relation.value
        entity_scope_clause = " AND (e.project_id=? OR e.entity_scope='GOVERNED_GLOBAL')" if project_id else ""
        edge_scope_clause = (
            " AND (g.edge_scope='GOVERNED_GLOBAL' OR (g.edge_scope='PROJECT' AND g.edge_project_id=?))"
            if project_id else ""
        )
        scope_clause = entity_scope_clause + edge_scope_clause
        scope_params = [project_id, project_id] if project_id else []
        out: list = []
        for i in range(0, len(node_ids), _BFS_CHUNK):
            chunk = list(node_ids[i:i + _BFS_CHUNK])
            ph = ",".join("?" * len(chunk))
            if direction in ("outgoing", "both"):
                q = (f"SELECT e.* FROM kg_entities e JOIN kg_edges g ON e.id=g.to_id "
                     f"WHERE g.from_id IN ({ph}) AND g.relation=?{scope_clause}")
                out.extend(dict(r) for r in conn.execute(q, [*chunk, rel, *scope_params]).fetchall())
            if direction in ("incoming", "both"):
                q = (f"SELECT e.* FROM kg_entities e JOIN kg_edges g ON e.id=g.from_id "
                     f"WHERE g.to_id IN ({ph}) AND g.relation=?{scope_clause}")
                out.extend(dict(r) for r in conn.execute(q, [*chunk, rel, *scope_params]).fetchall())
        return out

    def _get_neighbors(self, conn, node_id: str, relation: Relation,
                       direction: str, project_id: str = "") -> list:
        rel = relation.value
        # Packet 1G: entity-level scoping applied at the JOIN itself, on
        # every hop, so a foreign-project or unclassified entity is
        # structurally excluded from ever being a neighbor, not merely
        # filtered out of the caller's final result. Second follow-up
        # review requirement #1 — the OR-clause checks entity_scope=
        # 'GOVERNED_GLOBAL', NOT project_id=''; a blank project_id alone
        # (the legacy/default value for a producer that omitted tenant
        # identity) no longer implicitly admits an entity into every
        # project's traversal.
        #
        # Follow-up review requirement #2 — the entity-level clause above is
        # necessary but not sufficient: two entities that are BOTH
        # legitimately global (e.g. two taxonomy nodes) can still be linked
        # by an edge that is really an artifact of one specific project's
        # ingestion, not a genuinely governed platform-wide relationship. So
        # the EDGE itself is also scoped, using its own edge_scope/
        # edge_project_id (set at write time by add_edge(), never inferred
        # here): governed-global edges always pass; project-owned edges
        # pass only for their own project; UNCLASSIFIED edges (every edge
        # written before this fix, or by any path that bypassed add_edge())
        # are EXCLUDED from every project-scoped traversal — fail closed,
        # never treated as if they were governed-global.
        entity_scope_clause = " AND (e.project_id=? OR e.entity_scope='GOVERNED_GLOBAL')" if project_id else ""
        edge_scope_clause = (
            " AND (g.edge_scope='GOVERNED_GLOBAL' OR (g.edge_scope='PROJECT' AND g.edge_project_id=?))"
            if project_id else ""
        )
        scope_clause = entity_scope_clause + edge_scope_clause
        if direction == "outgoing":
            q = f"SELECT e.* FROM kg_entities e JOIN kg_edges g ON e.id=g.to_id WHERE g.from_id=? AND g.relation=?{scope_clause}"
        elif direction == "incoming":
            q = f"SELECT e.* FROM kg_entities e JOIN kg_edges g ON e.id=g.from_id WHERE g.to_id=? AND g.relation=?{scope_clause}"
        else:  # both
            q = f"""
                SELECT e.* FROM kg_entities e JOIN kg_edges g ON e.id=g.to_id WHERE g.from_id=? AND g.relation=?{scope_clause}
                UNION
                SELECT e.* FROM kg_entities e JOIN kg_edges g ON e.id=g.from_id WHERE g.to_id=? AND g.relation=?{scope_clause}
            """
            params = ((node_id, rel, project_id, project_id, node_id, rel, project_id, project_id)
                      if project_id else (node_id, rel, node_id, rel))
            return [dict(r) for r in conn.execute(q, params).fetchall()]
        params = (node_id, rel, project_id, project_id) if project_id else (node_id, rel)
        return [dict(r) for r in conn.execute(q, params).fetchall()]

    # ── High-Level Queries ─────────────────────────────────────────────────────

    def impact_propagation(self, release: str, module_name: str) -> List[dict]:
        """
        Find all test cases and processes at risk from changes in a given
        release for a given module. Uses graph traversal from CHANGE entities.
        """
        conn = self._read_conn()
        at_risk = []
        try:
            # Find change entities for this release + module
            rows = conn.execute("""
                SELECT e.id FROM kg_entities e
                WHERE e.type='change'
                  AND json_extract(e.props_json, '$.release') = ?
                  AND (e.name LIKE ? OR json_extract(e.props_json, '$.module') = ?)
            """, (release, f"%{module_name}%", module_name)).fetchall()

            change_ids = [r["id"] for r in rows]

            for cid in change_ids:
                # Find test cases affected by this change. Runs on THIS scoped
                # connection (a tenant-scoped graph must stay scoped through
                # the traversal, not only for the change lookup above) and
                # opens no further connection per change.
                tcs = self._traverse_on(conn, cid, Relation.AFFECTED_BY, "incoming", 2,
                                        EntityType.TEST_CASE, "")
                at_risk.extend(tcs)
        finally:
            conn.close()

        # Deduplicate by entity id
        seen = set()
        unique = []
        for e in at_risk:
            if e["id"] not in seen:
                seen.add(e["id"])
                unique.append(e)
        return unique

    def get_module_coverage(self, project_id: str = "") -> List[dict]:
        """
        Return test case count per module — powers the Coverage Heatmap.
        """
        conn = self._read_conn()
        try:
            # project_id narrows WHICH TEST CASES are counted, not which modules
            # are listed. It used to filter the module rows (`m.project_id=?`),
            # but modules are shared reference entities with a blank project_id,
            # so a project-filtered call returned no modules at all — the
            # heatmap showed an empty (all-gap) picture for any project.
            tc_project_clause = " AND tc.project_id=?" if project_id else ""
            filter_clause = self._relevant_modules_clause()
            params = [project_id] if project_id else []
            # Exclude pillar-level entities stored as module type (pillar="Other" is the
            # signature — real modules always have a named pillar from _module_pillar())
            #
            # COUNT(DISTINCT tc.id) — NOT COUNT(DISTINCT e.from_id) (a pre-
            # existing, platform-wide inaccuracy fixed here): the join to
            # `tc` filters to type='test_case', but counting `e.from_id`
            # ignored that filter entirely (a LEFT JOIN never excludes a
            # row), so ANY entity linked to a module via one of these
            # relations was counted — including seed_from_kb_entry()'s own
            # KB_ENTRY -> module BELONGS_TO edge, inflating every module's
            # count by roughly its KB-file count (confirmed against the
            # real graph: Transportation Management showed tc_count=102 —
            # 91 real test cases + 11 KB_ENTRY files — before this fix).
            # Counting tc.id instead only counts rows that actually joined
            # to a real test_case entity, matching this function's own
            # docstring ("test case count per module").
            rows = conn.execute(f"""
                SELECT m.id, m.name, m.props_json,
                       COUNT(DISTINCT tc.id) as tc_count
                FROM kg_entities m
                LEFT JOIN kg_edges e ON e.to_id=m.id AND e.relation IN ('TESTS','belongs_to','BELONGS_TO')
                LEFT JOIN kg_entities tc ON tc.id=e.from_id AND tc.type='test_case'{tc_project_clause}
                WHERE m.type='module'
                  AND json_extract(m.props_json, '$.pillar') != 'Other'
                  {filter_clause}
                GROUP BY m.id
                ORDER BY m.name
            """, params).fetchall()

            result = []
            for r in rows:
                d = dict(r)
                d["props"] = json.loads(d.get("props_json") or "{}")
                tc_count = d["tc_count"]
                d["coverage_level"] = "strong" if tc_count >= 10 else "partial" if tc_count >= 3 else "gap"
                result.append(d)
            return result
        finally:
            conn.close()

    def get_stats(self, project_id: str = "") -> dict:
        conn = self._read_conn()
        try:
            total_entities = conn.execute("SELECT COUNT(*) FROM kg_entities").fetchone()[0]
            total_edges    = conn.execute("SELECT COUNT(*) FROM kg_edges").fetchone()[0]
            by_type = {
                r["type"]: r["cnt"]
                for r in conn.execute(
                    "SELECT type, COUNT(*) as cnt FROM kg_entities GROUP BY type"
                ).fetchall()
            }
            # Exclude pillar-level entities stored as module type from the module count
            rel = self._relevant_modules_clause()
            by_type["module"] = conn.execute(
                "SELECT COUNT(*) FROM kg_entities m "
                f"WHERE m.type='module' AND json_extract(m.props_json,'$.pillar')!='Other'{rel}"
            ).fetchone()[0]
            total_entities -= (conn.execute(
                "SELECT COUNT(*) FROM kg_entities "
                "WHERE type='module' AND json_extract(props_json,'$.pillar')='Other'"
            ).fetchone()[0])
            # Module breakdown by pillar with TC counts
            modules_by_pillar: dict = {}
            coverage_by_pillar: dict = {}
            for r in conn.execute(f"""
                SELECT m.props_json,
                       COUNT(DISTINCT e.from_id) as tc_count
                FROM kg_entities m
                LEFT JOIN kg_edges e ON e.to_id=m.id
                    AND e.relation IN ('TESTS','belongs_to','BELONGS_TO')
                LEFT JOIN kg_entities tc ON tc.id=e.from_id AND tc.type='test_case'
                WHERE m.type='module'
                  AND json_extract(m.props_json, '$.pillar') != 'Other'{rel}
                GROUP BY m.id
            """).fetchall():
                try:
                    p = json.loads(r["props_json"] or "{}").get("pillar", "Other")
                    modules_by_pillar[p] = modules_by_pillar.get(p, 0) + 1
                    tc_count = r["tc_count"] or 0
                    if p not in coverage_by_pillar:
                        coverage_by_pillar[p] = {"modules": 0, "covered": 0, "tcs": 0}
                    coverage_by_pillar[p]["modules"] += 1
                    coverage_by_pillar[p]["tcs"] += tc_count
                    if tc_count > 0:
                        coverage_by_pillar[p]["covered"] += 1
                except Exception:
                    pass

            total_modules = by_type["module"]
            covered_modules = conn.execute(f"""
                SELECT COUNT(DISTINCT m.id) FROM kg_entities m
                JOIN kg_edges e ON e.to_id=m.id
                    AND e.relation IN ('TESTS','belongs_to','BELONGS_TO')
                JOIN kg_entities tc ON tc.id=e.from_id AND tc.type='test_case'
                WHERE m.type='module'
                  AND json_extract(m.props_json,'$.pillar')!='Other'{rel}
            """).fetchone()[0]

            # ── AI-based test case count (TCs referencing AI agents / capabilities) ──
            ai_based_tcs = 0
            try:
                from core.tc_semantic_index import is_ai_based
                for r in conn.execute(
                    "SELECT name FROM kg_entities WHERE type='test_case'"
                ).fetchall():
                    if is_ai_based(r["name"] or ""):
                        ai_based_tcs += 1
            except Exception:
                pass

            # ── Registered AI agents (authoritative release registry) ──────────────
            ai_agents_registered = 0
            try:
                from core.impact_analyzer import KNOWN_AI_AGENTS_BY_RELEASE
                ai_agents_registered = sum(len(v) for v in KNOWN_AI_AGENTS_BY_RELEASE.values())
            except Exception:
                pass

            total_tcs = by_type.get("test_case", 0)

            return {
                "entities": total_entities,
                "edges": total_edges,
                "by_type": by_type,
                "modules_by_pillar": modules_by_pillar,
                "coverage_by_pillar": coverage_by_pillar,
                "ai_intelligence": {
                    "ai_based_test_cases": ai_based_tcs,
                    "ai_agents_registered": ai_agents_registered,
                    "ai_tc_pct": round(ai_based_tcs / total_tcs * 100, 1) if total_tcs else 0,
                },
                "coverage_summary": {
                    "total_modules": total_modules,
                    "covered_modules": covered_modules,
                    "gap_modules": total_modules - covered_modules,
                    "coverage_pct": round(covered_modules / total_modules * 100) if total_modules else 0,
                },
            }
        finally:
            conn.close()


# ── KB → Graph seeding helper ──────────────────────────────────────────────────

_SAFE_ID_CHARS = re.compile(r"[^A-Za-z0-9._-]")


def _kb_tc_entity_id(kb_id: str, tc_id_val, tc_name: str) -> str:
    """Deterministic KG entity id for ONE test case of a KB entry.

    The previous scheme was f"tc_{kb_id[:8]}_{tc_id[:8]}". Real KB test-case
    ids look like "0255cf12-001" — their first 8 characters are the KB entry's
    own prefix — so every test case of an entry hashed to the SAME entity id
    and the upsert folded them into one node. Measured on the committed
    knowledge_base/test_generation files: 3,219 test cases became 498 graph
    entities, so the coverage heatmap and module test-case counts under-counted
    by ~6.5x for KB-seeded cases.

    Now the FULL tc_id is used (sanitised; hashed down when long), so ids that
    were already <= 8 safe characters keep exactly the id they had before.
    A case with no tc_id used to get a random uuid on every seeding, i.e. a
    duplicate entity per re-seed; it now derives a stable id from its name."""
    kb8 = (kb_id or "")[:8]
    raw = str(tc_id_val).strip() if tc_id_val not in (None, "") else ""
    if raw:
        safe = _SAFE_ID_CHARS.sub("_", raw)
        if len(safe) > 48:
            safe = f"{safe[:24]}_{hashlib.new('sha1', raw.encode('utf-8')).hexdigest()[:12]}"
        return f"tc_{kb8}_{safe}"
    digest = hashlib.new("sha1", (tc_name or "").strip().lower().encode("utf-8")).hexdigest()[:12]
    return f"tc_{kb8}_n{digest}"


def seed_from_kb_entry(kg: KnowledgeGraph, entry: dict) -> int:
    """
    Build graph entities and edges from one KB entry.
    Called during KB save and migration script.
    Returns count of new edges created.

    Best-effort per sub-write, matching core/knowledge_graph/ingestion.py's
    submit_observations() pattern: one entity/edge failing KGWriteError
    (e.g. transient lock contention — see graph.py's module-level _conn()/
    _execute_write() docstrings) logs and is skipped rather than aborting
    the rest of the entry's test cases. The KB_ENTRY node itself is the one
    exception — nothing else in this entry can link to it if it doesn't
    exist, so that failure does end the whole call.
    """
    kb_id     = entry.get("kb_id", "")
    meta      = entry.get("meta", {})
    module    = meta.get("module") or entry.get("oracle_version") or ""
    release   = meta.get("oracle_release") or ""
    entry_type = entry.get("entry_type", "")
    project_id = entry.get("project_id", "")

    if not kb_id:
        return 0

    edge_count = 0

    # KB entry entity — everything below links to this, so a failure here
    # ends the call; nothing partial to salvage.
    try:
        kb_eid = kg.add_entity(EntityType.KB_ENTRY, f"KB:{kb_id[:8]}",
                                {"entry_type": entry_type, "module": module, "release": release},
                                project_id=project_id, entity_id=f"kb_{kb_id[:12]}")
    except KGWriteError as e:
        logger.warning("seed_from_kb_entry: KB_ENTRY write failed for %s: %s", kb_id[:8], e)
        return 0

    # Module entity (find or create)
    mod_eid = None
    if module and module not in ("", "All", "Other"):
        try:
            mod_eid = kg.find_or_create(EntityType.MODULE, module, {"pillar": _module_pillar(module)},
                                         governed_global=True)
            kg.add_edge(kb_eid, mod_eid, Relation.BELONGS_TO)
            edge_count += 1
        except KGWriteError as e:
            logger.warning("seed_from_kb_entry: module link failed for %s (%s): %s", kb_id[:8], module, e)
            mod_eid = None

    # Release entity
    if release:
        try:
            rel_eid = kg.find_or_create(EntityType.RELEASE, release, {"version": release},
                                         governed_global=True)
            kg.add_edge(kb_eid, rel_eid, Relation.INTRODUCED_IN)
            edge_count += 1
        except KGWriteError as e:
            logger.warning("seed_from_kb_entry: release link failed for %s (%s): %s", kb_id[:8], release, e)

    # Test case entities from KB entry
    test_cases = entry.get("test_cases", [])
    for tc in test_cases[:20]:   # cap to avoid huge entries
        tc_name = tc.get("tc_name", "")
        if not tc_name or len(tc_name) < 5:
            continue
        tc_id_val = tc.get("tc_id", tc.get("id", ""))
        try:
            tc_eid = kg.add_entity(
                EntityType.TEST_CASE, tc_name,
                {
                    "tc_type": tc.get("test_type", ""),
                    "priority": tc.get("priority", ""),
                    "module": module,
                    "kb_entry_id": kb_id,
                    "tc_id": tc_id_val,
                },
                project_id=project_id,
                entity_id=_kb_tc_entity_id(kb_id, tc_id_val, tc_name),
            )
            kg.add_edge(tc_eid, kb_eid, Relation.TRAINED_FROM)
            if mod_eid:
                kg.add_edge(tc_eid, mod_eid, Relation.BELONGS_TO)
            edge_count += 1
        except KGWriteError as e:
            logger.warning("seed_from_kb_entry: test case write failed for %s (%s): %s", kb_id[:8], tc_name[:40], e)
            continue

    return edge_count


_PILLAR_MAP = {
    # Financials — canonical names from oracle_modules.json
    "general ledger": "Financials",
    "accounts payable": "Financials", "payables": "Financials",
    "accounts receivable": "Financials", "receivables": "Financials",
    "fixed assets": "Financials",
    "cash management": "Financials", "treasury": "Financials",
    "expenses": "Financials", "tax": "Financials",
    "intercompany processing": "Financials", "intercompany": "Financials",
    "financial reporting": "Financials",
    "lease accounting": "Financials", "revenue management": "Financials",
    "collections": "Financials", "joint ventures": "Financials",
    # Procurement
    "purchasing": "Procurement", "sourcing": "Procurement",
    "supplier management": "Procurement",
    "procurement contracts": "Procurement",
    "self-service procurement": "Procurement", "contracts": "Procurement",
    "receiving": "Procurement",
    # HCM — canonical names from oracle_modules.json
    "global human resources": "HCM", "core hr": "HCM",
    "payroll": "HCM", "benefits": "HCM", "absence management": "HCM",
    "talent management": "HCM", "recruiting": "HCM", "learning": "HCM",
    "workforce management": "HCM", "compensation": "HCM",
    "hcm common": "HCM", "learning and development": "HCM",
    # SCM
    "inventory management": "SCM", "order management": "SCM",
    "manufacturing": "SCM", "cost management": "SCM",
    "warehouse management": "SCM", "shipping": "SCM",
    "transportation management": "SCM",
    # Projects
    "project management": "Projects", "project billing": "Projects",
    "project costing": "Projects", "grants management": "Projects",
    # EPM
    "planning": "EPM", "financial consolidation": "EPM",
    "account reconciliation": "EPM",
    # CX
    "sales": "CX", "service": "CX", "marketing": "CX",
    # Platform
    "security console": "Platform", "otbi": "Platform", "bi publisher": "Platform",
    "rest apis": "Platform", "fbdi": "Platform", "oic": "Platform",
    "redwood ui": "Platform", "scheduled processes": "Platform",
}


def _module_pillar(module: str) -> str:
    return _PILLAR_MAP.get(module.lower(), "Other")
