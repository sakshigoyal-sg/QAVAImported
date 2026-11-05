"""
Release knowledge layer — structured access to release_features, durable_
oracle_patterns, oracle_navigation_paths, release_image_evidence (schema in
core/database.py's init_db(), design in analysis/portal_knowledge_schema.md).

This module is the ONLY place that reads/writes these four tables — callers
(ingestion scripts, core/knowledge_service.py, the Navigation Resolver) go
through these functions, not raw SQL, so the upsert/idempotency rules below
stay enforced in one place.

Idempotency rules, by table:
- release_features: upsert on (release, change_id) — re-ingesting a release
  replaces each row's classification fields, never duplicates it.
- durable_oracle_patterns: upsert on (category, name) — same rule.
- oracle_navigation_paths: upsert on (work_area, task, page, action), merging
  observation_count/first_observed_at/last_observed_at like
  core/knowledge_graph/graph.py's atomic-upsert pattern — a repeated
  observation of the same verified path corroborates it, it never overwrites
  a higher-confidence prior observation with a lower one.
- release_image_evidence: no upsert — a release's rows are deleted and
  re-inserted wholesale on re-ingest (see delete_release_image_evidence),
  since there is no natural single-row identity finer than the release.
"""
import asyncio
import json
import logging
import re
import time
from typing import Optional

import aiosqlite

from core.repository import DatabaseDomain, router as _repo

logger = logging.getLogger(__name__)

_CONFIDENCE_RANK = {"": 0, "LOW": 1, "UNVERIFIED": 1, "MEDIUM": 2, "HIGH": 3}

# Columns promoted out of change_register.json's 92 fields into their own
# release_features columns — chosen because core/knowledge_service.py,
# core/test_generator.py, and core/release_cycle.py all need to filter/
# aggregate on these specifically (see portal_knowledge_schema.md). Every
# other field is preserved, unpromoted, in full_row_json.
RELEASE_FEATURE_COLUMNS = [
    "change_id", "oracle_feature_id", "feature_name", "pillar", "module",
    "product_area", "oracle_impact_classification", "oracle_enablement_classification",
    "our_customer_impact", "testing_priority", "testing_coverage", "security_kind",
    "integration_change", "redwood_ui_change_kind", "confidence", "source_files",
    "oracle_reference",
]


def _bool_int(row: dict, field: str) -> int:
    return 1 if row.get(field) else 0


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_RANK_NOISE = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "with",
               "oracle", "fusion", "cloud", "new", "features", "feature", "changes", "change",
               "release", "all"}


def _rank_tokens(text: str) -> set:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 2 and t not in _RANK_NOISE}


def rank_release_features(rows: list, query: str, limit: Optional[int] = None) -> list:
    """Stable relevance ordering of release_features rows against free text
    (a requirement, a feature name, a change id), best first; ties keep the
    original (table) order. Deterministic, no model, no network.

    Why: the structured lookup returns EVERY row of a module and its caller keeps
    only the first 10 — so for a module with more than 10 rows (e.g. 26D's
    "Applications Security", 18 rows) the one feature actually being asked about
    could sit at row 17 and be silently cut ("known limitation", CLAUDE.md). With
    the query in hand the right rows can be put in the first 10 instead:
      +100  the row's change_id appears in the query ("26D-F24269")
      +80   its numeric Oracle feature id appears (>=5 digits)
      +50   its whole feature name appears verbatim
      +10/shared word between feature name and query, plus the share of the name
            covered (so a 2-word name fully present beats a 9-word name partly)
    An empty query returns the rows unchanged."""
    rows = list(rows or [])
    q = (query or "").strip().lower()
    if not q or len(rows) < 2:
        return rows[:limit] if limit else rows
    qtok = _rank_tokens(q)

    def _score(row: dict) -> float:
        score = 0.0
        change_id = str(row.get("change_id") or "").strip().lower()
        feature_id = str(row.get("oracle_feature_id") or "").strip().lower()
        if change_id and change_id in q:
            score += 100
        if len(feature_id) >= 5 and feature_id in q:
            score += 80
        name = str(row.get("feature_name") or "").strip().lower()
        if len(name) >= 6 and name in q:
            score += 50
        name_tokens = _rank_tokens(name)
        if name_tokens:
            overlap = len(name_tokens & qtok)
            score += overlap * 10 + overlap / len(name_tokens)
        return score

    ranked = [row for _, row in sorted(enumerate(rows), key=lambda p: (-_score(p[1]), p[0]))]
    return ranked[:limit] if limit else ranked


