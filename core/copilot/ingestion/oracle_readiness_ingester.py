"""
Oracle Readiness Documentation Ingester
Crawls docs.oracle.com/en/cloud/saas/readiness/ for all What's New guides,
extracts feature summaries, and persists them as KB entries + RAG documents.
"""
from __future__ import annotations
from core.source_authorization import gated

import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_BASE = "https://docs.oracle.com/en/cloud/saas/readiness"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
_SESSION = requests.Session()
_SESSION.headers.update(_HEADERS)

# ── Canonical guide catalog ────────────────────────────────────────────────
# Format: (area, release_label, dir_path, pillar, product_name)
# area = URL segment after /readiness/
# release_label = canonical release label e.g. "26A"
# dir_path = the guide directory containing index.html
# pillar = Oracle pillar
# product_name = human-readable product name
_GUIDE_CATALOG: list[tuple[str, str, str, str, str]] = [

    # ── FINANCIALS (ERP) ──────────────────────────────────────────────
    ("erp", "25C", "25c/fins25c", "Finance", "Financials"),
    ("erp", "25D", "25d/fins25d", "Finance", "Financials"),
    ("erp", "26A", "26a/fins26a", "Finance", "Financials"),
    ("erp", "26B", "26b/fins26b", "Finance", "Financials"),
    ("erp", "26C", "26c/fins26c", "Finance", "Financials"),

    ("erp", "25C", "25c/ssfin25c", "Finance", "Self Service Financials"),
    ("erp", "25D", "25d/ssfin25d", "Finance", "Self Service Financials"),
    ("erp", "26A", "26a/ssfin26a", "Finance", "Self Service Financials"),
    ("erp", "26B", "26b/ssfin26b", "Finance", "Self Service Financials"),
    ("erp", "26C", "26c/ssfin26c", "Finance", "Self Service Financials"),

    ("erp", "25C", "25c/ah25c",   "Finance", "Accounting Hub"),
    ("erp", "25D", "25d/ah25d",   "Finance", "Accounting Hub"),
    ("erp", "26A", "26a/ah26a",   "Finance", "Accounting Hub"),

    ("erp", "25C", "25c/ppm25c",  "Projects", "Project Management"),
    ("erp", "25D", "25d/ppm25d",  "Projects", "Project Management"),
    ("erp", "26A", "26a/ppm26a",  "Projects", "Project Management"),
    ("erp", "26B", "26b/ppm26b",  "Projects", "Project Management"),
    ("erp", "26C", "26c/ppm26c",  "Projects", "Project Management"),

    ("erp", "25C", "25c/risk25c", "Finance", "Risk Management"),
    ("erp", "25D", "25d/risk25d", "Finance", "Risk Management"),
    ("erp", "26A", "26a/risk26a", "Finance", "Risk Management"),
    ("erp", "26B", "26b/risk26b", "Finance", "Risk Management"),
    ("erp", "26C", "26c/risk26c", "Finance", "Risk Management"),

    # ── PROCUREMENT / SCM ─────────────────────────────────────────────
    ("scm", "25C", "25c/proc25c", "Procurement", "Procurement"),
    ("scm", "25D", "25d/proc25d", "Procurement", "Procurement"),
    ("scm", "26A", "26a/proc26a", "Procurement", "Procurement"),
    ("scm", "26B", "26b/proc26b", "Procurement", "Procurement"),
    ("scm", "26C", "26c/proc26c", "Procurement", "Procurement"),

    ("scm", "25C", "25c/ssproc25c", "Procurement", "Self Service Procurement"),
    ("scm", "25D", "25d/ssproc25d", "Procurement", "Self Service Procurement"),
    ("scm", "26A", "26a/ssproc26a", "Procurement", "Self Service Procurement"),
    ("scm", "26B", "26b/ssproc26b", "Procurement", "Self Service Procurement"),
    ("scm", "26C", "26c/ssproc26c", "Procurement", "Self Service Procurement"),

    ("scm", "25C", "25c/demand25c", "SCM", "Demand Management"),
    ("scm", "25D", "25d/demand25d", "SCM", "Demand Management"),
    ("scm", "26A", "26a/demand26a", "SCM", "Demand Management"),
    ("scm", "26B", "26b/demand26b", "SCM", "Demand Management"),
    ("scm", "26C", "26c/demand26c", "SCM", "Demand Management"),

    ("scm", "25C", "25c/sop25c",   "SCM", "Sales and Operations Planning"),
    ("scm", "25D", "25d/sop25d",   "SCM", "Sales and Operations Planning"),
    ("scm", "26A", "26a/sop26a",   "SCM", "Sales and Operations Planning"),
    ("scm", "26B", "26b/sop26b",   "SCM", "Sales and Operations Planning"),
    ("scm", "26C", "26c/sop26c",   "SCM", "Sales and Operations Planning"),

    ("scm", "25C", "25c/sccv25c",  "SCM", "Supply Chain Collaboration"),
    ("scm", "25D", "25d/sccv25d",  "SCM", "Supply Chain Collaboration"),
    ("scm", "26A", "26a/sccv26a",  "SCM", "Supply Chain Collaboration"),
    ("scm", "26B", "26b/sccv26b",  "SCM", "Supply Chain Collaboration"),
    ("scm", "26C", "26c/sccv26c",  "SCM", "Supply Chain Collaboration"),

    ("scm", "25C", "25c/scp25c",   "SCM", "Supply Planning"),
    ("scm", "25D", "25d/scp25d",   "SCM", "Supply Planning"),
    ("scm", "26A", "26a/scp26a",   "SCM", "Supply Planning"),
    ("scm", "26B", "26b/scp26b",   "SCM", "Supply Planning"),
    ("scm", "26C", "26c/scp26c",   "SCM", "Supply Planning"),

    ("scm", "25C", "25c/maint25c", "SCM", "Maintenance"),
    ("scm", "25D", "25d/maint25d", "SCM", "Maintenance"),
    ("scm", "26A", "26a/maint26a", "SCM", "Maintenance"),
    ("scm", "26B", "26b/maint26b", "SCM", "Maintenance"),
    ("scm", "26C", "26c/maint26c", "SCM", "Maintenance"),

    ("scm", "25C", "25c/mfg25c",   "Manufacturing", "Manufacturing"),
    ("scm", "25D", "25d/mfg25d",   "Manufacturing", "Manufacturing"),
    ("scm", "26A", "26a/mfg26a",   "Manufacturing", "Manufacturing"),
    ("scm", "26B", "26b/mfg26b",   "Manufacturing", "Manufacturing"),
    ("scm", "26C", "26c/mfg26c",   "Manufacturing", "Manufacturing"),

    ("scm", "25C", "25c/order25c", "SCM", "Order Management"),
    ("scm", "25D", "25d/order25d", "SCM", "Order Management"),
    ("scm", "26A", "26a/order26a", "SCM", "Order Management"),
    ("scm", "26B", "26b/order26b", "SCM", "Order Management"),
    ("scm", "26C", "26c/order26c", "SCM", "Order Management"),

    ("scm", "25C", "25c/plm25c",   "SCM", "Product Lifecycle Management"),
    ("scm", "25D", "25d/plm25d",   "SCM", "Product Lifecycle Management"),
    ("scm", "26A", "26a/plm26a",   "SCM", "Product Lifecycle Management"),
    ("scm", "26B", "26b/plm26b",   "SCM", "Product Lifecycle Management"),
    ("scm", "26C", "26c/plm26c",   "SCM", "Product Lifecycle Management"),

    ("scm", "25C", "25c/inv25c",   "SCM", "Inventory Management"),
    ("scm", "25D", "25d/inv25d",   "SCM", "Inventory Management"),
    ("scm", "26A", "26a/inv26a",   "SCM", "Inventory Management"),
    ("scm", "26B", "26b/inv26b",   "SCM", "Inventory Management"),
    ("scm", "26C", "26c/inv26c",   "SCM", "Inventory Management"),

    # Logistics — uses a different area path
    ("logistics", "25C", "25c/wms25c",  "SCM", "Warehouse Management"),
    ("logistics", "25D", "25d/wms25d",  "SCM", "Warehouse Management"),
    ("logistics", "26A", "26a/wms26a",  "SCM", "Warehouse Management"),
    ("logistics", "26B", "26b/wms26b",  "SCM", "Warehouse Management"),

    ("logistics", "25C", "25c/otm25c",  "SCM", "Transportation Management"),
    ("logistics", "25D", "25d/otm25d",  "SCM", "Transportation Management"),
    ("logistics", "26A", "26a/otm26a",  "SCM", "Transportation Management"),
    ("logistics", "26B", "26b/otm26b",  "SCM", "Transportation Management"),
    ("logistics", "26C", "26c/otm26c",  "SCM", "Transportation Management"),

    ("logistics", "25C", "25c/gtm25c",  "SCM", "Global Trade Management"),
    ("logistics", "25D", "25d/gtm25d",  "SCM", "Global Trade Management"),
    ("logistics", "26A", "26a/gtm26a",  "SCM", "Global Trade Management"),
    ("logistics", "26B", "26b/gtm26b",  "SCM", "Global Trade Management"),
    ("logistics", "26C", "26c/gtm26c",  "SCM", "Global Trade Management"),

    # ── HCM ───────────────────────────────────────────────────────────
    ("hcm", "25C", "25c/hure-25c", "HCM", "Human Resources"),
    ("hcm", "25D", "25d/hure-25d", "HCM", "Human Resources"),
    ("hcm", "26A", "26a/hure-26a", "HCM", "Human Resources"),
    ("hcm", "26B", "26b/hure-26b", "HCM", "Human Resources"),
    ("hcm", "26C", "26c/hure-26c", "HCM", "Human Resources"),

    ("hcm", "25C", "25c/benf-25c", "HCM", "Benefits"),
    ("hcm", "25D", "25d/benf-25d", "HCM", "Benefits"),
    ("hcm", "26A", "26a/benf-26a", "HCM", "Benefits"),
    ("hcm", "26B", "26b/benf-26b", "HCM", "Benefits"),
    ("hcm", "26C", "26c/benf-26c", "HCM", "Benefits"),

    ("hcm", "25C", "25c/comp-25c", "HCM", "Compensation"),
    ("hcm", "25D", "25d/comp-25d", "HCM", "Compensation"),
    ("hcm", "26A", "26a/comp-26a", "HCM", "Compensation"),
    ("hcm", "26B", "26b/comp-26b", "HCM", "Compensation"),
    ("hcm", "26C", "26c/comp-26c", "HCM", "Compensation"),

    ("hcm", "25C", "25c/hcom-25c", "HCM", "HCM Common"),
    ("hcm", "25D", "25d/hcom-25d", "HCM", "HCM Common"),
    ("hcm", "26A", "26a/hcom-26a", "HCM", "HCM Common"),
    ("hcm", "26B", "26b/hcom-26b", "HCM", "HCM Common"),
    ("hcm", "26C", "26c/hcom26c",  "HCM", "HCM Common"),

    ("hcm", "25C", "25c/lear-25c", "HCM", "Learning and Development"),
    ("hcm", "25D", "25d/lear-25d", "HCM", "Learning and Development"),
    ("hcm", "26A", "26a/lear-26a", "HCM", "Learning and Development"),
    ("hcm", "26B", "26b/lear-26b", "HCM", "Learning and Development"),
    ("hcm", "26C", "26c/lear-26c", "HCM", "Learning and Development"),

    ("hcm", "25C", "25c/recr-25c", "HCM", "Recruiting"),
    ("hcm", "25D", "25d/recr-25d", "HCM", "Recruiting"),
    ("hcm", "26A", "26a/recr-26a", "HCM", "Recruiting"),
    ("hcm", "26B", "26b/recr-26b", "HCM", "Recruiting"),
    ("hcm", "26C", "26c/recr-26c", "HCM", "Recruiting"),

    ("hcm", "25C", "25c/tama-25c", "HCM", "Talent Management"),
    ("hcm", "25D", "25d/tama-25d", "HCM", "Talent Management"),
    ("hcm", "26A", "26a/tama-26a", "HCM", "Talent Management"),
    ("hcm", "26B", "26b/tama-26b", "HCM", "Talent Management"),
    ("hcm", "26C", "26c/tama-26c", "HCM", "Talent Management"),

    ("hcm", "25C", "25c/dyns-25c", "HCM", "Dynamic Skills"),
    ("hcm", "25D", "25d/dyns-25d", "HCM", "Dynamic Skills"),
    ("hcm", "26A", "26a/dyns-26a", "HCM", "Dynamic Skills"),
    ("hcm", "26B", "26b/dyns-26b", "HCM", "Dynamic Skills"),
    ("hcm", "26C", "26c/dyns-26c", "HCM", "Dynamic Skills"),

    ("hcm", "25C", "25c/opma-25c", "HCM", "Opportunity Marketplace"),
    ("hcm", "26A", "26a/opma-26a", "HCM", "Opportunity Marketplace"),
    ("hcm", "26B", "26b/opma-26b", "HCM", "Opportunity Marketplace"),
    ("hcm", "26C", "26c/opma-26c", "HCM", "Opportunity Marketplace"),

    ("hcm", "26B", "26b/meex-26b", "HCM", "Oracle Me Employee Experience"),
    ("hcm", "26C", "26c/meex-26c", "HCM", "Oracle Me Employee Experience"),

    ("hcm", "25C", "25c/meex-25c", "HCM", "Oracle Me Employee Experience"),
    ("hcm", "25D", "25d/meex-25d", "HCM", "Oracle Me Employee Experience"),

    # ── CX / SALES ────────────────────────────────────────────────────
    ("sales", "25C", "25c/sfau-25c", "CX", "Sales Force Automation"),
    ("sales", "25D", "25d/sfau-25d", "CX", "Sales Force Automation"),
    ("sales", "26A", "26a/sfau-26a", "CX", "Sales Force Automation"),
    ("sales", "26B", "26b/sfau-26b", "CX", "Sales Force Automation"),
    ("sales", "26C", "26c/sfau-26c", "CX", "Sales Force Automation"),

    ("sales", "25C", "25c/scdm-25c", "CX", "Customer Data Management"),
    ("sales", "25D", "25d/scdm-25d", "CX", "Customer Data Management"),
    ("sales", "26A", "26a/scdm-26a", "CX", "Customer Data Management"),

    ("sales", "25C", "25c/salm-25c", "CX", "Sales Performance Management"),
    ("sales", "25D", "25d/salm-25d", "CX", "Sales Performance Management"),
    ("sales", "26A", "26a/salm-26a", "CX", "Sales Performance Management"),
    ("sales", "26B", "26b/salm-26b", "CX", "Sales Performance Management"),
    ("sales", "26C", "26c/salm-26c", "CX", "Sales Performance Management"),

    ("sales", "25C", "25c/scpq-25c", "CX", "Configure Price Quote"),
    ("sales", "25D", "25d/scpq-25d", "CX", "Configure Price Quote"),
    ("sales", "26A", "26a/scpq-26a", "CX", "Configure Price Quote"),
    ("sales", "26B", "26b/scpq-26b", "CX", "Configure Price Quote"),
    ("sales", "26C", "26c/scpq-26c", "CX", "Configure Price Quote"),

    ("sales", "25C", "25c/ssma-25c", "CX", "Subscription Management"),
    ("sales", "25D", "25d/ssma-25d", "CX", "Subscription Management"),
    ("sales", "26A", "26a/ssma-26a", "CX", "Subscription Management"),

    ("sales", "25C", "25c/btbc-25c", "CX", "B2B Commerce"),
    ("sales", "26A", "26a/btbc-26a", "CX", "B2B Commerce"),
    ("sales", "26B", "26b/btbc26b",  "CX", "B2B Commerce"),
    ("sales", "26C", "26c/btbc-26c", "CX", "B2B Commerce"),

    # ── SERVICE ───────────────────────────────────────────────────────
    ("service", "25C", "25c/shde-25c", "CX", "Help Desk"),
    ("service", "25D", "25d/shde-25d", "CX", "Help Desk"),
    ("service", "26A", "26a/shde-26a", "CX", "Help Desk"),
    ("service", "26B", "26b/shde-26b", "CX", "Help Desk"),
    ("service", "26C", "26c/shde-26c", "CX", "Help Desk"),

    ("service", "25C", "25c/fscv-25c", "CX", "Field Service"),
    ("service", "25D", "25d/fscv-25d", "CX", "Field Service"),
    ("service", "26A", "26a/fscv-26a", "CX", "Field Service"),
    ("service", "26B", "26b/fscv-26b", "CX", "Field Service"),
    ("service", "26C", "26c/fscv-26c", "CX", "Field Service"),

    ("service", "25C", "25c/bsvc-25c", "CX", "Service Center"),
    ("service", "25D", "25d/bsvc-25d", "CX", "Service Center"),
    ("service", "26A", "26a/bsvc-26a", "CX", "Service Center"),
    ("service", "26B", "26b/bsvc-26b", "CX", "Service Center"),
    ("service", "26C", "26c/bsvc-26c", "CX", "Service Center"),

    ("service", "25C", "25c/bbkm-25c", "CX", "Knowledge Management"),
    ("service", "25D", "25d/bbkm-25d", "CX", "Knowledge Management"),
    ("service", "26A", "26a/bbkm-26a", "CX", "Knowledge Management"),
    ("service", "26B", "26b/bbkm-26b", "CX", "Knowledge Management"),

    ("service", "25C", "25c/bdcs-25c", "CX", "Digital Customer Service"),
    ("service", "25D", "25d/bdcs-25d", "CX", "Digital Customer Service"),
    ("service", "26A", "26a/bdcs-26a", "CX", "Digital Customer Service"),
    ("service", "26B", "26b/bdcs-26b", "CX", "Digital Customer Service"),

    ("service", "25C", "25c/oiac-25c", "CX", "Intelligent Advisor"),
    ("service", "25D", "25d/oiac-25d", "CX", "Intelligent Advisor"),
    ("service", "26A", "26a/oiac-26a", "CX", "Intelligent Advisor"),

    # ── COMMON / FUSION PLATFORM ──────────────────────────────────────
    ("common", "25C", "25c/common25c", "All", "Common Technologies"),
    ("common", "25D", "25d/common25d", "All", "Common Technologies"),
    ("common", "26A", "26a/common26a", "All", "Common Technologies"),
    ("common", "26B", "26b/common26b", "All", "Common Technologies"),
    ("common", "26C", "26c/common26c", "All", "Common Technologies"),
]

