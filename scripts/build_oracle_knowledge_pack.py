#!/usr/bin/env python3
"""Build a provenance-carrying Oracle knowledge pack from data the portal already holds.

Pilot pack: ``core_hr`` (Oracle's "Global Human Resources" product area).

Nothing here comes from model memory. Every fact is read from:
  * ``data/oracle_taxonomy.json``        (process hierarchy, Tier 3 structural backbone)
  * ``data/oracle_module_registry.json`` (canonical module vocabulary)
  * the ``release_features`` table       (the QC'd release register, rows keyed by change_id)

Scope is data-driven, not hand-picked: a release row belongs to Core HR when Oracle's own
readiness folder for it (``source_files``) sits under ``.../Global Human Resources/``.

The pack is marked ``sme_review: pending``. Until a subject expert signs it off, consumers
must treat it as unreviewed reference data, never as an approved answer.

Usage:
    python3 scripts/build_oracle_knowledge_pack.py core_hr [--db data/portal.db] [--out data/oracle_knowledge/core_hr.json]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent

PACKS: Dict[str, Dict[str, Any]] = {
    "core_hr": {
        "title": "Core HR (Global Human Resources)",
        "pillar_prefix": "Human",  # register pillar "Human Capital Management"
        "source_folder": "/Global Human Resources/",
        "process": "Hire to Retire",
        "l1": "Employee Lifecycle",
    }
}

EXTENSION_POLICY = (
    "Do not add an entry from general or training knowledge. A row belongs here only if it is "
    "read from the sources listed in _meta.sources. New content needs a source file first."
)


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def build_pack(pack_id: str, db_path: Path, root: Path = ROOT) -> Dict[str, Any]:
    if pack_id not in PACKS:
        raise SystemExit(f"Unknown pack {pack_id!r}. Known: {', '.join(PACKS)}")
    cfg = PACKS[pack_id]

    taxonomy = _load_json(root / "data" / "oracle_taxonomy.json")
    registry = _load_json(root / "data" / "oracle_module_registry.json")

    l1 = (taxonomy.get(cfg["process"], {}).get("l1s", {}) or {}).get(cfg["l1"], {})
    processes = {l2: list(l3 or []) for l2, l3 in l1.items()}

    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT release, change_id, oracle_feature_id, feature_name, module, "
            "oracle_impact_classification, oracle_enablement_classification, "
            "ai_related, oracle_reference, source_files "
            "FROM release_features WHERE pillar LIKE ? AND source_files LIKE ? "
            "ORDER BY module, change_id",
            (cfg["pillar_prefix"] + "%", "%" + cfg["source_folder"] + "%"),
        ).fetchall()
    finally:
        con.close()

    modules: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        name = r["module"] or "Unspecified"
        entry = modules.setdefault(
            name,
            {
                "module": name,
                "in_module_registry": name in registry.get("modules", {}),
                "changes": [],
            },
        )
        entry["changes"].append(
            {
                "release": r["release"],
                "change_id": r["change_id"],
                "oracle_feature_id": r["oracle_feature_id"],
                "feature_name": r["feature_name"],
                "impact": r["oracle_impact_classification"],
                "enablement": r["oracle_enablement_classification"],
                "ai_related": bool(r["ai_related"]),
                "oracle_reference": r["oracle_reference"],
            }
        )

    releases = sorted({c["release"] for m in modules.values() for c in m["changes"]})
    return {
        "_meta": {
            "pack": pack_id,
            "title": cfg["title"],
            "generated_by": "scripts/build_oracle_knowledge_pack.py",
            "generated_on": date.today().isoformat(),
            "sources": [
                "data/oracle_taxonomy.json",
                "data/oracle_module_registry.json",
                "release_features table (register ingested from the QC'd 26D change_register.json)",
            ],
            "scope_rule": (
                f"pillar starts with {cfg['pillar_prefix']!r} and the Oracle readiness folder "
                f"contains {cfg['source_folder']!r}"
            ),
            "releases_covered": releases,
            "sme_review": "pending",
            "sme_reviewed_by": None,
            "extension_policy": EXTENSION_POLICY,
            "known_limits": [
                "Only releases present in release_features are covered (26D today).",
                "The process hierarchy is Oracle's taxonomy for the whole Employee Lifecycle, "
                "not a Core HR-only subset; no module-to-process mapping is asserted.",
                "No configuration steps, field values or setup guidance are included; those need "
                "Oracle product-guide sources that are not ingested.",
            ],
        },
        "process": {"name": cfg["process"], "l1": cfg["l1"], "l2_to_l3": processes},
        "modules": sorted(modules.values(), key=lambda m: m["module"]),
        "counts": {
            "modules": len(modules),
            "changes": sum(len(m["changes"]) for m in modules.values()),
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pack")
    ap.add_argument("--db", default=str(ROOT / "data" / "portal.db"))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    pack = build_pack(a.pack, Path(a.db))
    out = Path(a.out) if a.out else ROOT / "data" / "oracle_knowledge" / f"{a.pack}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}: {pack['counts']['modules']} modules, {pack['counts']['changes']} changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
