#!/usr/bin/env python3
"""
Test-Case KB Remediation — Phase 1: quality-inventory engine.

KB-wide sibling to scripts/audit_test_suite.py (which audits one job's
outputs/*.json) — this audits the persisted knowledge_base/test_generation/
library itself, filtered to a pilot module set. Read-only: never mutates a
test case, never auto-approves semantic correctness (per the remediation
plan's own instruction) — every dimension is an objective/heuristic check
that defaults to Unknown/Missing rather than guessing, and "decision" is a
suggestion for human review, not an applied action.

Usage:
    python3 scripts/audit_kb_test_library.py [--no-grounding] [--out-dir DIR]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from core.taxonomy_coverage import validate_taxonomy_l3_path, taxonomy_pillar_for_path  # noqa: E402

TC_DIR = ROOT / "knowledge_base" / "test_generation"
OUT_DIR = ROOT / "docs" / "tc_remediation"

# Pilot scope — closest real equivalent in this KB's module naming to the
# review's "Procurement and Payables... Receiving... P2P" pilot (this KB has
# no "Payables" bucket; "Source to Pay" IS the combined P2P bucket). Mapped
# to their expected taxonomy L0 pillar for cross-pillar detection — all four
# Procurement-family buckets canonically belong to the Source-to-Pay process.
PILOT_MODULES = {
    "Source to Pay": "Source to Pay",
    "Receiving": "Source to Pay",
    "Common Procurement": "Source to Pay",
    "Procurement Contracts": "Source to Pay",
    "Self Service Procurement": "Source to Pay",
}

_GENERIC_NAV_PATTERNS = [
    r"\brelevant screen\b", r"\bequivalent action\b", r"\bappropriate (page|screen|module)\b",
    r"\bnavigate to the (module|page|screen)\b(?!.*>)",
]
_WEAK_RESULT_PATTERNS = [
    r"\bas expected\b", r"\bappropriate result\b", r"\bshould work correctly\b",
    r"\bsuccessfully\b\s*$", r"\bworks as intended\b",
]
_FABRICATED_DATA_PATTERNS = ["V1 - Seattle Mfg", "AS54888", "FGI"]  # same legacy leak signal as audit_test_suite.py

_COVERAGE_TYPES = ["Positive", "Negative", "Boundary", "Security", "Integration", "Reconciliation", "Resilience"]


def _blob(val: Any) -> str:
    return json.dumps(val, default=str).lower()


def _classify_ui_type(tc: Dict[str, Any]) -> str:
    """No Redwood/Classic seed data exists anywhere in this codebase (confirmed
    by grep during planning) — the only positive signal available is the
    legacy 'Navigator > ...' breadcrumb pattern, which reliably indicates
    Classic. There is no reliable way to positively confirm Redwood from text
    alone, so this never claims Redwood — only Classic (detected) or Unknown
    (everything else, including cases that may well be Redwood already)."""
    navs = [tc.get("navigation_path", "")]
    for step in tc.get("steps", []) or []:
        navs.append(step.get("navigation_path", "") or "")
    blob = " ".join(navs)
    if re.search(r"Navigator\s*>", blob):
        return "Classic"
    if not blob.strip():
        return "Unknown"
    return "Unknown"


def _validate_taxonomy(tc: Dict[str, Any], expected_pillar: Optional[str]) -> Dict[str, Any]:
    tags = tc.get("taxonomy_l3") or []
    if not tags:
        return {"status": "Missing", "invalid_paths": [], "cross_pillar": []}
    invalid = [t for t in tags if not validate_taxonomy_l3_path(t)]
    cross_pillar = []
    if expected_pillar:
        for t in tags:
            if t in invalid:
                continue
            pillar = taxonomy_pillar_for_path(t)
            if pillar and pillar != expected_pillar:
                cross_pillar.append({"tag": t, "actual_pillar": pillar, "expected_pillar": expected_pillar})
    if invalid:
        status = "Invalid"
    elif cross_pillar:
        status = "Ambiguous"
    else:
        status = "Valid"
    return {"status": status, "invalid_paths": invalid, "cross_pillar": cross_pillar}


def _classify_navigation(tc: Dict[str, Any]) -> str:
    navs = [tc.get("navigation_path", "")]
    for step in tc.get("steps", []) or []:
        navs.append(step.get("navigation_path", "") or "")
    blob = " ".join(n for n in navs if n)
    if not blob.strip():
        return "Missing"
    for pat in _GENERIC_NAV_PATTERNS:
        if re.search(pat, blob, re.IGNORECASE):
            return "Generic"
    return "Present"


def _classify_expected_result(tc: Dict[str, Any]) -> str:
    results = [tc.get("expected_result", ""), tc.get("expected_final_outcome", "")]
    for step in tc.get("steps", []) or []:
        results.append(step.get("expected_result", "") or "")
    blob = " ".join(r for r in results if r)
    if not blob.strip():
        return "Missing"
    for pat in _WEAK_RESULT_PATTERNS:
        if re.search(pat, blob, re.IGNORECASE):
            return "Weak"
    return "Deterministic"


def _classify_test_data(tc: Dict[str, Any]) -> str:
    blob = _blob(tc.get("test_data", ""))
    if any(pat.lower() in blob for pat in _FABRICATED_DATA_PATTERNS):
        return "Fabricated"
    has_step_data = any((step.get("test_data") for step in (tc.get("steps") or [])))
    if tc.get("test_data") or has_step_data:
        return "Executable"
    return "Missing"


def _classify_source(tc: Dict[str, Any], grounder) -> Dict[str, Any]:
    """Reuses the citation-grounding pattern from
    core/impact_analyzer.py's _ground_citations_from_kb (this session's
    work): embed the test case's identifying text, semantic-search
    COLLECTION_ORACLE, tier by similarity. 'Missing' means grounding
    infrastructure was unavailable (no embeddings/no ingested KB), distinct
    from 'INFERRED' (checked, no real match found)."""
    if grounder is None:
        return {"tier": "Missing", "citation": None, "confidence": None}
    query = " ".join(str(x) for x in [
        tc.get("tc_name", ""), tc.get("summary", ""), tc.get("navigation_path", ""),
    ]).strip()
    if len(query) < 15:
        return {"tier": "INFERRED", "citation": None, "confidence": None}
    return grounder(query)


def _make_grounder():
    """Returns a callable(query) -> {"tier", "citation", "confidence"} or
    None if grounding infra isn't available — mirrors
    core/impact_analyzer.py's _GROUND_MIN_SIMILARITY thresholds exactly."""
    try:
        from core.copilot.embeddings import embed_single, embeddings_available
        from core.copilot.vector_store import search, COLLECTION_ORACLE, get_collection
        if not embeddings_available():
            return None
        if get_collection(COLLECTION_ORACLE).count() == 0:
            return None
    except Exception as e:
        print(f"[audit] Source grounding unavailable: {e}", file=sys.stderr)
        return None

    SAME_MODULE_BAR = 0.45  # matches core/impact_analyzer.py's _GROUND_MIN_SIMILARITY
    VERIFIED_MARGIN = 0.15  # matches this session's impact-analysis citation_tier logic

    def grounder(query: str) -> Dict[str, Any]:
        try:
            qvec = embed_single(query)
            hits = search(COLLECTION_ORACLE, qvec, n_results=3)
        except Exception as e:
            print(f"[audit] Grounding query failed: {e}", file=sys.stderr)
            return {"tier": "INFERRED", "citation": None, "confidence": None}
        if not hits:
            return {"tier": "INFERRED", "citation": None, "confidence": None}
        top = hits[0]
        similarity = 1.0 - top.get("distance", 1.0)
        if similarity < SAME_MODULE_BAR:
            return {"tier": "INFERRED", "citation": None, "confidence": round(similarity, 2)}
        meta = top.get("metadata", {})
        url = meta.get("url", "")
        tier = "VERIFIED" if similarity >= SAME_MODULE_BAR + VERIFIED_MARGIN else "SUPPORTED"
        return {"tier": tier, "citation": url or None, "confidence": round(similarity, 2)}

    return grounder