# Severity mapping from Oracle's impact levels
_IMPACT_TO_SEVERITY = {
    "larger scale": "High",
    "large scale":  "High",
    "medium scale": "Medium",
    "small scale":  "Low",
    "report":       "Low",
    "none":         "Low",
    "":             "Low",
}

# Action to Enable → opt-in flag
_OPTIN_ACTIONS = {"opt in", "opt-in", "setup required", "service request required"}

_KB_DIR     = Path(__file__).parent.parent.parent.parent / "knowledge_base" / "impact_analysis"
_STATE_FILE = Path(__file__).parent.parent.parent.parent / "data" / "readiness_ingest_state.json"

_running = False
_last_result: dict = {}


# ── Low-level fetch helpers ─────────────────────────────────────────────────

def _fetch(url: str, retries: int = 3, delay: float = 1.5) -> Optional[str]:
    for attempt in range(retries):
        try:
            r = _SESSION.get(url, timeout=20)
            if r.status_code == 200:
                return r.text
            if r.status_code == 404:
                return None
            logger.debug("HTTP %s fetching %s (attempt %d)", r.status_code, url, attempt + 1)
        except Exception as exc:
            logger.debug("Fetch error %s: %s (attempt %d)", url, exc, attempt + 1)
        if attempt < retries - 1:
            time.sleep(delay)
    return None


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


