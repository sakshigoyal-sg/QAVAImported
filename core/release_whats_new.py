"""
Release-level "What's New" catalog (2026-08-11).

One canonical, per-release reference the portal surfaces alongside each Release
Impact Analysis: new vs. enhanced features, opt-in vs. mandatory, AI-capability
highlights, and (where the source doc stated them) effort / how-to-enable /
how-to-use / benefits.

Deliberately small and single-purpose (CLAUDE.md's "smallest pipeline" rule):
it only READS two artifacts that already exist —
  1. data/release_features/{release}.json  (built at ingestion time by
     core/copilot/ingestion/release_ingester.py::_extract_structured_features)
  2. KNOWN_AI_AGENTS_BY_RELEASE            (core/impact_analyzer.py)
— and does NOT re-run any LLM extraction. It never fabricates the effort/
how-to-* / benefits fields; a null there means the source doc didn't state it,
and the frontend renders that as "—".
"""
import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_FEATURES_DIR = Path(__file__).parent.parent / "data" / "release_features"


def _load_release_file(release: str) -> dict:
    """Load data/release_features/{release}.json's module map. Tolerant of both
    the newer {"_meta": ..., "modules": {...}} and the older flat
    {module: [features]} shape. Returns {} if the file is absent/unreadable."""
    path = _FEATURES_DIR / f"{release.upper()}.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except Exception as exc:
        logger.debug("[release_whats_new] Could not read %s: %s", path.name, exc)
        return {}
    if isinstance(data, dict) and "modules" in data:
        return data.get("modules", {}) or {}
    return data if isinstance(data, dict) else {}


def list_available_releases() -> list:
    """Release codes with a catalog file on disk, newest first (lexicographic —
    Oracle release codes like 26B/26C sort correctly this way). Backs the
    release picker so the What's New entry point doesn't depend on any
    project having already run an Impact Analysis job for that release."""
    if not _FEATURES_DIR.exists():
        return []
    codes = sorted((p.stem for p in _FEATURES_DIR.glob("*.json")), reverse=True)
    return codes


def get_release_ai_summary(release: str) -> dict:
    """AI-capability rollup for a release: the curated AI agents from
    KNOWN_AI_AGENTS_BY_RELEASE plus how many catalog features the extractor
    flagged as AI-related."""
    try:
        from core.impact_analyzer import KNOWN_AI_AGENTS_BY_RELEASE
        agents = KNOWN_AI_AGENTS_BY_RELEASE.get(release.upper(), []) or []
    except Exception:
        agents = []

    modules = _load_release_file(release)
    ai_related = 0
    for feats in modules.values():
        for f in feats:
            if f.get("is_ai_related"):
                ai_related += 1

    return {
        "release": release.upper(),
        "agent_count": len(agents),
        "agents": [
            {"agent_name": a.get("agent_name", ""), "module": a.get("module", ""),
             "description": a.get("description", ""), "enablement": a.get("enablement", ""),
             "risk_level": a.get("risk_level", ""), "source_citation": a.get("source_citation", "")}
            for a in agents
        ],
        "ai_related_feature_count": ai_related,
    }


def get_release_catalog(release: str, module: str = "", opt_in_only: bool = False,
                        ai_only: bool = False) -> dict:
    """Filtered per-release feature catalog + AI summary — the backing function
    for GET /api/releases/{release}/whats-new.

    Filters (all additive): `module` narrows to one module; `opt_in_only` keeps
    only opt-in features; `ai_only` keeps only AI-related features. Counts in
    the return reflect the FILTERED set the caller asked for."""
    modules = _load_release_file(release)
    module_filter = module.strip().upper()

    out_modules: dict = {}
    total = 0
    opt_in_count = 0
    mandatory_count = 0
    for mod, feats in modules.items():
        if module_filter and mod.upper() != module_filter:
            continue
        rows = []
        for f in feats:
            if opt_in_only and not f.get("opt_in_required"):
                continue
            if ai_only and not f.get("is_ai_related"):
                continue
            rows.append(f)
            total += 1
            if f.get("opt_in_required"):
                opt_in_count += 1
            else:
                mandatory_count += 1
        if rows:
            out_modules[mod] = rows

    return {
        "release": release.upper(),
        "available": bool(modules),
        "modules": out_modules,
        "counts": {
            "total": total,
            "opt_in": opt_in_count,
            "mandatory": mandatory_count,
        },
        "ai_summary": get_release_ai_summary(release),
    }
