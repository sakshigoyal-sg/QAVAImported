#!/usr/bin/env python3
"""Derive attributed intelligence artifacts from the STAGED UPL-1.0 Oracle repositories (no network, no LLM, live store untouched).

Inputs : the staging directory written by scripts/acquire_upl_repos.py (QAVA_STAGING_DIR) and data/oracle_knowledge/upl_staging_manifest.json.
Outputs (metadata and structure only; each record carries repo, pinned commit, path, licence and copyright):
  data/oracle_knowledge/upl_intelligence/skill_index.json          every SKILL.md frontmatter in the three skill repos
  data/oracle_knowledge/upl_intelligence/hcm_setup_dependencies.json   Oracle-published HCM setup-skill dependency graph
  data/oracle_knowledge/upl_intelligence/setup_task_catalog_summary.json   offering -> functional area -> task counts
  data/oracle_knowledge/upl_intelligence/repo_patterns.json         per-repo purpose, interfaces and patterns (from READMEs + file kinds)

Evidence class of the dependency graph: `vendor_published_dependency` = an edge Oracle itself published in a structured file. It is
stronger than a co-mention, weaker than SME review: it relates SETUP SKILLS (guided setup units), not proven runtime or configuration
dependencies in a customer pod. sme_review stays pending.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGING = Path(os.environ.get("QAVA_STAGING_DIR", str(ROOT.parent.parent / "qava-staging" / "upl-repos")))
OUT_DIR = ROOT / "data" / "oracle_knowledge" / "upl_intelligence"
MANIFEST = ROOT / "data" / "oracle_knowledge" / "upl_staging_manifest.json"
FM = re.compile(r"\A---\n(.*?)\n---", re.S)


def _manifest() -> dict:
    return {r["repo"]: r for r in json.loads(MANIFEST.read_text())["repos"] if r.get("status") == "acquired"}


def _prov(m: dict, repo: str, path: str) -> dict:
    r = m[repo]
    return {"repo": repo, "commit": r["commit"], "path": path, "licence": "UPL-1.0",
            "copyright": (r["licence_at_revision"]["copyright_lines"] or [None])[0]}


def _frontmatter(text: str) -> dict:
    m = FM.match(text)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():  # flat scalar keys only; lists and nested blocks are not needed for the index
        k = re.match(r"^([A-Za-z_]+):\s*(.+)$", line)
        if k:
            out[k.group(1)] = k.group(2).strip().strip('"')
    return out


def _yaml_frontmatter(text: str) -> dict:
    import yaml
    m = FM.match(text)
    try:
        d = yaml.safe_load(m.group(1)) if m else None
    except yaml.YAMLError:
        return {}
    return d if isinstance(d, dict) else {}


def skill_index(m: dict) -> dict:
    rows = []
    for repo in ("oracle/Fusion-Setup-Configuration-Registry", "oracle-samples/fusion-ai-skills", "oracle/fusion-ai-studio"):
        base = STAGING / repo.replace("/", "__")
        for p in sorted(base.rglob("SKILL.md")):
            fm = _frontmatter(p.read_text(errors="replace"))
            rel = str(p.relative_to(base))
            rows.append({"skill_id": fm.get("skill_id") or fm.get("name") or rel, "name": fm.get("name"), "description": (fm.get("description") or "")[:300],
                         "layer": fm.get("layer"), "pillar": fm.get("pillar"), "offering": fm.get("offering"), "functional_area": fm.get("functional_area"),
                         "execution_mode": fm.get("execution_mode"), "type": fm.get("type"), "version": fm.get("version"), "provenance": _prov(m, repo, rel)})
    by = Counter((r["provenance"]["repo"].split("/")[1], r["pillar"] or r["layer"] or "unclassified") for r in rows)
    return {"_meta": _meta("skill_index", "Every SKILL.md frontmatter (flat keys) in the three Oracle skill repositories. Descriptions truncated to 300 characters."),
            "counts": {f"{a}|{b}": n for (a, b), n in sorted(by.items())}, "execution_modes": dict(Counter(r["execution_mode"] for r in rows)), "skills": rows}


def hcm_dependencies(m: dict) -> dict:
    repo = "oracle/Fusion-Setup-Configuration-Registry"
    path = "knowledge/dependency-graphs/hcm-dependency-graph.json"
    g = json.loads((STAGING / repo.replace("/", "__") / path).read_text())
    nodes = []
    for n in g["nodes"]:
        nodes.append({"id": n["id"], "label": n["label"], "area": n["id"].split(".")[1], "sequence_status": n["taskCallSequenceStatus"],
                      "ordered_tasks": [{"order": t["callOrder"], "code": t["id"].removeprefix("task:"), "label": t["label"], "depends_on": t.get("dependsOn", [])}
                                        for t in n["taskCallSequence"]], "unsequenced_task_count": len(n["unsequencedTaskIds"])})
    ids = {n["id"] for n in nodes}
    edges = [{"from": e["from"], "to": e["to"], "relationship": e["relationship"], "evidence_class": "vendor_published_dependency"} for e in g["edges"]]
    dangling = [e for e in edges if e["from"] not in ids or e["to"] not in ids]
    core = [n["id"] for n in nodes if n["area"] == "global-human-resources"]
    core_edges = [e for e in edges if e["from"] in core or e["to"] in core]
    return {"_meta": _meta("hcm_setup_dependencies", "Oracle-published dependency graph between HCM setup skills. Edge semantics are Oracle's 'depends-on' between guided setup "
                           "units; this is not proof of a runtime dependency in a given pod.", extra={"source_file": _prov(m, repo, path), "evidence_class": "vendor_published_dependency"}),
            "counts": {"nodes": len(nodes), "edges": len(edges), "dangling_edges": len(dangling), "sequence_status": dict(Counter(n["sequence_status"] for n in nodes)),
                       "global_human_resources_nodes": len(core), "edges_touching_global_human_resources": len(core_edges)},
            "nodes": nodes, "edges": edges}


def setup_catalog(m: dict) -> dict:
    repo = "oracle/Fusion-Setup-Configuration-Registry"
    base = STAGING / repo.replace("/", "__") / "knowledge/setup-task-catalog/effective"
    offs = json.loads((base / "Offerings_catalog.json").read_text())["items"]
    fas = json.loads((base / "Functional_areas_catalog.json").read_text())
    tasks = json.loads((base / "setupTasksAll.json").read_text())
    return {"_meta": _meta("setup_task_catalog_summary", "Counts and names only from Oracle's effective setup catalog (release - pre_release.removals + pre_release.items + custom.items). "
                           "Task-level content stays in staging.", extra={"source_dir": _prov(m, repo, "knowledge/setup-task-catalog/effective")}),
            "counts": {"offerings": len(offs), "functional_area_catalog_items": len(fas.get("items", [])), "setup_tasks": tasks.get("count")},
            "offering_names": sorted({o.get("FeatureName") for o in offs if o.get("FeatureName")})}


def repo_patterns(m: dict) -> dict:
    rows = []
    for repo, r in m.items():
        base = STAGING / repo.replace("/", "__")
        readme = next((p for p in base.glob("README*") if p.is_file()), None)
        text = readme.read_text(errors="replace") if readme else ""
        title = re.search(r"(?m)^#\s+(.+)$", text)
        first = next((ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith(("#", "[", "!", "<", "|", "-", "*", ">"))), "")
        exts = Counter(p.suffix.lower() for p in base.rglob("*") if p.is_file() and ".git" not in p.parts)
        rows.append({"repo": repo, "commit": r["commit"], "commit_date": r["commit_date"], "licence": "UPL-1.0", "copyright": (r["licence_at_revision"]["copyright_lines"] or [None])[0],
                     "title": title.group(1).strip() if title else None, "purpose_excerpt": first[:240], "files_kept": r["files_kept"], "by_category": r["by_category"],
                     "top_extensions": dict(exts.most_common(6)), "third_party_notice_files": r["third_party_notice_files"], "archived_upstream": repo.startswith("oracle/cloud-asset")})
    return {"_meta": _meta("repo_patterns", "Per-repository purpose (first README paragraph, quoted) and file composition."), "repos": rows}


FLOW_PREFIXES = {  # skill-id prefixes where a flow's stages can legitimately be supported (restricts lexical matches to the right domain)
    "R2R": ("erp.financials", "erp.risk", "scm.manufacturing-and-supply-chain-materials-management.cost-accounting", "scm.manufacturing-and-supply-chain-materials-management.receipt-accounting"),
    "S2P": ("scm.procurement", "erp.financials.payables", "erp.financials.payments", "erp.financials.expenses", "erp.financials.procurement"),
    "O2C": ("scm.order-management", "erp.financials.customer", "erp.financials.receivables", "scm.manufacturing-and-supply-chain-materials-management", "cx.customer-data-management"),
    "P2M": ("scm.supply-chain-planning", "scm.manufacturing-and-supply-chain-materials-management", "scm.quality"),
}
_STOP = {"manage", "maintain", "and", "the", "of", "for", "setup", "implementation", "guidance", "skill", "analyze", "track", "define", "execute", "a", "to", "in"}


def _toks(x: str | None) -> set:
    out = set()
    for w in re.sub(r"[^a-z0-9]+", " ", (x or "").lower()).split():
        if w not in _STOP:
            out.add(w[:-1] if w.endswith("s") and len(w) > 3 else w)
    return out


def flow_vendor_links(m: dict, skills: list) -> dict:
    """Candidate links from each business-flow stage to Oracle-published setup skills. LEXICAL candidates only: a name match is not a verified
    mapping, and a skill that supports a stage's setup does not show the stage is executed in any particular way."""
    flows = json.loads((ROOT / "data/oracle_knowledge/process_models/cross_module.json").read_text())["flows"]
    out, summary = {}, {}
    for fname, fl in flows.items():
        code = fl["taxonomy_code"]
        prefixes = FLOW_PREFIXES.get(code, ())
        rows, hits = [], 0
        for st in fl["stages"]:
            t = _toks(st["l2"])
            exact, cand = [], []
            for r in skills:
                sid = r["skill_id"] or ""
                if not sid.startswith(prefixes) or len(sid.split(".")) > 5:
                    continue
                fa = _toks(r["functional_area"])
                if t and fa == t:
                    exact.append(sid)
                elif t and len(t) >= 2 and t <= (fa | _toks(sid.split(".")[-1])):
                    cand.append(sid)
            if exact or cand:
                hits += 1
            rows.append({"stage": st["l2"], "corpus_covered": st["covered"], "exact_functional_area_match": exact[:5], "lexical_candidates": cand[:5],
                         "evidence_class": "lexical_candidate_requires_sme_confirmation"})
        out[code] = rows
        summary[code] = {"stages": len(rows), "stages_with_vendor_skill_candidate": hits,
                         "stages_corpus_uncovered_but_vendor_candidate": sum(1 for r in rows if not r["corpus_covered"] and (r["exact_functional_area_match"] or r["lexical_candidates"]))}
    return {"_meta": _meta("flow_vendor_skill_candidates", "Per stage of the four business flows: Oracle-published setup skills whose functional-area name equals (exact) or "
                           "contains (lexical) the stage name, restricted to the flow's own domain prefixes. Candidates are NOT verified mappings; stage coverage in cross_module.json "
                           "is unchanged and reflects corpus text only."), "summary": summary, "flows": out}


