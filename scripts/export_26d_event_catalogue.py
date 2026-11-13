#!/usr/bin/env python3
"""Export a PUBLIC-safe 26D catalogue for the Oracle AI World event booth page.

Reads the already-verified internal Release Explorer dataset
(data/release_explorer/26D/changes.json + detail-*.json, built by
scripts/export_26d_explorer_data.py and scripts/build_26d_feature_details.py)
and writes a slimmer, public-safe dataset under data/event_catalogue/26D/.

What's dropped, and why (see docs/architecture/event-26d-impact.md):
  - `tc` (matched test cases) — reveals InfoBeans' internal test library.
  - `an` (internal analysis block) — internal commentary/confidence notes.
  - `ci`/`ca`/`tp` (our_customer_impact/customer_action/testing_priority) —
    InfoBeans' internal classification codes, not Oracle's.
  - changes tagged only "Industries" (Oracle's vertical solutions: Public
    Sector, Higher Education, Communications, Utilities) — not one of the
    pillars this event page offers, and not the same thing as the visitor's
    own business industry collected in Step 1.
  - "not yet classified" (nc) rows whose Oracle write-up is empty — nothing
    to show a visitor.

What's kept, because it's Oracle's own published content:
  - name, pillar, module/product area, Oracle's own summary and
    classification (`oi`/`oe`, normalized), Oracle's doc link, opt-in/expiry,
    geo/tax signals, the agentic/Redwood/workflow flags, and the advisory
    PDFs' affected-objects/business-process/region facts plus Oracle's own
    "Recommended Actions" text (copied from Oracle's readiness doc, not
    InfoBeans guidance).

Also assigns each change to zero or more curated UI modules (the short,
visitor-facing module lists) via MODULE_MAP below, and a synthesized
cross-cutting "Platform, AI Agents and Redwood" pillar. This bucketing is
InfoBeans' own curation for a scannable event UI, not an Oracle grouping —
documented as such.

Usage: python3 scripts/export_26d_event_catalogue.py
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT, "data/release_explorer/26D")
OUT_DIR = os.path.join(ROOT, "data/event_catalogue/26D")
SHARDS = ("erp", "scm", "hcm", "ind", "ext")

OI_NORMALIZE = {
    "small scale": "Small scale",
    "large scale": "Larger scale",
    "larger scale": "Larger scale",
    "none": "Not classified by Oracle",
    "report": "Report",
}
OE_NORMALIZE = {
    "not stated": "Not specified by Oracle",
    "none": "Not specified by Oracle",
}

# Visitor-facing module buckets per pillar. One bucket per real Oracle
# product area (the register's `a` field) so every real module shows up in
# the Step 3 picker — nothing is pre-curated away into a handful of coarse
# groups any more (2026-10-26, in response to "ensure every module show up
# in list"). `m` (the finer-grained module field) is used only for the two
# HCM Data Loader / HCM Extracts buckets below, which all share the single
# product area "HCM Common" and would otherwise be indistinguishable from
# every other HCM Common change — those rows are intentionally double-
# tagged (both "HCM Common" and their own bucket), not miscounted.
# Ordered by real 26D frequency (most common first) so the picker's early
# chips are the modules visitors are most likely to actually run.
# Anything that still matches none of these (e.g. a genuinely new product
# area in a future release) still appears, under an "Other <pillar> changes"
# catch-all, so nothing real is ever hidden.
MODULE_MAP = {
    "ERP": {
        "Financials": {"a": ["Financials"]},
        "Procurement": {"a": ["Procurement"]},
        "Risk Management (Redwood)": {"a": ["Risk Management Redwood"]},
        "Self Service Procurement": {"a": ["Self Service Procurement"]},
        "Project Management": {"a": ["Project Management"]},
        "Manufacturing": {"a": ["Manufacturing"]},
        "Risk Management (Classic)": {"a": ["Risk Management Classic"]},
        "Resource Management": {"a": ["Resource Management"]},
        "Maintenance": {"a": ["Maintenance"]},
        "Inventory Management": {"a": ["Inventory Management"]},
        "E-Signatures and E-Records": {"a": ["E-Signatures and E-Records"]},
        "Planning, Scheduling, and Forecasting": {"a": ["Planning, Scheduling, and Forecasting"]},
        "Pricing": {"a": ["Pricing"]},
        "Asset Acquisition, Maintenance, and Lease": {"a": ["Asset Acquisition, Maintenance, and Lease"]},
        "Supply Chain Financial Orchestration": {"a": ["Supply Chain Financial Orchestration"]},
        "AI Agent Studio": {"a": ["AI Agent Studio"]},
        "Ledger Agent": {"a": ["Ledger Agent"]},
    },
    "SCM": {
        "Inventory Management": {"a": ["Inventory Management"]},
        "Procurement": {"a": ["Procurement"]},
        "Demand Management": {"a": ["Demand Management"]},
        "Manufacturing": {"a": ["Manufacturing"]},
        "Self Service Procurement": {"a": ["Self Service Procurement"]},
        "Order Management": {"a": ["Order Management"]},
        "Maintenance": {"a": ["Maintenance"]},
        "Common Technologies and User Experience": {"a": ["Common Technologies and User Experience"]},
        "Product Lifecycle Management": {"a": ["Product Lifecycle Management"]},
        "Supply Planning": {"a": ["Supply Planning"]},
        "WMS Common": {"a": ["WMS Common"]},
        "Outbound Logistics": {"a": ["Outbound Logistics"]},
        "Financials": {"a": ["Financials"]},
        "Inventory Operations": {"a": ["Inventory Operations"]},
        "Inbound Logistics": {"a": ["Inbound Logistics"]},
        "Redwood Mobile WMS": {"a": ["Redwood Mobile WMS"]},
        "Sales and Operations Planning": {"a": ["Sales and Operations Planning"]},
        "Sourcing": {"a": ["Sourcing"]},
        "Cloud SCM Integration": {"a": ["Cloud SCM Integration"]},
        "Resource Management": {"a": ["Resource Management"]},
        "Purchasing": {"a": ["Purchasing"]},
        "E-Signatures and E-Records": {"a": ["E-Signatures and E-Records"]},
        "Planning, Scheduling, and Forecasting": {"a": ["Planning, Scheduling, and Forecasting"]},
        "Pricing": {"a": ["Pricing"]},
        "Asset Acquisition, Maintenance, and Lease": {"a": ["Asset Acquisition, Maintenance, and Lease"]},
        "Supply Chain Financial Orchestration": {"a": ["Supply Chain Financial Orchestration"]},
        "Smart Operations": {"a": ["Smart Operations"]},
        "Discrete Manufacturing": {"a": ["Discrete Manufacturing"]},
        "Quality Inspection Management": {"a": ["Quality Inspection Management"]},
        "Common Procurement": {"a": ["Common Procurement"]},
        "AI Agent Studio": {"a": ["AI Agent Studio"]},
        "Supplier Portal": {"a": ["Supplier Portal"]},
    },
    "HCM": {
        "Human Resources": {"a": ["Human Resources"]},
        "Payroll": {"a": ["Payroll"]},
        "Recruiting": {"a": ["Recruiting"]},
        "Compensation": {"a": ["Compensation"]},
        "Common Technologies and User Experience": {"a": ["Common Technologies and User Experience"]},
        "Learning and Development": {"a": ["Learning and Development"]},
        "Oracle Me Employee Experience": {"a": ["Oracle Me Employee Experience"]},
        "Workforce Scheduling": {"a": ["Workforce Scheduling"]},
        "Time and Labor": {"a": ["Time and Labor"]},
        "Help Desk": {"a": ["Help Desk"]},
        "Manufacturing": {"a": ["Manufacturing"]},
        "Absence Management": {"a": ["Absence Management"]},
        "Benefits": {"a": ["Benefits"]},
        "HCM Common": {"a": ["HCM Common"]},
        "Global Human Resources": {"a": ["Global Human Resources"]},
        "Opportunity Marketplace": {"a": ["Opportunity Marketplace"]},
        "Dynamic Skills": {"a": ["Dynamic Skills"]},
        "Resource Management": {"a": ["Resource Management"]},
        "Maintenance": {"a": ["Maintenance"]},
        "Employment": {"a": ["Employment"]},
        "Inventory Management": {"a": ["Inventory Management"]},
        "E-Signatures and E-Records": {"a": ["E-Signatures and E-Records"]},
        "Planning, Scheduling, and Forecasting": {"a": ["Planning, Scheduling, and Forecasting"]},
        "Pricing": {"a": ["Pricing"]},
        "Asset Acquisition, Maintenance, and Lease": {"a": ["Asset Acquisition, Maintenance, and Lease"]},
        "Supply Chain Financial Orchestration": {"a": ["Supply Chain Financial Orchestration"]},
        "Human Capital Management for Peru": {"a": ["Human Capital Management for Peru"]},
        "Payroll for India": {"a": ["Payroll for India"]},
        "AI Agent Studio": {"a": ["AI Agent Studio"]},
        "Learning Administrators": {"a": ["Learning Administrators"]},
        "Learners": {"a": ["Learners"]},
        "Learning Connect": {"a": ["Learning Connect"]},
        "Global Payroll": {"a": ["Global Payroll"]},
        "Workforce Modeling": {"a": ["Workforce Modeling"]},
        "Workforce Directory Management": {"a": ["Workforce Directory Management"]},
        "HCM Data Loader": {"m": ["HCM Data Loader", "HCM Spreadsheet Data Loader"]},
        "HCM Extracts": {"m": ["HCM Extract", "HCM Extracts"]},
    },
}

# Pillars offered on the event page with zero verified 26D content today.
UNVERIFIED_PILLARS = ["CX", "EPM"]

PLATFORM_PILLAR = "Platform, AI Agents and Redwood"


_DOC_DIR_RX = re.compile(r"(https://docs\.oracle\.com/en/cloud/saas/readiness/[a-z]+/26d/[a-z0-9-]+/)")


def build_doc_url_fixer(all_rows):
    """A handful of register rows carry a bare filename ('26D-hr-wn-f...htm#...')
    instead of the full docs.oracle.com URL. Where another row sharing the same
    product area DOES have the full URL, and every such sibling agrees on one
    directory, reuse that directory to reconstruct the full link — same Oracle
    doc, just a relative reference in the source register. Where no sibling
    exists, the fixer returns None and the row is dropped rather than guessed
    (see "Each release item must have a traceable source")."""
    dir_by_area = {}
    for r in all_rows:
        m = _DOC_DIR_RX.match(r["u"])
        if m:
            dir_by_area.setdefault(r["a"], set()).add(m.group(1))

    def fix(row):
        u = row["u"]
        if u.startswith("http"):
            return u
        dirs = dir_by_area.get(row["a"])
        if dirs and len(dirs) == 1:
            return next(iter(dirs)) + u.split("#")[0]
        return None

    return fix


def norm(value, table):
    key = (value or "").strip().lower()
    return table.get(key, value or "Not classified by Oracle")


def bucket_modules(pillar, a, m):
    """Curated UI module labels a change belongs to within one pillar."""
    buckets = MODULE_MAP.get(pillar, {})
    hits = []
    for label, rule in buckets.items():
        if a in rule.get("a", []) or m in rule.get("m", []):
            hits.append(label)
    return hits or [f"Other {pillar} changes"]


def platform_modules(row):
    """Cross-cutting Platform/AI Agents/Redwood modules this change also belongs to."""
    a, m, n = row["a"], row["m"], row["n"]
    hits = []
    if a == "AI Agent Studio" or row.get("ag"):
        hits.append("AI Agent Studio")
    if (row.get("rw") or a == "Common Technologies and User Experience") and "AI Agent Studio" not in hits:
        hits.append("Redwood UX")
    hay = f"{a} {m}".lower()
    if "security" in hay:
        hits.append("Applications Security")
    if "reporting" in hay or "analytics" in hay or "bicc" in hay:
        hits.append("Reporting and Analytics")
    return hits


def public_row(row, detail, oracle_url):
    ui_modules = {}
    for pillar in row["p"]:
        if pillar in MODULE_MAP:
            ui_modules[pillar] = bucket_modules(pillar, row["a"], row["m"])
    plat = platform_modules(row)
    if plat:
        ui_modules[PLATFORM_PILLAR] = plat

    ok = (detail or {}).get("ok") or {}
    out = {
        "id": row["id"],
        "name": row["n"],
        "pillars": [p for p in row["p"] if p in MODULE_MAP],
        "ui_modules": ui_modules,
        "product_area": row["a"],
        "module": row["m"],
        "summary": row["s"],
        "oracle_impact": norm(row["oi"], OI_NORMALIZE),
        "oracle_enablement": norm(row["oe"], OE_NORMALIZE),
        "oracle_url": oracle_url,
        "is_ai_related": bool(row.get("ai")) or bool(row.get("ag")),
        "is_agentic": bool(row.get("ag")),
        "is_redwood": bool(row.get("rw")),
        "needs_workflow_review": bool(row.get("wf")),
        "opt_in_required": "Opt In" in (row.get("oe") or ""),
        # `ox` is the release in which an opt-in stops being optional ("26D", "27B", "27C",
        # "27D", "20A" all occur). Only "26D" means it closes with this release: the earlier
        # bool(ox) flagged every opt-in that ends in ANY release, so the public page showed
        # "Opt-in closes in 26D" on opt-ins ending in 27B and later (fixed 2026-11-04).
        "opt_in_ends_26d": row.get("ox") == "26D",
        "geo_signal": row.get("geo") or [],
        "tax_signal": bool(row.get("tx")),
        "affected_objects": ok.get("affected_objects") or [],
        "impacted_business_processes": ok.get("business_processes") or [],
        "impacted_regions": ok.get("regions") or [],
        # Oracle's own "Recommended Actions" from its readiness doc, not InfoBeans guidance.
        "oracle_recommended_actions": ok.get("recommended_actions") or [],
        "is_newly_added": bool(row.get("nc")),
    }
    return out


def main():
    changes = json.load(open(os.path.join(SRC_DIR, "changes.json")))["rows"]
    shards = {s: json.load(open(os.path.join(SRC_DIR, f"detail-{s}.json"))) for s in SHARDS
              if os.path.isfile(os.path.join(SRC_DIR, f"detail-{s}.json"))}

    fix_doc_url = build_doc_url_fixer(changes)
    out_rows = []
    skipped_industries_only = 0
    skipped_empty_nc = 0
    skipped_no_traceable_link = 0
    for row in changes:
        pillars = [p for p in row["p"] if p in MODULE_MAP]
        if not pillars:
            skipped_industries_only += 1
            continue
        detail = shards.get(row.get("sh"), {}).get(row["id"])
        if row.get("nc") and not (detail or {}).get("sec"):
            skipped_empty_nc += 1
            continue
        oracle_url = fix_doc_url(row)
        if not oracle_url:
            skipped_no_traceable_link += 1
            continue
        out_rows.append(public_row(row, detail, oracle_url))

    os.makedirs(OUT_DIR, exist_ok=True)
    payload = {
        "release": "26D",
        "source": "Oracle Fusion Cloud Applications 26D readiness notes, as already verified in the "
                  "internal Release Explorer catalogue. InfoBeans-curated module groupings for this "
                  "event page; Oracle's own pillar/module names are also included on every item.",
        "generated_from": "data/release_explorer/26D/changes.json",
        "pillars_available": sorted({p for r in out_rows for p in r["pillars"]}) + [PLATFORM_PILLAR],
        "pillars_not_yet_verified": UNVERIFIED_PILLARS,
        "count": len(out_rows),
        "changes": out_rows,
    }
    out_path = os.path.join(OUT_DIR, "catalogue.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {out_path}: {len(out_rows)} changes "
          f"(skipped {skipped_industries_only} Industries-only, {skipped_empty_nc} empty-draft, "
          f"{skipped_no_traceable_link} with no traceable Oracle doc link)")


if __name__ == "__main__":
    main()
