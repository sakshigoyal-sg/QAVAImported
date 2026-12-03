#!/usr/bin/env python3
"""Build data/oracle_knowledge/source_authorization.json and docs/engineering/source-authorization-matrix.md.

Source-specific replacement for the blanket ADR-096 pause. Each row says, per action, what the terms we READ allow.
This is an engineering control, NOT a legal opinion: no restricted source is declared authorised. A row only becomes
`allowed` for a restricted source when `rights_confirmation` (by, date, reference) is recorded (validated in
core/source_authorization.py). Values: allowed | conditional | hold | prohibited | not_determined.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "oracle_knowledge" / "source_authorization.json"
DOC = ROOT / "docs" / "engineering" / "source-authorization-matrix.md"
ACTIONS = ["discovery_access", "automated_collection", "local_storage", "knowledge_extraction", "embedding_indexing",
           "runtime_retrieval", "commercial_product_use", "customer_facing_reproduction", "training_finetuning"]
A, C, H, P, N = "allowed", "conditional", "hold", "prohibited", "not_determined"

WEB = "Oracle Web Sites Terms of Use (https://www.oracle.com/legal/terms/, last revised 2024-08-10, read 2026-12-02)"
SUP = "Oracle Support Portal Terms of Use (https://www.oracle.com/in/support/supportportalterms.html, last updated 2026-07-10, read 2026-12-02)"
DOCS_BASIS = (f"{WEB}: s.3 lets Materials be downloaded, stored and displayed only for personal, informational, noncommercial purposes, unmodified and not redistributed; "
              "s.7 forbids robots, spiders, scrapers or other automated means without Oracle's express written permission; s.1 says area-specific terms take precedence. "
              "docs.oracle.com Legal Notices (ADR-096): no copying, reproducing, distributing or displaying except as the licence agreement or law allows. "
              "Neither page grants commercial, embedding or AI use; additional permission is the only route found.")
ROUTES = ["written permission from Oracle", "a documentation or content licence under a customer cloud-services agreement",
          "an Oracle PartnerNetwork / partner agreement clause", "Oracle Legal confirmation for the intended QAVA use"]

SOURCES = [
 {"id": "oracle_help_center_docs", "name": "Oracle public product documentation, implementation and using guides (docs.oracle.com)",
  "matrix": [A, H, H, H, H, H, H, H, H], "basis": DOCS_BASIS, "routes_to_permission": ROUTES, "attribution": "Oracle copyright; cite chapter URL and edition",
  "stored_locally": "knowledge_base/oracle_docs (26B excerpts)", "notes": "Human reading is the only allowed action. Existing stored copies are held in place by ADR-096."},
 {"id": "oracle_readiness", "name": "Oracle quarterly release readiness (docs.oracle.com/en/cloud/saas/readiness)",
  "matrix": [A, H, H, H, H, H, H, H, H], "basis": DOCS_BASIS + " Readiness pages are on the same domain and fall under the same terms as far as read.", "routes_to_permission": ROUTES,
  "attribution": "Oracle copyright; cite release and module", "stored_locally": "knowledge_base/oracle_readiness, data/release_features/*.json (derived)", "notes": "Release features already extracted are derived from this source: held, not removed."},
 {"id": "oracle_rest_soap_docs", "name": "Oracle REST and SOAP API documentation (docs.oracle.com)",
  "matrix": [A, H, H, H, H, H, H, H, H], "basis": DOCS_BASIS + " API reference pages were not individually inspected.", "routes_to_permission": ROUTES,
  "attribution": "Oracle copyright", "stored_locally": "chapter excerpts inside knowledge_base/oracle_docs where present", "notes": "No payloads or endpoints are written from memory."},
 {"id": "oracle_security_refs", "name": "Oracle security references (privilege, role and duty guides on docs.oracle.com)",
  "matrix": [A, H, H, H, H, H, H, H, H], "basis": DOCS_BASIS, "routes_to_permission": ROUTES, "attribution": "Oracle copyright",
  "stored_locally": "security sentences inside data/oracle_knowledge/modules/*.json (verbatim quotes)", "notes": "Privilege and role codes in module packs derive from stored guide text: held."},
 {"id": "oracle_ombp", "name": "Oracle Modern Best Practice (OMBP)", "matrix": [A, N, N, N, N, N, N, N, N],
  "basis": "Hosting location and applicable terms were not inspected. Treated as held until its terms are read.", "routes_to_permission": ROUTES,
  "attribution": "unknown", "stored_locally": "none", "notes": "domain_coverage.json: no local source."},
 {"id": "infobeans_internal_ombp_workbooks", "name": "InfoBeans OMBP workbooks (Navigator_OMBP_Details, OMBP coverage sheets, per-industry OMBP lists)",
  "matrix": [A, H, H, H, H, H, H, H, P],
  "basis": "The user's own Drive files, read read-only on 2026-12-02 on the owner's instruction. They combine InfoBeans test counts with OMBP names that originate from Oracle's published OMBP catalog (oracle.com/applications/modern-best-practice); that site's terms were not read. A derived classification map exists for internal analysis (data/oracle_knowledge/ombp_intelligence/); no reuse is assumed.",
  "routes_to_permission": ["owner confirmation of InfoBeans-owned content", "terms of the Oracle OMBP catalog site read and recorded", "Oracle Legal confirmation for any customer-facing reuse of OMBP names"],
  "attribution": "InfoBeans (test counts) + Oracle (OMBP names)", "stored_locally": "derived map only: data/oracle_knowledge/ombp_intelligence/ (not in any vector store)",
  "notes": "Internal analysis and reporting (core/oracle_ombp.py); not wired into prompts, retrieval or customer output. Executable coverage needs oracleautomationproject read access."},
 {"id": "oracle_github_upl", "name": "Oracle-owned GitHub repositories under UPL-1.0 (fusion-ai-studio, Fusion Setup Configuration Registry, fusion-ai-skills, cloud-asset samples)",
  "matrix": [A, C, C, C, C, C, C, C, N],
  "basis": "Licence read from GitHub's public repository metadata per repo (data/oracle_knowledge/github_licence_check.json): 22 of the 23 listed repos report UPL-1.0; the one community repo has no licence and is excluded. UPL-1.0 is a permissive licence; its text and any repo NOTICE govern the conditions.",
  "conditions": ["licence verified per repo in github_licence_check.json (UPL-1.0 only)", "copyright and licence notice retained with any reproduced file",
                 "repo pinned to a reviewed commit; GitHub API used within its rate limits, no scraping", "only repos in data/oracle_github_discovery.json with should_ingest true",
                 "Oracle Legal confirmation still advised before customer-facing reproduction"],
  "routes_to_permission": [], "attribution": "UPL-1.0 notice + repo URL + reviewed commit", "stored_locally": "READMEs in the vector store; reviewed text only",
  "notes": "Training and fine-tuning not determined: confirm with Legal before any such use. FSCR is a sample/reference, not a supported product feature."},
 {"id": "oracle_customer_connect", "name": "Oracle Customer Connect / community", "matrix": [A, P, H, H, H, H, P, P, H],
  "basis": f"{WEB}: s.4 limits Community Services to personal, informational, noncommercial use and bars redistribution; s.7 bars automated access without written permission. Customer Connect-specific terms were not read. Tier 4 in docs/KNOWLEDGE_SOURCES.md (excluded).",
  "routes_to_permission": ROUTES, "attribution": "n/a", "stored_locally": "none", "notes": "Stays excluded."},
 {"id": "oracle_my_oracle_support", "name": "My Oracle Support", "matrix": [C, P, P, P, P, P, P, P, P],
  "basis": f"{SUP}: access for designated support contacts only; Materials only in support of the customer's own authorised use; no robots or automated means; Materials may not be used for services to third parties nor shared with them; confidential to Oracle; explicitly no download, reproduction or use to develop, build, train or fine-tune AI.",
  "conditions": ["designated support contact reading for own authorised use only"], "routes_to_permission": ["prior written permission of Oracle (stated in the terms)"],
  "attribution": "n/a", "stored_locally": "none", "notes": "Never a QAVA source. Its terms prohibit the intended use outright."},
 {"id": "youtube_oracle_channels", "name": "Oracle YouTube channels (video transcripts)", "matrix": [A, N, N, N, N, N, N, N, N],
  "basis": "YouTube and channel-owner terms were not read.", "routes_to_permission": ROUTES, "attribution": "n/a", "stored_locally": "possible transcripts in the vector store",
  "notes": "Scheduled ingestion is now gated off until the terms are read."},
 {"id": "oracle_ai_terms", "name": "Oracle Artificial Intelligence Terms (oracle-ai-terms.pdf)", "matrix": [N] * 9,
  "basis": "Read in full on 2026-12-02 (6 pages, effective 2026-09-16). It governs a customer's use of AI Functionality in ordered Oracle Cloud Services: output is customer-owned and may be inaccurate, the customer is solely responsible for agentic AI actions, and an acceptable-use policy bans circumventing guardrails. It says nothing about crawling, copying or embedding Oracle documentation and grants no documentation rights. Not legal advice.",
  "routes_to_permission": [], "attribution": "n/a", "stored_locally": "none", "notes": "Read: it neither grants nor restricts documentation reuse, so every action stays not_determined. Oracle Legal should confirm scope. Relevant when QAVA validates Oracle agents: agentic actions are the customer's responsibility."},
 {"id": "infobeans_owned_assets", "name": "InfoBeans-owned implementation assets and SME-authored knowledge", "matrix": [C, C, C, C, C, C, C, C, N],
  "basis": "Rights are InfoBeans' own, but this repository cannot confirm ownership or reuse per asset.", "conditions": ["`rights_confirmed_by` and date recorded per asset or batch", "no customer-specific content (see customer_project_artifacts)", "source provenance and author recorded"],
  "routes_to_permission": [], "attribution": "InfoBeans + author", "stored_locally": "to be inventoried (data/oracle_knowledge/internal_assets.json)", "notes": "Training and fine-tuning need a separate decision."},
 {"id": "customer_project_artifacts", "name": "Customer-specific project artifacts (FDDs, workbooks, test cases, evidence)", "matrix": [C, C, C, C, C, C, C, C, P],
  "basis": "Tenant-bound by design (docs/reference/tenant-scope.md). Customer agreements and confidentiality govern; none were inspected here.",
  "conditions": ["use only inside the owning customer's project scope", "never enters shared/global knowledge or training without that customer's written authorisation", "provenance and tenant id preserved"],
  "routes_to_permission": ["written customer authorisation"], "attribution": "customer", "stored_locally": "project-scoped KB/KG only",
  "may_enter_shared_knowledge": False, "notes": "Shared intelligence derived from customer material needs explicit authorisation."},
]

RECONCILE = [
 ("knowledge_base/oracle_docs (guide excerpts)", "oracle_help_center_docs", "held_in_place", "ADR-096: kept, no new collection, no external distribution"),
 ("knowledge_base/oracle_readiness and data/release_features", "oracle_readiness", "held_in_place", "derived from readiness pages"),
 ("data/oracle_knowledge/core_hr_functional.json (572 short quotes)", "oracle_help_center_docs", "held_in_place", "short verbatim quotes kept as provenance; ADR-096 asks owner/Legal to confirm quotation scope"),
 ("data/oracle_knowledge/modules/*.json (verbatim sentences)", "oracle_help_center_docs", "held_in_place", "same basis as Core HR pack"),
 ("data/oracle_knowledge/ombp_intelligence/*", "infobeans_internal_ombp_workbooks", "held_in_place", "internal analysis only, SME review pending, not ingested"),
 ("data/oracle_knowledge/process_models/*", "oracle_help_center_docs", "held_in_place", "derived from the two rows above; same status"),
 ("GitHub README text in the vector store", "oracle_github_upl", "conditional", "UPL-1.0 verified per repo; attribution to be attached"),
 ("YouTube transcripts (if any)", "youtube_oracle_channels", "not_determined", "terms not read"),
]


def build() -> dict:
    lic = json.loads((ROOT / "data/oracle_knowledge/github_licence_check.json").read_text())
    repos = [{"repo": r["repo"], "spdx": r.get("spdx"), "should_ingest": r["should_ingest"], "archived": r.get("archived"), "fork": r.get("fork"),
              "eligible": bool(r.get("spdx") == "UPL-1.0" and r["repo"].split("/")[0] in ("oracle", "oracle-samples"))} for r in lic["repos"]]
    rows = []
    for s in SOURCES:
        row = dict(s)
        row["actions"] = dict(zip(ACTIONS, row.pop("matrix")))
        row.setdefault("conditions", [])
        row["rights_confirmation"] = None
        rows.append(row)
    return {"_meta": {"generated_by": "scripts/build_source_authorization.py", "generated_on": "2026-12-02", "supersedes": "ADR-096 blanket pause (ADR-100)",
                      "not_legal_advice": "Reads of published terms, not a legal opinion. No restricted source is declared authorised. Owner/Legal must confirm.",
                      "values": {"allowed": "permitted by the terms read", "conditional": "permitted if every listed condition holds", "hold": "restricted by the terms read; needs rights confirmation",
                                 "prohibited": "the terms read prohibit it", "not_determined": "terms not read; treated as hold"},
                      "gate": "core/source_authorization.py: allowed and conditional pass, everything else blocks collection and ingestion",
                      "terms_read": [{"url": "https://www.oracle.com/legal/terms/", "read": True, "date": "2026-12-02"},
                                     {"url": "https://www.oracle.com/in/support/supportportalterms.html", "read": True, "date": "2026-12-02"},
                                     {"url": "https://www.oracle.com/contracts/", "read": True, "note": "index of agreements (CSA, OMA); contains no documentation-use terms"},
                                     {"url": "https://www.oracle.com/contracts/docs/oracle-ai-terms.pdf", "read": False, "note": "6 pages, effective 2026-09-16; not machine-readable here"}],
                      "automated_fetch_note": "An automated fetch of the same pages returned HTTP 403; they were read in the in-app browser and not retried automatically."},
            "actions": ACTIONS, "sources": rows, "github_repositories": repos, "stored_corpus_reconciliation": [
                {"stored": a, "source_id": b, "status": c, "note": d} for a, b, c, d in RECONCILE]}


def render(d: dict) -> str:
    sym = {"allowed": "yes", "conditional": "if conditions", "hold": "HOLD", "prohibited": "NO", "not_determined": "not read"}
    short = ["discover", "collect", "store", "extract", "embed", "retrieve", "commercial", "reproduce", "train"]
    L = ["# Source authorization matrix", "", "Status: engineering control, **not a legal opinion**. Generated by `scripts/build_source_authorization.py` from "
         "`data/oracle_knowledge/source_authorization.json`; replaces the blanket ADR-096 pause with per-source decisions (ADR-100).", "",
         "Terms read on 2026-12-02: Oracle Web Sites Terms of Use (revised 2024-08-10), Oracle Support Portal Terms (updated 2026-07-10), the Oracle contracts index. "
         "The Oracle AI Terms PDF (effective 2026-09-16) was read in full on 2026-12-02: it governs customers' use of AI features in ordered Cloud Services, grants no documentation rights and does not mention crawling or embedding; its actions stay *not read* (undetermined). Not legal advice. An automated fetch returned HTTP 403, so the pages were read in the in-app browser, once each.", "",
         "| Source | " + " | ".join(short) + " |", "|---|" + "---|" * 9]
    for s in d["sources"]:
        L.append(f"| {s['id']} | " + " | ".join(sym[s['actions'][a]] for a in ACTIONS) + " |")
    L += ["", "`HOLD` and `not read` block collection and ingestion in code. `if conditions` passes only for the listed conditions.", "", "## What the terms say (summary)", ""]
    for s in d["sources"]:
        L.append(f"- **{s['id']}**: {s['basis']}")
    L += ["", "## Routes to additional permission (not determined which applies)", ""] + [f"- {r}" for r in ROUTES]
    L += ["", "Which of these, if any, covers QAVA's intended use cannot be told from the pages read. The owner and Oracle Legal decide.", "",
          "## Eligible GitHub repositories (UPL-1.0, verified from public metadata)", "", "| Repo | SPDX | Eligible | In ingest list |", "|---|---|---|---|"]
    for r in d["github_repositories"]:
        L.append(f"| {r['repo']} | {r.get('spdx')} | {r['eligible']} | {r['should_ingest']} |")
    L += ["", "## Existing stored corpus", "", "| Stored | Source | Status | Note |", "|---|---|---|---|"]
    for r in d["stored_corpus_reconciliation"]:
        L.append(f"| {r['stored']} | {r['source_id']} | {r['status']} | {r['note']} |")
    L += ["", "Runtime retrieval over held content is unchanged by this work; whether it may continue is an owner/Legal decision listed in the report.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    d = build()
    OUT.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    DOC.write_text(render(d))
    print(len(d["sources"]), "sources;", sum(r["eligible"] for r in d["github_repositories"]), "eligible repos")