# ── Guide-level extraction ──────────────────────────────────────────────────

def _get_feature_summary_url(base_url: str) -> Optional[str]:
    """Fetch toc.htm and return the URL of the Feature Summary page."""
    toc_html = _fetch(base_url + "toc.htm")
    if not toc_html:
        return None
    soup = _soup(toc_html)
    for a in soup.find_all("a", href=True):
        text = a.get_text(strip=True).lower()
        if "feature summary" in text:
            href = a["href"].split("#")[0]
            return base_url + href
    return None


def _parse_feature_summary(html: str, product_name: str, release: str) -> list[dict]:
    """
    Parse the Feature Summary table into a list of module-feature dicts.
    Returns: [{module, feature, impact, action_to_enable, severity, opt_in_required}, ...]
    """
    soup = _soup(html)
    rows = []
    current_module = product_name  # fallback

    # The table has alternating module-header rows and feature rows
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
            if not cells:
                continue
            # Skip pure header rows
            if all(c.lower() in {"module", "feature", "impact to existing processes",
                                  "action to enable", ""} for c in cells):
                continue
            if len(cells) == 1:
                current_module = cells[0]
                continue
            if len(cells) >= 3:
                module = cells[0] if cells[0] else current_module
                feature = cells[1] if len(cells) > 1 else ""
                impact  = cells[2] if len(cells) > 2 else ""
                action  = cells[3] if len(cells) > 3 else ""
                if not feature:
                    continue
                severity = _IMPACT_TO_SEVERITY.get(impact.lower().strip(), "Low")
                if "larger" in impact.lower():
                    severity = "High"
                elif "large" in impact.lower():
                    severity = "High"
                opt_in = any(tok in action.lower() for tok in _OPTIN_ACTIONS)
                rows.append({
                    "module":           module,
                    "feature":          feature,
                    "impact":           impact,
                    "action_to_enable": action,
                    "severity":         severity,
                    "opt_in_required":  opt_in,
                })
    return rows


