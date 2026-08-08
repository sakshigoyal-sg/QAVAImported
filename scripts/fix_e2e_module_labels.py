#!/usr/bin/env python3
"""
Fix E2E-flow test cases carrying an L0 pillar/flow name (e.g. "Hire to
Retire", "Order to Cash") in their `module` field instead of a real Oracle
Fusion module. seed_e2e_flows.py set `module_label = l1_filter or l0_name`
(scripts/seed_e2e_flows.py:225) — when no L1 sub-process filter was given,
the flow's own L0 pillar name (from data/oracle_taxonomy.json, none of which
are real modules — see data/oracle_modules.json) got stored as `module`
directly. That value then surfaces everywhere `module` is read as if it
were a canonical Oracle module: Automation Coverage by Pillar, Test
Management's module filter, coverage-by-module stats, etc. — visibly wrong
to anyone who knows Oracle Fusion's real module names (flagged repeatedly
during a client demo review).

This is a pure relabel: every real Oracle module name below is picked as
the single module that most concretely owns that E2E flow's core system of
record (e.g. Record to Report's system of record is General Ledger; Acquire
to Retire's is Fixed Assets). tc_id, test content, and everything else is
untouched — only kg_entities.props_json.module is rewritten, in place,
across every test_case entity in the DB regardless of project_id (orphaned
pool + already-linked demo1/demo2 rows alike), so re-running
link_kb_testcases_to_project.py later never reintroduces the fake names.

Idempotent: after one run, no entity's module value is a map key anymore,
so a second run touches zero rows.

Usage:
    python3 scripts/fix_e2e_module_labels.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

# L0 pillar/flow name (data/oracle_taxonomy.json) -> real Oracle module
# (data/oracle_modules.json) that most concretely owns that flow.
# "Product Lifecycle Management" is the one taxonomy L0 name that already IS
# a real module (SCM) — deliberately not in this map.
REAL_MODULE_MAP = {
    "Hire to Retire":          "Global Human Resources",
    "Acquire to Retire":       "Fixed Assets",
    "Cloud Service Management": "Help Desk",
    "Lead to Order":           "Sales",
    "Order to Cash":           "Order Management",
    "Plan to Perform":         "Planning and Budgeting",
    "Plan to Produce":         "Production Scheduling",
    "Project to Result":       "Project Management",
    "Record to Report":        "General Ledger",
    "Request to Resolution":   "Service Request Management",
    "Risk and Compliance":     "Advanced Financial Controls",
    "Source to Pay":           "Purchasing",
    "Target to Lead":          "Marketing",
}


def _run(dry_run: bool) -> None:
    from core.database import DB_PATH

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, project_id, props_json FROM kg_entities WHERE type='test_case'"
        ).fetchall()

        remapped = Counter()
        for r in rows:
            props = json.loads(r["props_json"] or "{}")
            module = props.get("module", "")
            new_module = REAL_MODULE_MAP.get(module)
            if not new_module:
                continue
            props["module"] = new_module
            remapped[f"{module} -> {new_module}"] += 1
            if not dry_run:
                conn.execute(
                    "UPDATE kg_entities SET props_json=? WHERE id=?",
                    (json.dumps(props, default=str), r["id"]),
                )

        if not dry_run:
            conn.commit()

        if not remapped:
            print("No fake-module test cases found — nothing to fix.")
            return
        print("Relabeled by mapping:")
        total = 0
        for label, n in sorted(remapped.items()):
            print(f"  {label:<55} {n:>5}")
            total += n
        print(f"\nTotal test cases relabeled: {total}")
        if dry_run:
            print("(dry run — no changes written)")
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Print what would happen, write nothing.")
    args = parser.parse_args()
    _run(args.dry_run)


if __name__ == "__main__":
    main()
