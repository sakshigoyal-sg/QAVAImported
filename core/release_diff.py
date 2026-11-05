"""
Release-over-Release Diff — compares two Oracle Fusion releases (e.g. 26C vs 26D)
using only data this platform has actually ingested, never guessed:

  - Structured feature catalog (data/release_features/<release>.json, via
    core.release_whats_new.get_release_catalog) — the real, QC'd per-release
    feature register (counts, modules, change types, opt-in/AI flags). This
    is the PRIMARY signal (2026-10-05): it's the same catalog What's New
    reads, built from the structured register rather than a web crawl, and
    it's the only one of these signals that reliably has real content for a
    release the moment its readiness corpus is ingested — the others below
    depend on separate, slower jobs that can lag well behind it.
  - Ingestion state (data/release_ingestion_state.json)          — pages/chunks per release
    (the release-notes web-crawl path only; a release ingested via
    ingest_local_corpus() instead, see core/copilot/ingestion/release_ingester.py,
    never writes this file — so this can read 0/stale even when the feature
    catalog above is fully populated. Shown as secondary context, never
    the reason a diff comes up empty.)
  - Curated AI agent registry (impact_analyzer.KNOWN_AI_AGENTS_BY_RELEASE) — hand-verified, high confidence
  - Discovered AI agent mentions (data/discovered_agents_<release>.json)  — regex-extracted, low confidence,
    surfaced only as a count signal, never as named entities (extraction quality isn't clean enough to name)
  - Module coverage from ingested oracle_docs KB entries (knowledge_base/oracle_docs/)
  - Deprecation-keyword hit counts inside ingested ChromaDB chunks per release

If a release has no ingested content yet, the diff says so explicitly rather
than fabricating a comparison.
"""
import json
import logging
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).parent.parent
_STATE_FILE = _BASE_DIR / "data" / "release_ingestion_state.json"
_ORACLE_DOCS_DIR = _BASE_DIR / "knowledge_base" / "oracle_docs"


_RELEASE_CODE_RE = re.compile(r"^\d{2}[A-D]$")


def _validate_release(code: str) -> str:
    """Normalised Oracle release code (YY + A-D). The value is interpolated into
    data-file names (discovered_agents_<code>.json) and metadata filters, and
    arrives from a query string — reject anything else instead of building paths
    from it."""
    normalised = (code or "").strip().upper()
    if not _RELEASE_CODE_RE.match(normalised):
        raise ValueError(f"Not a recognised Oracle release code: {code!r} (expected e.g. 26C)")
    return normalised


def _load_ingestion_state() -> dict:
    try:
        return json.loads(_STATE_FILE.read_text()).get("ingested_releases", {})
    except Exception:
        return {}


def _load_discovered_agents(release: str) -> list:
    f = _BASE_DIR / "data" / f"discovered_agents_{release.upper()}.json"
    if not f.exists():
        return []
    try:
        return json.loads(f.read_text())
    except Exception:
        return []


