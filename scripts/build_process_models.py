#!/usr/bin/env python3
"""Structured process models from ALREADY-STORED local knowledge (no network, no LLM, no new collection).

Writes data/oracle_knowledge/process_models/:
  core_hr.json         Global Core HR lifecycle: 17 process models built from the 572 verified Core HR statements
  cross_module.json    Record to Report, Source to Pay (P2P), Order to Cash, Plan to Produce stages -> modules -> dependencies
  module_relationships.json  reusable module-to-module relationships (verbatim evidence)
Evidence rule: every element carries basis = verified_quote (a verbatim quote and URL) | verified_cooccurrence (two named
objects appear in one verbatim quote; the relation word is the cue found between them, direction is textual order only) |
inferred (derived from verified edges, lists its premises) | modelling_vocabulary (an authored name or grouping, not an
Oracle claim). All carry sme_review: pending. A relationship we expected but could not evidence is listed as unsupported,
never kept. Source rights: same status as the underlying corpus (ADR-096 / ADR-100, row oracle_help_center_docs: held).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KO = ROOT / "data" / "oracle_knowledge"
OUTDIR = KO / "process_models"

OBJECTS = {
    "Person": r"\bperson(?: records?)?\b", "Worker": r"\b(?:workers?|employees?)\b", "Pending Worker": r"\bpending workers?\b",
    "Contingent Worker": r"\bcontingent workers?\b", "Work Relationship": r"\bwork relationships?\b", "Assignment": r"\bassignments?\b",
    "Enterprise": r"\benterprise\b", "Legal Entity": r"\blegal entit(?:y|ies)\b", "Legal Employer": r"\blegal employers?\b",
    "Business Unit": r"\bbusiness units?\b", "Department": r"\bdepartments?\b", "Location": r"\blocations?\b", "Job": r"\bjobs?\b",
    "Position": r"\bpositions?\b", "Grade": r"\bgrades?\b", "Payroll Statutory Unit": r"\bpayroll statutory units?\b|\bPSUs?\b",
    "Tax Reporting Unit": r"\btax reporting units?\b|\bTRUs?\b", "Legislative Data Group": r"\blegislative data groups?\b|\bLDGs?\b",
    "Manager": r"\bmanagers?\b", "Action": r"\bactions?\b", "Reference Data Set": r"\breference data sets?\b", "Data Role": r"\bdata roles?\b",
    "Security Profile": r"\bsecurity profiles?\b", "Approval": r"\bapprovals?\b|\bapprovers?\b", "Effective Date": r"\beffective (?:start )?dates?\b|\bdate-effective\b|\beffective dating\b",
    "Worker Number": r"\b(?:worker|person|assignment) numbers?\b", "Journey": r"\bjourneys?\b", "Profile Option": r"\bprofile options?\b",
}
CUES = [("creates", r"\bcreat(?:e|es|ed|ing)\b"), ("ends", r"\bends?\b|\bended\b|\bterminat\w+"), ("inherits", r"\binherit\w*|\bdefaults?\b|\bcop(?:y|ies|ied)\b"),
        ("determines", r"\bdetermin\w+|\bbased on\b|\bderived?\b"), ("requires", r"\brequires?\b|\bmust\b|\bonly (?:if|from|when)\b"),
        ("associated_with", r"\bassociat\w+|\bassign\w*|\blink\w*|\bbelong\w*|\battach\w*|\bpart of\b|\bwithin\b|\bcontain\w*")]
FACET_DIM = {"business_purpose": "business_purpose", "prerequisites": "prerequisites", "configuration": "configuration", "required_data": "required_data",
             "responsible_roles": "actors", "process_sequence": "execution_stages", "business_rules": "business_rules", "negative_scenarios": "validation",
             "exceptions": "exceptions", "expected_outcomes": "expected_outcomes", "security_restrictions": "security", "supported_interfaces": "integration",
             "cross_module_dependencies": "cross_module_dependencies"}
DIMS = ["business_purpose", "prerequisites", "configuration", "required_data", "actors", "business_objects", "execution_stages", "business_rules", "validation",
        "exceptions", "expected_outcomes", "security", "integration", "cross_module_dependencies"]

# phase = authored grouping of the sources (modelling_vocabulary), register_modules = 26D register module names (curated)
PROCESSES = [
    ("enterprise_structures", "Enterprise and workforce structures", "setup", ["enterprise_structures", "workforce_structures"], None, ["Workforce Structures"]),
    ("legal_employers_and_business_units", "Legal employers and business units", "setup", ["legal_employers_and_entities", "business_units"], None, ["Workforce Structures"]),
    ("departments_and_locations", "Departments and locations", "setup", ["departments", "locations"], None, ["Workforce Structures"]),
    ("jobs_positions_grades", "Jobs, positions and grades", "setup", ["jobs", "positions", "grades"], None, ["Workforce Structures"]),
    ("person_and_employment_records", "Person and employment records", "records", ["person_records", "work_relationships", "employment_assignments"], None, ["Person", "Employment"]),
    ("hire_and_pending_workers", "Hiring and pending workers", "lifecycle", ["hire_and_rehire"], r"^(?!.*\brehire)", ["Employment", "Person"]),
    ("contingent_workers", "Contingent workers", "lifecycle", ["contingent_workers"], None, ["Employment"]),
    ("assignment_changes", "Assignment changes and manager changes", "change", ["employment_assignments", "manager_changes", "multiple_assignments"], None, ["Employment"]),
    ("transfers", "Local transfers", "change", ["transfers"], r"^(?!.*\bglobal)", ["Employment"]),
    ("promotions", "Promotions", "change", ["promotions"], None, ["Employment"]),
    ("global_transfers", "Global transfers and global temporary assignments", "change", ["transfers"], r"\bglobal", ["Employment"]),
    ("termination", "Termination", "exit", ["termination"], None, ["Employment"]),
    ("rehire_and_reinstatement", "Rehire and reversing a termination", "exit", ["hire_and_rehire", "reinstatement"], r"rehire|revers|reinstat", ["Employment"]),
    ("effective_dating_and_corrections", "Effective dating and corrections", "cross_cutting", ["effective_dating"], None, ["Employment"]),
    ("approval_workflows", "Approval workflows", "cross_cutting", ["approval_workflows"], None, []),
    ("security_and_data_access", "Security profiles and data access", "cross_cutting", ["hcm_data_roles", "security_profiles", "areas_of_responsibility"], None, []),
    ("cross_module_dependencies", "Dependencies on payroll, absence, compensation and other modules", "cross_cutting",
     ["payroll_dependencies", "absence_dependencies", "compensation_dependencies", "journeys", "multi_country_variations"], None, ["Journeys", "Absence Management"]),
]
LIFECYCLE = ["enterprise_structures", "legal_employers_and_business_units", "departments_and_locations", "jobs_positions_grades", "person_and_employment_records",
             "hire_and_pending_workers", "contingent_workers", "assignment_changes", "transfers", "global_transfers", "promotions", "termination", "rehire_and_reinstatement"]
MODULE_TERMS = {"Payroll": r"\bpayroll\b", "Absence Management": r"\babsence", "Time and Labor": r"\btime (?:and|&) labor\b|\btime cards?\b", "Compensation": r"\bcompensation\b|\bsalary\b",
                "Benefits": r"\bbenefits?\b", "Recruiting": r"\brecruit\w*|\bjob offers?\b", "Talent / Performance": r"\btalent\b|\bperformance\b", "Learning": r"\blearning\b",
                "Journeys": r"\bjourneys?\b", "Financials (cost centers)": r"\bcost cent(?:er|re)s?\b|\bgeneral ledger\b", "Inventory": r"\binventory\b", "Projects": r"\bprojects?\b"}
EXPECTED = [("Person", "Work Relationship"), ("Work Relationship", "Assignment"), ("Legal Employer", "Business Unit"), ("Legal Employer", "Department"), ("Legal Employer", "Location"),
            ("Assignment", "Job"), ("Assignment", "Position"), ("Position", "Job"), ("Position", "Grade"), ("Job", "Grade"), ("Assignment", "Manager"), ("Legal Employer", "Payroll Statutory Unit"),
            ("Assignment", "Department"), ("Work Relationship", "Legal Employer"), ("Business Unit", "Reference Data Set"), ("Data Role", "Security Profile"), ("Position", "Approval")]


def _ev(it: dict, topic: str, facet: str) -> dict:
    return {"statement": it["statement"], "quote": it["quote"], "source_url": it["source_url"], "facet": facet, "topic": topic, "basis": "verified_quote", "sme_review": "pending"}


def core_hr() -> dict:
    pack = json.loads((KO / "core_hr_functional.json").read_text())
    reg = json.loads((ROOT / "data/release_features/26D.json").read_text())["modules"]
    orx = {k: re.compile(v, re.I) for k, v in OBJECTS.items()}
    procs, all_items = [], []
    for pid, name, phase, topics, flt, regmods in PROCESSES:
        dims = {d: [] for d in DIMS}
        seen, notes = set(), []
        for tp in topics:
            t = pack["topics"][tp]
            notes.append({"topic": tp, "coverage_note": t["coverage_note"]})
            for facet, items in t["process_knowledge"].items():
                for it in items:
                    if flt and not re.search(flt, it["statement"] + " " + it["quote"], re.I):
                        continue
                    key = (it["quote"], it["source_url"], facet)
                    if key in seen:
                        continue
                    seen.add(key)
                    e = _ev(it, tp, facet)
                    dims[FACET_DIM[facet]].append(e)
                    all_items.append((pid, e))
        objs = []
        for oname, rx in orx.items():
            hits = [e for d in dims.values() for e in d if rx.search(e["quote"])]
            if hits:
                hits.sort(key=lambda e: len(e["quote"]))
                objs.append({"object": oname, "mentions": len(hits), "basis": "verified_quote_mention", "evidence": [{"quote": h["quote"], "source_url": h["source_url"]} for h in hits[:2]]})
        dims["business_objects"] = sorted(objs, key=lambda o: -o["mentions"])
        feats = [{"feature_name": f["feature_name"], "change_type": f.get("change_type"), "opt_in_required": f.get("opt_in_required"), "register_module": m}
                 for m in regmods for f in reg.get(m, [])]
        mods = defaultdict(list)
        for e in dims["cross_module_dependencies"] + dims["integration"] + dims["configuration"] + dims["business_rules"]:
            for m, rx in MODULE_TERMS.items():
                if re.search(rx, e["quote"], re.I):
                    mods[m].append(e)
        procs.append({"id": pid, "name": name, "phase": phase, "phase_basis": "modelling_vocabulary", "source_topics": topics, "dimensions": dims,
                      "touches_modules": [{"module": m, "evidence": [{"quote": e["quote"], "source_url": e["source_url"]} for e in sorted(v, key=lambda e: len(e["quote"]))[:2]], "basis": "verified_cooccurrence"} for m, v in sorted(mods.items())],
                      "release_applicability": {"guide_edition": "26B (ingested guides; per-release cross-check not done)", "register_26d_features": feats, "register_match": "curated register module names, not feature-level matching",
                                              "feature_count": len(feats)},
                      "gaps": [d for d in DIMS if not dims[d]], "coverage_notes": notes, "sme_review": "pending"})
    # relationships: object pairs inside one verbatim quote; the label is the cue seen in >=2 quotes, else co_mentioned
    pair_ev = defaultdict(lambda: {"evidence": [], "procs": set(), "cues": Counter()})
    names = list(orx)
    for pid, e in all_items:
        q = e["quote"]
        ms = sorted((m.start(), m.end(), n) for n in names for m in orx[n].finditer(q))
        for i, (s1, e1, a) in enumerate(ms):
            for s2, e2, b in ms[i + 1:]:
                if a == b or s2 - e1 > 120:
                    continue
                span = q[e1:s2]
                cue_rel = None
                for r, crx in CUES:
                    m = re.search(crx, span, re.I)
                    if m:
                        cue_rel = (r, m.group(0), a, b)
                        break
                if cue_rel is None:
                    for r, crx in CUES[:2]:  # a verb just before the first object, e.g. "creates a work relationship and assignment"
                        m = re.search(crx, q[max(0, s1 - 30):s1], re.I)
                        if m:
                            cue_rel = (r, m.group(0), a, b)
                            break
                d = pair_ev[frozenset((a, b))]
                d["procs"].add(pid)
                if not any(x["quote"] == q for x in d["evidence"]):
                    d["evidence"].append({"quote": q, "source_url": e["source_url"], "cue": cue_rel[1] if cue_rel else None, "order": [a, b]})
                    if cue_rel:
                        d["cues"][(cue_rel[0], cue_rel[2], cue_rel[3])] += 1
    rels = []
    for pair, v in pair_ev.items():
        (rel, a, b), n = (v["cues"].most_common(1) or [(("co_mentioned", None, None), 0)])[0]
        if n < 2:
            a, b = sorted(pair)
            rel = "co_mentioned"
        rels.append({"subject": a, "relation": rel, "object": b, "support": len(v["evidence"]), "relation_label_support": n if rel != "co_mentioned" else 0,
                     "processes": sorted(v["procs"]), "basis": "verified_cooccurrence",
                     "label_confidence": ("medium" if rel != "co_mentioned" and n >= 3 and n * 2 >= len(v["evidence"]) else "low" if rel != "co_mentioned" else "not_applicable"),
                     "label_note": ("relation word is a cue seen between the objects in at least two quotes; direction is textual order, not verified" if rel != "co_mentioned"
                                    else "objects appear together in verbatim quotes; no relation word repeated enough to label"),
                     "evidence": sorted(v["evidence"], key=lambda x: len(x["quote"]))[:3], "sme_review": "pending"})
    rels.sort(key=lambda r: (-r["support"], r["subject"], r["object"]))
    pairs = {frozenset((r["subject"], r["object"])): r for r in rels}
    unsupported = [{"expected": f"{a} - {b}", "result": "no verbatim quote in the local corpus names both"} for a, b in EXPECTED if frozenset((a, b)) not in pairs]
    supported = [{"expected": f"{a} - {b}", "support": pairs[frozenset((a, b))]["support"]} for a, b in EXPECTED if frozenset((a, b)) in pairs]
    adj = defaultdict(dict)
    for r in rels:
        adj[r["subject"]][r["object"]] = r["support"]
        adj[r["object"]][r["subject"]] = r["support"]
    inferred = []
    hubs = ["Person", "Work Relationship", "Assignment", "Legal Employer", "Position", "Job", "Business Unit"]
    for b in hubs:
        for a in adj[b]:
            for c in adj[b]:
                if a < c and c not in adj[a] and min(adj[b][a], adj[b][c]) >= 2:
                    inferred.append({"between": [a, c], "via": b, "basis": "inferred", "premises": [f"{a} - {b} (support {adj[b][a]})", f"{b} - {c} (support {adj[b][c]})"], "needs_sme": True})
    inferred.sort(key=lambda x: -min(int(p.split("support ")[1].rstrip(")")) for p in x["premises"]))
    share = Counter()
    for i, p in enumerate(procs):
        for q in procs[i + 1:]:
            n = len({o["object"] for o in p["dimensions"]["business_objects"]} & {o["object"] for o in q["dimensions"]["business_objects"]})
            if n:
                share[(p["id"], q["id"])] = n
    return {"_meta": {"generated_by": "scripts/build_process_models.py", "source": "data/oracle_knowledge/core_hr_functional.json (572 machine-verified quotes) + data/release_features/26D.json",
                      "bases": {"verified_quote": "verbatim sentence exists at the cited URL (machine-checked upstream)", "verified_cooccurrence": "two objects appear in one verbatim quote",
                                "inferred": "derived from verified edges; premises listed", "modelling_vocabulary": "authored name or grouping, not an Oracle claim"},
                      "sme_review": "pending", "sme_reviewed_by": None, "rights_status": "held (source row oracle_help_center_docs in source_authorization.json)",
                      "limits": ["Actors are empty for most processes: the corpus gives no role names.", "Relationship direction is textual order, not verified.", "Statements are first-pass; correctness of each reading is SME-pending.",
                                 "Release applicability is the 26B guide edition; the 26D register is matched by curated module names only."]},
            "lifecycle_order": {"order": LIFECYCLE, "basis": "modelling_vocabulary"}, "processes": procs, "objects": [{"object": k, "pattern": v, "basis": "modelling_vocabulary"} for k, v in OBJECTS.items()],
            "relationships": rels, "unsupported_expected_relationships": unsupported, "supported_expected_relationships": supported, "inferred_paths": inferred[:40],
            "process_object_overlap": [{"a": a, "b": b, "shared_objects": n} for (a, b), n in share.most_common(40)]}


STOP = {"Tax", "Skills", "Notifications", "Maintenance", "Receiving", "Shipping", "Financials Common", "SCM Common", "Oracle Me"}


def cross_module() -> tuple:
    idx = json.loads((KO / "modules" / "index.json").read_text())["modules"]
    packs = {m["module"]: json.loads((KO / "modules" / m["file"]).read_text()) for m in idx}
    tax = json.loads((ROOT / "data/oracle_taxonomy.json").read_text())
    names = sorted((m for m in packs if m not in STOP), key=len, reverse=True)
    rx = {n: re.compile(r"(?<![A-Za-z])" + re.escape(n) + r"(?![A-Za-z])") for n in names}
    rel_kind = {"integrations": "integrates_with", "prerequisites": "requires_setup_in", "configuration": "configured_with", "business_rules": "rule_mentions", "exceptions": "exception_mentions", "security": "security_mentions"}
    edges = defaultdict(lambda: {"evidence": []})
    for mname, pk in packs.items():
        for facet, kind in rel_kind.items():
            for it in pk["facets"].get(facet, []):
                text = it["text"]
                masked = text
                for n in names:  # longest first, mask so "Self Service Procurement" is not also "Procurement"
                    if n != mname and rx[n].search(masked):
                        k = (mname, kind, n)
                        e = edges[k]
                        if not any(x["quote"] == text for x in e["evidence"]):
                            e["evidence"].append({"quote": text, "source_url": it["source_url"], "facet": facet})
                        masked = rx[n].sub(" ", masked)
    rels = [{"from_module": a, "from_pillar": next(m["pillar"] for m in idx if m["module"] == a), "relation": r, "to_module": b, "to_pillar": next(m["pillar"] for m in idx if m["module"] == b),
             "support": len(v["evidence"]), "basis": "verified_cooccurrence", "evidence": sorted(v["evidence"], key=lambda x: len(x["quote"]))[:3], "sme_review": "pending"} for (a, r, b), v in edges.items()]
    rels.sort(key=lambda r: (-r["support"], r["from_module"], r["to_module"]))
    flows = {}
    for proc in ("Record to Report", "Source to Pay", "Order to Cash", "Plan to Produce"):
        t = tax[proc]
        stages, in_proc = [], defaultdict(set)
        for l1, l2s in t["l1s"].items():
            for l2, l3s in l2s.items():
                linked = defaultdict(list)
                for mname, pk in packs.items():
                    for lk in pk["process_links"]:
                        if lk["process"] == proc and lk["l1"] == l1 and lk["l2"] == l2:
                            linked[mname].append({"task": lk["task"], "evidence_url": lk["evidence_url"], "match": lk["match"]})
                            in_proc[mname].add(l1)
                for mname in packs:
                    if mname.lower() == l1.lower() and not any(lk["match"].startswith("taxonomy L1") for lk in linked.get(mname, [])):
                        linked[mname].append({"task": None, "evidence_url": None, "match": "taxonomy L1 name equals module name (name match only, no chapter)"})
                        in_proc[mname].add(l1)
                stages.append({"l1": l1, "l2": l2, "l3_tasks": len(l3s), "modules": [{"module": m, "links": v} for m, v in sorted(linked.items())],
                               "covered": bool(linked)})
        mods = set(in_proc)
        flows[proc] = {"process": proc, "taxonomy_code": t["code"], "stage_basis": "taxonomy listing order (data/oracle_taxonomy.json), not asserted as execution order",
                       "stages": stages, "stages_total": len(stages), "stages_with_local_module_evidence": sum(s["covered"] for s in stages),
                       "modules_with_evidence": sorted(mods),
                       "dependencies_inside_flow": [r for r in rels if r["from_module"] in mods and r["to_module"] in mods][:25],
                       "dependencies_to_outside_modules": [r for r in rels if r["from_module"] in mods and r["to_module"] not in mods][:15],
                       "gaps": [f"{s['l1']} / {s['l2']}" for s in stages if not s["covered"]][:40], "sme_review": "pending"}
    views = {"Procure to Pay": ["Source to Pay"], "Inventory": ["Order to Cash: Materials Management and Logistics"], "Manufacturing": ["Plan to Produce: Production"]}
    cm = {"_meta": {"generated_by": "scripts/build_process_models.py", "source": "data/oracle_taxonomy.json + data/oracle_knowledge/modules/*.json (54 packs)", "sme_review": "pending",
                    "rights_status": "held (derived from oracle_help_center_docs)",
                    "limits": ["Module links come from taxonomy task names matched to chapter titles; most taxonomy tasks have no matching chapter excerpt in the local corpus.", "Dependencies are co-mentions of a module name in a verbatim sentence, not verified integration contracts."]},
          "flows": flows, "focus_views": views}
    return cm, {"_meta": {"generated_by": "scripts/build_process_models.py", "basis": "verified_cooccurrence", "sme_review": "pending", "count": len(rels),
                          "reading": "A relation means module A's stored sentences name module B in that facet; it is a lead to read, not a verified integration."}, "relationships": rels}


def main() -> dict:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    c = core_hr()
    cm, mr = cross_module()
    for name, d in (("core_hr.json", c), ("cross_module.json", cm), ("module_relationships.json", mr)):
        (OUTDIR / name).write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    return {"processes": len(c["processes"]), "relationships": len(c["relationships"]), "unsupported_expected": len(c["unsupported_expected_relationships"]),
            "inferred": len(c["inferred_paths"]), "module_edges": mr["_meta"]["count"],
            "flows": {k: (v["stages_with_local_module_evidence"], v["stages_total"], len(v["modules_with_evidence"])) for k, v in cm["flows"].items()}}


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
