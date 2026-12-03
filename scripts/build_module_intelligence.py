#!/usr/bin/env python3
"""Build per-module Oracle intelligence packs from the ALREADY-INGESTED local corpus (no network, no LLM, no new ingestion).

Input : knowledge_base/oracle_docs/*.json chapter entries (edition recorded in each entry; today 26B), the E2E process
        taxonomy, the module registry, the coverage audit and data/release_features/<release>.json.
Output: data/oracle_knowledge/modules/<pillar>__<module>.json and modules/index.json.

Method (deterministic): each chapter excerpt is split into sentences; a sentence is kept VERBATIM when a cue pattern
marks it as one of: prerequisites, configuration, navigation, security, integrations, business_rules, exceptions.
Nothing is paraphrased, so every item is a contiguous quote of the cited chapter (re-checked by tests). Verification level is
"machine_verified_quote" (the quote exists at the URL); it is NOT SME-verified and says nothing about completeness.
Process links are string matches of taxonomy L3 task names in the chapter title/text. Release impact is read from the QC'd
release_features register. Facets with no matching sentence are reported as gaps, never filled.

    python3 scripts/build_module_intelligence.py [--check]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "knowledge_base" / "oracle_docs"
OUT = ROOT / "data" / "oracle_knowledge" / "modules"
PER_FACET_CAP = 25
MIN_LEN, MAX_LEN = 50, 420

# Order matters: the first matching facet wins for a sentence (most specific first).
FACETS = [
    ("security", r"\b(privileges?|duty roles?|job roles?|data roles?|security profiles?|role provisioning|data security|"
                 r"access to|secured by|segregation of duties)\b"),
    ("prerequisites", r"\b(before you|prerequisites?|you must (first |already )?(have|set up|create|define|enable|complete|"
                      r"configure)|make sure|ensure that|must (already )?(exist|be (set up|created|defined|enabled)))\b"),
    ("navigation", r"(\bNavigator\b|\bSetup and Maintenance\b|\bwork area\b|\bfunctional area\b|\btask list\b|\boffering\b|"
                   r"\bManage [A-Z][A-Za-z ,&/-]{2,60}\b task|\bTools\s*>|\bMy Client Groups\b)"),
    ("integrations", r"\b(REST|SOAP|FBDI|File-Based Data Import|HDL|HCM Data Loader|HSDL|HCM Spreadsheet Data Loader|BICC|"
                     r"BI Cloud Connector|OIC|Oracle Integration|OTBI|BI Publisher|Enterprise Scheduler|ESS|web services?|"
                     r"import|export|upload|spreadsheet|interface table|extract|integration)\b"),
    ("exceptions", r"\b(errors?|fails?|failed|failure|invalid|can't|cannot|unable to|doesn't|isn't allowed|"
                   r"not (valid|allowed|supported|permitted))\b"),
    ("business_rules", r"\b(must|only (if|when|for)|required|unique|at least|at most|can only|is determined by|"
                       r"depends on|based on|defaults? to|are validated)\b"),
    ("configuration", r"\b(set up|configure[sd]?|you can (specify|define|enable|select)|profile options?|lookups?|"
                      r"flexfields?|value sets?|setup options?|enable the)\b"),
]
FACET_RES = [(n, re.compile(p, re.I if n != "navigation" else 0)) for n, p in FACETS]
PRIV_RX = re.compile(r"([A-Z][A-Za-z0-9 ,&/'-]{3,70}?)\s*\(((?:[A-Z][A-Z0-9]+_)+(?:PRIV|DUTY|JOB|ABSTRACT)[A-Z0-9_]*)\)")
STOP = set("the a an and or of to for in on with by from manage setup set up your".split())
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def sentences(content: str) -> list:
    out = []
    for s in SENT_SPLIT.split(content or ""):
        s = s.strip()
        if s.startswith("Oracle ") and "Chapter:" in s:  # ingester header, not Oracle text
            continue
        if MIN_LEN <= len(s) <= MAX_LEN and s[-1] in ".!?":  # drop clipped trailing fragments
            out.append(s)
    return out


def load_chapters() -> list:
    chapters, best = [], {}
    for f in sorted(DOCS.glob("*.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if d.get("entry_type") != "oracle_docs_chapter":
            continue
        meta = d.get("meta")
        meta = meta if isinstance(meta, dict) else {}
        url = d.get("chapter_url") or meta.get("chapter_url")
        key = (meta.get("oracle_release") or d.get("oracle_version"), url)
        content = d.get("content") or ""
        # ADR-097 identity (release, canonical URL). Duplicate copies may hold different excerpt lengths: keep the longest.
        if not url or (key in best and len(best[key]["content"]) >= len(content)):
            continue
        best[key] = {
            "module": d.get("product") or meta.get("module") or "Unknown",
            "pillar": d.get("pillar") or meta.get("pillar") or "Unknown",
            "guide_code": meta.get("guide_code") or "", "guide_title": d.get("guide_title") or meta.get("guide_title") or "",
            "title": d.get("chapter_title") or meta.get("chapter_title") or "", "url": url,
            "edition": meta.get("oracle_release") or d.get("oracle_version") or "unknown",
            "content": content,
        }
    return [best[k] for k in sorted(best, key=lambda k: (str(k[0]), str(k[1])))]


def taxonomy_l3() -> list:
    t = json.loads((ROOT / "data" / "oracle_taxonomy.json").read_text())
    rows = []
    for l0, v in t.items():
        for l1, l2s in v["l1s"].items():
            for l2, l3s in l2s.items():
                for l3 in l3s:
                    if len(l3) >= 12:  # very short names match everywhere; skip
                        rows.append((l0, l1, l2, l3, norm(l3)))
    return rows


def release_index(release: str) -> dict:
    p = ROOT / "data" / "release_features" / f"{release}.json"
    return json.loads(p.read_text()).get("modules", {}) if p.exists() else {}


def _reg_match(module: str, feat_module: str) -> bool:
    a, b = norm(module), norm(feat_module)
    return a == b or bool(re.search(rf"\b{re.escape(a)}\b", b)) or (len(b.split()) >= 2 and bool(re.search(rf"\b{re.escape(b)}\b", a)))


def release_impact(module: str, modules: dict, aliases: dict, release: str) -> dict:
    names = [n for n in modules if _reg_match(module, n)]
    feats = [f for n in names for f in modules[n]]
    if not feats:
        return {"release": release, "features": 0, "matched_register_modules": [],
                "note": "no register module name matched (register uses sub-module names; match is by whole-word name containment)"}
    by = defaultdict(int)
    for f in feats:
        by[f.get("change_type") or "unknown"] += 1
    top = [f for f in feats if f.get("testing_priority") in ("high", "critical")][:15]
    return {"release": release, "features": len(feats), "match_basis": "approximate: whole-word module-name containment",
            "matched_register_modules": sorted(names), "opt_in_required": sum(1 for f in feats if f.get("opt_in_required")),
            "by_change_type": dict(by),
            "high_priority": [{"feature_id": f.get("feature_id"), "name": f.get("feature_name"),
                               "change_type": f.get("change_type"), "opt_in_required": f.get("opt_in_required"),
                               "testing_priority": f.get("testing_priority"), "reference": f.get("oracle_reference")}
                              for f in top]}


def build() -> dict:
    chapters = load_chapters()
    tax = taxonomy_l3()
    reg = json.loads((ROOT / "data" / "oracle_module_registry.json").read_text())
    aliases = {a: c for a, c in (reg.get("alias_index") or {}).items() if isinstance(c, str)}
    cov = {g["guide_code"]: g for g in json.loads((ROOT / "data/oracle_knowledge/coverage_audit.json").read_text())["guides"]}
    rel = release_index("26D")
    groups = defaultdict(list)
    for c in chapters:
        groups[(c["pillar"], c["module"])].append(c)
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for (pillar, module), chs in sorted(groups.items()):
        facets = {n: [] for n, _ in FACETS}
        seen = set()
        for ch in chs:
            for s in sentences(ch["content"]):
                k = norm(s)
                if k in seen:
                    continue
                seen.add(k)
                for name, rx in FACET_RES:
                    if rx.search(s):
                        facets[name].append({"text": s, "source_url": ch["url"], "chapter": ch["title"],
                                             "guide": ch["guide_code"], "edition": ch["edition"]})
                        break
        for name in facets:  # diversify across chapters, then cap
            by_ch = defaultdict(list)
            for it in facets[name]:
                by_ch[it["source_url"]].append(it)
            picked, i = [], 0
            while len(picked) < PER_FACET_CAP and any(len(v) > i for v in by_ch.values()):
                picked += [v[i] for v in by_ch.values() if len(v) > i]
                i += 1
            facets[name] = picked[:PER_FACET_CAP]
        sec_objs, oseen = [], set()
        for ch in chs:
            for m in PRIV_RX.finditer(ch["content"]):
                code = m.group(2)
                if code not in oseen:
                    oseen.add(code)
                    sec_objs.append({"code": code, "kind": "privilege" if "_PRIV" in code else "role_or_duty", "label": m.group(1).strip(),
                                     "source_url": ch["url"], "chapter": ch["title"]})
        links, lseen = [], set()
        for ch in chs:
            blob = norm(ch["title"] + " " + ch["content"])
            for l0, l1, l2, l3, n3 in tax:
                if n3 in blob and (l0, l3) not in lseen:
                    lseen.add((l0, l3))
                    links.append({"process": l0, "l1": l1, "l2": l2, "task": l3, "evidence_url": ch["url"],
                                  "match": "verbatim: taxonomy task name found in chapter title or excerpt"})
            tt = {w for w in re.findall(r"[a-z]{3,}", norm(ch["title"])) if w not in STOP}
            for l0, l1, l2, l3, n3 in tax:
                lt = {w for w in re.findall(r"[a-z]{3,}", n3) if w not in STOP}
                if len(lt) >= 2 and lt <= tt and (l0, l3) not in lseen:
                    lseen.add((l0, l3))
                    links.append({"process": l0, "l1": l1, "l2": l2, "task": l3, "evidence_url": ch["url"],
                                  "match": "title tokens: every word of the taxonomy task name appears in the chapter title (weaker)"})
        guides = sorted({c["guide_code"] for c in chs})
        gcov = [{"guide": g, "title": cov[g]["title"], "toc_chapters": cov[g]["toc_chapters"],
                 "chapters_local": cov[g]["kb_unique_chapters"], "coverage_pct": cov[g]["coverage_pct"]}
                for g in guides if g in cov]
        gaps = [f"facet '{n}': no sentence in the local excerpts matched" for n, v in facets.items() if not v]
        gaps.append("local text is a capped excerpt of each ingested chapter; most of the guide's chapters are not ingested")
        gaps.append("sme_review pending: statements are verbatim quotes, not validated process knowledge")
        pack = {"_meta": {"module": module, "pillar": pillar, "generated_by": "scripts/build_module_intelligence.py",
                          "source": "knowledge_base/oracle_docs (docs.oracle.com guides already ingested; ADR-096: no new ingestion)",
                          "editions": sorted({c["edition"] for c in chs}), "verification_level": "machine_verified_quote",
                          "sme_review": "pending", "sme_reviewed_by": None,
                          "extension_policy": "Items are verbatim sentences from the cited chapter. Never add an item from general or "
                                              "training knowledge; a gap stays a gap until a source chapter exists."},
                "chapters_used": len(chs), "guide_coverage": gcov, "facets": facets, "security_objects": sec_objs[:80], "process_links": links[:60],
                "release_impact": release_impact(module, rel, aliases, "26D"), "gaps": gaps}
        fn = f"{slug(pillar)}__{slug(module)}.json"
        (OUT / fn).write_text(json.dumps(pack, indent=1, ensure_ascii=False) + "\n")
        index.append({"pillar": pillar, "module": module, "file": fn, "chapters": len(chs),
                      "facet_counts": {n: len(v) for n, v in facets.items()}, "security_objects": len(sec_objs), "process_links": len(links),
                      "release_26d_features": pack["release_impact"].get("features", 0)})
    (OUT / "index.json").write_text(json.dumps({"_meta": {
        "generated_by": "scripts/build_module_intelligence.py", "modules": len(index),
        "verification_level": "machine_verified_quote", "sme_review": "pending",
        "not_covered": "see data/oracle_knowledge/domain_coverage.json (EPM, OIC, FDI, OTM, GTM, industry processes have no approved local source)"},
        "modules": index}, indent=1) + "\n")
    return {"modules": len(index), "chapters": len(chapters)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="build and print the summary only")
    ap.parse_args()
    print(json.dumps(build()))
    sys.exit(0)
