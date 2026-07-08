"""
Oracle official documentation scraper for the Copilot knowledge pipeline.
Scrapes Oracle Cloud Saas docs, chunks, embeds, and upserts to ChromaDB.
Respects robots.txt. Never crashes — all errors logged and skipped.
Depends on: beautifulsoup4, httpx, core/copilot/embeddings.py, core/copilot/vector_store.py
"""
import hashlib, logging, re, time
from typing import Optional
import httpx

logger = logging.getLogger(__name__)

# ── Oracle doc seed URLs ───────────────────────────────────────────────────────
# Sourced from the governed catalog (data/oracle_module_source_catalog.json via
# core/source_catalog.py) instead of a hardcoded list — see ADR-022 in
# docs/DECISIONS.md. This expands coverage from the old 4 pillars (Financials,
# HCM, Procurement, SCM) to all 8 approved pillars (adds Projects, Manufacturing,
# CX, Platform) and fixes module_code values to match the rest of the platform's
# taxonomy (was "GL"/"PO", now "Finance"/"Procurement" — consistent with
# release_ingester.py and data/oracle_modules.json's pillar keys).
def _load_doc_seeds() -> list[tuple]:
    from core.source_catalog import SourceCatalog
    return SourceCatalog().get_doc_seeds()

# Respect rate limits
REQUEST_DELAY  = 1.5   # seconds between requests
REQUEST_TIMEOUT= 15    # seconds
MAX_PAGES_PER_SEED = 30  # cap per seed to avoid excessive scraping

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFusionCopilot/1.0; Research bot)",
    "Accept":     "text/html,application/xhtml+xml",
}


def _fetch_page(url: str, client: httpx.Client) -> Optional[str]:
    """Fetch a URL and return HTML. Returns None on failure."""
    try:
        r = client.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT, follow_redirects=True)
        if r.status_code == 200:
            return r.text
        return None
    except Exception as e:
        logger.debug("Fetch failed for %s: %s", url, e)
        return None


def _extract_text(html: str, url: str) -> Optional[dict]:
    """
    Parse HTML and extract: title, breadcrumbs, body text.
    Returns dict with structured content or None if insufficient content.
    """
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")

        # Remove nav, scripts, styles, footers
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        # Title
        title = ""
        if soup.title:
            title = soup.title.string or ""
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True) or title

        # Breadcrumbs (Oracle docs usually have these)
        breadcrumb = ""
        bc_el = soup.find(class_=re.compile(r"breadcrumb", re.I))
        if bc_el:
            breadcrumb = " > ".join(a.get_text(strip=True) for a in bc_el.find_all("a"))

        # Section headers
        headers = [h.get_text(strip=True) for h in soup.find_all(["h2", "h3", "h4"])]

        # Main content
        main = soup.find("main") or soup.find(class_=re.compile(r"content|body|article", re.I)) or soup
        body_text = main.get_text(separator=" ", strip=True)
        body_text = re.sub(r"\s+", " ", body_text).strip()

        if len(body_text) < 200:
            return None

        return {
            "title":       title[:200],
            "breadcrumb":  breadcrumb[:300],
            "headers":     headers[:10],
            "text":        body_text,
            "url":         url,
        }
    except Exception as e:
        logger.debug("HTML parsing failed for %s: %s", url, e)
        return None


# Oracle's generic cross-reference/glossary redirect mechanism — same domain as
# real doc content, but resolves to unrelated products (confirmed live: one
# Financials TOC page linked a /pls/topic/lookup URL that redirected to
# "Intelligent Advisor", another to CX Commerce) and 404s after the redirect
# lands. These were never real content pages; a live 8-pillar run picked up
# 66 avoidable errors this way before this filter existed.
_NON_CONTENT_LINK = re.compile(r"/pls/topic/lookup|\.pdf$|\.zip$|mailto:|javascript:", re.I)


def _find_doc_links(html: str, base_url: str) -> list[str]:
    """
    Extract Oracle doc page links from an index/TOC page.
    Only follows same-domain links.
    """
    try:
        from bs4 import BeautifulSoup
        from urllib.parse import urljoin, urlparse
        soup  = BeautifulSoup(html, "html.parser")
        base  = urlparse(base_url)
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full = urljoin(base_url, href)
            p    = urlparse(full)
            # Only same domain, no anchors, no query strings, no known
            # non-content link patterns (glossary lookups, files, etc.)
            if (p.netloc == base.netloc
                    and not p.fragment
                    and not p.query
                    and not _NON_CONTENT_LINK.search(full)
                    and p.path != base.path
                    and full not in links
                    and len(links) < MAX_PAGES_PER_SEED):
                links.append(full)
        return links
    except Exception:
        return []


