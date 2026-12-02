"""
Oracle Cloud SaaS Product Documentation Ingester.

Crawls official Oracle documentation guides (Using, Implementing, Getting Started)
across all major product pillars. Each guide's chapters are fetched as static HTML
(no JS needed), chunked, embedded, and stored in ChromaDB for the Copilot RAG layer.

A summary KB entry is also written to the knowledge_base/ JSON store.

Guide catalog covers: Financials, HCM, Talent, SCM, Procurement, Projects, CX.
Total: ~250 priority guides across 8 product pillars.

Usage:
    python3 -m core.copilot.ingestion.oracle_product_docs_ingester
    python3 -m core.copilot.ingestion.oracle_product_docs_ingester --pillar HCM
    python3 -m core.copilot.ingestion.oracle_product_docs_ingester --guide faugl
    python3 -m core.copilot.ingestion.oracle_product_docs_ingester --dry-run
"""
from core.source_authorization import gated
import hashlib
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional
from urllib.parse import urljoin
import httpx
from bs4 import BeautifulSoup

_KB_ROOT = Path(__file__).parent.parent.parent.parent / "knowledge_base"
_KB_DOCS_DIR = _KB_ROOT / "oracle_docs"
_KB_TTL_DAYS = 365  # docs are stable — 1-year TTL

logger = logging.getLogger(__name__)

REQUEST_DELAY   = 1.0   # seconds between requests — be polite to oracle.com
REQUEST_TIMEOUT = 20    # seconds per request
MAX_CHAPTERS    = 15    # max chapters to fetch per guide (toc has many, we focus on key ones)
MIN_TEXT_LEN    = 300   # skip chapters with insufficient content

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFusionCopilot/1.0; +https://infobeans.com)",
    "Accept": "text/html,application/xhtml+xml",
}

