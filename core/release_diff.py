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
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).parent.parent
_STATE_FILE = _BASE_DIR / "data" / "release_ingestion_state.json"
_ORACLE_DOCS_DIR = _BASE_DIR / "knowledge_base" / "oracle_docs"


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


def _feature_catalog_diff(release_a: str, release_b: str) -> dict:
    """The real, structured diff: What's changed per the ingested feature
    catalog (data/release_features/<release>.json) for each release — counts,
    module-level new/dropped, and change-type/opt-in/AI breakdowns for the
    newer release. Returns {"available": False} if neither catalog exists,
    so the caller can fall back to the legacy signals without fabricating
    structured numbers from nothing."""
    from core.release_whats_new import get_release_catalog
    cat_a = get_release_catalog(release_a)
    cat_b = get_release_catalog(release_b)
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


def _deprecation_signal_count(release: str) -> int:
    """Count ingested chunks matching deprecation keywords, for this release."""
    try:
        from core.impact_analyzer import DEPRECATION_KEYWORDS
        from core.copilot.vector_store import get_collection, COLLECTION_ORACLE
    except Exception:
        return 0
    try:
        coll = get_collection(COLLECTION_ORACLE)
        if coll.count() == 0:
            return 0
        sample = coll.get(limit=5000, include=["documents", "metadatas"])
        count = 0
        for doc, meta in zip(sample["documents"], sample["metadatas"]):
            rel = (meta.get("oracle_release") or meta.get("release") or "").upper()
            if rel != release.upper():
                continue
            doc_lower = (doc or "").lower()
            if any(kw in doc_lower for kw in DEPRECATION_KEYWORDS):
                count += 1
        return count
    except Exception as e:
        logger.debug("[ReleaseDiff] Deprecation signal scan failed for %s: %s", release, e)
        return 0


def compare_releases(release_a: str, release_b: str) -> dict:
    """
    Compare release_a (older) against release_b (newer).
    Returns a dict describing exactly what changed, sourced only from what
    has actually been ingested — never invented.
    """
    release_a, release_b = release_a.upper(), release_b.upper()
    state = _load_ingestion_state()
    state_a, state_b = state.get(release_a, {}), state.get(release_b, {})

    ingested_a = bool(state_a.get("pages_fetched") or state_a.get("chunks_created"))
    ingested_b = bool(state_b.get("pages_fetched") or state_b.get("chunks_created"))

    result = {
        "release_a": release_a,
        "release_b": release_b,
        "ingested_a": ingested_a,
        "ingested_b": ingested_b,
        "notes": [],
    }

    if not ingested_a or not ingested_b:
        missing = release_a if not ingested_a else release_b
        result["notes"].append(
            f"{missing} has not been ingested yet (0 pages fetched) — this diff will be "
            f"incomplete until the Oracle Readiness/product docs for {missing} are published "
            f"and the weekly ingestion job picks them up."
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
    result["feature_catalog"] = _feature_catalog_diff(release_a, release_b)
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
    dep_a = _deprecation_signal_count(release_a) if ingested_a else 0
    dep_b = _deprecation_signal_count(release_b) if ingested_b else 0
    result["deprecation_signal"] = {
        release_a: dep_a, release_b: dep_b,
        "delta": dep_b - dep_a,
        "interpretation": (
            "More deprecation-flagged content in the newer release — review before upgrading"
            if dep_b > dep_a else
            "No increase in deprecation-flagged content detected"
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
    if dep_b > dep_a:
        summary_parts.append(f"deprecation signal increased ({dep_a} → {dep_b} flagged chunks)")
    result["summary"] = "; ".join(summary_parts) if summary_parts else \
        "No significant documented differences detected between the two releases yet."

    return result