def _feature_catalog_diff(release_a: str, release_b: str, cat_a: Optional[dict] = None,
                          cat_b: Optional[dict] = None) -> dict:
    """The real, structured diff: What's changed per the ingested feature
    catalog (data/release_features/<release>.json) for each release — counts,
    module-level new/dropped, and change-type/opt-in/AI breakdowns for the
    newer release. Returns {"available": False} if neither catalog exists,
    so the caller can fall back to the legacy signals without fabricating
    structured numbers from nothing."""
    from core.release_whats_new import get_release_catalog
    cat_a = cat_a if cat_a is not None else get_release_catalog(release_a)
    cat_b = cat_b if cat_b is not None else get_release_catalog(release_b)
    if not cat_a.get("available") and not cat_b.get("available"):
        return {"available": False}

    mods_a = set(cat_a.get("modules") or {})
    mods_b = set(cat_b.get("modules") or {})

    change_types_b: dict = {}
    for feats in (cat_b.get("modules") or {}).values():
        for f in feats:
            ct = f.get("change_type") or "unknown"
            change_types_b[ct] = change_types_b.get(ct, 0) + 1

    # Some older releases' catalogs were built by the retired web-crawl path,
    # which grouped features into ~5-6 coarse pillar buckets (e.g. "Finance",
    # "HCM"), while releases built from the structured register (2026-10-05
    # onward, see CLAUDE.md) use the register's own ~150+ fine-grained module
    # names. Diffing module name sets across that boundary isn't a real
    # new/dropped signal — it would always report every coarse pillar name as
    # "dropped" and every fine-grained name as "new", which looks like a
    # content regression that never happened. Detect the mismatch by module
    # count (a real fine-grained catalog is an order of magnitude larger than
    # a coarse one) and disclose it instead of presenting a false comparison.
    _COARSE_MODULE_COUNT_CEILING = 10
    granularity_mismatch = (
        bool(mods_a) and bool(mods_b) and
        min(len(mods_a), len(mods_b)) <= _COARSE_MODULE_COUNT_CEILING and
        max(len(mods_a), len(mods_b)) > _COARSE_MODULE_COUNT_CEILING * 3
    )

    result = {
        "available": True,
        "counts": {release_a: cat_a.get("counts", {}), release_b: cat_b.get("counts", {})},
        "module_granularity_mismatch": granularity_mismatch,
        f"{release_b}_change_types": change_types_b,
        "ai_related_feature_count": {
            release_a: (cat_a.get("ai_summary") or {}).get("ai_related_feature_count", 0),
            release_b: (cat_b.get("ai_summary") or {}).get("ai_related_feature_count", 0),
        },
    }
    if granularity_mismatch:
        result["modules_new_in_b"] = []
        result["modules_dropped_from_a"] = []
        result["module_granularity_note"] = (
            f"{release_a} and {release_b} catalog modules aren't at the same "
            f"granularity ({len(mods_a)} vs {len(mods_b)} module names) — "
            f"module-level new/dropped comparison is not meaningful across them."
        )
    else:
        result["modules_new_in_b"] = sorted(mods_b - mods_a)
        result["modules_dropped_from_a"] = sorted(mods_a - mods_b) if cat_a.get("available") else []
    return result


def _module_coverage(release: str) -> dict:
    """Module -> chapter count, from ingested oracle_docs KB entries for this release."""
    coverage: dict = {}
    if not _ORACLE_DOCS_DIR.exists():
        return coverage
    for f in _ORACLE_DOCS_DIR.glob("*.json"):
        try:
            data = json.loads(f.read_text())
        except Exception:
            continue
        meta = data.get("meta", {})
        if meta.get("oracle_release", "").upper() != release.upper():
            continue
        module = meta.get("module", "Unknown")
        coverage[module] = coverage.get(module, 0) + 1
    return coverage


def _deprecation_signal_count(release: str) -> Optional[int]:
    """Count ingested chunks matching deprecation keywords, for this release.
    Returns None — not 0 — when the signal cannot be measured (vector store
    unavailable, or no chunk is tagged with this release): "0 deprecation
    chunks" and "we have nothing to scan" are different statements, and the diff
    used to report both as 0 and then claim "no increase detected".

    Scans only this release's chunks (a metadata filter on both tag spellings the
    ingestion paths use, paged). It used to read the first 5000 chunks of the
    whole collection and filter in Python, silently under-counting once the
    collection outgrew that sample."""
    try:
        from core.impact_analyzer import _mentions_deprecation
        from core.copilot.vector_store import get_collection, COLLECTION_ORACLE
    except Exception:
        return None
    try:
        coll = get_collection(COLLECTION_ORACLE)
        if coll.count() == 0:
            return None
        rel = release.upper()
        seen_ids: set = set()
        matched = 0
        for key in ("oracle_release", "release"):
            offset = 0
            while True:
                batch = coll.get(where={key: rel}, limit=1000, offset=offset, include=["documents"])
                ids = batch.get("ids") or []
                docs = batch.get("documents") or []
                if not ids:
                    break
                for chunk_id, doc in zip(ids, docs):
                    if chunk_id in seen_ids:
                        continue
                    seen_ids.add(chunk_id)
                    if _mentions_deprecation((doc or "").lower()):
                        matched += 1
                offset += len(ids)
                if len(ids) < 1000:
                    break
        return matched if seen_ids else None
    except Exception as e:
        logger.debug("[ReleaseDiff] Deprecation signal scan failed for %s: %s", release, e)
        return None