async def upsert_release_feature(release: str, row: dict, source: str) -> None:
    """row is one record from change_register.json (or an equivalently-shaped
    dict) — only RELEASE_FEATURE_COLUMNS + the three boolean ai_* flags are
    promoted to columns; the full row is kept verbatim in full_row_json so no
    field is lost even though most of the 92 are not individually queryable."""
    now = time.time()
    values = {col: row.get(col, "") or "" for col in RELEASE_FEATURE_COLUMNS}
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.execute(
            """
            INSERT INTO release_features (
                release, change_id, oracle_feature_id, feature_name, pillar, module,
                product_area, oracle_impact_classification, oracle_enablement_classification,
                our_customer_impact, testing_priority, testing_coverage, security_kind,
                integration_change, redwood_ui_change_kind, ai_related, agentic_ai,
                generative_ai, confidence, source_files, oracle_reference, full_row_json,
                ingested_at, ingestion_source
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(release, change_id) DO UPDATE SET
                oracle_feature_id=excluded.oracle_feature_id,
                feature_name=excluded.feature_name,
                pillar=excluded.pillar,
                module=excluded.module,
                product_area=excluded.product_area,
                oracle_impact_classification=excluded.oracle_impact_classification,
                oracle_enablement_classification=excluded.oracle_enablement_classification,
                our_customer_impact=excluded.our_customer_impact,
                testing_priority=excluded.testing_priority,
                testing_coverage=excluded.testing_coverage,
                security_kind=excluded.security_kind,
                integration_change=excluded.integration_change,
                redwood_ui_change_kind=excluded.redwood_ui_change_kind,
                ai_related=excluded.ai_related,
                agentic_ai=excluded.agentic_ai,
                generative_ai=excluded.generative_ai,
                confidence=excluded.confidence,
                source_files=excluded.source_files,
                oracle_reference=excluded.oracle_reference,
                full_row_json=excluded.full_row_json,
                ingested_at=excluded.ingested_at,
                ingestion_source=excluded.ingestion_source
            """,
            (
                release, values["change_id"], values["oracle_feature_id"], values["feature_name"],
                values["pillar"], values["module"], values["product_area"],
                values["oracle_impact_classification"], values["oracle_enablement_classification"],
                values["our_customer_impact"], values["testing_priority"], values["testing_coverage"],
                values["security_kind"], values["integration_change"], values["redwood_ui_change_kind"],
                _bool_int(row, "ai_related"), _bool_int(row, "agentic_ai"), _bool_int(row, "generative_ai"),
                values["confidence"], values["source_files"], values["oracle_reference"],
                json.dumps(row), now, source,
            ),
        )
        await conn.commit()


async def get_release_feature(release: str, change_id: str) -> Optional[dict]:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM release_features WHERE release=? AND change_id=?",
            (release, change_id),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_release_features(release: str, module: str = "", pillar: str = "") -> list:
    query = "SELECT * FROM release_features WHERE release=?"
    params: list = [release]
    if module:
        query += " AND module=?"
        params.append(module)
    if pillar:
        query += " AND pillar=?"
        params.append(pillar)
    query += " ORDER BY id"  # deterministic table order (was implementation-defined)
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(query, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


async def search_release_features(release: str, text: str, rank_query: str = "", limit: int = 10) -> list:
    """Keyword fallback for when an exact module match misses — the register's
    own `module`/`product_area` values are Oracle's documentation taxonomy
    (e.g. "Payables Agent"), which does NOT always match entity_registry.
    json's canonical module names (e.g. "Accounts Payable") — a confirmed,
    real mismatch found while wiring this up (see analysis/portal_knowledge_
    architecture_inventory.md §5). This is still keyword/exact retrieval
    (SQL LIKE), never vector similarity — consistent with
    portal_knowledge_architecture_assessment.md §1's 'keyword/exact
    retrieval' bucket for feature/module/process names.

    The LIKE used to be cut with an unordered ``LIMIT 10``, i.e. an arbitrary 10
    of however many rows matched. It now fetches up to 200 matches and returns
    the ``limit`` best by rank_release_features() against ``rank_query`` (default:
    the search text) — same filter, deterministic best-first top-10."""
    if not text:
        return []
    like = f"%{text.strip()}%"
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            """SELECT * FROM release_features WHERE release=? AND
               (module LIKE ? OR product_area LIKE ? OR feature_name LIKE ?)
               ORDER BY id LIMIT 200""",
            (release, like, like, like),
        ) as cur:
            rows = await cur.fetchall()
    return rank_release_features([dict(r) for r in rows], rank_query or text, limit=limit)


