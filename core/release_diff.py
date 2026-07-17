"""
Release-over-Release Diff — compares two Oracle Fusion releases (e.g. 26B vs 26C)
using only data this platform has actually ingested, never guessed:

  - Ingestion state (data/release_ingestion_state.json)          — pages/chunks per release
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
    summary_parts = []
    if modules_new_in_b:
        summary_parts.append(f"{len(modules_new_in_b)} module(s) have new documentation in {release_b}: "
                             f"{', '.join(modules_new_in_b[:5])}")
    if result["ai_agents"][f"new_agents_in_{release_b}"]:
        summary_parts.append(f"{len(result['ai_agents'][f'new_agents_in_{release_b}'])} new curated AI agent(s) in {release_b}")
    if dep_b > dep_a:
        summary_parts.append(f"deprecation signal increased ({dep_a} → {dep_b} flagged chunks)")
    result["summary"] = "; ".join(summary_parts) if summary_parts else \
        "No significant documented differences detected between the two releases yet."

    return result