def agentic_patterns(m: dict) -> dict:
    """Structure of Oracle's published AI Studio agentic apps: artifact kinds per area and workflow node-type frequency (counts only)."""
    repo = "oracle/fusion-ai-studio"
    base = STAGING / repo.replace("/", "__")
    kinds, areas, nodes, per_wf = Counter(), defaultdict(Counter), Counter(), []
    for f in sorted((base / "aiapps").rglob("*")):
        if not f.is_file() or f.suffix == ".md":
            continue
        rel = f.relative_to(base / "aiapps").parts
        kinds[f.suffix] += 1
        areas[f"{rel[0]}/{rel[1]}"][f.suffix] += 1
        if f.suffix == ".wf":
            try:
                d = json.loads(f.read_text())
            except ValueError:
                continue
            c = Counter()

            def walk(o):
                if isinstance(o, dict):
                    ty = o.get("nodeType") or o.get("type")
                    if isinstance(ty, str) and ty.isupper():
                        c[ty] += 1
                    for v in o.values():
                        walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)
            walk(d)
            nodes.update(c)
            per_wf.append({"workflow": d.get("workflowCode"), "path": str(f.relative_to(base)), "node_types": dict(c)})
    return {"_meta": _meta("agentic_workflow_patterns", "Counts from the .wf workflow files in oracle/fusion-ai-studio aiapps/. Node types are the uppercase `type`/`nodeType` "
                           "values found in each file; counts are of occurrences, not of distinct executions.", extra={"source": _prov(m, repo, "aiapps")}),
            "artifact_kinds": dict(kinds), "areas": {k: dict(v) for k, v in sorted(areas.items())}, "workflow_node_types": dict(nodes.most_common()),
            "workflows": per_wf}


