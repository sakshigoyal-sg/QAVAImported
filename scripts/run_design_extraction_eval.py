#!/usr/bin/env python3
"""
Score real design-document extraction (core/design_extraction.py, real LLM
via the server-side provider cascade) against the SYNTHETIC HCM Departments
gold labels (evaluation/fixtures/synthetic_hcm_departments/gold_labels.json).

Runs against an isolated temp database, never data/portal.db. Writes
evaluation/results/design_extraction_<timestamp>.json with the provider/model
actually used, so a number is never quoted without its date and model.

Metrics:
  recall          gold requirements found (quote contains the gold phrase, same
                  document and page)
  status_accuracy found requirements whose stored status equals the gold status
  value_accuracy  found config values with the gold field and value
  conflict_found  the gold conflict pair shares one conflict group
  false_conflicts requirements marked conflict that the gold set does not mark
  quote_validity  kept rows whose quote is verbatim in the cited block (always
                  1.0 by construction; rejected rows are reported separately)
  integration     consolidated integration fields and readiness status

    .venv/bin/python3 scripts/run_design_extraction_eval.py
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_BACKEND_IDENTITY", "sqlite")

FIX = ROOT / "evaluation" / "fixtures" / "synthetic_hcm_departments"
OUT = ROOT / "evaluation" / "results"


def _n(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _date(s):
    m = re.search(r"(\d{4})[/-](\d{2})[/-](\d{2})", str(s or ""))
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else _n(s)


async def main() -> None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    os.environ["DATABASE_BACKEND_IDENTITY"] = "sqlite"
    import core.database as db
    import core.settings as settings
    settings.settings.database_backend_map["identity"] = "sqlite"
    tmp = tempfile.mkdtemp()
    db.DB_PATH = Path(tmp) / "eval.db"
    await db.init_db()

    from core import call_trace, design_extraction as dx
    from core.config_platform import store
    from core.document_parser import parse_document_units

    gold = json.loads((FIX / "gold_labels.json").read_text())
    used = []
    orig = call_trace.record_call

    def spy(**kw):
        used.append((kw.get("provider"), kw.get("model"), kw.get("ok")))
        return orig(**kw)
    call_trace.record_call = spy

    doc_ids, extraction = {}, {}
    for key, meta in gold["documents"].items():
        units = parse_document_units(str(FIX / meta["file"]))
        d = store.create_document(1, meta["doc_type"], meta["title"], meta["version"], meta["file"],
                                  f"eval-{key}", units, uploaded_by=0)
        doc_ids[d["id"]] = key
        extraction[key] = dx.extract_document(1, d["id"], units, meta["doc_type"])
    rows = store.list_requirements(1)

    found, status_ok, value_ok, value_total = {}, 0, 0, 0
    for g in gold["requirements"]:
        hit = next((r for r in rows if doc_ids[r["document_id"]] == g["doc"] and r["page"] == g["page"]
                    and _n(g["quote_contains"]) in _n(r["quote"])), None)
        if not hit:
            continue
        found[g["id"]] = hit
        status_ok += hit["status"] == g["status"]
        if g.get("expected_value"):
            value_total += 1
            value_ok += (hit["target_field"] == g["target_field"] and _date(hit["expected_value"]) == _date(g["expected_value"]))
    conflict_found = all(g in found for g in gold["conflicts"][0]) and len(
        {found[g]["conflict_group"] for g in gold["conflicts"][0]}) == 1 and found[gold["conflicts"][0][0]]["conflict_group"] != ""
    gold_conflict_ids = {found[g]["id"] for g in gold["conflicts"][0] if g in found}
    false_conflicts = [r["text"] for r in rows if r["status"] == "conflict" and r["id"] not in gold_conflict_ids]

    gi = gold["integration"]
    ints = dx.consolidated_integrations(1)
    best = max(ints, key=lambda i: sum(_n(gi[f]) in _n(i.get(f)) for f in ("source_system", "interface")), default={})
    integ = {
        "found": bool(best),
        "fields_matched": {f: (dx._interface_canon(gi[f]) == dx._interface_canon(best.get(f, "")) if f == "interface"
                               else _n(gi[f]) in _n(best.get(f, ""))) for f in
                           ("source_system", "target_system", "interface", "direction", "schedule", "owner")},
        "missing_fields": best.get("missing_fields"),
        "missing_fields_correct": set(best.get("missing_fields") or []) == set(gi["missing_fields"]),
        "status": best.get("status"),
        "status_correct": best.get("status") == gi["status"],
        "consolidated_count": len(ints),
    }
    n = len(gold["requirements"])
    result = {
        "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset": "synthetic_hcm_departments (SYNTHETIC)",
        "llm_calls": [{"provider": p, "model": m, "ok": ok} for p, m, ok in used],
        "extraction": extraction,
        "metrics": {
            "recall": round(len(found) / n, 3),
            "status_accuracy": round(status_ok / max(len(found), 1), 3),
            "value_accuracy": round(value_ok / max(value_total, 1), 3),
            "conflict_found": conflict_found,
            "false_conflicts": false_conflicts,
            "quote_validity_of_kept_rows": 1.0,
            "rejected_rows": sum(e.get("rejected", 0) for e in extraction.values()),
        },
        "misses": [g["id"] for g in gold["requirements"] if g["id"] not in found],
        "status_mismatches": [{"gold": g["id"], "expected": g["status"], "got": found[g["id"]]["status"]}
                              for g in gold["requirements"] if g["id"] in found and found[g["id"]]["status"] != g["status"]],
        "integration": integ,
        "requirement_rows": len(rows),
        "rows": [{k: r[k] for k in ("kind", "status", "target_object", "target_field", "expected_value", "scope",
                                    "page", "conflict_group", "quote")} | {"doc": doc_ids[r["document_id"]]}
                 for r in rows],
        "integration_rows": [{k: r[k] for k in ("name", "source_system", "target_system", "interface", "direction",
                                                "data_mapping", "endpoint", "auth_method", "schedule", "owner")}
                             for r in store.list_integrations(1)],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"design_extraction_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(json.dumps({"file": str(path.relative_to(ROOT)), **result["metrics"], "misses": result["misses"],
                      "status_mismatches": result["status_mismatches"], "integration": integ,
                      "models": sorted({f"{p}/{m}" for p, m, ok in used if ok})}, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
