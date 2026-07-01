"""
Oracle Release Notes Ingester — autonomous background ingestion of Oracle Cloud
Readiness "What's New" pages for a given release (e.g. 26B).

Pipeline per source URL:
  1. Fetch HTML from Oracle Cloud Readiness page
  2. Parse: extract title, breadcrumb, body, AI-agent mentions
  3. Chunk + embed → ChromaDB (oracle_release metadata tag)
  4. Save structured impact_analysis KB entry (for release impact jobs)

State is tracked in data/release_ingestion_state.json so re-runs are incremental.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

# ── State file (tracks which releases are ingested) ───────────────────────────
_STATE_FILE = Path(__file__).parent.parent.parent.parent / "data" / "release_ingestion_state.json"

# ── Oracle Cloud Readiness URL catalogue ──────────────────────────────────────
# Format: (label, module_code, url)
# Oracle uses consistent URL patterns: /<product>/cloud/readiness/<release>/<module>/

_RELEASE_SOURCES: dict[str, list[tuple]] = {
    "26B": [
        ("Financials Release Guide",     "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/26b/release-guide/"),
        ("HCM Release Guide",            "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/26b/release-guide/"),
        ("Procurement Release Guide",    "Procurement",     "https://docs.oracle.com/en/cloud/saas/procurement/26b/release-guide/"),
        ("SCM Release Guide",            "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/26b/release-guide/"),
        ("Projects Release Guide",       "Projects",        "https://docs.oracle.com/en/cloud/saas/project-portfolio-management/26b/release-guide/"),
        ("CX Sales Release Guide",       "CX",              "https://docs.oracle.com/en/cloud/saas/sales/26b/release-guide/"),
        ("CX Service Release Guide",     "CX",              "https://docs.oracle.com/en/cloud/saas/service/26b/release-guide/"),
        ("Financials 26B Docs",          "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/26b/"),
        ("HCM 26B Docs",                 "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/26b/"),
        ("SCM 26B Docs",                 "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/26b/"),
        ("Projects 26B Docs",            "Projects",        "https://docs.oracle.com/en/cloud/saas/project-portfolio-management/26b/"),
    ],
    "26A": [
        ("Financials 26A Release Guide", "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/26a/release-guide/"),
        ("HCM 26A Release Guide",        "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/26a/release-guide/"),
        ("Procurement 26A Release Guide","Procurement",     "https://docs.oracle.com/en/cloud/saas/procurement/26a/release-guide/"),
        ("SCM 26A Release Guide",        "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/26a/release-guide/"),
        ("Projects 26A Release Guide",   "Projects",        "https://docs.oracle.com/en/cloud/saas/project-portfolio-management/26a/release-guide/"),
        ("Payables 26A Guide",           "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/26a/"),
        ("HCM 26A Docs",                 "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/26a/"),
        ("SCM 26A Docs",                 "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/26a/"),
        ("Manufacturing 26A Guide",      "Manufacturing",   "https://docs.oracle.com/en/cloud/saas/manufacturing-and-supply-chain-materials-management/26a/"),
        ("CX Sales 26A Guide",           "CX",              "https://docs.oracle.com/en/cloud/saas/sales/26a/release-guide/"),
    ],
    "25D": [
        ("Financials 25D Release Guide", "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/25d/release-guide/"),
        ("HCM 25D Release Guide",        "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/25d/release-guide/"),
        ("Procurement 25D Release Guide","Procurement",     "https://docs.oracle.com/en/cloud/saas/procurement/25d/release-guide/"),
        ("SCM 25D Release Guide",        "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/25d/release-guide/"),
        ("Projects 25D Release Guide",   "Projects",        "https://docs.oracle.com/en/cloud/saas/project-portfolio-management/25d/release-guide/"),
        ("Financials 25D Docs",          "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/25d/"),
        ("HCM 25D Docs",                 "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/25d/"),
        ("SCM 25D Docs",                 "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/25d/"),
        ("Manufacturing 25D Guide",      "Manufacturing",   "https://docs.oracle.com/en/cloud/saas/manufacturing-and-supply-chain-materials-management/25d/"),
        ("CX Sales 25D Guide",           "CX",              "https://docs.oracle.com/en/cloud/saas/sales/25d/release-guide/"),
    ],
    "25C": [
        ("Financials 25C Release Guide", "Finance",         "https://docs.oracle.com/en/cloud/saas/financials/25c/release-guide/"),
        ("HCM 25C Release Guide",        "HCM",             "https://docs.oracle.com/en/cloud/saas/human-resources/25c/release-guide/"),
        ("SCM 25C Release Guide",        "SCM",             "https://docs.oracle.com/en/cloud/saas/supply-chain-management/25c/release-guide/"),
        ("Procurement 25C Release Guide","Procurement",     "https://docs.oracle.com/en/cloud/saas/procurement/25c/release-guide/"),
    ],
}

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFusionResearch/1.0)",
    "Accept":     "text/html,application/xhtml+xml",
}
_REQUEST_DELAY   = 2.0   # seconds between requests (polite crawling)
_REQUEST_TIMEOUT = 20    # seconds

# ── AI agent pattern detection ────────────────────────────────────────────────
_AI_AGENT_PATTERNS = [
    r"([A-Z][a-zA-Z\s]+ Agent)",
    r"([A-Z][a-zA-Z\s]+ Advisor)",
    r"([A-Z][a-zA-Z\s]+ Assistant)",
    r"AI[- ](powered|driven|enabled)\s+([A-Z][a-zA-Z\s]+)",
    r"autonomous[ly]?\s+([a-z][a-zA-Z\s]+)",
    r"agentic\s+([a-z][a-zA-Z\s]+)",
]

_OPT_IN_KEYWORDS = ["opt-in", "opt in", "enable feature", "feature opt", "requires configuration", "must enable"]
_RISK_KEYWORDS   = {"critical": "Critical", "high impact": "High", "significant": "High", "breaking": "High"}


# ── State management ──────────────────────────────────────────────────────────

def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text())
        except Exception:
            pass
    return {"ingested_releases": {}, "last_checked": {}}


def _save_state(state: dict) -> None:
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps(state, indent=2, default=str))


def is_release_ingested(oracle_release: str) -> bool:
    state = _load_state()
    return oracle_release.upper() in state.get("ingested_releases", {})


def get_ingestion_state() -> dict:
    return _load_state()


# ── Fetching & parsing ────────────────────────────────────────────────────────

def _fetch(url: str, client: httpx.Client) -> Optional[str]:
    try:
        r = client.get(url, headers=_HEADERS, timeout=_REQUEST_TIMEOUT, follow_redirects=True)
        return r.text if r.status_code == 200 else None
    except Exception as e:
        logger.debug("[ReleaseIngester] Fetch failed %s: %s", url, e)
        return None


def _parse_html(html: str, url: str) -> Optional[dict]:
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        title = ""
        if soup.title:
            title = soup.title.string or ""
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True) or title

        breadcrumb = ""
        bc = soup.find(class_=re.compile(r"breadcrumb", re.I))
        if bc:
            breadcrumb = " > ".join(a.get_text(strip=True) for a in bc.find_all("a"))

        main = soup.find("main") or soup.find(class_=re.compile(r"content|body|article", re.I)) or soup
        body = re.sub(r"\s+", " ", main.get_text(separator=" ", strip=True)).strip()

        if len(body) < 150:
            return None

        return {"title": title[:200], "breadcrumb": breadcrumb[:300], "text": body, "url": url}
    except Exception as e:
        logger.debug("[ReleaseIngester] Parse failed %s: %s", url, e)
        return None


def _extract_ai_agents(text: str, module: str, oracle_release: str, source_url: str) -> list[dict]:
    """Extract AI agent mentions from page text."""
    agents = []
    seen_names = set()
    text_lower = text.lower()

    for pattern in _AI_AGENT_PATTERNS:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            name = m.group(1).strip() if m.lastindex >= 1 else m.group(0).strip()
            name = re.sub(r"\s+", " ", name).title()
            if len(name) < 5 or len(name) > 60 or name.lower() in seen_names:
                continue
            seen_names.add(name.lower())

            # Find context around the mention
            start = max(0, m.start() - 200)
            ctx = text[start:m.start() + 300].strip()

            # Detect opt-in requirement
            enablement = "Opt-in Required" if any(k in ctx.lower() for k in _OPT_IN_KEYWORDS) else "Auto-enabled"

            # Detect risk level from context
            risk = "Medium"
            for kw, level in _RISK_KEYWORDS.items():
                if kw in ctx.lower():
                    risk = level
                    break

            agents.append({
                "agent_name":         name,
                "module":             module,
                "description":        ctx[:300],
                "enablement":         enablement,
                "config_required":    "See Oracle Cloud Readiness for configuration steps",
                "automation_conflict":"Validate against existing customisations and integrations",
                "risk_level":         risk,
                "source_citation":    source_url,
                "discovered_from":    "release_ingester",
            })

    return agents


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


# ── Main ingestion function ───────────────────────────────────────────────────

def ingest_release(oracle_release: str, force: bool = False) -> dict:
    """
    Ingest Oracle Cloud Readiness pages for a release into ChromaDB and the
    impact_analysis KB. Skips already-ingested URLs unless force=True.

    Returns stats dict.
    """
    release_upper = oracle_release.strip().upper()
    sources = _RELEASE_SOURCES.get(release_upper)
    if not sources:
        return {"success": False, "error": f"No source URLs configured for release {release_upper}"}

    state = _load_state()
    already_done: set = set(state.get("ingested_releases", {}).get(release_upper, {}).get("url_hashes", []))

    stats = {
        "release": release_upper,
        "sources_attempted": len(sources),
        "pages_fetched": 0,
        "pages_skipped": 0,
        "chunks_created": 0,
        "kb_entries_saved": 0,
        "ai_agents_discovered": 0,
        "errors": 0,
    }

    discovered_agents: list[dict] = []
    all_module_texts: dict[str, list[str]] = {}

    # ── Import here to avoid circular deps at module level ──────────────────
    try:
        from core.copilot.embeddings import chunk_text, embed_texts, embeddings_available
        from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE
        _vector_available = embeddings_available()
        if not _vector_available:
            logger.info("[ReleaseIngester] Embeddings unavailable (no API key) — KB-only mode. "
                        "Set OPENAI_API_KEY in .env to enable ChromaDB storage.")
    except Exception as e:
        logger.warning("[ReleaseIngester] Vector store unavailable: %s — KB-only mode", e)
        _vector_available = False

    with httpx.Client(timeout=_REQUEST_TIMEOUT) as client:
        for label, module_code, url in sources:
            vh = _url_hash(url)
            if not force and vh in already_done:
                stats["pages_skipped"] += 1
                continue

            time.sleep(_REQUEST_DELAY)
            logger.info("[ReleaseIngester] Fetching %s — %s", release_upper, url)
            html = _fetch(url, client)
            if not html:
                logger.warning("[ReleaseIngester] Could not fetch %s", url)
                stats["errors"] += 1
                continue

            page = _parse_html(html, url)
            if not page:
                stats["pages_skipped"] += 1
                continue

            stats["pages_fetched"] += 1
            full_text = f"{page['title']}. {page['breadcrumb']}. {page['text']}"

            # Accumulate text per module for KB entry
            all_module_texts.setdefault(module_code, []).append(full_text[:4000])

            # Extract AI agents
            agents = _extract_ai_agents(page["text"], module_code, release_upper, url)
            discovered_agents.extend(agents)
            stats["ai_agents_discovered"] += len(agents)

            # Store in ChromaDB
            if _vector_available:
                try:
                    chunks = chunk_text(full_text)
                    if chunks:
                        embeddings = embed_texts(chunks)
                        docs = []
                        for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
                            docs.append({
                                "id":        f"rel_{release_upper.lower()}_{vh}_{i}",
                                "embedding": emb,
                                "text":      chunk,
                                "metadata":  {
                                    "url":            url,
                                    "url_hash":       vh,
                                    "title":          page["title"],
                                    "breadcrumb":     page["breadcrumb"],
                                    "module":         module_code,
                                    "oracle_release": release_upper,
                                    "content_type":   "release_notes",
                                    "source_type":    "oracle_readiness",
                                    "chunk_index":    str(i),
                                    "ingested_at":    str(int(time.time())),
                                },
                            })
                        upsert_chunks(COLLECTION_ORACLE, docs)
                        stats["chunks_created"] += len(docs)
                except Exception as e:
                    logger.warning("[ReleaseIngester] ChromaDB upsert failed for %s: %s", url, e)
                    stats["errors"] += 1

            already_done.add(vh)

    # ── Save KB entries per module ────────────────────────────────────────────
    if all_module_texts:
        try:
            _save_kb_entries(release_upper, all_module_texts, discovered_agents)
            stats["kb_entries_saved"] = len(all_module_texts)
        except Exception as e:
            logger.error("[ReleaseIngester] KB save failed: %s", e)
            stats["errors"] += 1

    # ── Save discovered agents to JSON ────────────────────────────────────────
    if discovered_agents:
        try:
            _save_discovered_agents(release_upper, discovered_agents)
        except Exception as e:
            logger.warning("[ReleaseIngester] Agent registry save failed: %s", e)

    # ── Update state ──────────────────────────────────────────────────────────
    state.setdefault("ingested_releases", {})[release_upper] = {
        "first_ingested_at": state.get("ingested_releases", {}).get(release_upper, {}).get("first_ingested_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        "last_ingested_at":  time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "pages_fetched":     stats["pages_fetched"],
        "chunks_created":    stats["chunks_created"],
        "kb_entries_saved":  stats["kb_entries_saved"],
        "ai_agents_found":   stats["ai_agents_discovered"],
        "url_hashes":        list(already_done),
    }
    state["last_checked"][release_upper] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _save_state(state)

    logger.info(
        "[ReleaseIngester] %s complete — %d pages, %d chunks, %d KB entries, %d AI agents",
        release_upper, stats["pages_fetched"], stats["chunks_created"],
        stats["kb_entries_saved"], stats["ai_agents_discovered"],
    )
    stats["success"] = True
    return stats


def _save_kb_entries(release: str, module_texts: dict[str, list[str]], agents: list[dict]) -> None:
    """Save one impact_analysis KB entry per module."""
    from core.knowledge_base import KnowledgeBase, SUBDIR_IA
    import uuid
    from datetime import datetime, timezone, timedelta

    SUBDIR_IA.mkdir(parents=True, exist_ok=True)
    kb = KnowledgeBase()

    agents_by_module: dict[str, list] = {}
    for ag in agents:
        agents_by_module.setdefault(ag["module"], []).append(ag)

    for module, texts in module_texts.items():
        combined = "\n\n".join(texts)[:8000]
        module_agents = agents_by_module.get(module, [])

        kb_id   = str(uuid.uuid4())
        now     = datetime.now(timezone.utc)
        expires = (now + timedelta(days=180)).isoformat()

        entry = {
            "kb_id":             kb_id,
            "entry_type":        "impact_analysis",
            "created_at":        now.isoformat(),
            "oracle_version":    release,
            "confidence":        0.75,
            "verified_by_human": False,
            "expires_at":        expires,
            "usage_count":       0,
            "source":            "release_ingester",
            "meta": {
                "module":          module,
                "oracle_release":  release,
                "source":          "oracle_cloud_readiness",
                "auto_ingested":   True,
                "ai_agents_found": len(module_agents),
            },
            "keywords": [release.lower(), module.lower(), "what's new", "release notes",
                         "oracle cloud readiness", "new feature"],
            "summary": {
                "module":             module,
                "oracle_release":     release,
                "ai_agents_found":    len(module_agents),
                "content_chars":      len(combined),
                "source":             "oracle_cloud_readiness",
            },
            "release_notes_text":     combined,
            "ai_agents_discovered":   module_agents,
            "impacted_modules": [{
                "module_name":        module,
                "overall_impact":     "Review Required",
                "severity":           "Medium",
                "summary":            f"Oracle {release} What's New for {module} — see release_notes_text for details",
                "oracle_release":     release,
            }],
        }

        safe_module = module.replace(" ", "_")[:20]
        fname = SUBDIR_IA / f"kb_{kb_id[:8]}_{safe_module}_{release}.json"
        fname.write_text(json.dumps(entry, indent=2, default=str))
        logger.info("[ReleaseIngester] KB entry saved: %s (%s %s)", fname.name, module, release)


def _save_discovered_agents(release: str, agents: list[dict]) -> None:
    """
    Persist discovered AI agents to data/discovered_agents_<release>.json
    so impact_analyzer can load them as a supplement to KNOWN_AI_AGENTS_BY_RELEASE.
    """
    out = Path(__file__).parent.parent.parent.parent / "data" / f"discovered_agents_{release}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if out.exists():
        try:
            existing = json.loads(out.read_text())
        except Exception:
            pass

    seen = {ag["agent_name"].lower() for ag in existing}
    new_agents = [ag for ag in agents if ag["agent_name"].lower() not in seen]
    combined = existing + new_agents
    out.write_text(json.dumps(combined, indent=2, default=str))
    logger.info("[ReleaseIngester] Saved %d discovered agents for %s → %s", len(new_agents), release, out.name)