def _suggest_decision(dims: Dict[str, Any]) -> str:
    """Suggestion only — a human reviews the backlog before anything is
    applied. Never auto-approves semantic correctness, per the plan."""
    issues = 0
    if dims["taxonomy"]["status"] in ("Invalid",):
        issues += 2
    elif dims["taxonomy"]["status"] in ("Ambiguous", "Missing"):
        issues += 1
    if dims["source"]["tier"] in ("INFERRED", "Missing"):
        issues += 1
    if dims["navigation"] in ("Generic", "Missing"):
        issues += 1
    if dims["expected_result"] in ("Weak", "Missing"):
        issues += 1
    if dims["test_data"] in ("Fabricated",):
        issues += 2
    elif dims["test_data"] == "Missing":
        issues += 1

    if issues == 0:
        return "Keep"
    if dims["taxonomy"]["status"] == "Invalid" or dims["test_data"] == "Fabricated":
        return "Retag" if dims["taxonomy"]["status"] == "Invalid" else "Update"
    if issues >= 3:
        return "Review"
    return "Update"


def audit_test_case(tc: Dict[str, Any], meta_release: str, expected_pillar: Optional[str], grounder) -> Dict[str, Any]:
    dims = {
        "release": meta_release or "AUTO",
        "ui_type": _classify_ui_type(tc),
        "taxonomy": _validate_taxonomy(tc, expected_pillar),
        "navigation": _classify_navigation(tc),
        "expected_result": _classify_expected_result(tc),
        "test_data": _classify_test_data(tc),
        "coverage_type": tc.get("test_type", "Unknown"),
    }
    dims["source"] = _classify_source(tc, grounder)
    dims["decision"] = _suggest_decision(dims)
    return dims


