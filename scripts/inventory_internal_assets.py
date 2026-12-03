#!/usr/bin/env python3
"""Inventory of QAVA's internal assets as possible Oracle-intelligence sources: what each is, its provenance, and whether it can be reused
in SHARED intelligence without customer authorisation. Counts are computed from the files; the classification rules are authored here and
are decisions to confirm, not facts about Oracle. Writes data/oracle_knowledge/internal_assets.json and docs/engineering/internal-intelligence-assets.md.

reuse classes: shared_reusable | shared_reusable_after_review | structure_only | tenant_bound | not_oracle_intelligence | blocked
"""
from __future__ import annotations

import collections
import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def J(p):
    return json.loads((ROOT / p).read_text(encoding="utf-8"))


def kb_dir(sub: str) -> dict:
    c = collections.Counter()
    for f in glob.glob(str(ROOT / "knowledge_base" / sub / "*.json")):
        try:
            x = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            c["unreadable"] += 1
            continue
        c[f"tier={x.get('knowledge_tier')}|provenance={x.get('provenance_status')}|project_bound={bool(x.get('project_id'))}"] += 1
    return dict(c)


def otm() -> dict:
    c, n = collections.Counter(), 0
    for g in J("data/otm_capability_map.json")["l2_groups"].values():
        for leaf in g.get("l3_leaves", {}).values():
            for s in leaf.get("sub_capabilities", []):
                c[s.get("provenance")] += 1
                n += 1
    return {"sub_capabilities": n, "by_provenance": dict(c)}


def build() -> dict:
    A = []

    def add(path, what, provenance, reuse, why, evidence=None):
        A.append({"path": path, "what": what, "provenance": provenance, "reuse": reuse, "why": why, "evidence": evidence or {}})

    tg, ia = kb_dir("test_generation"), kb_dir("impact_analysis")
    add("data/oracle_taxonomy.json", "Oracle process classification (14 processes, L1 to L3)", "project reference data (Tier 3)", "shared_reusable",
        "Structure only, no customer content; already consumed by grounding and used as the stage list of the process models.", {"processes": len(J("data/oracle_taxonomy.json"))})
    add("data/entity_registry.json", "Canonical module and entity names", "project reference data", "shared_reusable", "Names, no customer content.")
    add("data/fdd_role_report_catalog.json", "Standard security roles and reports per module", "Inventory Management entry transcribed from a named customer's consulting design document",
        "shared_reusable_after_review", "Roles are Oracle-published, but the stated provenance is a named customer document. Verify against Oracle's own role reference, then remove the customer name from shared metadata. Coverage is one module.",
        {"coverage": J("data/fdd_role_report_catalog.json").get("_meta", {}).get("coverage")})
    add("data/config_field_catalog.json", "Mandatory configuration fields per module", "tuned against real client configuration workbooks, no single Oracle source", "structure_only",
        "Heuristic derived from customer workbooks: usable as a completeness aid inside the reviewer, not as Oracle fact; do not publish into shared knowledge without confirming the derivation is aggregate and non-identifying.")
    add("data/integration_catalog.json", "Integration touchpoints per module (3PL, payment, EDI, OIC patterns)", "authored reference; no source citations", "structure_only",
        "Plausible patterns, not verified against Oracle text. Useful to enumerate test variations; must not be quoted as Oracle behaviour.")
    add("data/oracle_modules.json", "Module context: navigation, roles, test data, notes (release 26A)", "authored; no source field", "blocked",
        "No provenance; contains navigation and roles that the knowledge rules forbid from memory. Do not feed shared intelligence until each entry is sourced or SME-reviewed.", {"modules": J("data/oracle_modules.json").get("_meta", {}).get("total_modules") or 48})
    add("data/otm_capability_map.json", "OTM capability map anchored to the taxonomy, with per-item provenance flags", "internal authored; each sub-capability carries a provenance flag", "shared_reusable_after_review",
        "Only items flagged ORACLE_DOCUMENTATION are a candidate, and they still need a source citation check; UNVERIFIED items stay out. The only OTM structure in the repo, since no OTM source text is stored locally.", otm())
    p2p = J("data/p2p_golden_pack.json")
    add("data/p2p_golden_pack.json", "Curated Source-to-Pay test set (53 tests)", "curated from generated KB entries; human_verified per test; Redwood UI status assumed", "shared_reusable_after_review",
        "Useful as test-design evidence for P2P flows (taxonomy-linked). Entries derive from generated content, UI status is an explicit assumption.", {"tests": len(p2p["tests"]), "gaps": len(p2p["gaps"])})
    add("knowledge_base/test_generation", "Generated test-case entries (auto-saved)", "model-generated; all quarantined and private", "blocked",
        "Every entry is quarantined and private; generated text is not an Oracle source. Usable only as coverage statistics (taxonomy L3 links), never as knowledge.", tg)
    add("knowledge_base/impact_analysis", "Saved impact-analysis outputs", "model-generated; mostly quarantined; some project-bound", "tenant_bound",
        "Project-bound and generated; not Oracle source text.", ia)
    add("knowledge_base/video_analysis", "Video-derived test steps", "model-generated; quarantined, private", "tenant_bound", "Derived from customer recordings.", kb_dir("video_analysis"))
    add("knowledge_base/test_steps, e2e_flows, design_references, review_queue", "Seeded flows, step libraries, design references, review items", "mixed; no tier or provenance fields", "structure_only",
        "No provenance metadata to reuse safely; structure and counts only.", {d: len(glob.glob(str(ROOT / "knowledge_base" / d / "*.json"))) for d in ("test_steps", "e2e_flows", "design_references", "review_queue")})
    add("data/configuration_review/project_*.json, data/feature_adoption/project_*.json, data/test_data_tailoring/project_*.json, data/project_documents, data/project_exports, data/project_presentation",
        "Per-project configuration, adoption, tailoring, documents and demo bundles", "customer or demo project data", "tenant_bound",
        "Never into shared intelligence. Reusable only inside the owning project; shared derivatives need that customer's written authorisation.",
        {"project_files": len(glob.glob(str(ROOT / "data/configuration_review/project_*.json"))) + len(glob.glob(str(ROOT / "data/feature_adoption/project_*.json")))})
    add("data/discovered_agents_26A.json .. 26D.json", "AI agents found in readiness material per release", "derived from Oracle readiness pages", "blocked",
        "Derived from held source (oracle_readiness); same status until rights are confirmed.", {"26D": len(J("data/discovered_agents_26D.json"))})
    add("tests/playwright/*.spec.ts", "QAVA's own portal smoke and accessibility tests (TypeScript)", "QAVA product tests", "not_oracle_intelligence",
        "They test the QAVA portal, not Oracle Fusion. No OMBP suites or tags exist in this repository or in the fusion_test_studio checkout (searched).",
        {"specs": len(glob.glob(str(ROOT / "tests/playwright/*.spec.ts")))})
    add("OMBP test suites and tags", "Oracle Modern Best Practice suites and tags", "not found", "blocked",
        "No local asset. The domain coverage map reports no local source. Needs a source decision (see source-authorization-matrix: oracle_ombp not read).")
    add("project knowledge graph (database)", "Project-scoped entities and relations; GOVERNED_GLOBAL release entities", "produced by QAVA from project work and release files", "tenant_bound",
        "Project entities are tenant-scoped; GOVERNED_GLOBAL release entities derive from release relationships (held source). Read through scoped helpers only.")
    return {"_meta": {"generated_by": "scripts/inventory_internal_assets.py", "generated_on": "2026-12-02", "sme_review": "pending",
                      "rule": "Classification is an engineering proposal: confirm with the owner before any shared reuse. No customer identifier is copied into shared knowledge."},
            "assets": A}


