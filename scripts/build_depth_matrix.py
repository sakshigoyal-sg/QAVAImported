#!/usr/bin/env python3
"""Measure Oracle knowledge depth: 14 dimensions x modules, grouped into the six priority pillars (A2 step 1).

Every cell is one of: documented (a cited local source item exists), inferred (relationship derived by name match or co-mention; the
evidence is listed and the cell is labelled), gap (no authorised local source), source_missing (needs a source decision). Nothing is
filled from model memory. The output carries counts and chapter URLs only, no Oracle text, but it is CONTROLLED (derived from the restricted corpus; never committed) until a publication decision is recorded. Cells measure evidence presence, never
correctness or implementation completeness; every pack stays sme_review: pending.

Usage: build_depth_matrix.py [--root DIR] [--check]    (reads controlled packs from DIR, default this checkout; writes data/oracle_knowledge/depth_matrix.json)
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402
OUT = (ka.external_root() or ROOT) / "data" / "oracle_knowledge" / "depth_matrix.json"

DIMENSIONS = ["business_purpose_lifecycle", "enterprise_structures", "functional_configuration", "setup_dependencies", "business_objects",
              "roles_security", "navigation", "approvals", "business_rules", "integrations", "exceptions", "cross_module_dependencies",
              "testing_automation", "implementation_release"]
STATES = ("documented", "inferred", "gap", "source_missing")

PILLARS = {  # priority pillar -> module names in modules/index.json
    "core_hr": ["Global Human Resources"],
    "financials": None,  # every index entry with pillar Financials
    "procurement": ["Procurement"],
    "order_management": ["Order Management", "Order Promising", "Shipping"],
    "scm_manufacturing": ["Manufacturing", "Maintenance", "Inventory Management", "Cost Management", "Quality Management", "Product Development",
                          "Product Management", "Receiving", "Replenishment Planning", "Supply Planning", "Supply Chain Planning", "Demand Management",
                          "Supply Chain Collaboration", "SCM Common"],
    "projects": None,  # every index entry with pillar Projects
}
KEYWORD = {
    "enterprise_structures": re.compile(r"enterprise structure|business unit|legal entit|legal employer|ledger|organization hierarch|reference data set|enterprise|location", re.I),
    "approvals": re.compile(r"approv|workflow|notification", re.I),
}
FACET_FOR = {"functional_configuration": "configuration", "roles_security": "security", "navigation": "navigation",
             "business_rules": "business_rules", "integrations": "integrations", "exceptions": "exceptions"}


def _json(p: Path):
    """Read a dataset file from the given root, falling back to this checkout for shipped (git-tracked) data."""
    if not p.exists():
        try:
            p = ROOT / p.relative_to(_json.root)
        except ValueError:
            pass
    return json.loads(p.read_text(encoding="utf-8"))


_json.root = ROOT


def pillar_of(entry: dict) -> str:
    for pillar, names in PILLARS.items():
        if names is None:
            if entry["pillar"] == {"financials": "Financials", "projects": "Projects"}[pillar]:
                return pillar
        elif entry["module"] in names:
            return pillar
    return "other"


STRENGTHS = ("strong", "moderate", "thin", "none")


def cell(state: str, evidence: list, basis: str = "") -> dict:
    """strength counts DISTINCT evidence items (chapters, registry areas): 3+ strong, 2 moderate, 1 thin. A thin cell is a mention, not depth."""
    n = len(set(evidence))
    strength = "none" if not evidence else ("strong" if n >= 3 else "moderate" if n == 2 else "thin")
    return {"state": state, "evidence_count": len(evidence), "distinct_evidence": n, "strength": strength, "evidence": sorted(set(evidence))[:3], "basis": basis}


def build(root: Path) -> dict:
    _json.root = root
    kd = root / "data" / "oracle_knowledge"
    idx = _json(kd / "modules" / "index.json")["modules"]
    setup = {m["module"]: m for m in _json(kd / "upl_intelligence" / "module_setup_map.json")["modules"]}
    cross = _json(kd / "process_models" / "cross_module.json")
    flow_ev = {}
    for f in cross["flows"].values():
        for st in f["stages"]:
            for m in st.get("modules", []):
                flow_ev.setdefault(m["module"], []).extend(l["evidence_url"] for l in m.get("links", []) if l.get("evidence_url"))
    core_hr = _json(kd / "process_models" / "core_hr.json")
    treq = {}
    tr_path = kd / "testing_requirements.json"
    if tr_path.exists():
        treq = _json(tr_path)["modules"]
    modules = []
    for e in idx:
        pillar = pillar_of(e)
        if pillar == "other":
            continue
        pack = _json(kd / "modules" / e["file"])
        facets = pack.get("facets", {})
        cells = {}
        cells["business_purpose_lifecycle"] = (cell("documented", [f"process_models/core_hr.json:{p['id']}" for p in core_hr["processes"]], "lifecycle phases from Oracle guide chapters")
                                              if pillar == "core_hr" else cell("gap", [], "no process model for this module in local corpus"))
        cells["business_objects"] = (cell("documented", [f"process_models/core_hr.json:objects ({len(core_hr['objects'])})"], "object model from Oracle guide chapters")
                                    if pillar == "core_hr" else cell("gap", [], "no object model for this module"))
        for dim, facet in FACET_FOR.items():
            items = facets.get(facet) or []
            cells[dim] = cell("documented", [i["source_url"] for i in items], f"verbatim quotes, facet {facet}") if items else cell("gap", [], f"facet {facet}: no sentence in local excerpts")
        texts = [(i, "\n".join(x.get("text", "") for x in (facets.get(f) or []))) for i, f in enumerate(("configuration", "prerequisites", "business_rules"))]
        blob = "\n".join(t for _, t in texts)
        for dim in ("enterprise_structures", "approvals"):
            hits = [m.group(0).lower() for m in KEYWORD[dim].finditer(blob)]
            urls = [i["source_url"] for f in ("configuration", "prerequisites", "business_rules") for i in (facets.get(f) or []) if KEYWORD[dim].search(i.get("text", ""))]
            cells[dim] = cell("documented", urls, f"keyword match in cited quotes ({len(set(hits))} terms)") if urls else cell("gap", [], "no cited sentence mentions this")
        s = setup.get(e["module"], {})
        reg = s.get("registry") or []
        cells["setup_dependencies"] = (cell("inferred", [f"{r}" for r in reg], "UPL registry areas joined to the module by name match; carries no ordering")
                                      if reg else cell("gap", [], s.get("gap", "no registry areas for this module")))
        cells["cross_module_dependencies"] = (cell("inferred", flow_ev[e["module"]], "taxonomy task name found in a cited chapter; flow membership, not asserted as dependency order")
                                             if flow_ev.get(e["module"]) else cell("gap", [], "no taxonomy-linked flow evidence"))
        reqs = list(treq.get(e["module"], [])) + (treq.get("Core HR (functional pack)", []) if pillar == "core_hr" else [])
        cells["testing_automation"] = (cell("inferred", [r["source_url"] for r in reqs], f"{len(reqs)} template-derived test requirements, each tied to one cited premise; labelled inference, not Oracle guidance")
                                       if reqs else cell("gap", [], "no testing requirements derived (no qualifying cited premise)"))
        rel = e.get("release_26d_features", 0)
        cells["implementation_release"] = cell("documented", [f"release_26d_features:{rel}"], "26D features linked to this module") if rel else cell("gap", [], "no 26D features linked")
        modules.append({"module": e["module"], "pillar": pillar, "chapters_local": e["chapters"], "cells": cells})
    return {"modules": modules}


def summarise(modules: list) -> dict:
    by = {}
    for m in modules:
        p = by.setdefault(m["pillar"], {"modules": 0, "dimensions": {d: Counter() for d in DIMENSIONS}})
        p["modules"] += 1
        for d in DIMENSIONS:
            p["dimensions"][d][m["cells"][d]["state"]] += 1
    out = {}
    for pillar, v in by.items():
        total = v["modules"] * len(DIMENSIONS)
        counts = Counter()
        for d in DIMENSIONS:
            counts.update(v["dimensions"][d])
        strong = sum(1 for m in modules if m["pillar"] == pillar for d in DIMENSIONS if m["cells"][d]["strength"] == "strong")
        thin = sum(1 for m in modules if m["pillar"] == pillar for d in DIMENSIONS if m["cells"][d]["strength"] == "thin")
        out[pillar] = {"modules": v["modules"], "cells": total, "strong_cells": strong, "thin_cells": thin, "strong_pct": round(100 * strong / total, 1), "by_state": {s: counts.get(s, 0) for s in STATES},
                       "evidence_coverage_pct": round(100 * (counts["documented"] + counts["inferred"]) / total, 1),
                       "documented_pct": round(100 * counts["documented"] / total, 1),
                       "dimensions": {d: {s: v["dimensions"][d].get(s, 0) for s in STATES} for d in DIMENSIONS}}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.external_root() or ROOT))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    data = build(Path(a.root))
    result = {"_meta": {"purpose": "evidence presence per knowledge dimension, not correctness or completeness", "generated_by": "scripts/build_depth_matrix.py",
                        "contains": "counts and identifiers only, no Oracle text", "sme_review": "pending", "dimensions": DIMENSIONS, "states": list(STATES), "strengths": list(STRENGTHS), "strength_reading": "strong = 3+ distinct evidence items, moderate = 2, thin = 1 (a mention, not depth)",
                        "reading": "documented = a cited local source item exists; inferred = derived by name match/co-mention; gap = no authorised local source; source_missing = needs a source decision"},
              "summary": summarise(data["modules"]), "modules": data["modules"]}
    text = json.dumps(result, indent=1) + "\n"
    if a.check:
        return 0 if OUT.exists() and OUT.read_text(encoding="utf-8") == text else 1
    OUT.write_text(text, encoding="utf-8")
    for p, s in result["summary"].items():
        print(f"{p:18} modules={s['modules']:2} documented={s['documented_pct']:5}% evidence={s['evidence_coverage_pct']:5}% strong={s['strong_pct']:5}% thin={s['thin_cells']:3} {s['by_state']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
