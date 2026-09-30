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
# Crawl targets now live in the governed catalog (data/oracle_release_source_catalog.json,
# managed via core/source_catalog.py) instead of a hardcoded dict here. Same real,
# curl-verified URLs as before — see that file's _meta for the verification history
# and the release-mismatch guard note (still enforced below in _ingest_one_page).

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFusionResearch/1.0)",
    "Accept":     "text/html,application/xhtml+xml",
}
_REQUEST_DELAY   = 2.0   # seconds between requests (polite crawling)
_REQUEST_TIMEOUT = 20    # seconds

# ── AI agent pattern detection ────────────────────────────────────────────────
# Real Oracle agent names are Title Case, 1-4 words ("Payables Agent", "Ledger
# Agent", "Source-to-Settle Assurance Advisor"). Each captured word must itself
# start with a capital letter and contain no whitespace/punctuation, so the
# match can never cross a sentence or paragraph boundary — the previous
# `[A-Z][a-zA-Z\s]+` was greedy across `\s` (which matches newlines too),
# so on a long page it would span from one capital letter all the way to the
# LAST "Agent" mention in the document, gluing unrelated sentence fragments
# into garbage names like "S New Adopt Redwood Fusion Ai Ai Agent".
_TITLE_WORD = r"[A-Z][a-zA-Z\-]*"
_SEP = r"[ \t]+"  # same-line whitespace only — \s would also match \n and glue
                  # a heading on one line to unrelated capitalized words below it