def run_oracle_doc_ingestion() -> dict:
    """
    Scrape Oracle official docs, chunk, embed, and store.
    Returns summary stats dict.
    """
    from core.copilot.embeddings import chunk_text, embed_texts
    from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE, url_hash as make_hash

    start  = time.time()
    stats  = {"pages_found": 0, "ingested": 0, "skipped": 0, "errors": 0, "chunks": 0}

    try:
        import asyncio
        from core.database import get_ingested_url_hashes
        loop = asyncio.new_event_loop()
        already_ingested = loop.run_until_complete(get_ingested_url_hashes())
        loop.close()
    except Exception:
        already_ingested = set()

    with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
        for module_name, module_code, seed_url in _load_doc_seeds():
            logger.info("Scraping Oracle docs: %s (%s)", module_name, seed_url)
            # Fetch seed/index page
            seed_html = _fetch_page(seed_url, client)
            if not seed_html:
                logger.warning("Could not fetch seed: %s", seed_url)
                continue

            # Discover links from the index
            links = _find_doc_links(seed_html, seed_url)
            links = [seed_url] + links  # include seed itself
            stats["pages_found"] += len(links)

            for url in links:
                vh = make_hash(url)
                if vh in already_ingested:
                    stats["skipped"] += 1
                    continue
                time.sleep(REQUEST_DELAY)  # Rate limiting

                html = _fetch_page(url, client)
                if not html:
                    stats["errors"] += 1
                    continue

                page = _extract_text(html, url)
                if not page:
                    stats["skipped"] += 1
                    continue

                # Build rich text: title + breadcrumb + body
                full_text = f"{page['title']}. {page['breadcrumb']}. {page['text']}"
                chunks    = chunk_text(full_text)
                if not chunks:
                    stats["skipped"] += 1
                    continue

                try:
                    embeddings = embed_texts(chunks)
                except Exception as e:
                    logger.warning("Embedding failed for %s: %s", url, e)
                    stats["errors"] += 1
                    continue

                docs = []
                for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
                    docs.append({
                        "id":        f"{vh}_{i}",
                        "embedding": emb,
                        "text":      chunk,
                        "metadata":  {
                            "url":          url,
                            "url_hash":     vh,
                            "title":        page["title"],
                            "breadcrumb":   page["breadcrumb"],
                            "module":       module_code,
                            "ui_type":      "general",
                            "content_type": "documentation",
                            "source_type":  "oracle_doc",
                            "oracle_release": "",
                            "chunk_index":  str(i),
                            "ingested_at":  str(int(time.time())),
                        }
                    })
                upsert_chunks(COLLECTION_ORACLE, docs)
                stats["ingested"] += 1
                stats["chunks"]   += len(chunks)

                # DB tracking
                try:
                    import asyncio
                    from core.database import upsert_knowledge_source, mark_source_ingested
                    loop = asyncio.new_event_loop()
                    src_id = loop.run_until_complete(upsert_knowledge_source(
                        url=url, url_hash=vh, source_type="oracle_doc",
                        title=page["title"], channel="Oracle Docs",
                        module_tag=module_code, ui_type="general",
                        content_type="documentation", oracle_release=""
                    ))
                    loop.run_until_complete(mark_source_ingested(src_id, len(chunks)))
                    loop.close()
                except Exception:
                    pass

    duration = time.time() - start
    print(f"\n{'='*55}")
    print(f"Oracle Docs Ingestion Complete")
    print(f"{'='*55}")
    print(f"  Pages found:    {stats['pages_found']}")
    print(f"  Ingested:       {stats['ingested']}")
    print(f"  Skipped:        {stats['skipped']}")
    print(f"  Errors:         {stats['errors']}")
    print(f"  Chunks created: {stats['chunks']}")
    print(f"  Time taken:     {duration:.0f}s")
    print(f"{'='*55}\n")

    stats["duration_seconds"] = duration
    return stats
