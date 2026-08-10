#!/usr/bin/env python3
"""
Phase 7 — Link real Knowledge Graph test cases into the demo project.

The KG holds thousands of real, human-quality test_case entities accumulated
across many past sessions that were never attached to any project
(kg_entities.project_id=''). demo1's project ("Oracle Cloud Transformation")
only had the 19 cases seeded for the original Phase 5 demo, which reads as a
toy dataset. This script links a real, module-relevant subset of the
orphaned pool into that project instead of generating or fabricating new
rows — every case linked already existed as real content.

Selected modules (the ones a manufacturing-ERP transformation actually
touches — Acme Manufacturing / Oracle Cloud Transformation's own narrative):
Inventory Management, Order to Cash, Transportation Management,
Plan to Produce, Source to Pay, Product Lifecycle Management,
Order Management, Manufacturing, Flow Manufacturing, Lead to Order,
Record to Report, Project to Result. Together these hold ~1,012 orphaned
cases as of this writing.

These orphaned entities came from the Phase 1 KB->KG bulk migration, not the
normal generate_test_cases job pipeline, so they're missing the two fields
the rest of the app needs per test case: `tc_id` (short code shown in the
UI/execution buttons) and `props._meta.source_ref` (the job_id execution
records key off). This script backfills both, deterministically, alongside
reassigning project_id. It never touches the original 19 real-pipeline
entities (they already carry real tc_id/source_ref from real jobs).

Idempotent: every linked entity is stamped with props._demo_linked="phase7";
re-running skips anything already stamped, so it's safe to run repeatedly
(e.g. before every client session, same as scripts/reset_demo_presentation.py).

Phase 8 added a second preset for demo2@infobeans.com's project (id=4,
"InfoBeans GBU" / "Oracle HCM & Finance Transformation") — a
distinct HCM/Finance module slice so the two demo accounts read as two real
clients, not copies of each other.

Usage:
    python3 scripts/link_kb_testcases_to_project.py [--dry-run] [--project-id 2] [--preset demo1|demo2]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

PRESETS = {
    "demo1": {
        "Inventory Management": "INV",
        "Order to Cash": "OTC",
        "Transportation Management": "TRN",
        "Plan to Produce": "PTP",
        "Source to Pay": "STP",
        "Product Lifecycle Management": "PLM",
        "Order Management": "ORM",
        "Manufacturing": "MFG",
        "Flow Manufacturing": "FLM",
        "Lead to Order": "LTO",
        "Record to Report": "RTR",
        "Project to Result": "PJR",
    },
    "demo2": {
        "Hire to Retire": "HTR",
        "Global Human Resources": "GHR",
        "Learning and Development": "LND",
        "HCM Common": "HCC",
        "Planning and Budgeting": "PLB",
        "General Ledger": "GL",
        "Risk and Compliance": "RSK",
        "Acquire to Retire": "ATR",
        "Target to Lead": "TTL",
        "Cloud Service Management": "CSM",
        "Request to Resolution": "RTQ",
        "Plan to Perform": "PLF",
    },
}


def _run(project_id: str, dry_run: bool, preset: str) -> None:
    MODULE_CODES = PRESETS[preset]
    from core.database import DB_PATH

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, props_json FROM kg_entities WHERE type='test_case' AND project_id=''"
        ).fetchall()

        candidates = []
        already_linked = 0
        for r in rows:
            props = json.loads(r["props_json"] or "{}")
            if props.get("_demo_linked"):
                already_linked += 1
                continue
            module = props.get("module", "")
            if module in MODULE_CODES:
                candidates.append((r["id"], module, props))

        # Deterministic numbering across runs: order by entity id within module.
        candidates.sort(key=lambda c: (c[1], c[0]))
        counters = defaultdict(int)
        per_module_count = defaultdict(int)

        for eid, module, props in candidates:
            code = MODULE_CODES[module]
            counters[code] += 1
            tc_id = f"{code}-{counters[code]:04d}"
            kb_entry_id = props.get("kb_entry_id", eid)
            job_id = f"kb-import-{str(kb_entry_id)[:8]}"

            props["tc_id"] = tc_id
            meta = props.get("_meta") or {}
            meta["source_ref"] = job_id
            props["_meta"] = meta
            props["_demo_linked"] = f"linked-{preset}"
            # This orphaned pool came from the Phase 1 KB->KG bulk migration,
            # which stored the field as "tc_type" — every real-pipeline
            # entity (and every reader in app.py/portal.js) uses "test_type".
            # Normalize on the way in so the Test Type column isn't blank
            # for 99% of the project's rows.
            if "tc_type" in props and "test_type" not in props:
                props["test_type"] = props.pop("tc_type")

            per_module_count[module] += 1

            if not dry_run:
                conn.execute(
                    "UPDATE kg_entities SET project_id=?, props_json=? WHERE id=?",
                    (project_id, json.dumps(props, default=str), eid),
                )

        if not dry_run:
            conn.commit()

        print(f"Already linked (skipped, idempotent): {already_linked}")
        print("Newly linked by module:")
        total = 0
        for module in MODULE_CODES:
            n = per_module_count.get(module, 0)
            if n:
                print(f"  {module:<32} {n:>5}  ({MODULE_CODES[module]}-0001..{MODULE_CODES[module]}-{n:04d})")
            total += n
        print(f"Grand total newly linked: {total}")
        if dry_run:
            print("\n(dry run — no changes written)")
        else:
            print(f"\nProject id={project_id} now has {already_linked + total} linked test case(s) from this script "
                  f"(plus any original real-pipeline cases untouched by this script).")
    finally:
        conn.close()


_DEFAULT_PROJECT_ID = {"demo1": "2", "demo2": "4"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Print what would happen, write nothing.")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="demo1",
                         help="Which module slice to link (default: demo1).")
    parser.add_argument("--project-id", default=None,
                         help="Target project id (default: 2 for demo1, 4 for demo2).")
    args = parser.parse_args()
    project_id = args.project_id or _DEFAULT_PROJECT_ID[args.preset]
    _run(project_id, args.dry_run, args.preset)


if __name__ == "__main__":
    main()
