#!/usr/bin/env python3
"""Index of official Oracle guides per domain: what is already approved/ingested, and what is only a candidate.

Approved and ingested = the guide catalog in core/copilot/ingestion/oracle_product_docs_ingester.py (Tier 1 roots in
docs/KNOWLEDGE_SOURCES.md). Candidates = official docs.oracle.com URLs found by research on 2026-12-01 that are NOT in an
approved ingestion root: they are listed for provenance only and must be logged in docs/DECISIONS.md before any ingestion.
Access to those pages returned HTTP 403 to the research agent, so their titles are unverified.

    python3 scripts/build_oracle_domain_sources.py
"""
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.copilot.ingestion import oracle_product_docs_ingester as ing  # noqa: E402

CANDIDATES = {
    "Core HR REST (Workers API)": ["https://docs.oracle.com/en/cloud/saas/human-resources/farws/Quick_Start.html",
                                   "https://docs.oracle.com/en/cloud/saas/human-resources/api.html"],
    "SOAP (HCM business object services, 20b edition)": ["https://docs.oracle.com/en/cloud/saas/human-resources/20b/oeswh/business-object-services.html"],
    "OIC (HCM adapter)": ["https://docs.oracle.com/en/cloud/paas/application-integration/hcm-adapter/oracle-hcm-cloud-adapter-capabilities.html"],
    "FDI (Administering Fusion Data Intelligence)": ["https://docs.oracle.com/en/cloud/saas/analytics/26r1/fawag/administering-oracle-fusion-data-intelligence.pdf"],
    "EPM (Administering Data Integration)": ["https://docs.oracle.com/en/cloud/saas/enterprise-performance-management-common/diepm/integrations_about_110x65a03764.html"],
    "AI Agent Studio (26D guide)": ["https://docs.oracle.com/en/cloud/saas/fusion-ai/26d/aiaas/how-do-i-use-ai-agent-studio.pdf"],
    "Fusion Claw (26D What's New, Ledger)": ["https://docs.oracle.com/en/cloud/saas/readiness/erp/26d/fins26d/26D-fin-wn-f51915.htm"],
    "Fusion AI SCM matrix": ["https://docs.oracle.com/en/cloud/saas/fusion-ai/aiafl/ai-scm.html"],
}
NOT_FOUND = ["Oracle Modern Best Practices", "Redwood design guidance (official)", "Oracle application security guide (Securing HCM link not confirmed)",
             "General EPM administration guide", "General OIC 3 guide"]

by = defaultdict(list)
for code, title, pillar, module, url in ing.GUIDE_CATALOG:
    by[pillar].append({"guide_code": code, "title": title, "module": module, "url": url})
out = {
    "_meta": {"generated_by": "scripts/build_oracle_domain_sources.py", "generated_on": date.today().isoformat(),
              "approved_roots": "docs/KNOWLEDGE_SOURCES.md", "sme_review": "pending",
              "extension_policy": "Do not add a guide from memory; each entry is from the ingester catalog or a recorded research URL."},
    "approved_and_ingested": {p: sorted(v, key=lambda g: g["guide_code"]) for p, v in sorted(by.items())},
    "candidates_not_ingested": {"status": "unverified access (HTTP 403 to research agent); needs a docs/DECISIONS.md entry before ingestion", "items": CANDIDATES},
    "no_official_source_identified": NOT_FOUND,
}
p = ROOT / "data" / "oracle_knowledge" / "domain_sources.json"
p.write_text(json.dumps(out, indent=2) + "\n")
print("wrote", p, {k: len(v) for k, v in out["approved_and_ingested"].items()})