def core_hr_setup_order(m: dict, deps: dict) -> dict:
    """Setup order of Oracle's Global Human Resources setup skills, from the published depends-on edges (prerequisites first).
    Mutually dependent skills (a cycle in Oracle's graph) are reported as one group, not broken arbitrarily."""
    core = {n["id"]: n for n in deps["nodes"] if n["area"] == "global-human-resources"}
    pre = {i: sorted({e["to"] for e in deps["edges"] if e["from"] == i and e["to"] in core}) for i in core}
    # strongly connected groups (Tarjan), then level = longest prerequisite chain through groups
    idx, low, st, on, comp, c = {}, {}, [], set(), {}, [0]

    def sc(v):
        idx[v] = low[v] = len(idx)
        st.append(v)
        on.add(v)
        for w in pre[v]:
            if w not in idx:
                sc(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], idx[w])
        if low[v] == idx[v]:
            while True:
                w = st.pop()
                on.discard(w)
                comp[w] = c[0]
                if w == v:
                    break
            c[0] += 1
    for v in core:
        if v not in idx:
            sc(v)
    groups = defaultdict(list)
    for v, g in comp.items():
        groups[g].append(v)
    gpre = {g: {comp[w] for v in vs for w in pre[v] if comp[w] != g} for g, vs in groups.items()}
    level = {}

    def lv(g):
        if g not in level:
            level[g] = 1 + max((lv(h) for h in gpre[g]), default=-1)
        return level[g]
    for g in groups:
        lv(g)
    layers = defaultdict(list)
    for g, vs in groups.items():
        layers[level[g]].append({"skills": sorted(v.split(".")[-1] for v in vs), "mutually_dependent": len(vs) > 1,
                                 "prerequisites_in_group_scope": sorted({w.split(".")[-1] for v in vs for w in pre[v] if comp[w] != g}),
                                 "outside_group_dependencies": sorted({e["to"] for v in vs for e in deps["edges"] if e["from"] == v and e["to"] not in core})})
    return {"_meta": _meta("core_hr_setup_order", "Order in which Oracle's Global Human Resources setup skills depend on each other (level 0 has no prerequisite inside this group). "
                           "Derived from Oracle-published depends-on edges between setup skills; it is a guided-setup order, not a statement about runtime behaviour, and "
                           "level numbers carry no timing. Direction follows Oracle's from->to depends-on exactly; some results (e.g. Enterprise listed as depending on Employment Actions Framework) look "
                           "counter-intuitive to a functional reader and need SME confirmation before anyone relies on the order.", extra={"evidence_class": "vendor_published_dependency", "source_artifact": "hcm_setup_dependencies.json"}),
            "skills_in_scope": len(core), "layers": [{"level": k, "groups": sorted(v, key=lambda x: x["skills"])} for k, v in sorted(layers.items())]}