def run_audit(use_grounding: bool = True) -> Dict[str, Any]:
    grounder = _make_grounder() if use_grounding else None
    if use_grounding and grounder is None:
        print("[audit] Grounding infra unavailable — Source dimension will report 'Missing' for all cases.",
              file=sys.stderr)

    per_case: List[Dict[str, Any]] = []
    files_scanned = 0
    modules_seen: Counter = Counter()

    for f in sorted(TC_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text())
        except Exception as e:
            print(f"[audit] SKIP {f.name}: {e}", file=sys.stderr)
            continue
        meta = data.get("meta") or {}
        module = meta.get("module", "Unknown")
        if module not in PILOT_MODULES:
            continue
        files_scanned += 1
        modules_seen[module] += 1
        release = meta.get("oracle_release") or data.get("oracle_version") or "AUTO"
        expected_pillar = PILOT_MODULES[module]

        for tc in data.get("test_cases", []):
            dims = audit_test_case(tc, release, expected_pillar, grounder)
            per_case.append({
                "tc_id": tc.get("tc_id"),
                "kb_id": data.get("kb_id"),
                "kb_file": f.name,
                "module": module,
                "tc_name": tc.get("tc_name", ""),
                **dims,
            })

    # Ranking: pilot modules already filtered; within-module rank by count of
    # failing dimensions weighted toward Source/Taxonomy/Navigation (the
    # three the review calls out as highest-risk).
    def risk_score(case: Dict[str, Any]) -> int:
        score = 0
        if case["taxonomy"]["status"] == "Invalid":
            score += 3
        elif case["taxonomy"]["status"] in ("Ambiguous", "Missing"):
            score += 2
        if case["source"]["tier"] in ("INFERRED", "Missing"):
            score += 3
        if case["navigation"] in ("Generic", "Missing"):
            score += 2
        if case["expected_result"] in ("Weak", "Missing"):
            score += 1
        if case["test_data"] in ("Fabricated", "Missing"):
            score += 1
        return score

    for case in per_case:
        case["risk_score"] = risk_score(case)
    per_case.sort(key=lambda c: -c["risk_score"])

    dim_summary = {
        "ui_type": Counter(c["ui_type"] for c in per_case),
        "taxonomy_status": Counter(c["taxonomy"]["status"] for c in per_case),
        "source_tier": Counter(c["source"]["tier"] for c in per_case),
        "navigation": Counter(c["navigation"] for c in per_case),
        "expected_result": Counter(c["expected_result"] for c in per_case),
        "test_data": Counter(c["test_data"] for c in per_case),
        "coverage_type": Counter(c["coverage_type"] for c in per_case),
        "decision": Counter(c["decision"] for c in per_case),
    }
    missing_coverage_types = {
        module: [t for t in _COVERAGE_TYPES
                 if Counter(c["coverage_type"] for c in per_case if c["module"] == module).get(t, 0) == 0]
        for module in modules_seen
    }
    missing_coverage_types = {m: gaps for m, gaps in missing_coverage_types.items() if gaps}

    return {
        "pilot_modules": PILOT_MODULES,
        "files_scanned": files_scanned,
        "modules_seen": dict(modules_seen),
        "total_test_cases": len(per_case),
        "dimension_summary": {k: dict(v) for k, v in dim_summary.items()},
        "missing_coverage_types": missing_coverage_types,
        "grounding_used": grounder is not None,
        "cases": per_case,
    }