def render(d: dict) -> str:
    L = ["# Internal assets as Oracle-intelligence sources", "", "Generated by `scripts/inventory_internal_assets.py`. Reuse classes: `shared_reusable`, `shared_reusable_after_review`, "
         "`structure_only`, `tenant_bound`, `not_oracle_intelligence`, `blocked`. These are proposals to confirm, not rulings.", "", "| Asset | What | Reuse | Why |", "|---|---|---|---|"]
    for a in d["assets"]:
        L.append(f"| `{a['path']}` | {a['what']} | **{a['reuse']}** | {a['why']} |")
    L += ["", "## Findings", ""]
    by = collections.Counter(a["reuse"] for a in d["assets"])
    L.append("- Classes: " + ", ".join(f"{k} {v}" for k, v in by.most_common()) + ".")
    L += ["- There are no OMBP suites or tags in the repository to extract; the OMBP gap stays open.",
          "- All 438 generated test-generation entries are quarantined and private: they are not an Oracle source.",
          "- `data/fdd_role_report_catalog.json` cites a named customer document as provenance: confirm and clean before it is shared.",
          "- `data/oracle_modules.json` has no provenance and holds navigation and roles: blocked from shared intelligence until sourced.",
          "- The OTM capability map is the only internal OTM structure; its provenance flags decide what may be used.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    d = build()
    (ROOT / "data/oracle_knowledge/internal_assets.json").write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    (ROOT / "docs/engineering/internal-intelligence-assets.md").write_text(render(d))
    print(render(d)[:3000])
