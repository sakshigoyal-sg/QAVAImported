#!/usr/bin/env python3
"""Link a project's knowledge-graph test cases to their modules (BELONGS_TO).

A project's test cases carry props.module; the Process Map and coverage views count tests per module
through BELONGS_TO edges, so a project whose test cases were linked without those edges shows every
module as 0% covered. This adds the missing edges (and the shared module entity when the name is new,
pillar from the same map test-generation uses). Idempotent; dry run by default.

    python3 scripts/link_project_tests_to_modules.py --project-id 230 [--execute]
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from core import database as db
from core.knowledge_graph import KnowledgeGraph
from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.graph import _module_pillar
from core.knowledge_graph.relations import Relation


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    c = sqlite3.connect(db.DB_PATH)
    c.row_factory = sqlite3.Row
    rows = c.execute("SELECT id, props_json FROM kg_entities WHERE type='test_case' AND project_id=?", (a.project_id,)).fetchall()
    have = {r[0] for r in c.execute(
        "SELECT e.from_id FROM kg_edges e JOIN kg_entities t ON t.id=e.from_id "
        "JOIN kg_entities m ON m.id=e.to_id AND m.type='module' "   # an edge to a module that no longer exists links nothing
        "WHERE t.project_id=? AND e.relation IN ('belongs_to','BELONGS_TO')", (a.project_id,))}
    todo, no_module = [], 0
    for r in rows:
        mod = (json.loads(r["props_json"] or "{}").get("module") or "").strip()
        if not mod or mod in ("All", "Other"):
            no_module += 1
        elif r["id"] not in have:
            todo.append((r["id"], mod))
    by_mod = {}
    for _, m in todo:
        by_mod[m] = by_mod.get(m, 0) + 1
    print(f"{len(rows)} test cases, {len(have)} already linked, {len(todo)} to link, {no_module} without a module")
    for m, n in sorted(by_mod.items(), key=lambda x: -x[1]):
        print(f"  {m:<34} {n:>4}   pillar {_module_pillar(m)}")
    if not a.execute:
        print("Dry run. Re-run with --execute to write.")
        return 0
    kg = KnowledgeGraph()
    ids = {}
    for tc, m in todo:
        if m not in ids:
            ids[m] = kg.find_or_create(EntityType.MODULE, m, {"pillar": _module_pillar(m)}, governed_global=True)
        kg.add_edge(tc, ids[m], Relation.BELONGS_TO)
    print(f"Linked {len(todo)} test cases to {len(ids)} modules.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