def write_markdown(report: Dict[str, Any], out_path: Path) -> None:
    lines = [
        "# Pilot Test-Case Quality Inventory",
        "",
        f"Modules: {', '.join(report['pilot_modules'].keys())}",
        f"Files scanned: **{report['files_scanned']}** | Test cases: **{report['total_test_cases']}**",
        f"Source grounding: `{'used (local embeddings)' if report['grounding_used'] else 'unavailable — all Source=Missing'}`",
        "",
        "## Dimension Breakdown",
        "",
    ]
    for dim, counts in report["dimension_summary"].items():
        lines.append(f"**{dim}**")
        lines.append("")
        lines.append("| Value | Count |")
        lines.append("|---|---|")
        for val, count in sorted(counts.items(), key=lambda x: -x[1]):
            lines.append(f"| {val} | {count} |")
        lines.append("")

    if report["missing_coverage_types"]:
        lines += ["## Modules Missing Key Coverage Types", ""]
        for module, gaps in report["missing_coverage_types"].items():
            lines.append(f"- **{module}**: missing {', '.join(gaps)}")
        lines.append("")

    lines += ["## Top 30 Highest-Risk Test Cases", "",
              "| Risk | Module | tc_id | Name | Taxonomy | Source | Navigation | Expected Result | Decision |",
              "|---|---|---|---|---|---|---|---|---|"]
    for c in report["cases"][:30]:
        lines.append(
            f"| {c['risk_score']} | {c['module']} | {c['tc_id']} | {c['tc_name'][:40]} | "
            f"{c['taxonomy']['status']} | {c['source']['tier']} | {c['navigation']} | "
            f"{c['expected_result']} | {c['decision']} |"
        )

    out_path.write_text("\n".join(lines) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-grounding", action="store_true", help="Skip Source-dimension embedding grounding (faster)")
    ap.add_argument("--out-dir", default=None, help="Output directory (default: docs/tc_remediation)")
    args = ap.parse_args()

    out_dir = Path(args.out_dir) if args.out_dir else OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    report = run_audit(use_grounding=not args.no_grounding)

    today = date.today().isoformat()
    json_out = out_dir / f"pilot_backlog_{today}.json"
    md_out = out_dir / f"pilot_backlog_{today}.md"

    json_out.write_text(json.dumps(report, indent=2, default=str))
    write_markdown(report, md_out)

    print(f"Audit complete. {report['total_test_cases']} test cases across {report['files_scanned']} files.")
    print(f"JSON report: {json_out}")
    print(f"Markdown summary: {md_out}")


if __name__ == "__main__":
    main()
