#!/usr/bin/env python3
"""Cross-module coverage and technical-interface intelligence from the ALREADY-INGESTED local corpus (no network, no LLM).

Writes data/oracle_knowledge/domain_coverage.json:
  functional : per pillar/domain, local chapter count, modules with packs, 26D register features, status
  technical  : per Oracle technology (REST, SOAP, FBDI, HDL, HSDL, BICC, OIC, FDI, OTBI, BI Publisher, ESS, FSM, Redwood,
               OMBP, security), verbatim sentences from local chapters (with URL) and 26D register features that name it
  industry   : BFSI, Healthcare, Manufacturing, Retail, OTM/GTM, EPM: what the local corpus and register actually contain
Every status is computed from counts; a domain with no local text is reported "no_local_source" (never filled from memory).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_module_intelligence import ROOT, load_chapters, sentences  # noqa: E402

OUT = ROOT / "data" / "oracle_knowledge" / "domain_coverage.json"
TECH = {
    "REST": r"\bREST (API|APIs|web services?|resources?|services?)\b|\bREST\b", "SOAP": r"\bSOAP\b",
    "FBDI": r"\bFBDI\b|File-Based Data Import", "HDL": r"\bHDL\b|HCM Data Loader", "HSDL": r"\bHSDL\b|HCM Spreadsheet Data Loader",
    "BICC": r"\bBICC\b|BI Cloud Connector", "OIC": r"\bOIC\b|Oracle Integration Cloud|Oracle Integration\b",
    "FDI": r"\bFDI\b|Fusion Data Intelligence", "OTBI": r"\bOTBI\b|Transactional Business Intelligence",
    "BI Publisher": r"BI Publisher", "ESS": r"Enterprise Scheduler|\bESS\b", "FSM": r"Functional Setup Manager|\bFSM\b|Setup and Maintenance",
    "Redwood": r"\bRedwood\b", "OMBP": r"\bOMBP\b|Modern Best Practice", "Security": r"\bprivileges?\b|\bduty roles?\b|\bdata roles?\b|\bsecurity profiles?\b",
    "AI Agent Studio": r"AI Agent Studio|Agentic", "Fusion Claw": r"Fusion Claw",
}
DOMAINS = {
    "EPM": r"\bEPM\b|Enterprise Performance Management|Planning and Budgeting|Account Reconciliation|Narrative Reporting|Financial Consolidation",
    "OTM": r"Transportation Management|\bOTM\b", "GTM": r"Global Trade Management|\bGTM\b",
    "BFSI": r"\binsurance\b|financial services (industry|firm|institution)|\bBFSI\b|banking (industry|institution)|Public Sector Financial|underwriting",
    "Healthcare": r"\bhealth ?care\b|\bpatient\b|\bhospital\b|\bclinical\b|life sciences",
    "Manufacturing": r"\bmanufactur(ing|e)\b|work order|work definition|bill of materials",
    "Retail": r"\bretail\b|\bpoint of sale\b|merchandis",
}
CAP = 12


def main() -> dict:
    chapters = load_chapters()
    reg = json.loads((ROOT / "data/release_features/26D.json").read_text())["modules"]
    feats = [(m, f) for m, fs in reg.items() for f in fs]
    tech_out, dom_out = {}, {}

    def scan(rx: re.Pattern):
        sents, chs = [], set()
        for ch in chapters:
            hit = False
            for s in sentences(ch["content"]):
                if rx.search(s):
                    hit = True
                    sents.append({"text": s, "source_url": ch["url"], "chapter": ch["title"], "module": ch["module"],
                                  "pillar": ch["pillar"], "edition": ch["edition"]})
            if hit or rx.search(ch["title"]):
                chs.add(ch["url"])
        by_mod = defaultdict(list)
        for s in sents:
            by_mod[s["module"]].append(s)
        picked, i = [], 0
        while len(picked) < CAP and any(len(v) > i for v in by_mod.values()):  # spread across modules
            picked += [v[i] for v in by_mod.values() if len(v) > i]
            i += 1
        rf = [{"feature_id": f.get("feature_id"), "name": f.get("feature_name"), "module": m, "change_type": f.get("change_type"),
               "opt_in_required": f.get("opt_in_required"), "testing_priority": f.get("testing_priority")}
              for m, f in feats if rx.search((f.get("feature_name") or "") + " " + (f.get("description") or ""))]
        return {"local_chapters": len(chs), "local_sentences": len(sents), "modules": dict(Counter(s["module"] for s in sents).most_common(8)),
                "sample": picked[:CAP], "register_26d_features": len(rf), "register_26d_examples": rf[:8]}

    for name, p in TECH.items():
        r = scan(re.compile(p, re.I if name not in ("REST", "FSM", "ESS", "HDL", "FBDI", "OIC", "OMBP") else 0))
        r["status"] = ("local_text_and_release_register" if r["local_chapters"] and r["register_26d_features"] else
                       "local_text_only" if r["local_chapters"] else "release_register_only" if r["register_26d_features"] else "no_local_source")
        tech_out[name] = r
    for name, p in DOMAINS.items():
        r = scan(re.compile(p, re.I if name not in ("EPM", "OTM", "GTM", "BFSI") else 0))
        r["status"] = ("local_text_and_release_register" if r["local_chapters"] > 5 and r["register_26d_features"] else
                       "thin_local_text" if r["local_chapters"] else "release_register_only" if r["register_26d_features"] else "no_local_source")
        dom_out[name] = r
    pillars = Counter()
    for c in chapters:
        pillars[c["pillar"]] += 1
    out = {"_meta": {"generated_by": "scripts/build_domain_coverage.py", "source": "knowledge_base/oracle_docs (26B guides, already ingested) + data/release_features/26D.json",
                     "chapters_scanned": len(chapters), "verification_level": "machine_verified_quote", "sme_review": "pending",
                     "reading": "local_chapters counts chapters whose excerpt names the term; a high count is not depth. 'no_local_source' means the "
                                "approved corpus holds no text (ADR-096 blocks new docs.oracle.com ingestion); it does not mean Oracle has no such feature.",
                     "extension_policy": "Counts and quotes only. No definition, procedure or interface detail is added from general knowledge."},
           "pillar_chapters": dict(pillars), "technical": tech_out, "domains": dom_out}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    return {k: {n: (v["local_chapters"], v["register_26d_features"], v["status"]) for n, v in out[k].items()} for k in ("technical", "domains")}


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