def _fetch_feature_detail(base_url: str, toc_html: str, max_features: int = 30) -> dict[str, str]:
    """
    Fetch individual feature detail pages from toc.htm and return
    {feature_name: description_text} for the most important features.
    Limited to max_features to avoid too many HTTP calls.
    """
    soup = _soup(toc_html)
    detail_links = []
    for a in soup.find_all("a", href=True):
        href = a.get("href", "")
        text = a.get_text(strip=True)
        # Feature detail pages have f-prefixed filenames or specific naming
        if (href.endswith(".htm") and
                text and len(text) > 20 and
                "feature summary" not in text.lower() and
                "revision history" not in text.lower() and
                "overview" not in text.lower()):
            detail_links.append((text, href.split("#")[0]))

    details: dict[str, str] = {}
    for feature_name, href in detail_links[:max_features]:
        url = base_url + href
        html = _fetch(url)
        if not html:
            continue
        detail_soup = _soup(html)
        # Get main content area
        main = (detail_soup.find("main") or
                detail_soup.find("div", id="content") or
                detail_soup.find("article") or
                detail_soup.body)
        if main:
            text = main.get_text(separator=" ", strip=True)
            # Clean up whitespace
            text = re.sub(r"\s+", " ", text)
            # Remove nav-only pages
            if len(text) > 200:
                details[feature_name] = text[:1500]
        time.sleep(0.3)  # polite crawl rate

    return details


