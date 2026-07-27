#!/usr/bin/env python3
"""
Build data/oracle_module_registry.json — the single canonical Oracle module
vocabulary, reconciled from the two lists that disagreed with each other.

WHY THIS EXISTS
---------------
Before this, the portal had two competing module lists with no crosswalk:

  data/oracle_modules.json   110 modules, Oracle *product* naming
                             ("Accounts Payable", "Global Human Resources"),
                             pillar vocabulary "Finance", no EPM.
                             Carries nav_base/roles/key_processes and feeds
                             MODULE_CONTEXT in core/test_generator.py.

  data/entity_registry.json   51 modules, colloquial short names ("Payables",
                             "Core HR") MIXED WITH technology components
                             ("OIC", "FBDI", "REST APIs", "BI Publisher"),
                             pillar vocabulary "Financials" + "EPM".
                             Feeds ORACLE_CANONICAL_MODULES in
                             core/impact_analyzer.py (coverage-gap diffing)
                             and resolve_module() in core/knowledge_service.py.

Only 25 names appeared in both, and 9 of those disagreed on pillar. Every
module-scoped claim the product makes rested on that. They were never
duplicates — they are different *granularities* of the same domain, which is
why a naive merge would have been wrong.

RECONCILIATION RULES
--------------------
1. Oracle's own product naming (oracle_modules.json) wins as the canonical name.
2. entity_registry's short names become ALIASES of the canonical name, never
   separate modules — but only where the mapping is unambiguous by name.
3. Registry entries that are technology components, not functional modules,
   are kept with type="technology_component" so impact analysis can still
   report "REST APIs changed" without claiming a functional module changed.
4. Registry entries with no confident counterpart are KEPT (never dropped —
   dropping them would silently shrink coverage-gap detection) and flagged
   needs_oracle_doc_verification=true, to be settled in Phase 2 against
   Oracle's own Feature Summary "Module" column, which is the arbiter.
5. Nothing here is invented from training knowledge. Every entry traces to one
   of the two source files; the alias table below only asserts equivalences
   that are evident from the names themselves, and anything genuinely
   ambiguous is deliberately left unaliased (see _AMBIGUOUS).

Regenerate with:  python3 scripts/build_module_registry.py
Idempotent — safe to re-run.
"""
import json
import sys
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
OUT_PATH = DATA_DIR / "oracle_module_registry.json"

# ── Pillar vocabulary ────────────────────────────────────────────────────────
# oracle_modules.json's spelling wins ("Finance", not "Financials"). EPM is kept
# as a real pillar rather than folded into Finance: entity_registry marks three
# modules EPM, and data/oracle_module_source_catalog.json independently carries
# an EPM pillar with its own readiness_root — corroboration, not invention.
_PILLAR_ALIASES = {
    "financials": "Finance",
}

# entity_registry assigns these to EPM while oracle_modules files them under
# Finance. EPM wins for exactly these three (see corroboration note above).
_EPM_MODULES = {
    "Account Reconciliation",
    "Financial Consolidation",
    "Planning and Budgeting",
}

# ── Alias table: entity_registry short name → oracle_modules canonical name ──
# Only unambiguous, name-evident equivalences. Each is a claim; keep it small.
_ALIASES = {
    # Finance — colloquial vs Oracle product name
    "Payables":                 "Accounts Payable",
    "Receivables":              "Accounts Receivable",
    "Tax":                      "Tax Management",
    "Joint Ventures":           "Joint Venture Management",
    "Intercompany":             "Intercompany Processing",
    "Planning":                 "Planning and Budgeting",
    # HCM
    "Core HR":                  "Global Human Resources",
    "Learning":                 "Learning and Development",
    # Procurement — hyphenation only
    "Self-Service Procurement": "Self Service Procurement",
    # Projects — singular/plural only
    "Grants Management":        "Grant Management",
    # Platform
    "Redwood UI":               "User Experience (Redwood)",
}

# ── Technology components, not functional modules ────────────────────────────
# These are real things impact analysis must be able to flag, but calling them
# "modules" is what made the two lists look incompatible. parent_module points
# at the oracle_modules.json product they live inside, where one exists.
_TECHNOLOGY_COMPONENTS = {
    "OTBI":               "Reporting and Analytics",
    "BI Publisher":       "Reporting and Analytics",
    "OIC":                "Data Integration",
    "FBDI":               "Data Integration",
    "REST APIs":          "Data Integration",
    "Security Console":   "Applications Security",
    "Scheduled Processes": None,   # no oracle_modules parent product
}

# ── Deliberately NOT aliased ─────────────────────────────────────────────────
# Each of these has two or more plausible targets in oracle_modules.json, so
# guessing would encode a fabricated mapping into the canonical vocabulary.
# They survive as their own entries pending Phase 2 verification.
_AMBIGUOUS = {
    "Contracts": "Procurement Contracts vs Enterprise Contracts",
    "Sales":     "Sales Force Automation vs Sales Performance Management",
    "Service":   "Service Center vs Service Request Management vs Field Service",
}


def _load(name: str) -> dict:
    path = DATA_DIR / name
    if not path.exists():
        sys.exit(f"ERROR: {path} not found")
    return json.loads(path.read_text(encoding="utf-8"))


