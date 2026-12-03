"""Read-only lookup over the Oracle Fusion Setup Configuration Registry task hierarchy (data/oracle_knowledge/upl_intelligence/).

Built by scripts/build_upl_intelligence.py from the pinned oracle/Fusion-Setup-Configuration-Registry commit (UPL-1.0). Each task is a
name Oracle publishes plus the load mode Oracle declares (FSM, REST, HDL, FBDI, ESS, CXIMPORT). Verification level
`machine_extracted_from_vendor_file`, sme_review pending.

What this is NOT: Oracle publishes no inter-task ordering for ERP/SCM tasks in this source, so this module never returns or implies one;
the load mode is a hint for choosing a test route, not a recommendation; a task that is missing here is not missing from Oracle (the
catalog lists more tasks than have a task file).

Consumed through core/knowledge_service.get_context (GroundedContext.setup_intelligence). The source gate (core/source_authorization.py,
oracle_github_upl / runtime_retrieval) must pass, otherwise nothing is returned.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import List, Optional

_MAP_FILE = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "upl_intelligence" / "module_setup_map.json"
_FILE = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "upl_intelligence" / "setup_task_hierarchy.json"
MIN_TERMS = 2
MIN_SCORE = 5.0
_STOP = set("the and for are with that this what which when how does you your can will not from into have has was were its use used using should "
            "would could about between within who whom their there then than them they but any all oracle fusion cloud manage setup set up "
            "configure configuration test tests case cases create process".split())
# QAVA pillar -> (registry pillar, offering or None)
_PILLAR_SCOPE = {"financials": [("ERP", "Financials")], "projects": [("ERP", "Project Financial Management")], "procurement": [("SCM", "Procurement")],
                 "scm": [("SCM", None)], "hcm": [("HCM", None)], "cx": [("CX", None)]}
_state: dict = {}


def _tokens(text: str) -> list:
    out = []
    for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower()):
        if w in _STOP:
            continue
        out.append(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def _load() -> dict:
    if "idf" in _state:  # not `if _state`: setup_areas_for_module() caches its own key first and must not make the task index look loaded
        return _state
    _state.update({"tasks": [], "idf": {}, "avg": 1.0, "meta": {}})
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _state
    meta = data.get("_meta") or {}
    src = meta.get("source_dir") or {}
    _state["meta"] = {"repo": src.get("repo"), "commit": src.get("commit"), "licence": src.get("licence"), "copyright": src.get("copyright"),
                      "verification_level": meta.get("verification_level"), "sme_review": meta.get("sme_review", "pending")}
    for pillar, offerings in (data.get("pillars") or {}).items():
        for offering, areas in offerings.items():
            for area, body in areas.items():
                for t in body.get("tasks") or []:
                    toks = _tokens(f"{t.get('task_name', '')} {t.get('task_name', '')} {area} {offering}")
                    _state["tasks"].append({"pillar": pillar, "offering": offering, "area": area, "area_code": body.get("functional_area_code"),
                                            "task": t, "tf": Counter(toks), "len": len(toks)})
    tasks = _state["tasks"]
    df = Counter(w for t in tasks for w in t["tf"])
    n = max(len(tasks), 1)
    _state["idf"] = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
    _state["avg"] = sum(t["len"] for t in tasks) / n if tasks else 1.0
    return _state


def _in_scope(t: dict, pillar: Optional[str]) -> bool:
    scope = _PILLAR_SCOPE.get((pillar or "").strip().lower())
    if not scope:
        return True
    return any(t["pillar"] == p and (o is None or t["offering"] == o) for p, o in scope)


def _gate_ok() -> bool:
    try:
        from core.source_authorization import decision
        return bool(decision("oracle_github_upl", "runtime_retrieval")["allowed"])
    except Exception:
        return False  # an unreadable registry blocks, it does not allow


def find_setup_tasks(query: str, pillar: Optional[str] = None, k: int = 5) -> List[dict]:
    """Top k registry tasks for a question. [] when the gate blocks, the index is missing, or nothing clears the relevance bar
    (a question with no setup-task vocabulary gets nothing rather than a weak guess)."""
    if not _gate_ok():
        return []
    st = _load()
    q = [w for w in dict.fromkeys(_tokens(query)) if w in st["idf"]]
    if len(q) < MIN_TERMS:
        return []
    scored = []
    for t in st["tasks"]:
        if not _in_scope(t, pillar):
            continue
        matched = [w for w in q if w in t["tf"]]
        if len(matched) < MIN_TERMS:
            continue
        s = sum(st["idf"][w] * (t["tf"][w] * 2.2) / (t["tf"][w] + 1.2 * (0.25 + 0.75 * t["len"] / st["avg"])) for w in matched)
        if s >= MIN_SCORE:
            scored.append((s, t))
    scored.sort(key=lambda x: (-x[0], x[1]["task"].get("task_code") or ""))
    out = []
    for s, t in scored[:k]:
        tk = t["task"]
        out.append({"task_code": tk.get("task_code"), "task_name": tk.get("task_name"), "pillar": t["pillar"], "offering": t["offering"],
                    "functional_area": t["area"], "functional_area_code": t["area_code"], "load_mode": tk.get("dataloader_import_mode"),
                    "execution_mode": tk.get("execution_mode"),
                    "business_objects": tk.get("business_objects"), "security_codes": tk.get("security_codes"), "skill_id": tk.get("skill_id"), "path": tk.get("path"), "score": round(s, 3)})
    return out


def setup_areas_for_module(module: str) -> Optional[dict]:
    """Registry areas, task count and declared load modes for a Fusion module pack (module_setup_map.json); a `gap` row says the pinned
    registry has no task files for the module, which is not the same as Oracle having no setup for it. None when the module is unknown."""
    if "map" not in _state:
        try:
            _state["map"] = json.loads(_MAP_FILE.read_text(encoding="utf-8")).get("modules", [])
        except (OSError, ValueError):
            _state["map"] = []
    want = re.sub(r"[^a-z0-9]+", " ", (module or "").lower()).strip()
    return next((r for r in _state["map"] if re.sub(r"[^a-z0-9]+", " ", r["module"].lower()).strip() == want), None) if want else None


def get_setup_intelligence(query: str, module: str = "", pillar: Optional[str] = None, k: int = 4) -> Optional[dict]:
    """Compact setup-task context for one generation call, or None when nothing relevant (absence is reported, never invented)."""
    tasks = find_setup_tasks(f"{query} {module}", pillar=pillar, k=k)
    if not tasks:
        return None
    meta = _load()["meta"]
    return {"tasks": tasks, "module_areas": setup_areas_for_module(module) if _gate_ok() else None, "source": meta, "ordering": "not_published",
            "note": "task names and declared load modes from Oracle's Setup Configuration Registry (UPL-1.0); machine-extracted, not SME-reviewed; "
                    "Oracle publishes no ordering between these tasks here, and the load mode is a test-route hint, not a recommendation"}