# ── Guide Catalog ─────────────────────────────────────────────────────────────
# Format: (guide_code, guide_title, pillar, product, base_url)
# base_url is the index.html URL — toc.htm is derived from it.
GUIDE_CATALOG: List[tuple] = [

    # ── FINANCIALS ──────────────────────────────────────────────────────────────
    ("faugl", "Using General Ledger", "Financials", "General Ledger",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faugl/index.html"),
    ("fappp", "Using Payables Invoice to Pay", "Financials", "Payables",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/fappp/index.html"),
    ("faofc", "Using Receivables Credit to Cash", "Financials", "Receivables",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faofc/index.html"),
    ("faalm", "Using Assets", "Financials", "Fixed Assets",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faalm/index.html"),
    ("fawde", "Using Expenses", "Financials", "Expenses",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/fawde/index.html"),
    ("fafrm", "Using Revenue Management", "Financials", "Revenue Management",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/fafrm/index.html"),
    ("fautx", "Using Tax", "Financials", "Tax",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/fautx/index.html"),
    ("faigl", "Implementing Enterprise Structures and General Ledger", "Financials", "General Ledger",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faigl/index.html"),
    ("faipp", "Implementing Payables Invoice to Pay", "Financials", "Payables",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faipp/index.html"),
    ("fairp", "Implementing Receivables Credit to Cash", "Financials", "Receivables",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/fairp/index.html"),
    ("fafcf", "Implementing Common Features for Financials", "Financials", "Financials Common",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/fafcf/index.html"),
    ("facsf", "Getting Started with Your Financials Implementation", "Financials", "Financials Common",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/facsf/index.html"),
    ("occar", "Using Cash Management", "Financials", "Cash Management",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/occar/index.html"),
    ("faibs", "Implementing Budgetary Control and Encumbrance Accounting", "Financials", "Budgetary Control",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faibs/index.html"),
    ("faaac", "Implementing Accounting Hub", "Financials", "Accounting Hub",
     "https://docs.oracle.com/en/cloud/saas/financials/26b/faiac/index.html"),

    # ── HCM — HUMAN RESOURCES ────────────────────────────────────────────────
    ("fawhr", "Using Global Human Resources", "HCM", "Global Human Resources",
     "https://docs.oracle.com/en/cloud/saas/human-resources/fawhr/index.html"),
    ("faigh", "Implementing Global Human Resources", "HCM", "Global Human Resources",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faigh/index.html"),
    ("fauam", "Using Absence Management", "HCM", "Absence Management",
     "https://docs.oracle.com/en/cloud/saas/human-resources/fauam/index.html"),
    ("faiam", "Implementing Absence Management", "HCM", "Absence Management",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faiam/index.html"),
    ("facmb", "Using Benefits", "HCM", "Benefits",
     "https://docs.oracle.com/en/cloud/saas/human-resources/facmb/index.html"),
    ("faibf", "Implementing Benefits", "HCM", "Benefits",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faibf/index.html"),
    ("facmc", "Using Compensation", "HCM", "Compensation",
     "https://docs.oracle.com/en/cloud/saas/human-resources/facmc/index.html"),
    ("faiwc", "Implementing Compensation", "HCM", "Compensation",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faiwc/index.html"),
    ("oapay", "Using Global Payroll for Employees", "HCM", "Payroll",
     "https://docs.oracle.com/en/cloud/saas/human-resources/oapay/index.html"),
    ("faigp", "Implementing Global Payroll", "HCM", "Payroll",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faigp/index.html"),
    ("faagp", "Administering Global Payroll", "HCM", "Payroll",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faagp/index.html"),
    ("fautl", "Using Time and Labor", "HCM", "Time and Labor",
     "https://docs.oracle.com/en/cloud/saas/human-resources/fautl/index.html"),
    ("faitl", "Implementing Time and Labor", "HCM", "Time and Labor",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faitl/index.html"),
    ("faijh", "Implementing and Using Journeys", "HCM", "Journeys",
     "https://docs.oracle.com/en/cloud/saas/human-resources/faijh/index.html"),
    ("fauat", "Administering and Using Oracle Me Applications", "HCM", "Oracle Me",
     "https://docs.oracle.com/en/cloud/saas/human-resources/fauat/index.html"),
    ("fahdl", "HCM Data Loader", "HCM", "HCM Integration",
     "https://docs.oracle.com/en/cloud/saas/human-resources/fahdl/index.html"),
    ("fahex", "HCM Extracts", "HCM", "HCM Integration",
     "https://docs.oracle.com/en/cloud/saas/human-resources/fahex/index.html"),

    # ── HCM — TALENT MANAGEMENT ──────────────────────────────────────────────
    ("faush", "Using Recruiting", "HCM", "Recruiting",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faush/index.html"),
    ("faimh", "Implementing Recruiting", "HCM", "Recruiting",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faimh/index.html"),
    ("faupm", "Using Performance Management", "HCM", "Performance Management",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faupm/index.html"),
    ("faipm", "Implementing Performance Management", "HCM", "Performance Management",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faipm/index.html"),
    ("faugm", "Using Goal Management", "HCM", "Goal Management",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faugm/index.html"),
    ("faigm", "Implementing Goal Management", "HCM", "Goal Management",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faigm/index.html"),
    ("fatul", "Using Learning", "HCM", "Learning",
     "https://docs.oracle.com/en/cloud/saas/talent-management/fatul/index.html"),
    ("faiml", "Implementing Learning", "HCM", "Learning",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faiml/index.html"),
    ("fautr", "Using Talent Review and Succession Management", "HCM", "Succession Planning",
     "https://docs.oracle.com/en/cloud/saas/talent-management/fautr/index.html"),
    ("fatrs", "Implementing Talent Review and Succession Management", "HCM", "Succession Planning",
     "https://docs.oracle.com/en/cloud/saas/talent-management/fatrs/index.html"),
    ("faucd", "Using Career Development", "HCM", "Career Development",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faucd/index.html"),
    ("faudy", "Using Dynamic Skills", "HCM", "Skills",
     "https://docs.oracle.com/en/cloud/saas/talent-management/faudy/index.html"),

    # ── SCM ──────────────────────────────────────────────────────────────────
    ("famml", "Using Inventory Management", "SCM", "Inventory Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/famml/index.html"),
    ("fauom", "Using Order Management", "SCM", "Order Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fauom/index.html"),
    ("faiom", "Implementing Order Management", "SCM", "Order Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faiom/index.html"),
    ("faumf", "Using Manufacturing", "SCM", "Manufacturing",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faumf/index.html"),
    ("faims", "Implementing Manufacturing and Supply Chain Materials Management", "SCM", "Manufacturing",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faims/index.html"),
    ("fasdm", "Using Demand Management", "SCM", "Demand Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fasdm/index.html"),
    ("fausp", "Using Supply Planning", "SCM", "Supply Planning",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fausp/index.html"),
    ("faivc", "Implementing Supply Chain Planning", "SCM", "Supply Chain Planning",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faivc/index.html"),
    ("fascp", "Using Order Promising", "SCM", "Order Promising",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fascp/index.html"),
    ("fauqm", "Using Quality Management", "SCM", "Quality Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fauqm/index.html"),
    ("famli", "Using Receiving", "SCM", "Receiving",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/famli/index.html"),
    ("famlo", "Using Shipping", "SCM", "Shipping",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/famlo/index.html"),
    ("faupd", "Using Product Development", "SCM", "Product Development",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faupd/index.html"),
    ("fapim", "Using Product Master Data Management", "SCM", "Product Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fapim/index.html"),
    ("fapma", "Using Supply Chain Cost Management", "SCM", "Cost Management",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fapma/index.html"),
    ("faurp", "Using Replenishment Planning", "SCM", "Replenishment Planning",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faurp/index.html"),
    ("faucc", "Using Supply Chain Collaboration", "SCM", "Supply Chain Collaboration",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faucc/index.html"),
    ("faumm", "Using Maintenance", "SCM", "Maintenance",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/faumm/index.html"),
    ("fammi", "Getting Started with Manufacturing and Supply Chain Implementation", "SCM", "SCM Common",
     "https://docs.oracle.com/en/cloud/saas/supply-chain-and-manufacturing/26b/fammi/index.html"),

    # ── PROCUREMENT ──────────────────────────────────────────────────────────
    ("oaprc", "Using Procurement", "Procurement", "Procurement",
     "https://docs.oracle.com/en/cloud/saas/procurement/26b/oaprc/index.html"),
    ("oapro", "Implementing Procurement", "Procurement", "Procurement",
     "https://docs.oracle.com/en/cloud/saas/procurement/26b/oapro/index.html"),

    # ── PROJECTS ─────────────────────────────────────────────────────────────
    ("oapjc", "Using Project Costing", "Projects", "Project Costing",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/oapjc/index.html"),
    ("oapjb", "Using Project Revenue and Billing", "Projects", "Project Billing",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/oapjb/index.html"),
    ("oapem", "Using Project Execution Management", "Projects", "Project Execution",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/oapem/index.html"),
    ("oapjs", "Using Project Performance Reporting", "Projects", "Project Reporting",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/oapjs/index.html"),
    ("faugr", "Using Grants Management", "Projects", "Grants Management",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/faugr/index.html"),
    ("oapfm", "Implementing Project Financial Management and Grants Management", "Projects", "Project Management",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/oapfm/index.html"),
    ("oapex", "Implementing Project Execution Management", "Projects", "Project Execution",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/oapex/index.html"),
    ("fapfm", "Getting Started with Your Project Management Implementation", "Projects", "Project Management",
     "https://docs.oracle.com/en/cloud/saas/project-management/26b/fapfm/index.html"),

    # ── CX — SERVICE ─────────────────────────────────────────────────────────
    ("famug", "Using B2C Service", "CX", "B2C Service",
     "https://docs.oracle.com/en/cloud/saas/b2c-service/famug/index.html"),
    ("fauka", "Using Knowledge Advanced", "CX", "B2C Service",
     "https://docs.oracle.com/en/cloud/saas/b2c-service/fauka/index.html"),
    ("faiku", "Implementing Knowledge Advanced", "CX", "B2C Service",
     "https://docs.oracle.com/en/cloud/saas/b2c-service/faika/index.html"),
    ("faurd", "Using Help Desk", "CX", "Help Desk",
     "https://docs.oracle.com/en/cloud/saas/fusion-service/faurd/index.html"),
    ("farhd", "Implementing Help Desk", "CX", "Help Desk",
     "https://docs.oracle.com/en/cloud/saas/fusion-service/farhd/index.html"),
    ("faaca", "Using Core Application — Field Service", "CX", "Field Service",
     "https://docs.oracle.com/en/cloud/saas/field-service/faaca/index.html"),
    ("fagsf", "Getting Started with Oracle Fusion Field Service", "CX", "Field Service",
     "https://docs.oracle.com/en/cloud/saas/field-service/fagsf/index.html"),
    ("faadu", "Administering Oracle Fusion Field Service", "CX", "Field Service",
     "https://docs.oracle.com/en/cloud/saas/field-service/faadu/index.html"),
]

# Guides indexed by code for fast lookup
_CATALOG_BY_CODE = {g[0]: g for g in GUIDE_CATALOG}


# ── Core fetch/parse helpers ──────────────────────────────────────────────────

def _toc_url(index_url: str) -> str:
    """Convert index.html URL to toc.htm URL."""
    return index_url.replace("/index.html", "/toc.htm")


def _fetch(url: str, client: httpx.Client) -> Optional[str]:
    try:
        r = client.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        if r.status_code == 200:
            return r.text
        logger.debug("HTTP %s for %s", r.status_code, url)
        return None
    except Exception as e:
        logger.debug("Fetch failed %s: %s", url, e)
        return None


def _extract_chapter_links(toc_html: str, base_url: str) -> List[str]:
    """
    Parse toc.htm and extract chapter page hrefs.
    Oracle docs use descriptive slug URLs: {chapter-name}.html#{anchor}
    Older docs may use GUID-*.htm pattern.
    Returns absolute URLs (without fragment), capped at MAX_CHAPTERS.
    """
    soup = BeautifulSoup(toc_html, "html.parser")
    seen = set()
    links = []
    base = base_url.replace("toc.htm", "").rstrip("/") + "/"

    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        # Strip fragment
        path = href.split("#")[0]
        # Must be a local .html or .htm file (not empty, not index, not external)
        if not path or path.startswith("http") or path in ("index.html", "index.htm", "toc.htm"):
            continue
        if not (path.endswith(".html") or path.endswith(".htm")):
            continue
        # Skip generic preface / help links
        if any(x in path for x in ("get-help", "preface", "copyright")):
            continue

        full = urljoin(base, path)
        if full not in seen:
            seen.add(full)
            links.append(full)
        if len(links) >= MAX_CHAPTERS:
            break
    return links


def _extract_chapter_text(html: str, url: str) -> Optional[dict]:
    """
    Parse a chapter HTML page. Returns structured dict or None if too short.
    """
    try:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        title = ""
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)
        elif soup.title:
            title = soup.title.string or ""

        headers = [h.get_text(strip=True) for h in soup.find_all(["h2", "h3"])[:8]]

        main = (soup.find("main")
                or soup.find(id=re.compile(r"main|content", re.I))
                or soup.find(class_=re.compile(r"content|body", re.I))
                or soup)
        body = main.get_text(separator=" ", strip=True)
        body = re.sub(r"\s{2,}", " ", body).strip()

        if len(body) < MIN_TEXT_LEN:
            return None

        return {"title": title[:300], "headers": headers, "text": body[:8000], "url": url}
    except Exception as e:
        logger.debug("Parse failed %s: %s", url, e)
        return None



# ── Idempotent identity (ADR-096 follow-up, 2026-12-01) ───────────────────────
# Before this, every run minted uuid4() ids, so five runs left five copies of each chapter. Identity is now
# (release, canonical URL); a re-run skips unchanged content, updates changed content in place (version-aware) and never adds a copy.

def canonical_url(url: str) -> str:
    """Stable source identifier: https, lower-case host, no fragment/query, no trailing slash."""
    from urllib.parse import urlsplit
    u = urlsplit((url or "").strip())
    return f"https://{u.netloc.lower()}{u.path.rstrip('/')}" if u.netloc else (url or "").strip()


def release_from_url(url: str, default: str = "26B") -> str:
    """Release edition as published in the URL path (e.g. /26b/ -> 26B); the old constant only if the URL has none."""
    m = re.search(r"/(\d{2}[a-z])/", url or "")
    return m.group(1).upper() if m else default


def content_hash(text: str) -> str:
    import hashlib
    return hashlib.sha256(re.sub(r"\s+", " ", text or "").strip().encode("utf-8")).hexdigest()


def stable_kb_id(release: str, url: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{release}|{canonical_url(url)}"))


_INDEX_CACHE: dict = {}


def _atomic_write(path: Path, text: str) -> None:
    """Write then rename, so an interrupted run never leaves a truncated KB file (the next run simply continues)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _history_dir(kb_id: str) -> Path:
    return _KB_ROOT / "_history" / "oracle_docs" / kb_id


def _archive_version(path: Path) -> None:
    """Keep the full previous record (not just its hash) before an in-place update. Lives outside oracle_docs: no loader reads it."""
    old = json.loads(path.read_text(encoding="utf-8"))
    h = (old.get("meta") or {}).get("content_hash") or content_hash(old.get("content", ""))
    d = _history_dir(old.get("kb_id", path.stem))
    d.mkdir(parents=True, exist_ok=True)
    _atomic_write(d / f"{h}.json", json.dumps(old, indent=2, default=str))


def restore_version(kb_id: str, hash_: str) -> bool:
    """Roll a chapter back to an archived version (the current one is archived first, so a rollback is itself reversible)."""
    src = _history_dir(kb_id) / f"{hash_}.json"
    if not src.exists():
        return False
    for f in (_KB_ROOT / "oracle_docs").glob("kb_*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("kb_id") == kb_id:
            _archive_version(f)
            _atomic_write(f, src.read_text(encoding="utf-8"))
            _INDEX_CACHE.clear()
            return True
    return False


def _existing_index(target_dir: Path) -> dict:
    """canonical_url|release -> list of (path, content_hash). Built once per directory per process; read-only scan."""
    key = str(target_dir)
    if key not in _INDEX_CACHE:
        idx: dict = {}
        for f in target_dir.glob("kb_*.json") if target_dir.exists() else []:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            url = d.get("chapter_url") or (d.get("meta") or {}).get("chapter_url")
            if d.get("entry_type") != "oracle_docs_chapter" or not url:
                continue
            h = (d.get("meta") or {}).get("content_hash") or content_hash(d.get("content", ""))
            idx.setdefault(f"{release_from_url(url, d.get('oracle_version', '26B'))}|{canonical_url(url)}", []).append((f, h))
        _INDEX_CACHE[key] = idx
    return _INDEX_CACHE[key]


# ── KB persistence helper ─────────────────────────────────────────────────────

def _write_kb_json(entry: dict, subdir: str = "oracle_docs") -> bool:
    """Write a KB entry JSON file to knowledge_base/{subdir}/."""
    try:
        kb_id = entry["kb_id"]
        module = entry.get("meta", {}).get("module", "Other").replace(" ", "_")[:20]
        release = entry.get("oracle_version", "26B")
        target_dir = _KB_ROOT / subdir
        target_dir.mkdir(parents=True, exist_ok=True)
        fname = target_dir / f"kb_{kb_id[:8]}_{module}_{release}.json"
        _atomic_write(fname, json.dumps(entry, indent=2, default=str))
        return True
    except Exception as e:
        logger.warning("KB JSON write failed: %s", e)
        return False


def _save_guide_kb_entry(guide_code: str, guide_title: str, pillar: str,
                          product: str, chapters_ingested: int,
                          sample_headers: List[str], guide_url: str) -> None:
    """Write a summary KB entry for the ingested guide."""
    now = datetime.now(timezone.utc)
    kb_id = stable_kb_id(release_from_url(guide_url), guide_url)   # one guide summary per release+URL, overwritten in place
    topics = "; ".join(sample_headers[:8]) if sample_headers else "N/A"
    entry = {
        "kb_id": kb_id,
        "entry_type": "oracle_docs_guide",
        "created_at": now.isoformat(),
        "source": "oracle_product_docs_ingester",
        "oracle_version": "26B",
        "confidence": 0.95,
        "verified_by_human": False,
        "expires_at": (now + timedelta(days=_KB_TTL_DAYS)).isoformat(),
        "usage_count": 0,
        "meta": {
            "module": product,
            "oracle_release": "26B",
            "pillar": pillar,
            "guide_code": guide_code,
            "guide_title": guide_title,
            "guide_url": guide_url,
            "chapters_ingested": chapters_ingested,
            "source_type": "oracle_docs",
        },
        "keywords": sorted({guide_code, pillar.lower(), product.lower(),
                             "oracle_docs", "documentation"}),
        "summary": {
            "guide_title": guide_title,
            "product": product,
            "pillar": pillar,
            "chapters_ingested": chapters_ingested,
            "topics_covered": topics,
            "guide_url": guide_url,
        },
    }
    _write_kb_json(entry, subdir="oracle_docs")
    logger.debug("Guide KB entry written: %s", guide_code)


def _save_chapter_kb_entry(guide_code: str, guide_title: str, pillar: str,
                            product: str, chapter: dict) -> None:
    """
    Save a chapter's content as a searchable KB entry.
    Written even when embeddings are unavailable — powers KB text search.
    """
    now = datetime.now(timezone.utc)
    release = release_from_url(chapter["url"])
    kb_id = stable_kb_id(release, chapter["url"])
    body_excerpt = chapter["text"][:3000]
    entry = {
        "kb_id": kb_id,
        "entry_type": "oracle_docs_chapter",
        "created_at": now.isoformat(),
        "source": "oracle_product_docs_ingester",
        "oracle_version": release,
        "confidence": 0.90,
        "verified_by_human": False,
        "expires_at": (now + timedelta(days=_KB_TTL_DAYS)).isoformat(),
        "usage_count": 0,
        "meta": {
            "module": product,
            "oracle_release": release,
            "pillar": pillar,
            "guide_code": guide_code,
            "guide_title": guide_title,
            "chapter_title": chapter["title"],
            "chapter_url": chapter["url"],
            "source_type": "oracle_docs_chapter",
        },
        "keywords": sorted({guide_code, pillar.lower(), product.lower(),
                             "oracle_docs", "chapter",
                             *[w.lower() for w in chapter.get("headers", [])[:3]]}),
        "content": (
            f"Oracle {pillar} — {product}: {guide_title}. "
            f"Chapter: {chapter['title']}. "
            f"Sections: {', '.join(chapter.get('headers', [])[:5])}. "
            f"{body_excerpt}"
        ),
        "chapter_title": chapter["title"],
        "chapter_url": chapter["url"],
        "guide_title": guide_title,
        "product": product,
        "pillar": pillar,
    }
    entry["meta"]["content_hash"] = content_hash(entry["content"])
    entry["meta"]["canonical_url"] = canonical_url(chapter["url"])
    entry["sme_review"] = "pending"
    target = _KB_ROOT / "oracle_docs"
    found = _existing_index(target).get(f"{release}|{canonical_url(chapter['url'])}", [])
    if any(h == entry["meta"]["content_hash"] for _, h in found):
        logger.debug("Chapter unchanged, skipped: %s", chapter["url"])
        return "unchanged"
    if found:   # same source, new content: version-aware update in place, previous hash kept as provenance
        prev = json.loads(found[0][0].read_text(encoding="utf-8"))
        entry["meta"]["supersedes_hash"] = found[0][1]
        entry["meta"]["version"] = int((prev.get("meta") or {}).get("version", 1)) + 1
        entry["kb_id"] = kb_id = prev.get("kb_id", kb_id)
        _archive_version(found[0][0])
        _atomic_write(found[0][0], json.dumps(entry, indent=2, default=str))
        _existing_index(target)[f"{release}|{canonical_url(chapter['url'])}"] = [(found[0][0], entry["meta"]["content_hash"])]
        return "updated"
    if not _write_kb_json(entry, subdir="oracle_docs"):
        return "failed"          # not recorded in the index, so the next attempt retries
    _existing_index(target)[f"{release}|{canonical_url(chapter['url'])}"] = [(
        target / f"kb_{kb_id[:8]}_{entry['meta']['module'].replace(' ', '_')[:20]}_{release}.json", entry["meta"]["content_hash"])]
    return "created"


# ── Main ingestion logic ──────────────────────────────────────────────────────

@gated("oracle_help_center_docs")
def ingest_guide(guide_code: str, client: httpx.Client,
                 dry_run: bool = False) -> dict:
    """
    Ingest one guide: fetch toc → chapters → embed → store.
    Returns stats dict.
    """
    if guide_code not in _CATALOG_BY_CODE:
        return {"error": f"Unknown guide code: {guide_code}"}

    code, title, pillar, product, index_url = _CATALOG_BY_CODE[guide_code]
    stats = {"guide": code, "title": title, "pillar": pillar,
             "chapters_found": 0, "chapters_ingested": 0, "chunks": 0, "skipped": 0}

    toc_url = _toc_url(index_url)
    logger.info("Ingesting %s — %s (%s)", code, title, toc_url)

    # Fetch TOC
    toc_html = _fetch(toc_url, client)
    if not toc_html:
        # Fallback: try index.html directly
        toc_html = _fetch(index_url, client)
        if not toc_html:
            stats["error"] = "Could not fetch TOC or index"
            return stats

    chapter_urls = _extract_chapter_links(toc_html, toc_url)
    stats["chapters_found"] = len(chapter_urls)

    if not chapter_urls:
        # Index page itself may have content
        page = _extract_chapter_text(toc_html, index_url)
        if page:
            chapter_urls = [index_url]

    if dry_run:
        stats["dry_run"] = True
        return stats

    # Try to import embedding/vector stack — graceful fallback to KB-only mode
    _has_embeddings = True
    try:
        from core.copilot.embeddings import chunk_text, embed_texts
        from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE
    except ImportError:
        _has_embeddings = False
        logger.info("Guide %s: embedding stack unavailable — KB-only mode", code)

    all_headers: List[str] = []
    docs_to_upsert = []

    url_hash_fn = lambda u: hashlib.sha256(u.encode()).hexdigest()[:16]

    for ch_url in chapter_urls:
        time.sleep(REQUEST_DELAY)
        html = _fetch(ch_url, client)
        if not html:
            stats["skipped"] += 1
            continue

        page = _extract_chapter_text(html, ch_url)
        if not page:
            stats["skipped"] += 1
            continue

        all_headers.extend(page["headers"])

        # Always save chapter content as KB entry (no embedding required)
        _save_chapter_kb_entry(code, title, pillar, product, page)
        stats["chapters_ingested"] += 1

        # Optionally embed into ChromaDB for semantic search
        if _has_embeddings:
            rich_text = (
                f"Oracle {pillar} — {product}: {title}. "
                f"Chapter: {page['title']}. "
                f"Sections: {', '.join(page['headers'][:4])}. "
                f"{page['text']}"
            )
            try:
                chunks = chunk_text(rich_text)
                if chunks:
                    embeddings = embed_texts(chunks)
                    vh = url_hash_fn(ch_url)
                    for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
                        docs_to_upsert.append({
                            "id":        f"{vh}_{i}",
                            "embedding": emb,
                            "text":      chunk,
                            "metadata":  {
                                "url":          ch_url,
                                "url_hash":     vh,
                                "title":        f"{title} — {page['title']}",
                                "module":       product,
                                "pillar":       pillar,
                                "guide_code":   code,
                                "content_type": "oracle_product_docs",
                                "oracle_release": "26B",
                            },
                        })
                    stats["chunks"] += len(chunks)
            except Exception as e:
                logger.debug("Embedding failed for %s: %s", ch_url, e)

    if docs_to_upsert:
        try:
            upsert_chunks(docs_to_upsert, collection_name=COLLECTION_ORACLE)
        except Exception as e:
            logger.error("ChromaDB upsert failed for guide %s: %s", code, e)
            stats["vector_error"] = str(e)

    if stats["chapters_ingested"] > 0:
        _save_guide_kb_entry(code, title, pillar, product,
                             stats["chapters_ingested"], all_headers, index_url)

    logger.info("Guide %s done: %d chapters, %d chunks (vector)", code, stats["chapters_ingested"], stats["chunks"])
    return stats


@gated("oracle_help_center_docs")
def run_product_docs_ingestion(pillar_filter: str = "", guide_filter: str = "",
                                dry_run: bool = False) -> dict:
    """
    Run ingestion for all (or filtered) guides in the catalog.

    Args:
        pillar_filter: if set, only ingest guides in this pillar (e.g. "HCM")
        guide_filter:  if set, only ingest this specific guide code (e.g. "faugl")
        dry_run:       if True, discover chapters but do not embed or store

    Returns aggregate stats dict.
    """
    guides_to_run = GUIDE_CATALOG
    if guide_filter:
        guides_to_run = [g for g in GUIDE_CATALOG if g[0] == guide_filter]
    elif pillar_filter:
        guides_to_run = [g for g in GUIDE_CATALOG if g[2].lower() == pillar_filter.lower()]

    total = {
        "guides_attempted": len(guides_to_run),
        "guides_completed": 0,
        "chapters_ingested": 0,
        "chunks_total": 0,
        "errors": 0,
        "results": [],
    }

    logger.info("Oracle product docs ingestion: %d guides to process (pillar=%s guide=%s dry_run=%s)",
                len(guides_to_run), pillar_filter or "all", guide_filter or "all", dry_run)

    with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
        for guide_tuple in guides_to_run:
            guide_code = guide_tuple[0]
            try:
                result = ingest_guide(guide_code, client, dry_run=dry_run)
                total["results"].append(result)
                if "error" not in result:
                    total["guides_completed"] += 1
                    total["chapters_ingested"] += result.get("chapters_ingested", 0)
                    total["chunks_total"] += result.get("chunks", 0)
                else:
                    total["errors"] += 1
            except Exception as e:
                logger.error("Guide %s failed unexpectedly: %s", guide_code, e)
                total["errors"] += 1
                total["results"].append({"guide": guide_code, "error": str(e)})

    logger.info("Product docs ingestion complete: %d/%d guides, %d chapters, %d chunks",
                total["guides_completed"], total["guides_attempted"],
                total["chapters_ingested"], total["chunks_total"])
    return total


# ── CLI entrypoint ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Oracle Cloud product docs ingester")
    parser.add_argument("--pillar", default="", help="Filter by pillar (Financials, HCM, SCM, etc.)")
    parser.add_argument("--guide", default="", help="Ingest a single guide by code (e.g. faugl)")
    parser.add_argument("--dry-run", action="store_true", help="Discover chapters but do not embed/store")
    parser.add_argument("--list", action="store_true", help="List all guide codes and exit")
    args = parser.parse_args()

    if args.list:
        print(f"\n{'CODE':<12} {'PILLAR':<14} {'PRODUCT':<35} TITLE")
        print("-" * 100)
        for code, title, pillar, product, _ in sorted(GUIDE_CATALOG, key=lambda g: (g[2], g[3])):
            print(f"{code:<12} {pillar:<14} {product:<35} {title}")
        print(f"\nTotal: {len(GUIDE_CATALOG)} guides")
        sys.exit(0)

    result = run_product_docs_ingestion(
        pillar_filter=args.pillar,
        guide_filter=args.guide,
        dry_run=args.dry_run,
    )

    print(json.dumps({k: v for k, v in result.items() if k != "results"}, indent=2))
    if args.dry_run:
        for r in result["results"]:
            print(f"  {r.get('guide','?')}: {r.get('chapters_found',0)} chapters found")