async def count_release_features(release: str) -> int:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        async with conn.execute(
            "SELECT COUNT(*) FROM release_features WHERE release=?", (release,)
        ) as cur:
            row = await cur.fetchone()
            return int(row[0]) if row else 0


async def upsert_durable_pattern(category: str, name: str, description: str,
                                   evidence_example: str, durable: bool, derived_from: str) -> None:
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.execute(
            """
            INSERT INTO durable_oracle_patterns
                (category, name, description, evidence_example, durable, derived_from, ingested_at)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(category, name) DO UPDATE SET
                description=excluded.description,
                evidence_example=excluded.evidence_example,
                durable=excluded.durable,
                derived_from=excluded.derived_from,
                ingested_at=excluded.ingested_at
            """,
            (category, name, description, evidence_example, 1 if durable else 0, derived_from, now),
        )
        await conn.commit()


async def list_durable_patterns(category: str = "") -> list:
    query = "SELECT * FROM durable_oracle_patterns"
    params: list = []
    if category:
        query += " WHERE category=?"
        params.append(category)
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(query, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


_STOPWORDS = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "with"}


async def find_durable_patterns_by_keyword(keyword: str) -> list:
    """Exact-retrieval helper for core/knowledge_service.py — a cheap LIKE scan
    over name/description, not a vector search. This table is small by design
    (tens of rows, not thousands), so this is the correct tool (see
    portal_knowledge_asset_matrix.md: 'not worth vectorizing' at this size).

    `keyword` may be a multi-word free-text query (test_generation/impact_
    analysis callers pass their whole query string, not a single term) — each
    word of 4+ chars is matched independently (OR'd), since a single
    substring match on the full phrase would almost never hit a short,
    hand-written pattern description."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", keyword or "") if w.lower() not in _STOPWORDS]
    if not words:
        return []
    clauses = " OR ".join(["name LIKE ? OR description LIKE ?"] * len(words))
    params: list = []
    for w in words:
        like = f"%{w}%"
        params.extend([like, like])
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            f"SELECT * FROM durable_oracle_patterns WHERE {clauses}", params,
        ) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


async def upsert_navigation_path(module: str, work_area: str, task: str, page: str, action: str,
                                   redwood_equivalent: str, source_url: str, confidence: str,
                                   release_introduced: str = "") -> dict:
    """Merge semantics mirror core/knowledge_graph/graph.py::add_entity: a
    repeated observation increments observation_count and bumps
    last_observed_at, but confidence is the running MAX by rank
    (_CONFIDENCE_RANK), never downgraded by a later, weaker observation."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM oracle_navigation_paths WHERE work_area=? AND task=? AND page=? AND action=?",
            (work_area, task, page, action),
        ) as cur:
            existing = await cur.fetchone()
        if existing is None:
            await conn.execute(
                """INSERT INTO oracle_navigation_paths
                    (module, work_area, task, page, action, redwood_equivalent, source_url,
                     confidence, release_introduced, observation_count, first_observed_at, last_observed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,1,?,?)""",
                (module, work_area, task, page, action, redwood_equivalent, source_url,
                 confidence, release_introduced, now, now),
            )
        else:
            existing_rank = _CONFIDENCE_RANK.get(existing["confidence"], 0)
            new_rank = _CONFIDENCE_RANK.get(confidence, 0)
            best_confidence = confidence if new_rank > existing_rank else existing["confidence"]
            await conn.execute(
                """UPDATE oracle_navigation_paths SET
                    redwood_equivalent=?, source_url=?, confidence=?,
                    observation_count=observation_count+1, last_observed_at=?
                   WHERE id=?""",
                (redwood_equivalent or existing["redwood_equivalent"],
                 source_url or existing["source_url"], best_confidence, now, existing["id"]),
            )
        await conn.commit()
        async with conn.execute(
            "SELECT * FROM oracle_navigation_paths WHERE work_area=? AND task=? AND page=? AND action=?",
            (work_area, task, page, action),
        ) as cur:
            row = await cur.fetchone()
            return dict(row)


