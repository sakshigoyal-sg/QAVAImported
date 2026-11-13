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
import re
import threading
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

_FEATURES_DIR = Path(__file__).parent.parent / "data" / "release_features"
_RELEASE_CODE_RE = re.compile(r"^\d{2}[A-D]$")

# (path, mtime_ns, size) -> (modules, load_error). The catalogue file is read-only
# reference data; it used to be re-read and re-parsed on EVERY call — and a
# single get_release_catalog() read it twice (once for the features, once more
# inside get_release_ai_summary), while release_cycle / release_diff / the
# What's New routes each call it again per request. 26D's file is ~550 KB.
# Callers treat the returned structures as read-only.
_FILE_CACHE: dict = {}
_FILE_CACHE_LOCK = threading.Lock()


def _clean_modules(raw) -> dict:
    """{module: [feature dict]} with anything malformed dropped, so one corrupt
    entry cannot crash the What's New page, the release cycle or the diff."""
    if not isinstance(raw, dict):
        return {}
    out: dict = {}
    for module, feats in raw.items():
        if not isinstance(feats, list):
            continue
        rows = [f for f in feats if isinstance(f, dict)]
        if rows:
            out[str(module)] = rows
    return out


def _read_release_file(release: str) -> Tuple[dict, str]:
    """(modules, load_error). load_error is "" when the file is absent (a release
    that simply has no catalogue yet) and a short message when the file EXISTS but
    could not be read — those two used to be indistinguishable, so a corrupt
    catalogue was reported as "not yet published by Oracle"."""
    code = (release or "").strip().upper()
    if not _RELEASE_CODE_RE.match(code):
        return {}, ""
    path = _FEATURES_DIR / f"{code}.json"
    try:
        st = path.stat()
    except FileNotFoundError:
        return {}, ""
    except OSError as exc:
        return {}, f"{path.name} is not accessible ({type(exc).__name__})"
    stamp = (st.st_mtime_ns, st.st_size)
    key = str(path)
    with _FILE_CACHE_LOCK:
        cached = _FILE_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1], cached[2]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("modules", {}) if isinstance(data, dict) and "modules" in data else data
        modules, error = _clean_modules(raw), ""
        if not modules:
            error = f"{path.name} contains no usable modules"
    except Exception as exc:
        logger.warning("[release_whats_new] Could not read %s: %s", path.name, exc)
        modules, error = {}, f"{path.name} could not be read ({type(exc).__name__})"
    with _FILE_CACHE_LOCK:
        _FILE_CACHE[key] = (stamp, modules, error)
    return modules, error


def _load_release_file(release: str) -> dict:
    """Load data/release_features/{release}.json's module map. Tolerant of both
    the newer {"_meta": ..., "modules": {...}} and the older flat
    {module: [features]} shape. Returns {} if the file is absent/unreadable
    (use _read_release_file to tell those apart)."""
    return _read_release_file(release)[0]


def list_available_releases() -> list:
    """Release codes with a catalog file on disk, newest first (lexicographic —
    Oracle release codes like 26B/26C sort correctly this way). Backs the
    release picker so the What's New entry point doesn't depend on any
    project having already run an Impact Analysis job for that release. Only
    well-formed codes (YY + A-D) count: any other .json that lands in this
    directory (a backup, a failures file, an index) is not a release."""
    if not _FEATURES_DIR.exists():
        return []
    codes = sorted((p.stem.upper() for p in _FEATURES_DIR.glob("*.json")
                    if _RELEASE_CODE_RE.match(p.stem.upper())), reverse=True)
    return codes


def _step_back_release(release: str) -> Optional[str]:
    """One quarterly step back: 26C -> 26B -> 26A -> 25D -> 25C -> ...
    Oracle's own naming scheme (YY + A/B/C/D). Returns None once it would
    go earlier than year 00 quarter A — a hard floor, not an infinite walk."""
    r = release.strip().upper()
    if len(r) != 3 or not r[:2].isdigit() or r[2] not in "ABCD":
        return None
    year, quarter = int(r[:2]), r[2]
    if quarter != "A":
        return f"{year:02d}{chr(ord(quarter) - 1)}"
    if year == 0:
        return None
    return f"{year - 1:02d}D"


def get_release_ai_summary(release: str, _modules: Optional[dict] = None) -> dict:
    """AI-capability rollup for a release: the curated AI agents from
    KNOWN_AI_AGENTS_BY_RELEASE plus how many catalog features the extractor
    flagged as AI-related.

    Oracle AI agents introduced in a prior quarterly release don't disappear
    in the next one — so when the requested release has no curated entry of
    its own, this walks backward (26C -> 26B -> 26A -> ...) to the nearest
    release that does, and returns those agents explicitly labeled as
    carried forward. This is never a fabricated 26C-specific agent; it is
    the same real, already-curated 26B (or earlier) data, honestly
    attributed to the release it actually came from."""
    try:
        from core.impact_analyzer import KNOWN_AI_AGENTS_BY_RELEASE
    except Exception:
        KNOWN_AI_AGENTS_BY_RELEASE = {}

    requested = release.upper()
    agents = KNOWN_AI_AGENTS_BY_RELEASE.get(requested, []) or []
    carried_from = None
    if not agents:
        probe = _step_back_release(requested)
        seen = {requested}
        while probe and probe not in seen:
            seen.add(probe)
            found = KNOWN_AI_AGENTS_BY_RELEASE.get(probe, []) or []
            if found:
                agents, carried_from = found, probe
                break
            probe = _step_back_release(probe)

    modules = _modules if _modules is not None else _load_release_file(release)
    ai_related = 0
    for feats in modules.values():
        for f in feats:
            if f.get("is_ai_related"):
                ai_related += 1

    return {
        "release": requested,
        "agent_count": len(agents),
        "agents_carried_from": carried_from,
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
    modules, load_error = _read_release_file(release)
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

    result = {
        "release": release.upper(),
        "available": bool(modules),
        "modules": out_modules,
        "counts": {
            "total": total,
            "opt_in": opt_in_count,
            "mandatory": mandatory_count,
        },
        "ai_summary": get_release_ai_summary(release, _modules=modules),
    }
    if load_error:
        # Additive: the file exists but is unusable — "available": false alone
        # reads as "Oracle has not published this release yet".
        result["load_error"] = load_error
    return result
