"""Read-only access to the per-module Oracle intelligence packs (data/oracle_knowledge/modules/).

The packs are built by scripts/build_module_intelligence.py from the already-ingested local corpus. Every item is a VERBATIM
sentence of a cited docs.oracle.com chapter (verification level "machine_verified_quote"). That proves the quote exists at the
URL; it is not SME review and not completeness. Callers must label it that way, and must not treat an empty facet as "Oracle has
nothing": it means the local excerpts matched nothing.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

_DIR = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "modules"
_index: Optional[list] = None
_packs: dict = {}
FACETS = ("prerequisites", "configuration", "navigation", "security", "integrations", "business_rules", "exceptions")
VERIFICATION_LEVEL = "machine_verified_quote"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _load_index() -> list:
    global _index
    if _index is None:
        try:
            _index = json.loads((_DIR / "index.json").read_text(encoding="utf-8")).get("modules", [])
        except (OSError, ValueError):
            _index = []
    return _index


def find_pack_entry(*names: str) -> Optional[dict]:
    """Best index entry for any of the given module spellings, or None. Exact name first, then whole-word containment
    (either direction, names of 4+ characters); the pack with most chapters wins a tie."""
    cands = [_norm(n) for n in names if n and len(_norm(n)) >= 4]
    if not cands:
        return None
    idx = _load_index()
    exact = [e for e in idx if _norm(e["module"]) in cands]
    if exact:
        return max(exact, key=lambda e: e["chapters"])
    loose = []
    for e in idx:
        m = _norm(e["module"])
        if any(re.search(rf"\b{re.escape(c)}\b", m) or re.search(rf"\b{re.escape(m)}\b", c) for c in cands):
            loose.append(e)
    return max(loose, key=lambda e: e["chapters"]) if loose else None


def load_pack(entry: dict) -> dict:
    f = entry["file"]
    if f not in _packs:
        try:
            _packs[f] = json.loads((_DIR / f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _packs[f] = {}
    return _packs[f]


def get_module_intelligence(module: str, canonical_module: str = "", facets: tuple = FACETS, per_facet: int = 3) -> Optional[dict]:
    """Compact view of one module's pack: top items per requested facet (each with source_url), the pack's gaps and its
    verification level. None when no pack matches (that is "no local pack", not "no Oracle knowledge")."""
    entry = find_pack_entry(module, canonical_module)
    if not entry:
        return None
    pack = load_pack(entry)
    if not pack:
        return None
    return {
        "module": entry["module"], "pillar": entry["pillar"], "verification_level": VERIFICATION_LEVEL,
        "sme_review": (pack.get("_meta") or {}).get("sme_review", "pending"), "editions": (pack.get("_meta") or {}).get("editions", []),
        "facets": {f: (pack.get("facets", {}).get(f) or [])[:per_facet] for f in facets},
        "security_objects": (pack.get("security_objects") or [])[:per_facet * 2],
        "release_impact": pack.get("release_impact"), "gaps": pack.get("gaps", []),
    }
