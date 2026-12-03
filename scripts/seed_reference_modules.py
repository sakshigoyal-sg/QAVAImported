#!/usr/bin/env python3
"""Add the Oracle modules a pillar has to the knowledge graph as shared reference entities.

The Process Map of a project in scope for a pillar lists every module of that pillar, with the ones
it has no tests for shown as gaps. The graph only held the modules some project's tests had created
(8 Finance modules, 1 HCM), so an HCM project saw three modules. This adds the rest from
data/oracle_modules.json (the canonical list the coverage heatmap already uses). A module already in
the graph under another name (Payables for Accounts Payable) is not added twice. Idempotent; dry run
by default.

    python3 scripts/seed_reference_modules.py --pillars HCM,Finance [--execute]
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from core import database as db
from core.knowledge_graph import KnowledgeGraph
from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.identity import normalize_name

# The graph already says "Financials" where oracle_modules.json says "Finance".
PILLAR_NAME = {"Finance": "Financials"}
EXTRA_ALIASES = {"payment processing": ["payments"], "accounts payable": ["payables"], "accounts receivable": ["receivables"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pillars", default="HCM,Finance")
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    canon = json.loads((ROOT / "data" / "oracle_modules.json").read_text())
    reg = json.loads((ROOT / "data" / "oracle_module_registry.json").read_text())
    aliases = {}
    for alias, name in (reg.get("alias_index") or {}).items():
        aliases.setdefault(normalize_name(name), set()).add(normalize_name(alias))
    c = sqlite3.connect(db.DB_PATH)
    existing = {normalize_name(r[0]) for r in c.execute("SELECT name FROM kg_entities WHERE type='module'")}
    add = []
    for pillar in [p.strip() for p in a.pillars.split(",") if p.strip()]:
        for m in (canon.get(pillar) or {}).get("modules", []):
            name = m["name"] if isinstance(m, dict) else str(m)
            names = {normalize_name(name)} | aliases.get(normalize_name(name), set()) | set(EXTRA_ALIASES.get(normalize_name(name), []))
            if not (names & existing):
                add.append((PILLAR_NAME.get(pillar, pillar), name))
    print(f"{len(add)} modules to add")
    for pillar, name in add:
        print(f"  {pillar:<10} {name}")
    if not a.execute:
        print("Dry run. Re-run with --execute to write.")
        return 0
    kg = KnowledgeGraph()
    for pillar, name in add:
        kg.find_or_create(EntityType.MODULE, name, {"pillar": pillar}, governed_global=True)
    print(f"Added {len(add)} modules.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