# Security codes (privileges, duties, job roles) Oracle names in required_privileges text, e.g. "Manage Revision Preferences (FOM_MANAGE_REVISION_PREFERENCES)" or a bare *_PRIV code.
_PRIV_CODE = re.compile(r"\b([A-Z][A-Z0-9]*_[A-Z0-9_]{3,}(?:_PRIV)?)\b")


def setup_task_hierarchy(m: dict) -> dict:
    """pillar -> offering -> functional area -> setup task, from the task-level SKILL.md frontmatter Oracle publishes (names, codes, load modes)."""
    repo = "oracle/Fusion-Setup-Configuration-Registry"
    base = STAGING / repo.replace("/", "__") / "pillars"
    tree: dict = {}
    n = 0
    for p in sorted(base.rglob("SKILL.md")):
        text = p.read_text(errors="replace")
        fm = _frontmatter(text)
        if not fm.get("task_code"):
            continue
        fm = {**fm, **_yaml_frontmatter(text)}  # lists (businessObjects, required_privileges) need a real parser; the flat reader skips them
        n += 1
        area = tree.setdefault(fm.get("pillar") or "?", {}).setdefault(fm.get("offering") or "?", {}).setdefault(
            fm.get("functional_area") or "?", {"functional_area_code": fm.get("functional_area_code"), "tasks": []})
        bos = fm.get("businessObjects") or ([fm["businessObject"]] if fm.get("businessObject") else [])
        privs = sorted({c for x in (fm.get("required_privileges") or []) for c in _PRIV_CODE.findall(str(x))})
        area["tasks"].append({"business_objects": [str(b) for b in bos] or None, "security_codes": privs or None, "task_code": fm["task_code"], "task_name": fm.get("task_name"), "skill_id": fm.get("skill_id"), "dataloader_import_mode": fm.get("dataloader_import_mode") or None,
                              "export_import": fm.get("export_import_supported_flag"), "csv_export_import": fm.get("csv_export_import_supported_flag"),
                              "execution_mode": fm.get("execution_mode"), "path": str(p.relative_to(STAGING / repo.replace("/", "__")))})
    modes = Counter(t["dataloader_import_mode"] for o in tree.values() for f in o.values() for a in f.values() for t in a["tasks"])
    counts = {"tasks": n, "pillars": len(tree), "offerings": sum(len(o) for o in tree.values()), "functional_areas": sum(len(f) for o in tree.values() for f in o.values()),
              "by_dataloader_mode": dict(modes)}
    return {"_meta": _meta("setup_task_hierarchy", "Setup-task hierarchy and the load mode Oracle declares per task (FSM, REST, HDL, FBDI, ESS). The hierarchy is organisational; Oracle publishes "
                           "no inter-task ordering for ERP/SCM tasks here, so none is claimed.",
                           {"source_dir": _prov(m, repo, "pillars")}), "counts": counts, "pillars": tree}


