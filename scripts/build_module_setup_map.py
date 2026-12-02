"""Join the Fusion module packs (data/oracle_knowledge/modules/index.json) to the Setup Configuration Registry hierarchy.

Output: data/oracle_knowledge/upl_intelligence/module_setup_map.json. For each module pack: the registry (pillar, offering, functional areas)
that the module's name maps to, task counts, the load modes Oracle declares there, and an explicit `gap` when the registry has no task files
for it. The module-to-area mapping is a hand-written alias table below (basis `inferred_name_match`): it joins two Oracle vocabularies and is
SME-review pending; it never states a setup order. Offline, deterministic, no network.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "oracle_knowledge" / "upl_intelligence" / "module_setup_map.json"
# module pack -> list of (registry pillar, offering, [areas] or None for the whole offering)
MAP = {
    "Payables": [("ERP", "Financials", ["Payables", "Payments"])],
    "Receivables": [("ERP", "Financials", ["Receivables", "Customer Billing", "Customer Payments", "Customers"])],
    "General Ledger": [("ERP", "Financials", ["General Ledger", "Financial Reporting Structures", "Legal Structures"])],
    "Fixed Assets": [("ERP", "Financials", ["Fixed Assets"])],
    "Expenses": [("ERP", "Financials", ["Expenses"])],
    "Budgetary Control": [("ERP", "Financials", ["Budgetary Control and Encumbrance Accounting"])],
    "Project Management": [("ERP", "Project Financial Management", ["Project Foundation", "Project Organizations"])],
    "Project Costing": [("ERP", "Project Financial Management", ["Project Foundation", "Project Control"])],
    "Project Billing": [("ERP", "Project Financial Management", ["Project Foundation"])],
    "Procurement": [("SCM", "Procurement", None)],
    "Receiving": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Receiving", "Receipt Accounting"])],
    "Inventory Management": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Inventory Management", "Advanced Inventory Management", "Facilities", "Items"])],
    "Cost Management": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Cost Accounting", "Landed Cost Management"])],
    "Manufacturing": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Manufacturing Master Data"])],
    "Shipping": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Shipping", "Carriers and Transit Times"])],
    "Maintenance": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Maintenance Management"])],
    "Supply Chain Collaboration": [("SCM", "Manufacturing and Supply Chain Materials Management", ["Supply Chain Collaboration"])],
    "Order Management": [("SCM", "Order Management", None)],
    "Product Management": [("SCM", "Product Management", None)],
    "Supply Chain Planning": [("SCM", "Supply Chain Planning", None)],
    "Replenishment Planning": [("SCM", "Supply Chain Planning", None)],
    "Supply Planning": [("SCM", "Supply Chain Planning", None)],
    "Recruiting": [("HCM", "Recruiting", None)],
    "Benefits": [("HCM", "Benefits Configuration", None)],
    "Payroll": [("HCM", "Global Payroll", None)],
    "Time and Labor": [("HCM", "Workforce Time Management", None)],
    "Goal Management": [("HCM", "Goal Management", None)],
    "Performance Management": [("HCM", "Performance Management", None)],
    "Compensation": [("HCM", "Compensation", None)],
    "Absence Management": [("HCM", "Workforce Absence Management", None)],
    "Global Human Resources": [("HCM", "Global Human Resources", None)],
    "Learning": [("HCM", "Learning Management", None)],
}


def build() -> dict:
    h = json.loads((ROOT / "data/oracle_knowledge/upl_intelligence/setup_task_hierarchy.json").read_text(encoding="utf-8"))
    idx = json.loads((ROOT / "data/oracle_knowledge/modules/index.json").read_text(encoding="utf-8"))["modules"]
    rows = []
    for e in idx:
        spec = MAP.get(e["module"])
        if not spec:
            rows.append({"module": e["module"], "pillar": e["pillar"], "registry": [], "task_count": 0,
                         "gap": "no setup-task files for this module in the pinned registry commit (not the same as no setup in Oracle)"})
            continue
        regs, modes, total = [], Counter(), 0
        for pillar, offering, areas in spec:
            block = h["pillars"][pillar][offering]
            chosen = {a: v for a, v in block.items() if areas is None or a in areas}
            missing = [a for a in (areas or []) if a not in block]
            assert not missing, f"{e['module']}: areas not in registry: {missing}"
            n = sum(len(v["tasks"]) for v in chosen.values())
            for v in chosen.values():
                modes.update((t.get("dataloader_import_mode") or "none") for t in v["tasks"])
            total += n
            regs.append({"pillar": pillar, "offering": offering, "functional_areas": sorted(chosen), "tasks": n})
        rows.append({"module": e["module"], "pillar": e["pillar"], "registry": regs, "task_count": total, "load_modes": dict(sorted(modes.items())), "gap": None})
    return {"_meta": {"artifact": "module_setup_map", "generated_by": "scripts/build_module_setup_map.py", "basis": "inferred_name_match",
                      "verification_level": "machine_extracted_from_vendor_file", "sme_review": "pending", "live_store_written": False,
                      "attribution": h["_meta"]["attribution"], "source": h["_meta"]["source_dir"], "reading": "Which registry areas a module pack's setup lives in. Names are joined by a hand-written table; no ordering between tasks is published or implied."},
            "modules": rows, "counts": {"modules": len(rows), "with_registry_tasks": sum(1 for r in rows if r["task_count"]), "gaps": [r["module"] for r in rows if r["gap"]]}}


if __name__ == "__main__":
    d = build()
    OUT.write_text(json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(d["counts"]["modules"], "modules;", d["counts"]["with_registry_tasks"], "with tasks;", len(d["counts"]["gaps"]), "gaps:", ", ".join(d["counts"]["gaps"]))
