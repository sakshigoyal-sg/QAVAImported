"""Derive OMBP (Oracle Modern Best Practice) intelligence from an internal source extract (read-only analysis, SME review pending).

Input : data/oracle_knowledge/ombp_intelligence/source_extract.json (a controlled local transcription of the source files;
        it is the only input, nothing is fetched here).
Output: data/oracle_knowledge/ombp_intelligence/{ombp_catalog,ombp_industry_matrix,ombp_automation_gaps}.json

Evidence classes used in every record:
  documented            : a field stated in the source extract (name, category, count, flags, which list contains it)
  recomputed            : computed here from documented fields (coverage percentages)
  inferred_name_match   : two spellings judged to be the same OMBP (alias table in the controlled config; tier high/medium; SME to confirm)
  inferred_keyword      : OMBP linked to a Fusion module pack by words in its name (never a verified dependency)
The output schema has no roles, stages, scenarios, tags, dependencies or test-content fields; none is invented. An automation flag in the
source is a claim only; executable coverage stays unverified until the automation repository can be read.
Reuse status: internal analysis only. Not ingested, not licensed for reuse (ADR-100 row `infobeans_internal_ombp_workbooks`).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DIR = ROOT / "data" / "oracle_knowledge" / "ombp_intelligence"
SME = "pending"

CONFIG_FILE = DIR / "builder_config.json"
_EMPTY_CONFIG = {"word_fix": {}, "alias": {}, "related": {}, "keyword_modules": [], "data_quality_notes": [], "industry_notes": {}, "module_sheets": {}}
_cfg_cache: dict = {}


def load_config(path=None) -> dict:
    """Builder tables (spelling fixes, alias merges, related links, keyword-to-module links, data-quality notes, industry notes, module-sheet map).

    They are derived from the team's workbooks, so they live in a controlled local file (`builder_config.json` beside the generated
    outputs, never committed; ADR-100 hold). Absent file: the empty config, so nothing is merged, linked or annotated and the builder
    stays a generic processor. A present file that is unreadable or not an object raises: a broken controlled input must not pass as empty.
    """
    p = Path(path) if path else CONFIG_FILE
    key = str(p)
    if key not in _cfg_cache:
        if not p.exists():
            _cfg_cache[key] = dict(_EMPTY_CONFIG)
        else:
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(f"{p}: builder config must be a JSON object")
            _cfg_cache[key] = {k: data.get(k, v) for k, v in _EMPTY_CONFIG.items()}
    return _cfg_cache[key]


def norm(name: str, cfg: dict = None) -> str:
    cfg = cfg if cfg is not None else load_config()
    alias, word_fix = cfg["alias"], cfg["word_fix"]
    s = re.sub(r"\([^)]*\)", " ", (name or "").lower())
    s = s.replace("b2c:", " ").replace("work-life", "work life").replace("multi-channel", "multi channel")
    suffix = re.match(r"^(.*?)( - .*)$", s)
    if suffix and s.strip() in alias:
        return s.strip()
    s = re.sub(r"[^a-z0-9 ,.\-]", " ", s)
    toks = [word_fix.get(t, t) for t in re.sub(r"\s+", " ", s).strip().split(" ")]
    return " ".join(toks)


def canon(name: str, cfg: dict = None) -> tuple:
    """(canonical key, tier, note): tier 'exact' when the normalised spelling is already canonical."""
    cfg = cfg if cfg is not None else load_config()
    k = norm(name, cfg)
    if k in cfg["alias"]:
        c, tier, note = cfg["alias"][k]
        return c, (tier if c != k else "exact"), note
    return k, "exact", ""


def _module_index() -> dict:
    idx = json.loads((ROOT / "data" / "oracle_knowledge" / "modules" / "index.json").read_text(encoding="utf-8"))
    return {e["module"]: e["pillar"] for e in idx["modules"]}


def build(src: dict = None, cfg: dict = None, mods: dict = None, flows: dict = None) -> dict:
    """Pure over its inputs when they are passed (synthetic fixtures); otherwise reads the controlled local files."""
    cfg = cfg if cfg is not None else load_config()
    src = src if src is not None else json.loads((DIR / "source_extract.json").read_text(encoding="utf-8"))
    mods = mods if mods is not None else _module_index()
    keyword_modules = [(kw, ms) for kw, ms in cfg["keyword_modules"]]
    related = cfg["related"]
    entries: dict = {}

    def ent(key: str) -> dict:
        return entries.setdefault(key, {"canonical_key": key, "names_seen": {}, "industries": set(), "module_sheets": set(), "navigator": None})

    for r in src["navigator_rows"]:
        k, tier, note = canon(r["name"], cfg)
        e = ent(k)
        e["names_seen"].setdefault(r["name"].strip(), set()).add("navigator_details")
        e["navigator"] = {"pillar": r["pillar"], "test_scripts": r["test_scripts"], "automated_claimed": True, "name_in_workbook": r["name"].strip()}
    sheet_to_module = cfg["module_sheets"]  # which source sheets are module lists rather than industries (workbook layout: controlled config)
    for sheet, names in src["industry_sheets"].items():
        for n in names:
            k, tier, note = canon(n, cfg)
            e = ent(k)
            e["names_seen"].setdefault(n.strip(), set()).add(sheet)
            (e["module_sheets"] if sheet in sheet_to_module else e["industries"]).add(sheet_to_module.get(sheet, sheet))

    nav_keys = {k for k, e in entries.items() if e["navigator"]}
    if flows is None:
        flows = {}
        try:
            from core.oracle_process_intelligence import module_flows
            flows = {m: [f["process"] for f in module_flows(m)] for m in mods}
        except Exception:  # builder must still work without the runtime modules
            pass

    catalog = []
    for k, e in sorted(entries.items()):
        modules = []
        for kw, ms in keyword_modules:
            if kw in k:
                modules += [m for m in ms if m in mods and m not in modules]
        pillars = Counter(mods[m] for m in modules)
        rel = next((v for kk, v in related.items() if norm(kk, cfg) == k or kk == k), None)
        catalog.append({
            "id": "ombp:" + re.sub(r"[^a-z0-9]+", "-", k).strip("-"),
            "name": next(iter(sorted(e["names_seen"], key=len))) if len(e["names_seen"]) == 1 else sorted(e["names_seen"], key=lambda x: (-len(e["names_seen"][x]), x))[0],
            "canonical_key": k,
            "spellings": {n: sorted(srcs) for n, srcs in sorted(e["names_seen"].items())},
            "documented": {
                "navigator_pillar": e["navigator"]["pillar"] if e["navigator"] else None,
                "test_scripts": e["navigator"]["test_scripts"] if e["navigator"] else None,
                "automated_claimed": bool(e["navigator"]),
                "listed_for_industries": sorted(e["industries"]),
                "listed_in_module_sheets": sorted(e["module_sheets"]),
            },
            "inferred": {
                "fusion_modules": modules, "fusion_pillar": pillars.most_common(1)[0][0] if pillars else None,
                "flows": sorted({f for m in modules for f in flows.get(m, [])}), "basis": "inferred_keyword",
                "related_ombp_not_merged": rel,
                "spelling_merges": sorted({(n, canon(n, cfg)[1], canon(n, cfg)[2]) for n in e["names_seen"] if canon(n, cfg)[1] != "exact"}),
            },
            "evidence": {"documented": "workbook cells", "executable_verified": False, "sme_review": SME},
        })
    catalog = json.loads(json.dumps(catalog, default=list))

    # industry matrix with recomputed coverage
    tiers = {"strict": {"exact"}, "plus_high": {"exact", "high"}, "plus_medium": {"exact", "high", "medium"}}
    matrix = {}
    for ind, names in src["industry_sheets"].items():
        if ind in sheet_to_module:
            continue
        distinct = {}
        for n in names:
            k, tier, _ = canon(n, cfg)
            distinct.setdefault(k, tier)
        row = {"listed_transcribed": len(names), "distinct_ombps": len(distinct), "navigator_covered": {}, "not_covered": sorted(k for k in distinct if k not in nav_keys)}
        for tname, allowed in tiers.items():
            covered = [k for k, t in distinct.items() if k in nav_keys and (t in allowed or any(canon(n, cfg)[1] in allowed for n in names if canon(n, cfg)[0] == k))]
            row["navigator_covered"][tname] = {"count": len(covered), "percent": round(100 * len(covered) / len(distinct), 1)}
        st = src["stated_industry_coverage"].get(ind)
        row["stated_in_workbook"] = {"covered": st[0], "total": st[1], "percent": st[2]} if st else None
        if cfg["industry_notes"].get(ind):
            row["note"] = cfg["industry_notes"][ind]
        matrix[ind] = row

    gaps = defaultdict(list)
    for c in catalog:
        if not c["documented"]["automated_claimed"]:
            gaps["not_in_navigator"].append({"id": c["id"], "name": c["name"], "industries": c["documented"]["listed_for_industries"],
                                             "module_sheets": c["documented"]["listed_in_module_sheets"], "fusion_modules": c["inferred"]["fusion_modules"]})
    by_pillar = Counter(c["documented"]["navigator_pillar"] for c in catalog if c["documented"]["automated_claimed"])
    scripts = defaultdict(int)
    for c in catalog:
        if c["documented"]["automated_claimed"]:
            scripts[c["documented"]["navigator_pillar"]] += c["documented"]["test_scripts"]
    industries_per_ombp = Counter(len(c["documented"]["listed_for_industries"]) for c in catalog)
    quality = list(cfg["data_quality_notes"])
    summary = {
        "ombp_canonical": len(catalog), "navigator_automated_claimed": len(nav_keys), "by_navigator_pillar": dict(by_pillar),
        "test_scripts_by_pillar": dict(scripts), "test_scripts_total": sum(scripts.values()),
        "industries": sorted(matrix), "not_in_navigator": len(gaps["not_in_navigator"]),
        "ombp_with_no_fusion_module_pack_inferred": sum(1 for c in catalog if not c["inferred"]["fusion_modules"]),
        "ombp_by_number_of_industries": dict(sorted(industries_per_ombp.items())),
    }
    meta = {"basis": "read-only analysis of the user's own Drive workbooks, 2026-12-02", "sme_review": SME,
            "reuse_status": "internal_analysis_only: not ingested into any store, no rights confirmation recorded (ADR-100 row infobeans_internal_ombp_workbooks)",
            "evidence_classes": ["documented", "recomputed", "inferred_name_match", "inferred_keyword"],
            "source_files": src["_meta"]["files"], "contains_no": src["_meta"]["contains_no"],
            "executable_coverage": "unverified: needs read access to the oracleautomationproject repository (branch, runner, tag definitions)",
            "generator": "scripts/build_ombp_intelligence.py"}
    return {"ombp_catalog.json": {"_meta": meta, "summary": summary, "ombps": catalog},
            "ombp_industry_matrix.json": {"_meta": meta, "industries": matrix, "module_coverage_stated": src["stated_module_coverage"]},
            "ombp_automation_gaps.json": {"_meta": meta, "not_in_navigator": gaps["not_in_navigator"], "data_quality": quality,
                                         "industry_counts_raw": src["industry_counts_raw"]}}


def main() -> None:
    out = build()
    for name, body in out.items():
        (DIR / name).write_text(json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(out["ombp_catalog.json"]["summary"], indent=1))
    for ind, row in out["ombp_industry_matrix.json"]["industries"].items():
        print(ind, row["distinct_ombps"], row["navigator_covered"], row["stated_in_workbook"])


if __name__ == "__main__":
    main()