def compare_releases(release_a: str, release_b: str) -> dict:
    """
    Compare release_a (older) against release_b (newer).
    Returns a dict describing exactly what changed, sourced only from what
    has actually been ingested — never invented.
    """
    release_a, release_b = _validate_release(release_a), _validate_release(release_b)
    from core.release_whats_new import get_release_catalog
    state = _load_ingestion_state()
    state_a, state_b = state.get(release_a, {}), state.get(release_b, {})
    cat_a, cat_b = get_release_catalog(release_a), get_release_catalog(release_b)

    # "ingested" is the WEB-CRAWL ingestion state only. A release built from the
    # structured register (e.g. 26D) never writes that state, so it reads
    # "not ingested" here while its feature catalogue — the primary signal below —
    # is fully populated.
    ingested_a = bool(state_a.get("pages_fetched") or state_a.get("chunks_created"))
    ingested_b = bool(state_b.get("pages_fetched") or state_b.get("chunks_created"))
    catalog_a, catalog_b = bool(cat_a.get("available")), bool(cat_b.get("available"))

    result = {
        "release_a": release_a,
        "release_b": release_b,
        "ingested_a": ingested_a,
        "ingested_b": ingested_b,
        "catalog_available_a": catalog_a,
        "catalog_available_b": catalog_b,
        "notes": [],
    }

    if release_a > release_b:
        result["notes"].append(
            f"{release_a} is newer than {release_b}: this compares {release_a} (as the baseline) against "
            f"{release_b}, so 'new' / 'dropped' read in the opposite direction from a normal upgrade diff."
        )
    for rel, crawled, has_catalog in ((release_a, ingested_a, catalog_a), (release_b, ingested_b, catalog_b)):
        if not crawled and not has_catalog:
            result["notes"].append(
                f"{rel} has not been ingested yet (0 pages fetched, no feature catalogue) — this diff will be "
                f"incomplete until the Oracle Readiness/product docs for {rel} are published "
                f"and the weekly ingestion job picks them up."
            )
        elif not crawled:
            result["notes"].append(
                f"{rel}: the web-crawl ingestion state records no pages (its feature catalogue was built from "
                f"the structured release register instead) — the comparison below uses that catalogue."
            )

    # ── Ingestion volume ─────────────────────────────────────────────────────
    result["ingestion_volume"] = {
        release_a: {"pages_fetched": state_a.get("pages_fetched", 0),
                    "chunks_created": state_a.get("chunks_created", 0),
                    "kb_entries_saved": state_a.get("kb_entries_saved", 0)},
        release_b: {"pages_fetched": state_b.get("pages_fetched", 0),
                    "chunks_created": state_b.get("chunks_created", 0),
                    "kb_entries_saved": state_b.get("kb_entries_saved", 0)},
    }

    # ── Structured feature catalog diff (primary signal) ─────────────────────
    result["feature_catalog"] = _feature_catalog_diff(release_a, release_b, cat_a, cat_b)
    if result["feature_catalog"].get("module_granularity_note"):
        result["notes"].append(result["feature_catalog"]["module_granularity_note"])

    # ── Module coverage diff (from ingested oracle_docs chapters) ────────────
    cov_a, cov_b = _module_coverage(release_a), _module_coverage(release_b)
    modules_new_in_b = sorted(set(cov_b) - set(cov_a))
    modules_dropped_from_a = sorted(set(cov_a) - set(cov_b))
    if not cov_b:
        # Chapter-level doc scraping (oracle_product_docs_ingester) is a separate,
        # slower job from the release-notes ingestion that populates ingestion_volume
        # above — a release can show pages_fetched > 0 there while chapter scraping
        # for it hasn't run yet. Don't let that read as "documentation regressed."
        result["notes"].append(
            f"{release_b} has no chapter-level product documentation ingested yet "
            f"(separate from the release-notes ingestion above) — module coverage "
            f"comparison is not meaningful until that job runs for {release_b}."
        )
        modules_dropped_from_a = []
    if not cov_a:
        # Mirror image of the case above: with nothing ingested for the OLDER
        # release, every module in the newer one is trivially "not in a" — that is
        # missing data, not new documentation.
        if cov_b:
            result["notes"].append(
                f"{release_a} has no chapter-level product documentation ingested, so "
                f"'modules with new documentation' cannot be determined for {release_b}."
            )
        modules_new_in_b = []
    result["module_coverage"] = {
        "modules_with_new_documentation": modules_new_in_b,
        "modules_no_longer_documented": modules_dropped_from_a,
        f"{release_a}_module_chapter_counts": cov_a,
        f"{release_b}_module_chapter_counts": cov_b,
    }

    # ── Curated AI agents (high confidence — hand-verified registry) ─────────
    try:
        from core.impact_analyzer import KNOWN_AI_AGENTS_BY_RELEASE
    except Exception:
        KNOWN_AI_AGENTS_BY_RELEASE = {}
    curated_a = KNOWN_AI_AGENTS_BY_RELEASE.get(release_a, [])
    curated_b = KNOWN_AI_AGENTS_BY_RELEASE.get(release_b, [])
    names_a = {a["agent_name"] for a in curated_a}
    names_b = {a["agent_name"] for a in curated_b}
    # "Removed" only means something if release_b's registry has actually been
    # curated — an empty registry (not yet curated) is not evidence Oracle
    # dropped every agent from release_a, so don't report it as a removal.
    removed = sorted(names_a - names_b) if curated_b else []
    result["ai_agents"] = {
        "new_agents_in_" + release_b: [a for a in curated_b if a["agent_name"] not in names_a],
        "agents_removed_from_" + release_a: removed,
        "curated_registry_note": (
            f"{release_b} has no hand-verified agent entries yet — see "
            f"discovered_agent_mentions below for a rough signal until curated."
            if not curated_b else ""
        ),
    }

    # ── Discovered agent mentions — count only, extraction is regex-based ────
    disc_a = _load_discovered_agents(release_a)
    disc_b = _load_discovered_agents(release_b)
    result["discovered_agent_mentions"] = {
        release_a: len(disc_a),
        release_b: len(disc_b),
        "caveat": "Auto-extracted via keyword regex from release notes — a raw signal "
                  "of how much new AI-related content exists, not a reliable list of "
                  "agent names. Cross-check against Oracle Readiness before citing.",
    }

    # ── Deprecation signal ────────────────────────────────────────────────────
    dep_a = _deprecation_signal_count(release_a)
    dep_b = _deprecation_signal_count(release_b)
    measurable = dep_a is not None and dep_b is not None
    unmeasured = [r for r, d in ((release_a, dep_a), (release_b, dep_b)) if d is None]
    result["deprecation_signal"] = {
        release_a: dep_a, release_b: dep_b,
        "delta": (dep_b - dep_a) if measurable else None,
        "interpretation": (
            "More deprecation-flagged content in the newer release — review before upgrading"
            if measurable and dep_b > dep_a else
            "No increase in deprecation-flagged content detected"
            if measurable else
            f"Not assessed — no ingested release-note chunks to scan for {', '.join(unmeasured)}"
        ),
    }

    # ── Summary ───────────────────────────────────────────────────────────────
    # Structured catalog facts lead, since they're the most reliably-populated
    # real signal (see _feature_catalog_diff's docstring) — the legacy
    # chapter-doc/ingestion-state signals below are real too, just slower to
    # populate, so they're appended as additional context rather than being
    # what decides whether the summary has anything to say at all.
    summary_parts = []
    fc = result["feature_catalog"]
    if fc.get("available"):
        counts_b = fc["counts"].get(release_b, {})
        if counts_b.get("total"):
            summary_parts.append(
                f"{release_b} catalogs {counts_b['total']} feature(s) "
                f"({counts_b.get('opt_in', 0)} opt-in, {counts_b.get('mandatory', 0)} mandatory)"
            )
        if fc.get("modules_new_in_b"):
            summary_parts.append(
                f"{len(fc['modules_new_in_b'])} module(s) newly catalogued in {release_b}"
            )
        change_types_b = fc.get(f"{release_b}_change_types") or {}
        if change_types_b.get("new"):
            summary_parts.append(f"{change_types_b['new']} brand-new feature(s) in {release_b}")
        if change_types_b.get("removed"):
            summary_parts.append(f"{change_types_b['removed']} removed/deprecated in {release_b}")
    if modules_new_in_b:
        summary_parts.append(f"{len(modules_new_in_b)} module(s) have new product-guide documentation in {release_b}: "
                             f"{', '.join(modules_new_in_b[:5])}")
    if result["ai_agents"][f"new_agents_in_{release_b}"]:
        summary_parts.append(f"{len(result['ai_agents'][f'new_agents_in_{release_b}'])} new curated AI agent(s) in {release_b}")
    if disc_b:
        summary_parts.append(f"{len(disc_b)} AI-agent mention(s) discovered in {release_b}'s own content "
                              f"(vs {len(disc_a)} in {release_a})")
    if measurable and dep_b > dep_a:
        summary_parts.append(f"deprecation signal increased ({dep_a} → {dep_b} flagged chunks)")
    if summary_parts:
        result["summary"] = "; ".join(summary_parts)
    else:
        # "No differences" is a claim; with nothing to compare it is not one we
        # can make. Say which it is.
        compared_anything = bool(
            fc.get("available") or cov_a or cov_b or curated_a or curated_b or disc_a or disc_b or measurable
        )
        result["summary"] = (
            "No significant documented differences detected between the two releases yet."
            if compared_anything else
            "Not enough ingested data to compare these two releases yet — see the notes."
        )

    return result
