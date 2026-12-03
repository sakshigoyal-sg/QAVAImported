"""Read-only access to the structured Oracle process models (data/oracle_knowledge/process_models/).

Built by scripts/build_process_models.py from the already-stored local corpus (no network, no LLM). Elements carry a `basis`:
verified_quote, verified_cooccurrence, inferred or modelling_vocabulary, and sme_review: pending. This module never adds a fact:
it selects and trims stored elements, and returns None when nothing matches (absence is reported, not invented).
Consumed through core/knowledge_service.get_context (GroundedContext.process_intelligence); features do not call it directly.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

_DIR = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "process_models"
_cache: Dict[str, dict] = {}
PROMPT_DIMS = ("prerequisites", "business_rules", "validation", "execution_stages")


def _load(name: str) -> dict:
    if name not in _cache:
        try:
            _cache[name] = json.loads((_DIR / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache[name] = {}
    return _cache[name]


def _tok(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 3}


def list_core_hr_processes() -> List[dict]:
    return [{"id": p["id"], "name": p["name"], "phase": p["phase"], "gaps": p["gaps"]} for p in _load("core_hr.json").get("processes", [])]


def get_core_hr_process(pid: str) -> Optional[dict]:
    return next((p for p in _load("core_hr.json").get("processes", []) if p["id"] == pid), None)


def find_core_hr_processes(text: str, k: int = 2, pillar: Optional[str] = None) -> List[dict]:
    """Processes whose name, source topics or named objects the text mentions. A resolved non-HCM pillar vetoes (a Financials
    business unit is not a Core HR one). Needs at least one whole-phrase hit on a process name/topic/object, not a stray word."""
    if pillar and pillar.strip().lower() not in ("hcm", "human capital management", "general", ""):
        return []
    q = " " + re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()) + " "
    q = re.sub(r"\s+", " ", q)
    scored = []
    for p in _load("core_hr.json").get("processes", []):
        s = 0
        for tp in p["source_topics"] + [p["id"]]:
            ph = tp.replace("_", " ")
            if f" {ph} " in q or f" {ph}s " in q:
                s += 4
        for w in {t for t in _tok(p["name"]) if t not in ("and", "with", "workers")}:
            if f" {w} " in q or f" {w}s " in q:
                s += 2
        for o in p["dimensions"]["business_objects"][:8]:
            ph = o["object"].lower()
            if " " in ph and f" {ph} " in q:
                s += 3
        if s >= 4:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:k]]


def _compact(p: dict, per_dim: int) -> dict:
    d = p["dimensions"]
    return {"id": p["id"], "name": p["name"], "basis": "verified_quote", "sme_review": "pending",
            "dimensions": {dim: [{"quote": " ".join(e["quote"].split()), "source_url": e["source_url"]} for e in d[dim][:per_dim]] for dim in PROMPT_DIMS if d[dim]},
            "objects": [o["object"] for o in d["business_objects"][:6]], "touches_modules": [m["module"] for m in p["touches_modules"]],
            "gaps": p["gaps"]}


def module_flows(module: str) -> List[dict]:
    """End-to-end flows (Record to Report, Source to Pay, Order to Cash, Plan to Produce) whose stages the module appears in."""
    out = []
    for name, fl in _load("cross_module.json").get("flows", {}).items():
        if module in fl["modules_with_evidence"]:
            stages = [f"{s['l1']} / {s['l2']}" for s in fl["stages"] if any(m["module"] == module for m in s["modules"])]
            out.append({"process": name, "stages": stages[:4], "basis": "taxonomy + chapter-title match", "sme_review": "pending"})
    return out


def module_dependencies(module: str, limit: int = 4) -> List[dict]:
    rels = [r for r in _load("module_relationships.json").get("relationships", []) if module in (r["from_module"], r["to_module"])]
    return [{"from": r["from_module"], "relation": r["relation"], "to": r["to_module"], "support": r["support"],
             "quote": " ".join(r["evidence"][0]["quote"].split())[:240], "source_url": r["evidence"][0]["source_url"], "basis": "verified_cooccurrence"} for r in rels[:limit]]


def get_process_intelligence(query: str, module: str = "", canonical_module: str = "", pillar: Optional[str] = None, per_dim: int = 2) -> Optional[dict]:
    """Compact process context for one generation call, or None when no stored model matches."""
    procs = [_compact(p, per_dim) for p in find_core_hr_processes(f"{query} {module}", pillar=pillar)]
    from core.oracle_module_intelligence import find_pack_entry
    entry = find_pack_entry(module, canonical_module)
    mname = entry["module"] if entry else ""
    flows = module_flows(mname) if mname else []
    deps = module_dependencies(mname) if mname else []
    if not (procs or flows or deps):
        return None
    return {"core_hr_processes": procs, "module": mname, "flows": flows, "dependencies": deps,
            "note": "stored verbatim quotes and co-mentions; machine-verified, not SME-reviewed; not a statement of Oracle behaviour for a specific release"}
