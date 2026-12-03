"""Read-only lookup over the OMBP intelligence map (data/oracle_knowledge/ombp_intelligence/), for InfoBeans internal reporting and
test-planning tools.

Deliberately NOT wired into get_context, prompts, the vector store or any customer-facing output: the source lists Oracle's OMBP names, no
rights confirmation is recorded (ADR-100 row infobeans_internal_ombp_workbooks: reuse held) and every inference is sme_review pending.
Evidence classes are returned with every record: `documented` (source fields) versus `inferred` (name matches, keyword links to module
packs). An automation flag is a claim from the source, not a verified executable fact; `executable_verified` is always False
until the automation repository can be read.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

_DIR = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "ombp_intelligence"
_cache: dict = {}


def _load(name: str) -> dict:
    if name not in _cache:
        try:
            _cache[name] = json.loads((_DIR / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache[name] = {}
    return _cache[name]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def list_ombps(industry: Optional[str] = None, pillar: Optional[str] = None) -> List[dict]:
    out = []
    for o in _load("ombp_catalog.json").get("ombps", []):
        if industry and industry not in o["documented"]["listed_for_industries"]:
            continue
        if pillar and pillar not in (o["documented"]["navigator_pillar"], o["inferred"]["fusion_pillar"]):
            continue
        out.append(o)
    return out


def find_ombp(name: str) -> Optional[dict]:
    """Exact (normalised) match on any spelling the workbooks use; None when absent."""
    n = _norm(name)
    for o in _load("ombp_catalog.json").get("ombps", []):
        if n == _norm(o["name"]) or n == _norm(o["canonical_key"]) or any(n == _norm(s) for s in o["spellings"]):
            return o
    return None


def ombps_for_module(module: str) -> List[dict]:
    """OMBPs whose keyword-inferred Fusion modules include the module (inferred, not a verified dependency)."""
    m = _norm(module)
    return [o for o in _load("ombp_catalog.json").get("ombps", []) if any(_norm(x) == m for x in o["inferred"]["fusion_modules"])]


def industry_coverage(industry: str) -> Optional[dict]:
    """Recomputed Navigator coverage next to the figure the workbook states, with the not-covered names."""
    return (_load("ombp_industry_matrix.json").get("industries") or {}).get(industry)


def automation_gaps() -> dict:
    return _load("ombp_automation_gaps.json")


def status() -> dict:
    meta = _load("ombp_catalog.json").get("_meta") or {}
    return {"sme_review": meta.get("sme_review"), "reuse_status": meta.get("reuse_status"), "executable_coverage": meta.get("executable_coverage")}


def setup_areas_for_ombp(name: str) -> List[dict]:
    """Registry setup areas behind an OMBP: OMBP -> keyword-inferred module packs -> module_setup_map. Two inferred joins, so the result is
    a pointer for a human to review, never a verified dependency. Modules with no registry task files come back with their `gap`."""
    from core.oracle_setup_intelligence import setup_areas_for_module
    o = find_ombp(name)
    return [r for r in (setup_areas_for_module(m) for m in (o["inferred"]["fusion_modules"] if o else [])) if r]