def _build_kb_entry(
    area: str,
    release: str,
    pillar: str,
    product_name: str,
    rows: list[dict],
    detail_map: dict[str, str],
) -> dict:
    """Convert parsed feature rows into a KB entry (impact_analysis format)."""
    # Group rows by module
    modules: dict[str, list[dict]] = {}
    for r in rows:
        mod = r["module"]
        modules.setdefault(mod, []).append(r)

    # Build impacted_modules list
    impacted: list[dict] = []
    for mod_name, features in modules.items():
        severities = [f["severity"] for f in features]
        top_sev = "High" if "High" in severities else ("Medium" if "Medium" in severities else "Low")
        opt_in_count = sum(1 for f in features if f["opt_in_required"])
        changes = [f["feature"] for f in features]
        # Collect descriptions from detail pages
        descriptions = [detail_map.get(f["feature"], "") for f in features if detail_map.get(f["feature"])]
        impact_desc = "; ".join(descriptions[:2]) if descriptions else f"{len(changes)} new features in {mod_name}."

        impacted.append({
            "module_name":        mod_name,
            "module":             mod_name,
            "severity":           top_sev,
            "severity_justification": f"{len(features)} features, {opt_in_count} require opt-in.",
            "impact_description": impact_desc,
            "affected_features":  changes[:10],
            "key_changes":        changes,
            "effort_estimate":    "Medium" if top_sev == "High" else "Low",
            "opt_in_count":       opt_in_count,
        })

    all_features = [r["feature"] for r in rows]
    ai_features  = [f for f in all_features if any(kw in f.lower() for kw in
                    ("ai", "artificial intelligence", "ml ", "machine learning", "generative", "oracle digital assistant"))]

    now = datetime.now(timezone.utc).isoformat()
    kb_id = str(uuid.uuid4())[:8]
    return {
        "kb_id":              kb_id,
        "entry_type":         "impact_analysis",
        "source":             "oracle_readiness_docs",
        "oracle_version":     release,
        "created_at":         now,
        "confidence":         0.95,
        "verified_by_human":  False,
        "expires_at":         None,
        "usage_count":        0,
        "meta": {
            "pillar":        pillar,
            "product":       product_name,
            "area":          area,
            "feature_count": len(rows),
            "module_count":  len(modules),
        },
        "summary": (
            f"{product_name} {release} What's New: {len(rows)} features across "
            f"{len(modules)} modules. "
            f"{sum(1 for r in rows if r['opt_in_required'])} require opt-in/setup."
        ),
        "keywords":              [product_name, pillar, release, "what's new", "oracle readiness"] + list(modules.keys())[:5],
        "impacted_modules":      impacted,
        "impacted_configurations": [],
        "impacted_integrations":   [],
        "regression_test_areas":   list(modules.keys()),
        "recommended_actions":     [
            f"Review {mod_name} changes and run regression tests." for mod_name in list(modules.keys())[:5]
        ],
        "executive_summary": (
            f"Oracle {product_name} {release} delivers {len(rows)} new features and enhancements "
            f"across {len(modules)} functional areas. "
            + (f"AI-driven features: {len(ai_features)}. " if ai_features else "")
            + f"Features requiring opt-in or setup: {sum(1 for r in rows if r['opt_in_required'])}."
        ),
        "ai_capabilities": ai_features[:10],
    }


