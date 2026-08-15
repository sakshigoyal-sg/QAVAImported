"""
Taxonomy Coverage — cross-references data/oracle_taxonomy.json's L3 leaf
processes (1,077 of them across 14 L0 pillars) against live, SME-approved KB
test-generation entries to answer "does every L3 process have a test case
yet." Each KB test case is tagged with the L3 process(es) it covers by
core/knowledge_base.py::_tag_taxonomy_l3 (via
core/knowledge_service.py::resolve_taxonomy_l3), at write time for new
entries and by scripts/backfill_taxonomy_l3.py for entries that pre-date that
wiring.

Only verified_by_human=True (SME-approved, i.e. actually live) entries count
as coverage — this matches the review-gate architecture the rest of the KB
goes through (docs/DECISIONS.md): a case sitting in the pending review queue
does not count as "this L3 process is covered" until a human has approved it.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

_DATA_DIR = Path(__file__).parent.parent / "data"
_TAXONOMY_PATH = _DATA_DIR / "oracle_taxonomy.json"
_KB_TG_DIR = Path(__file__).parent.parent / "knowledge_base" / "test_generation"

_taxonomy_cache: Optional[dict] = None
_all_l3_paths_cache: Optional[dict] = None


def _load_taxonomy() -> dict:
    global _taxonomy_cache
    if _taxonomy_cache is None:
        with open(_TAXONOMY_PATH, "r", encoding="utf-8") as f:
            _taxonomy_cache = json.load(f)
    return _taxonomy_cache


def _all_l3_paths() -> dict:
    """Every real 'L0 > L1 > L2 > L3' path in the canonical taxonomy, mapped
    to its L0 pillar — the full universe (not just covered), used to validate
    a tag string rather than compute coverage against it."""
    global _all_l3_paths_cache
    if _all_l3_paths_cache is not None:
        return _all_l3_paths_cache
    taxonomy = _load_taxonomy()
    paths = {}
    for pillar_name, pillar in taxonomy.items():
        for l1_name, l2s in (pillar.get("l1s") or {}).items():
            for l2_name, l3_list in (l2s or {}).items():
                for l3_name in (l3_list or []):
                    key = f"{pillar_name} > {l1_name} > {l2_name} > {l3_name}"
                    paths[key] = pillar_name
    _all_l3_paths_cache = paths
    return paths


def _covered_l3_set() -> set:
    """Set of 'L0 > L1 > L2 > L3' strings covered by at least one live,
    SME-approved KB test case."""
    covered = set()
    if not _KB_TG_DIR.exists():
        return covered
    for f in _KB_TG_DIR.glob("*.json"):
        try:
            data = json.loads(f.read_text())
        except Exception:
            continue
        if not data.get("verified_by_human"):
            continue
        for tc in data.get("test_cases", []):
            for tag in (tc.get("taxonomy_l3") or []):
                covered.add(tag)
    return covered


def compute_coverage() -> dict:
    """Walk the full taxonomy tree and compute covered/total L3 counts at
    every level (L0/L1/L2/L3), plus the per-L3-leaf covered flag needed for a
    drill-down UI. A non-leaf node (L0/L1/L2) counts as "covered" once at
    least one L3 beneath it has a test case — that's the definition the
    top-level stats bar uses to answer "how many L0/L1/L2/L3 are covered out
    of the overall count," not just the L3 total. Returns:
    {
      "total_l0": int, "covered_l0": int,
      "total_l1": int, "covered_l1": int,
      "total_l2": int, "covered_l2": int,
      "total_l3": int, "covered_l3": int, "coverage_pct": float,
      "pillars": {
        "<L0 name>": {
          "code": str, "total_l3": int, "covered_l3": int, "coverage_pct": float,
          "l1s": {
            "<L1 name>": {
              "total_l3": int, "covered_l3": int,
              "l2s": { "<L2 name>": {"total_l3": int, "covered_l3": int, "l3s": [{"name": str, "covered": bool}, ...]} }
            }
          }
        }
      }
    }
    """
    taxonomy = _load_taxonomy()
    covered_set = _covered_l3_set()

    total_l3 = covered_l3 = 0
    total_l1 = covered_l1 = 0
    total_l2 = covered_l2 = 0
    covered_l0 = 0
    pillars_out = {}
    for pillar_name, pillar in taxonomy.items():
        pillar_total = pillar_covered = 0
        l1s_out = {}
        for l1_name, l2s in (pillar.get("l1s") or {}).items():
            l1_total = l1_covered = 0
            l2s_out = {}
            for l2_name, l3_list in (l2s or {}).items():
                l2_total = l2_covered = 0
                l3s_out = []
                for l3_name in (l3_list or []):
                    key = f"{pillar_name} > {l1_name} > {l2_name} > {l3_name}"
                    is_covered = key in covered_set
                    l3s_out.append({"name": l3_name, "covered": is_covered})
                    l1_total += 1
                    l2_total += 1
                    if is_covered:
                        l1_covered += 1
                        l2_covered += 1
                l2s_out[l2_name] = {"total_l3": l2_total, "covered_l3": l2_covered, "l3s": l3s_out}
                total_l2 += 1
                if l2_covered:
                    covered_l2 += 1
            l1s_out[l1_name] = {
                "total_l3": l1_total, "covered_l3": l1_covered, "l2s": l2s_out,
            }
            pillar_total += l1_total
            pillar_covered += l1_covered
            total_l1 += 1
            if l1_covered:
                covered_l1 += 1
        pillars_out[pillar_name] = {
            "code": pillar.get("code", ""),
            "total_l3": pillar_total, "covered_l3": pillar_covered,
            "coverage_pct": round(100 * pillar_covered / pillar_total, 1) if pillar_total else 0.0,
            "l1s": l1s_out,
        }
        total_l3 += pillar_total
        covered_l3 += pillar_covered
        if pillar_covered:
            covered_l0 += 1

    return {
        "total_l0": len(taxonomy), "covered_l0": covered_l0,
        "total_l1": total_l1, "covered_l1": covered_l1,
        "total_l2": total_l2, "covered_l2": covered_l2,
        "total_l3": total_l3, "covered_l3": covered_l3,
        "coverage_pct": round(100 * covered_l3 / total_l3, 1) if total_l3 else 0.0,
        "pillars": pillars_out,
    }


def uncovered_l3_for_pillar(l0_name: str) -> list:
    """Flat list of uncovered L3 leaves for one L0 pillar — the direct input
    a gap-closing generation script needs (e.g. scripts/seed_e2e_flows.py's
    future bulk runs)."""
    taxonomy = _load_taxonomy()
    pillar = taxonomy.get(l0_name)
    if not pillar:
        return []
    covered_set = _covered_l3_set()
    gaps = []
    for l1_name, l2s in (pillar.get("l1s") or {}).items():
        for l2_name, l3_list in (l2s or {}).items():
            for l3_name in (l3_list or []):
                key = f"{l0_name} > {l1_name} > {l2_name} > {l3_name}"
                if key not in covered_set:
                    gaps.append({"l1": l1_name, "l2": l2_name, "l3": l3_name})
    return gaps


def validate_taxonomy_l3_path(path: str) -> bool:
    """True if `path` (an 'L0 > L1 > L2 > L3' string, the exact format
    core/knowledge_service.py::resolve_taxonomy_l3 writes to tc['taxonomy_l3'])
    is a real leaf in data/oracle_taxonomy.json. Used by the KB remediation
    audit (scripts/audit_kb_test_library.py) to flag invalid taxonomy tags —
    this is a pure membership check, no semantic judgment about whether the
    test case actually exercises that process."""
    return path in _all_l3_paths()


def taxonomy_pillar_for_path(path: str) -> Optional[str]:
    """The L0 pillar name for a valid taxonomy_l3 path, or None if the path
    isn't valid. Used to detect cross-pillar mismatches: a test case whose
    module clearly belongs to one pillar but is tagged with an L3 path from
    a different pillar."""
    return _all_l3_paths().get(path)