async def find_navigation_path(work_area: str = "", task: str = "", page: str = "", module: str = "") -> list:
    """Exact/structured lookup — never similarity-based (portal_knowledge_
    architecture_assessment.md §6/§10). An empty filter returns nothing; this
    is a targeted lookup, not a browse-everything endpoint."""
    if not any([work_area, task, page, module]):
        return []
    query = "SELECT * FROM oracle_navigation_paths WHERE 1=1"
    params: list = []
    for field, value in (("work_area", work_area), ("task", task), ("page", page), ("module", module)):
        if value:
            query += f" AND {field}=?"
            params.append(value)
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(query, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


async def delete_release_image_evidence(release: str) -> None:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.execute("DELETE FROM release_image_evidence WHERE release=?", (release,))
        await conn.commit()


async def insert_image_evidence_batch(release: str, rows: list) -> int:
    """rows: list of dicts with change_id/image_path/inspected/legible/
    adds_detail/contradiction_found/finding_text. Caller is expected to have
    called delete_release_image_evidence(release) first for a clean
    re-ingest — this function only appends."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        await conn.executemany(
            """INSERT INTO release_image_evidence
                (release, change_id, image_path, inspected, legible, adds_detail,
                 contradiction_found, finding_text, ingested_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            [
                (release, r.get("change_id", ""), r.get("image_path", ""),
                 1 if r.get("inspected") else 0, r.get("legible", ""), r.get("adds_detail", ""),
                 1 if r.get("contradiction_found") else 0, r.get("finding_text", ""), now)
                for r in rows
            ],
        )
        await conn.commit()
        return len(rows)


async def get_image_evidence_for_feature(release: str, change_id: str) -> list:
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM release_image_evidence WHERE release=? AND change_id=?",
            (release, change_id),
        ) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]


def _run_sync(coro, fallback):
    """Shared loop-detection wrapper — same pattern as core/evidence_service.py
    ::write_evidence_sync (not re-invented): if this thread already has a
    running event loop, run the coroutine in a throwaway thread instead of
    calling asyncio.run() again (which would raise). Never raises — callers
    (nav_resolver.py, knowledge_service.py) are best-effort read/write paths
    whose own feature must keep working whether or not this succeeds."""
    try:
        try:
            asyncio.get_running_loop()
            loop_already_running = True
        except RuntimeError:
            loop_already_running = False

        if not loop_already_running:
            return asyncio.run(coro)

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    except Exception as e:
        logger.warning("release_knowledge: sync call failed: %s", e)
        return fallback


def upsert_navigation_path_sync(**kwargs) -> Optional[dict]:
    """Sync wrapper for core/nav_resolver.py's synchronous call sites."""
    return _run_sync(upsert_navigation_path(**kwargs), None)


def list_release_features_sync(release: str, module: str = "", pillar: str = "",
                               rank_query: str = "") -> list:
    """Sync wrapper for core/knowledge_service.py's synchronous get_context
    pipeline (it already calls _query_knowledge_graph from a thread-pool
    worker the same way — see that module's own concurrency comment).

    rank_query: when given, rows come back best-first for that text
    (rank_release_features) so the caller's "first 10" is the 10 most relevant
    rows of the module rather than the first 10 in table order."""
    rows = _run_sync(list_release_features(release, module=module, pillar=pillar), [])
    return rank_release_features(rows, rank_query) if rank_query else rows


def search_release_features_sync(release: str, text: str, rank_query: str = "") -> list:
    """Sync wrapper, same rationale as list_release_features_sync above."""
    return _run_sync(search_release_features(release, text, rank_query=rank_query), [])


def find_durable_patterns_by_keyword_sync(keyword: str) -> list:
    """Sync wrapper, same rationale as list_release_features_sync above."""
    return _run_sync(find_durable_patterns_by_keyword(keyword), [])


def find_navigation_path_sync(work_area: str = "", task: str = "", page: str = "", module: str = "") -> list:
    """Sync wrapper, same rationale as list_release_features_sync above."""
    return _run_sync(find_navigation_path(work_area=work_area, task=task, page=page, module=module), [])
