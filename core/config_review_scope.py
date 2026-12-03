"""Limits a Configuration Review's release context to a project's own modules.

Without a project (or a project with no test-case modules) nothing is filtered, so
reviews of an ad-hoc upload keep the whole-release view.
"""
import re
from typing import Dict, List, Optional

# label (lowercase) -> alternative stem sets; a register module key matches when it contains
# every stem of any one set. Labels not listed use their own words.
_LABEL_STEMS: Dict[str, List[List[str]]] = {
    "fixed assets": [["asset"]],
    "general ledger": [["ledger"]],
    "advanced financial controls": [["advanced", "financial", "control"], ["risk"]],
    "payables": [["payable"]],
    "accounts payable": [["payable"]],
    "payments": [["payment"]],
    "payment processing": [["payment"]],
    "cash management": [["cash"]],
    "expenses": [["expense"]],
    "revenue management": [["revenue", "management"]],
}
_EXCLUDE_STEMS = {"project", "maintenance", "billing", "lease", "supplier", "manufacturing"}
_OUT_OF_SCOPE_AREA_TERMS = (
    "purchase order", "requisition", "legal employer", "consolidation", "budget", "ar accounting",
    "receivable", "customer", "sales order", "payroll", "absence", "order fulfillment",
    "billing", "supplier portal", "supplier registration", "configuration validation",
)
_AREA_RENAMES = {"AP/AR Approval Routing": "AP Approval Routing", "AP/AR Tax Lines": "AP Tax Lines"}


def _stems(text: str) -> set:
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in re.findall(r"[a-z]+", (text or "").lower())}


def _matches(key: str, labels: List[str]) -> bool:
    ks = _stems(key)
    if ks & _EXCLUDE_STEMS:
        return False
    for label in labels:
        for stem_set in _LABEL_STEMS.get(label.strip().lower(), [sorted(_stems(label))]):
            if stem_set and all(s in ks for s in stem_set):
                return True
    return False


def project_module_labels(project_id: int) -> List[str]:
    """Distinct module labels of the project's own test cases (empty when it has none)."""
    try:
        from core.knowledge_graph.evidence_queries import find_test_cases_for_project
        return sorted({str((e.get("props") or {}).get("module") or "").strip()
                       for e in find_test_cases_for_project(str(project_id))} - {""})
    except Exception:
        return []


def scope_release_catalog(catalog: Optional[dict], labels: List[str], change_ids: Optional[set] = None) -> Optional[dict]:
    if not catalog or not catalog.get("available") or not labels:
        return catalog
    modules = {k: v for k, v in (catalog.get("modules") or {}).items() if _matches(k, labels)}
    if change_ids:
        # The project's own release analysis names the changes that apply to it; the review follows it.
        modules = {k: [f for f in v if f.get("feature_id") in change_ids] for k, v in (catalog.get("modules") or {}).items()}
        modules = {k: v for k, v in modules.items() if v}
    feats = [f for fs in modules.values() for f in fs]
    opt_in = sum(1 for f in feats if f.get("opt_in_required"))
    ai = catalog.get("ai_summary") or {}
    agents = []
    seen: set = set()
    for key, fs in modules.items():
        for f in fs:
            if f.get("is_ai_related") and f.get("feature_name") not in seen:
                seen.add(f.get("feature_name"))
                agents.append({
                    "agent_name": f.get("feature_name"), "module": key,
                    "description": f.get("description") or "",
                    "enablement": "Opt-in required" if f.get("opt_in_required") else "Included in the release",
                    "risk_level": {"high": "High", "medium": "Medium", "low": "Low"}.get(str(f.get("testing_priority")).lower(), "Medium"),
                    "source_citation": f.get("oracle_reference") or "",
                })
    return {
        **catalog, "modules": modules,
        "counts": {"total": len(feats), "opt_in": opt_in, "mandatory": len(feats) - opt_in},
        "ai_summary": {"release": catalog.get("release"), "agent_count": len(agents),
                       "agents_carried_from": None, "agents": agents, "ai_related_feature_count": 0},
    }


def _keep_area(name: str) -> bool:
    low = name.lower()
    return not any(t in low for t in _OUT_OF_SCOPE_AREA_TERMS)


def scope_impact(impact: dict, labels: List[str]) -> dict:
    """Drops process areas that belong to pillars outside the project and recomputes what they feed."""
    if not labels or not impact:
        return impact
    areas = []
    for a in impact.get("impacted_areas") or []:
        if _keep_area(a["area"]):
            areas.append({**a, "area": _AREA_RENAMES.get(a["area"], a["area"])})
    items = []
    for it in impact.get("impacted_items") or []:
        pa = [_AREA_RENAMES.get(x, x) for x in it.get("process_areas", []) if _keep_area(x)]
        items.append({**it, "process_areas": pa})
    out = {**impact, "impacted_areas": areas, "impacted_items": items,
           "high_risk_count": sum(1 for a in areas if a["severity"] == "HIGH")}
    high = [a["area"] for a in areas if a["severity"] == "HIGH"][:5]
    recs = []
    for r in impact.get("recommendations") or []:
        recs.append("HIGH priority test areas: " + "; ".join(high) if r.startswith("HIGH priority test areas") else r)
    out["recommendations"] = recs
    return out