_GUIDE_ITEM = re.compile(r"(?m)^###\s+(?:(\d+)\s+)?(.+?)\s*$")


def implementation_guide_order(m: dict) -> dict:
    """Oracle's own implementation-guide chapter order per offering (from FSCR product-guidance), as documentation pointers. Nothing is fetched from docs.oracle.com."""
    repo = "oracle/Fusion-Setup-Configuration-Registry"
    base = STAGING / repo.replace("/", "__") / "knowledge" / "product-guidance" / "pillars"
    rows = []
    for p in sorted(base.rglob("reference.md")):
        text = p.read_text(errors="replace")
        parts = re.split(r"(?m)^(?=###\s)", text)
        chapters = []
        for part in parts[1:]:
            h = _GUIDE_ITEM.match(part)
            url = re.search(r"URL:\s*\[(https?://[^\]\s]+)\]", part)
            rel = re.search(r"Relevance:\s*(\w+)", part)
            if not (h and url):
                continue
            rm = re.search(r"/saas/[a-z0-9-]+/(\d{2}[a-d])/", url.group(1))
            chapters.append({"order": int(h.group(1)) if h.group(1) else None, "title": h.group(2), "url": url.group(1), "release_in_url": rm.group(1).upper() if rm else None,
                             "relevance": rel.group(1) if rel else None})
        rel_path = p.relative_to(base)
        rows.append({"pillar": rel_path.parts[0], "offering": rel_path.parts[1] if len(rel_path.parts) > 2 else None, "chapter_count": len(chapters), "chapters": chapters,
                     "path": f"knowledge/product-guidance/pillars/{rel_path}"})
    return {"_meta": _meta("implementation_guide_order", "Chapter titles and URLs Oracle lists in FSCR product guidance. Numbered chapters mirror the order of Oracle's implementation guide for that offering; "
                           "un-numbered entries are additional references. Pointers only: no page was fetched.", {"source_dir": _prov(m, repo, "knowledge/product-guidance/pillars")}),
            "offerings": rows}


def _meta(name: str, reading: str, extra: dict | None = None) -> dict:
    return {"artifact": name, "generated_by": "scripts/build_upl_intelligence.py", "reading": reading,
            "attribution": "Derived from Oracle repositories released under the Universal Permissive License 1.0; each record carries repo, commit, path and copyright. "
                           "Licence text must accompany any redistribution of the source files themselves.",
            "licence_check": "text check at the pinned commit (scripts/acquire_upl_repos.py); not legal advice", "live_store_written": False,
            "verification_level": "machine_extracted_from_vendor_file", "sme_review": "pending", **(extra or {})}


def main() -> dict:
    if not MANIFEST.exists():
        raise SystemExit("run scripts/acquire_upl_repos.py first")
    m = _manifest()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    arts = {"skill_index": skill_index(m), "hcm_setup_dependencies": hcm_dependencies(m), "setup_task_catalog_summary": setup_catalog(m), "repo_patterns": repo_patterns(m)}
    arts["setup_task_hierarchy"] = setup_task_hierarchy(m)
    arts["implementation_guide_order"] = implementation_guide_order(m)
    arts["core_hr_setup_order"] = core_hr_setup_order(m, arts["hcm_setup_dependencies"])
    arts["agentic_workflow_patterns"] = agentic_patterns(m)
    arts["flow_vendor_skill_candidates"] = flow_vendor_links(m, arts["skill_index"]["skills"])
    for k, v in arts.items():
        (OUT_DIR / f"{k}.json").write_text(json.dumps(v, indent=1, ensure_ascii=False) + "\n")
    return {"skills": len(arts["skill_index"]["skills"]), "hcm": arts["hcm_setup_dependencies"]["counts"], "catalog": arts["setup_task_catalog_summary"]["counts"],
            "repos": len(arts["repo_patterns"]["repos"]), "agentic_workflows": len(arts["agentic_workflow_patterns"]["workflows"]), "flow_candidates": arts["flow_vendor_skill_candidates"]["summary"],
            "task_hierarchy": arts["setup_task_hierarchy"]["counts"], "guide_offerings": len(arts["implementation_guide_order"]["offerings"])}


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