# ── State management ────────────────────────────────────────────────────────

def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text())
        except Exception:
            pass
    return {"ingested": {}, "failed": {}}


def _save_state(state: dict) -> None:
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps(state, indent=2))


# ── Main ingestion entry point ──────────────────────────────────────────────

@gated("oracle_readiness")
def ingest_all_readiness(
    releases: Optional[list[str]] = None,
    pillars:  Optional[list[str]] = None,
    force:    bool = False,
    fetch_details: bool = False,
    max_workers: int = 3,
) -> dict:
    """
    Crawl all guides in the catalog, extract feature summaries, and persist as KB entries.

    Args:
        releases: filter to specific releases (e.g. ["26A", "26B"]). None = all.
        pillars:  filter to specific pillars (e.g. ["HCM", "Finance"]). None = all.
        force:    re-ingest even if already done.
        fetch_details: also fetch individual feature detail pages (slower but richer).
        max_workers: parallel HTTP workers (keep low to be polite to Oracle servers).

    Returns:
        Summary dict with counts.
    """
    global _running, _last_result
    if _running:
        return {"status": "already_running"}
    _running = True

    _KB_DIR.mkdir(parents=True, exist_ok=True)
    state = _load_state()
    summary = {"ingested": 0, "skipped": 0, "failed": 0, "total": 0}

    # ── Import here to avoid circular deps at module level ──────────────────
    # This ingester previously wrote KB JSON only — the 193 entries from
    # ADR-017 only became visible to knowledge_service.get_context() via a
    # one-off manual migration script, not this function itself. Embedding
    # inline here means every future scheduled/on-demand run stays grounded
    # without a separate migration step (see ADR-017, ADR-032-area plan).
    try:
        from core.copilot.embeddings import chunk_text, embed_texts, embeddings_available
        from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE
        _vector_available = embeddings_available()
        if not _vector_available:
            logger.info("[ReadinessIngester] Embeddings unavailable (no API key) — KB-only mode.")
    except Exception as e:
        logger.warning("[ReadinessIngester] Vector store unavailable: %s — KB-only mode", e)
        _vector_available = False

    try:
        # Filter catalog
        catalog = [
            (area, rel, dirp, pillar, prod)
            for area, rel, dirp, pillar, prod in _GUIDE_CATALOG
            if (releases is None or rel.upper() in [r.upper() for r in releases])
            and (pillars  is None or pillar in pillars)
        ]
        summary["total"] = len(catalog)
        logger.info("[Readiness Ingester] Starting: %d guides to process", len(catalog))

        def _process_guide(entry: tuple) -> tuple[str, str]:
            area, release, dirp, pillar, product_name = entry
            guide_key = f"{area}/{dirp}"
            base_url = f"{_BASE}/{area}/{dirp}/"

            if not force and guide_key in state["ingested"]:
                return guide_key, "skipped"

            # 1. Fetch toc.htm to find Feature Summary URL
            toc_html = _fetch(base_url + "toc.htm")
            if not toc_html:
                logger.warning("[Readiness] No toc.htm for %s", guide_key)
                state["failed"][guide_key] = "no_toc"
                return guide_key, "failed"

            fs_url = _get_feature_summary_url(base_url)
            if not fs_url:
                logger.warning("[Readiness] No Feature Summary link in toc for %s", guide_key)
                state["failed"][guide_key] = "no_feature_summary_link"
                return guide_key, "failed"

            # 2. Fetch Feature Summary page
            fs_html = _fetch(fs_url)
            if not fs_html:
                logger.warning("[Readiness] Could not fetch Feature Summary for %s", guide_key)
                state["failed"][guide_key] = "no_feature_summary_html"
                return guide_key, "failed"

            # 3. Parse feature rows
            rows = _parse_feature_summary(fs_html, product_name, release)
            if not rows:
                logger.warning("[Readiness] No feature rows parsed for %s", guide_key)
                state["failed"][guide_key] = "no_rows_parsed"
                return guide_key, "failed"

            # 4. Optionally fetch feature detail pages
            detail_map: dict[str, str] = {}
            if fetch_details:
                detail_map = _fetch_feature_detail(base_url, toc_html, max_features=25)

            # 5. Build and save KB entry
            entry_data = _build_kb_entry(area, release, pillar, product_name, rows, detail_map)
            kb_id = entry_data["kb_id"]
            safe_prod = re.sub(r"[^a-z0-9]+", "_", product_name.lower())
            fname = f"kb_{kb_id}_readiness_{release}_{safe_prod}.json"
            (_KB_DIR / fname).write_text(json.dumps(entry_data, indent=2))

            # Embed into ChromaDB so get_context() can retrieve this guide's
            # feature summary for grounding, same collection/tagging pattern
            # as release_ingester.py's chunks (module/oracle_release metadata,
            # so a release-scoped retrieval filter can select these too).
            if _vector_available:
                try:
                    embed_text = entry_data["executive_summary"] + " " + " ".join(
                        f"{m['module_name']}: {'; '.join(m['affected_features'][:5])}"
                        for m in entry_data["impacted_modules"]
                    )
                    chunks = chunk_text(embed_text)
                    if chunks:
                        vecs = embed_texts(chunks)
                        docs = [{
                            "id":        f"readiness_{kb_id}_{i}",
                            "embedding": vec,
                            "text":      chunk,
                            "metadata":  {
                                "kb_id":          kb_id,
                                "module":         list(entry_data["impacted_modules"])[0]["module_name"] if entry_data["impacted_modules"] else pillar,
                                "oracle_release":  release,
                                "content_type":   "release_notes",
                                "source_type":    "oracle_readiness",
                                "chunk_index":    str(i),
                                "ingested_at":    str(int(time.time())),
                            },
                        } for i, (chunk, vec) in enumerate(zip(chunks, vecs))]
                        upsert_chunks(COLLECTION_ORACLE, docs)
                except Exception as _emb_err:
                    logger.debug("[ReadinessIngester] Embedding skipped for %s: %s", guide_key, _emb_err)

            state["ingested"][guide_key] = {
                "kb_id":         kb_id,
                "features":      len(rows),
                "modules":       len({r["module"] for r in rows}),
                "ingested_at":   datetime.now(timezone.utc).isoformat(),
            }
            logger.info("[Readiness] %s %s (%s): %d features, %d modules → %s",
                        product_name, release, pillar, len(rows),
                        len({r["module"] for r in rows}), fname)
            time.sleep(0.5)  # polite rate between guides
            return guide_key, "ingested"

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {pool.submit(_process_guide, entry): entry for entry in catalog}
            for fut in as_completed(futs):
                try:
                    guide_key, result = fut.result()
                    if result == "ingested":
                        summary["ingested"] += 1
                    elif result == "skipped":
                        summary["skipped"] += 1
                    else:
                        summary["failed"] += 1
                except Exception as exc:
                    logger.exception("[Readiness] Unexpected error: %s", exc)
                    summary["failed"] += 1

    finally:
        _save_state(state)
        _running = False

    _last_result = summary
    logger.info("[Readiness Ingester] Done. %s", summary)
    return summary


def get_status() -> dict:
    state = _load_state()
    return {
        "running":  _running,
        "ingested": len(state.get("ingested", {})),
        "failed":   len(state.get("failed", {})),
        "by_release": _count_by_release(state),
        "last_result": _last_result,
    }


def _count_by_release(state: dict) -> dict:
    counts: dict[str, int] = {}
    for key in state.get("ingested", {}):
        # key format: "area/25d/fins25d"  → release is middle segment
        parts = key.split("/")
        if len(parts) >= 2:
            rel = parts[1].upper()
            counts[rel] = counts.get(rel, 0) + 1
    return counts