_AI_AGENT_PATTERNS = [
    rf"\b({_TITLE_WORD}(?:{_SEP}{_TITLE_WORD}){{0,3}}{_SEP}Agent)\b",
    rf"\b({_TITLE_WORD}(?:{_SEP}{_TITLE_WORD}){{0,3}}{_SEP}Advisor)\b",
    rf"\b({_TITLE_WORD}(?:{_SEP}{_TITLE_WORD}){{0,3}}{_SEP}Assistant)\b",
    rf"AI[- ](?:powered|driven|enabled){_SEP}({_TITLE_WORD}(?:{_SEP}{_TITLE_WORD}){{0,3}})",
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
    """True only if the release was ingested WITH content. A run that fetched
    0 pages (e.g. an upcoming release whose Oracle docs URLs are not live yet)
    does not count — the weekly check will keep retrying until content lands."""
    state = _load_state()
    rec = state.get("ingested_releases", {}).get(oracle_release.upper())
    if not rec:
        return False
    return (rec.get("pages_fetched", 0) or 0) > 0 or (rec.get("chunks_created", 0) or 0) > 0


def get_ingestion_state() -> dict:
    return _load_state()


# ── Fetching & parsing ────────────────────────────────────────────────────────

def _fetch(url: str, client: httpx.Client) -> Optional[str]:
    html, _final = _fetch_with_final_url(url, client)
    return html


def _fetch_with_final_url(url: str, client: httpx.Client) -> tuple:
    """Fetch a URL following redirects; returns (html, final_url).

    The final URL matters: Oracle silently redirects stale release-guide URLs to
    the CURRENT release under a possibly renamed product slug (confirmed live:
    .../supply-chain-management/26b/release-guide/ → 302 →
    .../supply-chain-and-manufacturing/26c/index.html). Callers must check the
    final URL still belongs to the requested release, or they will ingest
    current-release content mislabeled as the older release."""
    try:
        r = client.get(url, headers=_HEADERS, timeout=_REQUEST_TIMEOUT, follow_redirects=True)
        if r.status_code == 200:
            return r.text, str(r.url)
        return None, str(r.url)
    except Exception as e:
        logger.debug("[ReleaseIngester] Fetch failed %s: %s", url, e)
        return None, url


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


# ── Depth-1 content-link discovery ─────────────────────────────────────────────
# The catalogued release-guide URLs are landing/TOC pages: confirmed live, a full
# 26B ingestion fetched 10 pages and produced ZERO content chunks, because the
# landing page's own text is navigational boilerplate. The actual feature text
# lives one level deeper (per-chapter/per-feature pages the TOC links to). These
# constants bound the crawl: same docs.oracle.com host, same release path, and a
# hard per-landing-page cap so one TOC can't fan out into hundreds of requests.
_MAX_CHILD_LINKS_PER_PAGE = 12
_MAX_PAGES_PER_SOURCE = 25  # BFS page budget per catalogued source URL — raised
# from 15 (2026-09-29): live-verified Financials 26C alone has 46 real features
# per Oracle's own TOC page, and a full 26C run landed near the old 15-page cap
# for several sources — 15 was plausibly cutting off large pillars before the
# chain finished, on top of the (now-fixed) merge/truncation bug. Not proven to
# fully close the discovery gap for the very largest pillars — that needs a
# real re-ingestion run to confirm — so this is a supporting mitigation, not a
# guarantee every page is reached.
_CHILD_LINK_SKIP = re.compile(
    r"(\.pdf|\.zip|\.png|\.jpg|\.xlsx?|\.docx?|\.pptx?|\.csv|/index\.html?$|#|mailto:|javascript:)", re.I)


def _discover_content_links(html: str, base_url: str) -> list:
    """Return up to _MAX_CHILD_LINKS_PER_PAGE absolute same-release child-page URLs
    found on a landing/TOC page, deepest-path-first (deeper = more likely to be a
    real content page rather than another TOC layer)."""
    try:
        from bs4 import BeautifulSoup
        from urllib.parse import urljoin, urlparse
        soup = BeautifulSoup(html, "html.parser")
        base_parsed = urlparse(base_url)
        base_path = base_parsed.path.rstrip("/")
        # If the base URL ends in a filename (e.g. .../26c/index.html after a
        # redirect), scope children to its directory, not the file itself.
        if base_path.rsplit("/", 1)[-1].count("."):
            base_path = base_path.rsplit("/", 1)[0]
        found, seen = [], set()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href:
                continue
            absolute = urljoin(base_url, href)
            # Filter on the RESOLVED path, not the raw href — a relative
            # "index.html" href doesn't match the /index.html$ pattern until
            # it's joined to the base URL.
            if _CHILD_LINK_SKIP.search(absolute):
                continue
            p = urlparse(absolute)
            # Same host, strictly under the landing page's own release path
            if p.netloc != base_parsed.netloc:
                continue
            if not p.path.startswith(base_path + "/"):
                continue
            clean = f"{p.scheme}://{p.netloc}{p.path}"
            if clean in seen or clean.rstrip("/") == base_url.rstrip("/"):
                continue
            seen.add(clean)
            found.append(clean)
        # Deeper paths first — most likely to be leaf content pages
        found.sort(key=lambda u: u.count("/"), reverse=True)
        return found[:_MAX_CHILD_LINKS_PER_PAGE]
    except Exception as e:
        logger.debug("[ReleaseIngester] Link discovery failed for %s: %s", base_url, e)
        return []


def _extract_ai_agents(text: str, module: str, oracle_release: str, source_url: str) -> list[dict]:
    """Extract AI agent mentions from page text."""
    agents = []
    seen_names = set()
    text_lower = text.lower()

    for pattern in _AI_AGENT_PATTERNS:
        # No IGNORECASE: the whole point of requiring [A-Z]-led words is to
        # only capture genuine Title Case proper nouns. IGNORECASE silently
        # turned that into "any letter", so any lowercase filler word ("the",
        # "by", "automatically") satisfied it too — the actual source of the
        # garbage multi-word names, not the \s-across-newlines issue alone.
        for m in re.finditer(pattern, text):
            name = m.group(1).strip() if m.lastindex >= 1 else m.group(0).strip()
            name = re.sub(r"\s+", " ", name).title()
            # A sentence-initial word right before the real name is still
            # capitalized ("The Payables Agent") — strip common leading
            # filler so it dedupes against the bare "Payables Agent" match.
            name = re.sub(r"^(?:The|This|That|New|Its|Our|Your|A|An)\s+", "", name)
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


# ── Structural feature extraction ─────────────────────────────────────────────
# Text-diffing release notes with an LLM (the old approach in release_engine.py)
# re-interprets prose every comparison and drifts between runs. Instead, extract
# each release's features into a structured record ONCE at ingestion time, tag
# it with a canonical feature_id via the taxonomy, and let release comparisons
# do a deterministic set-diff against those records. Quality of this one-time
# extraction matters more than the (cheap, frequent) diff step downstream, so
# Claude is PREFERRED — but when Anthropic is unavailable (no key, credits
# exhausted, API error), fall back to the general provider cascade rather than
# silently produce nothing: an ADR-028 E2E review found a full re-ingestion had
# yielded zero structural data (so release comparison degraded to a thin
# module-level text-diff) purely because credits were exhausted, and
# "silently nothing" is a worse failure mode than cascade-quality output.

_STRUCT_FEATURE_MODEL = "claude-opus-4-6"

_STRUCT_FEATURE_SYSTEM = """You extract structured feature records from an Oracle Fusion Cloud release notes page.
Return ONLY a JSON array (no prose, no markdown fences). Each element:
{
  "feature_name": "short canonical name of the feature, e.g. 'Invoice Approval Rules'",
  "change_type": "new | enhanced | deprecated | removed",
  "description": "1-2 sentence description of what changed and why it matters for testing",
  "opt_in_required": true or false,
  "is_ai_related": true or false,
  "effort": "Low | Medium | High, ONLY if the page states or clearly implies the setup/adoption effort, otherwise null",
  "how_to_enable": "concise steps to enable the feature, ONLY if the page describes them, otherwise null",
  "how_to_use": "concise description of how to use the feature, ONLY if the page describes it, otherwise null",
  "benefits": "concise business/user benefit, ONLY if the page states it, otherwise null"
}
GROUNDING RULE (critical): effort, how_to_enable, how_to_use, and benefits must come ONLY from
what this page actually says. If the page does not state one of them, return null for that field —
never guess, never fill it from general Oracle knowledge. A null is correct and expected; a
plausible-sounding fabrication is a defect. is_ai_related is your judgment of whether the feature
is an AI/GenAI/agent capability.
Extract every distinct feature mentioned — do not merge unrelated features into one record.
If the page has no distinct features (e.g. it is a navigation/index page), return []."""


def _struct_feature_call_anthropic(user_prompt: str) -> Optional[str]:
    """Preferred path: direct Claude call. Returns raw text or None on any failure."""
    import os
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return None
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key, timeout=120.0)
        response = client.messages.create(
            model=_STRUCT_FEATURE_MODEL,
            max_tokens=4096,
            system=_STRUCT_FEATURE_SYSTEM,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return response.content[0].text
    except Exception as exc:
        logger.warning("[ReleaseIngester] Claude structured extraction unavailable (%s) — "
                       "falling back to provider cascade", exc)
        return None


def _struct_feature_call_cascade(user_prompt: str) -> Optional[str]:
    """Fallback: first working provider from the general cascade (skips anthropic,
    already tried). Returns raw text or None.

    Uses core/test_generator.py's create_ai_client() — the same client factory
    every other provider call in the codebase goes through — instead of a
    private base_urls mapping. That private copy (code-review finding,
    2026-07-09) omitted the default_headers create_ai_client sends for
    openrouter, and would have silently drifted from the canonical mapping on
    the next provider endpoint change."""
    try:
        from core.enterprise_provider import get_enterprise_providers
        from core.test_generator import call_ai, create_ai_client

        for prov, key, model in get_enterprise_providers():
            if prov in ("anthropic", "oci", "gemini"):
                continue  # anthropic already tried; oci/gemini need bespoke clients/prompts
            try:
                client = create_ai_client(prov, key)
                raw = call_ai(client, prov, model, _STRUCT_FEATURE_SYSTEM, user_prompt, max_tokens=4096)
                if raw and raw.strip():
                    logger.info("[ReleaseIngester] Structured extraction via cascade fallback: %s", prov)
                    return raw
            except Exception as exc:
                logger.debug("[ReleaseIngester] Cascade provider %s failed: %s", prov, exc)
                continue
    except Exception as exc:
        logger.debug("[ReleaseIngester] Cascade fallback unavailable: %s", exc)
    return None


def _extract_structured_features(text: str, module: str, release: str) -> list[dict]:
    """Best-effort structured extraction — Claude preferred, provider cascade as
    fallback. Returns [] only when every provider fails — structural diffing
    then falls back to the existing text-diff path, it never crashes."""
    if not text.strip():
        return []

    # 20000 chars is a generous cap for ONE Oracle content page (the caller now
    # passes single-page text, not a whole module's pages concatenated) — a
    # safety bound against a pathological page, not the truncation cliff the
    # old 6000-char per-MODULE cap was (see the 2026-09-29 fix note where this
    # was called from).
    user_prompt = f"Module: {module}\nRelease: {release}\n\n{text[:20000]}"
    raw = _struct_feature_call_anthropic(user_prompt)
    if raw is None:
        raw = _struct_feature_call_cascade(user_prompt)
    if not raw:
        return []

    try:
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        records = json.loads(raw)
        if not isinstance(records, list):
            return []
        def _opt_str(val, cap):
            # Preserve null per the grounding rule — do NOT coerce a missing/None
            # field into "" (which would read as "the page said nothing" vs. a real
            # empty answer identically, but "" also loses the "unknown" signal the
            # frontend renders as "—"). Only real, non-empty text survives.
            if val is None:
                return None
            s = str(val).strip()
            return s[:cap] if s else None

        cleaned = []
        for r in records:
            if not isinstance(r, dict) or not r.get("feature_name"):
                continue
            effort = _opt_str(r.get("effort"), 20)
            if effort:
                effort = effort.capitalize()
                if effort not in ("Low", "Medium", "High"):
                    effort = None  # only the grounded enum survives
            cleaned.append({
                "feature_name":    str(r.get("feature_name", "")).strip()[:150],
                "change_type":     str(r.get("change_type", "enhanced")).strip().lower(),
                "description":     str(r.get("description", "")).strip()[:500],
                "opt_in_required": bool(r.get("opt_in_required", False)),
                "is_ai_related":   bool(r.get("is_ai_related", False)),
                "effort":          effort,
                "how_to_enable":   _opt_str(r.get("how_to_enable"), 800),
                "how_to_use":      _opt_str(r.get("how_to_use"), 800),
                "benefits":        _opt_str(r.get("benefits"), 500),
            })
        return cleaned
    except Exception as exc:
        logger.debug("[ReleaseIngester] Structured feature extraction failed for %s/%s: %s",
                     module, release, exc)
        return []


def _save_structural_features(release: str, module_features: dict[str, list[dict]]) -> None:
    """Persist tagged structural feature records to data/release_features/{release}.json
    so release_engine.compare_releases() can set-diff two releases deterministically.

    File shape (2026-08-11): {"_meta": {...}, "modules": {module: [features]}}.
    The _meta.extension_policy is a guardrail against the effort/how_to_enable/
    how_to_use/benefits fields ever being back-filled from general LLM knowledge
    — they may only come from real ingested Oracle readiness-doc text via
    _extract_structured_features(). Readers tolerate the older flat
    {module: [features]} shape too (see release_engine._load_structural_features)."""
    import time as _time
    from core.oracle_intelligence.feature_taxonomy import FeatureTaxonomy

    out_dir = Path(__file__).parent.parent.parent.parent / "data" / "release_features"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{release.upper()}.json"

    taxonomy = FeatureTaxonomy()
    tagged: dict[str, list[dict]] = {}
    for module, features in module_features.items():
        rows = []
        seen_feature_ids: set = set()
        for feat in features:
            feature_id = taxonomy.register(module, feat["feature_name"], release)
            if not feature_id:
                continue
            # Per-page extraction (2026-09-29) can see the same feature summarized
            # across two chained pages; taxonomy.register()'s fuzzy name-match
            # then resolves both to the same feature_id — keep the first, not a
            # duplicate row.
            if feature_id in seen_feature_ids:
                continue
            seen_feature_ids.add(feature_id)
            rows.append({**feat, "feature_id": feature_id})
        if rows:
            tagged[module] = rows

    payload = {
        "_meta": {
            "release": release.upper(),
            "generated_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
            "source": "release_ingester._extract_structured_features",
            "extension_policy": (
                "Do NOT add or edit effort / how_to_enable / how_to_use / benefits "
                "from general or training LLM knowledge — only from the real ingested "
                "Oracle readiness-doc text via _extract_structured_features(). A null "
                "field is correct when the source doc did not state it."
            ),
        },
        "modules": tagged,
    }
    out_path.write_text(json.dumps(payload, indent=2))
    logger.info("[ReleaseIngester] Structural features saved: %s (%d modules)", out_path.name, len(tagged))


# ── Main ingestion function ───────────────────────────────────────────────────

def ingest_release(oracle_release: str, force: bool = False) -> dict:
    """
    Ingest Oracle Cloud Readiness pages for a release into ChromaDB and the
    impact_analysis KB. Skips already-ingested URLs unless force=True.

    Returns stats dict.
    """
    release_upper = oracle_release.strip().upper()
    from core.source_catalog import SourceCatalog
    sources = SourceCatalog().get_release_sources(release_upper)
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
        "structured_features_extracted": 0,
        "errors": 0,
    }

    discovered_agents: list[dict] = []
    all_module_texts: dict[str, list[str]] = {}
    # Structured features, accumulated PER PAGE as each page is fetched — not
    # one call over all of a module's pages concatenated-then-truncated. See
    # the 2026-09-29 fix note on _extract_structured_features()/this loop below
    # for why the old per-module approach silently dropped almost everything.
    structural: dict[str, list[dict]] = {}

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

        def _ingest_one_page(page_url: str, module_code: str) -> tuple:
            """Fetch + parse + accumulate + index one page. Returns
            (html, final_url) for child-link discovery by the caller —
            (None, None) on any skip/failure."""
            vh = _url_hash(page_url)
            if not force and vh in already_done:
                stats["pages_skipped"] += 1
                return None, None

            time.sleep(_REQUEST_DELAY)
            logger.info("[ReleaseIngester] Fetching %s — %s", release_upper, page_url)
            html, final_url = _fetch_with_final_url(page_url, client)
            if not html:
                logger.warning("[ReleaseIngester] Could not fetch %s", page_url)
                stats["errors"] += 1
                return None, None

            # Release-mismatch guard: Oracle redirects stale release URLs to the
            # CURRENT release (confirmed live for 26B → a 26C landing page).
            # Ingesting that would store wrong-release content labeled as
            # release_upper — the exact silent corruption found in the 26B KB.
            release_slug = release_upper.lower()
            if release_slug not in final_url.lower():
                logger.warning(
                    "[ReleaseIngester] %s redirected outside release %s (→ %s) — skipping "
                    "to avoid ingesting wrong-release content.",
                    page_url, release_upper, final_url)
                stats["pages_skipped"] += 1
                already_done.add(vh)  # don't retry a permanently-redirected URL every run
                return None, None

            page = _parse_html(html, final_url)
            if not page:
                stats["pages_skipped"] += 1
                return html, final_url  # unparseable body, but its links may still be useful

            stats["pages_fetched"] += 1
            full_text = f"{page['title']}. {page['breadcrumb']}. {page['text']}"

            # Accumulate text per module for KB entry
            all_module_texts.setdefault(module_code, []).append(full_text[:4000])

            # Extract AI agents
            agents = _extract_ai_agents(page["text"], module_code, release_upper, page_url)
            discovered_agents.extend(agents)
            stats["ai_agents_discovered"] += len(agents)

            # Structured feature extraction — ONE call for THIS page's own text,
            # right now, while it's a single real Oracle content page (a few KB
            # at most). Previously this ran once per module AFTER every source's
            # pages were concatenated together and hard-truncated to 6000 chars —
            # confirmed live (2026-09-29) that this silently dropped nearly
            # everything: Financials 26C alone has 46 real features per Oracle's
            # own TOC, but the old code captured 11 for the entire Finance module
            # (3 combined sources); Payroll 26C has exactly 10, and that was the
            # ENTIRE old HCM total across 5 combined sources — the other 4 HCM
            # source pages (Absence, Time & Labor, Recruiting, Global HR)
            # contributed zero features despite being fetched. Per-page
            # extraction removes the merge-then-truncate step entirely.
            try:
                feats = _extract_structured_features(page["text"], module_code, release_upper)
                if feats:
                    structural.setdefault(module_code, []).extend(feats)
                    stats["structured_features_extracted"] = stats.get("structured_features_extracted", 0) + len(feats)
            except Exception as e:
                logger.warning("[ReleaseIngester] Per-page structured extraction failed for %s: %s", page_url, e)
                stats["errors"] += 1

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
                                    "url":            final_url,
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
                    logger.warning("[ReleaseIngester] ChromaDB upsert failed for %s: %s", page_url, e)
                    stats["errors"] += 1

            already_done.add(vh)
            return html, final_url

        for label, module_code, url in sources:
            # Bounded BFS from each catalogued landing page. Oracle's readiness
            # "What's New" pages are a CHAIN — the module index links to the first
            # feature page, and each feature page links to the next (confirmed
            # live: inv26c/index.html → ...f46484.htm → ...f46487.htm) — so a
            # single depth-1 hop would only ever capture the first feature. BFS
            # with a per-source page budget walks the whole chain; the
            # release-mismatch guard within _ingest_one_page stops any hop that
            # leaves the requested release.
            queue = [url]
            visited: set = set()
            pages_budget = _MAX_PAGES_PER_SOURCE
            while queue and pages_budget > 0:
                current = queue.pop(0)
                if current in visited:
                    continue
                visited.add(current)
                html, final_url = _ingest_one_page(current, module_code)
                if not html:
                    continue
                pages_budget -= 1
                for child_url in _discover_content_links(html, final_url):
                    if child_url not in visited:
                        queue.append(child_url)

    # ── Save KB entries per module ────────────────────────────────────────────
    if all_module_texts:
        try:
            _save_kb_entries(release_upper, all_module_texts, discovered_agents)
            stats["kb_entries_saved"] = len(all_module_texts)
        except Exception as e:
            logger.error("[ReleaseIngester] KB save failed: %s", e)
            stats["errors"] += 1

        # ── Persist structured features (enables structural release diffing
        # and impact→existing-test mapping downstream) ──────────────────────
        # Extraction itself already ran per-page inside _ingest_one_page above;
        # `structural` is already fully populated by the time we get here.
        if structural:
            try:
                _save_structural_features(release_upper, structural)
            except Exception as e:
                logger.warning("[ReleaseIngester] Saving structured features failed: %s", e)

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
        # Fair-share the cap across pages instead of first-pages-win: with the
        # BFS crawl the first pages are the TOC/title/legal boilerplate, and a
        # naive join[:8000] filled the entire KB entry before any real feature
        # page's text was reached (confirmed on a live 15-page 26B ingestion).
        per_page = max(500, 12000 // max(len(texts), 1))
        combined = "\n\n".join(t[:per_page] for t in texts)[:12000]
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