def build() -> dict:
    oracle_modules = _load("oracle_modules.json")
    entity_registry = _load("entity_registry.json")

    modules: dict = {}

    # Pass 1 — oracle_modules.json is the canonical spine.
    for pillar, block in oracle_modules.items():
        if pillar.startswith("_") or not isinstance(block, dict):
            continue
        for name in block.get("modules", []):
            resolved_pillar = "EPM" if name in _EPM_MODULES else pillar
            modules[name] = {
                "pillar": resolved_pillar,
                "type": "functional_module",
                "aliases": [],
                "sources": ["oracle_modules.json"],
                "needs_oracle_doc_verification": False,
            }

    # Pass 2 — overlay entity_registry, aliasing where unambiguous.
    for name, raw_pillar in entity_registry.get("modules", {}).items():
        pillar = _PILLAR_ALIASES.get(raw_pillar.lower(), raw_pillar)

        canonical = _ALIASES.get(name)
        if canonical and canonical in modules:
            entry = modules[canonical]
            if name not in entry["aliases"]:
                entry["aliases"].append(name)
            if "entity_registry.json" not in entry["sources"]:
                entry["sources"].append("entity_registry.json")
            continue

        if name in _TECHNOLOGY_COMPONENTS:
            modules[name] = {
                "pillar": pillar,
                "type": "technology_component",
                "parent_module": _TECHNOLOGY_COMPONENTS[name],
                "aliases": [],
                "sources": ["entity_registry.json"],
                "needs_oracle_doc_verification": False,
            }
            continue

        if name in modules:
            # Present in both under the same name — record the second source and
            # let the EPM rule above stand as the pillar decision.
            entry = modules[name]
            if "entity_registry.json" not in entry["sources"]:
                entry["sources"].append("entity_registry.json")
            continue

        # Registry-only functional module with no confident counterpart. Kept so
        # coverage-gap detection does not silently shrink; flagged for Phase 2.
        modules[name] = {
            "pillar": pillar,
            "type": "functional_module",
            "aliases": [],
            "sources": ["entity_registry.json"],
            "needs_oracle_doc_verification": True,
        }
        if name in _AMBIGUOUS:
            modules[name]["ambiguity_note"] = _AMBIGUOUS[name]

    # Alias index — lowercased lookup for resolve_module(), covering canonical
    # names, every alias, and technology components.
    alias_index: dict = {}
    for canonical, entry in modules.items():
        alias_index[canonical.lower()] = canonical
        for a in entry["aliases"]:
            alias_index[a.lower()] = canonical

    pillars = sorted({e["pillar"] for e in modules.values()})

    unverified = sorted(n for n, e in modules.items() if e["needs_oracle_doc_verification"])

    return {
        "_meta": {
            "description": (
                "Canonical Oracle Fusion module vocabulary. Reconciles "
                "data/oracle_modules.json (Oracle product naming, 110 entries) with "
                "data/entity_registry.json (colloquial short names + technology "
                "components, 51 entries), which previously disagreed with no crosswalk. "
                "Oracle product naming is canonical; registry short names are aliases."
            ),
            "generated_by": "scripts/build_module_registry.py",
            "generated_on": date.today().isoformat(),
            "sources": ["data/oracle_modules.json", "data/entity_registry.json"],
            "extension_policy": (
                "Do not add a module, alias, or pillar from general/training LLM "
                "knowledge. New entries must come from a confirmed Oracle document — "
                "in Phase 2 that is the readiness Feature Summary table's 'Module' "
                "column, which is the arbiter for names and submodules. Aliases may "
                "only assert equivalences evident from the names themselves; anything "
                "ambiguous stays unaliased with an ambiguity_note."
            ),
            "pillar_note": (
                "'Finance' is canonical over entity_registry's 'Financials'. EPM is kept "
                "as a distinct pillar for the three modules entity_registry marks EPM, "
                "corroborated by an independent EPM pillar with its own readiness_root in "
                "data/oracle_module_source_catalog.json. Manufacturing is retained as its "
                "own pillar per oracle_modules.json, but note its Oracle documentation "
                "lives under the SCM readiness tree (readiness/scm/<rel>/mfg<rel>/) — "
                "Phase 2 doc routing must use SCM for it."
            ),
            "counts": {},
            "needs_oracle_doc_verification": unverified,
        },
        "pillars": pillars,
        "modules": dict(sorted(modules.items())),
        "alias_index": dict(sorted(alias_index.items())),
    }


def main():
    registry = build()
    mods = registry["modules"]
    registry["_meta"]["counts"] = {
        "total": len(mods),
        "functional_modules": sum(1 for e in mods.values() if e["type"] == "functional_module"),
        "technology_components": sum(1 for e in mods.values() if e["type"] == "technology_component"),
        "aliased": sum(1 for e in mods.values() if e["aliases"]),
        "in_both_sources": sum(1 for e in mods.values() if len(e["sources"]) == 2),
        "needs_verification": len(registry["_meta"]["needs_oracle_doc_verification"]),
        "alias_index_entries": len(registry["alias_index"]),
    }
    OUT_PATH.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    c = registry["_meta"]["counts"]
    print(f"Wrote {OUT_PATH.relative_to(Path.cwd())}")
    print(f"  pillars                : {', '.join(registry['pillars'])}")
    print(f"  total entries          : {c['total']}")
    print(f"    functional modules   : {c['functional_modules']}")
    print(f"    technology components: {c['technology_components']}")
    print(f"  entries with aliases   : {c['aliased']}")
    print(f"  present in both sources: {c['in_both_sources']}")
    print(f"  alias index entries    : {c['alias_index_entries']}")
    print(f"  need Oracle doc verify : {c['needs_verification']}")
    for n in registry["_meta"]["needs_oracle_doc_verification"]:
        note = mods[n].get("ambiguity_note")
        print(f"      - {n}" + (f"  ({note})" if note else ""))


if __name__ == "__main__":
    main()
