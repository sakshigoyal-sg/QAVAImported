"""
Migrate all existing KB JSON entries into the Knowledge Graph.

Idempotent — uses ON CONFLICT(id) DO UPDATE so running twice is safe.
Run once after deploying Phase 1, then KG stays current via auto-seeding in KnowledgeBase.

Usage:
    python3 scripts/migrate_kb_to_graph.py
    python3 scripts/migrate_kb_to_graph.py --dry-run
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

# Ensure project root on path
sys.path.insert(0, str(Path(__file__).parent.parent))


def main(dry_run: bool = False):
    from core.database import init_db
    asyncio.run(init_db())

    from core.knowledge_graph import KnowledgeGraph, seed_from_kb_entry

    kb_dir = Path(__file__).parent.parent / "knowledge_base"
    subdirs = [
        kb_dir / "test_generation",
        kb_dir / "impact_analysis",
        kb_dir / "video_analysis",
        kb_dir / "training",
    ]

    kg = KnowledgeGraph()
    total_files = 0
    total_edges = 0
    errors = 0

    for subdir in subdirs:
        if not subdir.exists():
            continue
        files = list(subdir.glob("*.json"))
        print(f"\n{subdir.name}: {len(files)} files")
        for fpath in files:
            try:
                entry = json.loads(fpath.read_text())
                if not entry.get("kb_id"):
                    print(f"  SKIP {fpath.name} — no kb_id")
                    continue
                if dry_run:
                    print(f"  [DRY] {fpath.name} kb_id={entry['kb_id'][:8]} "
                          f"type={entry.get('entry_type')} "
                          f"module={entry.get('meta', {}).get('module', '?')}")
                else:
                    edges = seed_from_kb_entry(kg, entry)
                    total_edges += edges
                    print(f"  OK  {fpath.name[:40]:40s}  +{edges} edges")
                total_files += 1
            except Exception as e:
                print(f"  ERR {fpath.name}: {e}")
                errors += 1

    stats = kg.get_stats()
    print(f"\n{'[DRY RUN] ' if dry_run else ''}Migration complete")
    print(f"  Files processed: {total_files}")
    print(f"  Edges created:   {total_edges}")
    print(f"  Errors:          {errors}")
    print(f"  Graph entities:  {stats['entities']}")
    print(f"  Graph edges:     {stats['edges']}")
    print(f"  Entity types:    {stats['by_type']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate KB JSON entries to Knowledge Graph")
    parser.add_argument("--dry-run", action="store_true", help="List files without writing")
    args = parser.parse_args()
    main(dry_run=args.dry_run)
