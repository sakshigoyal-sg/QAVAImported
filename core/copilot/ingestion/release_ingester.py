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
from core.source_authorization import gated

import hashlib
import json
import logging
import os
import re
import tempfile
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


# ── Atomic file writes ────────────────────────────────────────────────────────

def _atomic_write_text(path: Path, text: str) -> None:
    """Write via a temp file in the same directory + os.replace, so a crash or a
    concurrent reader never sees a half-written JSON file. A truncated
    release_ingestion_state.json made _load_state() fall back to "nothing is
    ingested" (re-triggering a full crawl) and a truncated
    data/release_features/{release}.json made the What's New catalogue read as
    "not published". The temp name never ends in .json, so the release-picker
    glob can't mistake it for a catalogue."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _catalog_profile(path: Path) -> Optional[dict]:
    """{"total": feature count, "register_built": bool} of an existing
    data/release_features/{release}.json, or None if absent/unreadable.
    register_built is True for a catalogue produced by
    build_catalog_from_structured_register() (its _meta.source names the
    structured register)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    modules = data.get("modules") if "modules" in data else data
    meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
    total = sum(len(v) for v in modules.values() if isinstance(v, list)) if isinstance(modules, dict) else 0
    source = str(meta.get("source") or "")
    return {"total": total, "register_built": ("release_knowledge" in source or "change_register" in source)}


# ── State management ──────────────────────────────────────────────────────────

def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text())
        except Exception:
            pass
    return {"ingested_releases": {}, "last_checked": {}}


def _save_state(state: dict) -> None:
    _atomic_write_text(_STATE_FILE, json.dumps(state, indent=2, default=str))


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
        from core.provider_preflight import preflight, record_usage
        preflight("anthropic", _STRUCT_FEATURE_MODEL, "release_structured_extraction", _STRUCT_FEATURE_SYSTEM, user_prompt, 4096, customer_content=False)
        client = anthropic.Anthropic(api_key=api_key, timeout=120.0)
        response = client.messages.create(
            model=_STRUCT_FEATURE_MODEL,
            max_tokens=4096,
            system=_STRUCT_FEATURE_SYSTEM,
            messages=[{"role": "user", "content": user_prompt}],
        )
        record_usage("anthropic", _STRUCT_FEATURE_MODEL, response, "release_structured_extraction")
        return response.content[0].text
    except Exception as exc:
        logger.warning("[ReleaseIngester] Claude structured extraction unavailable (%s) — "
                       "falling back to provider cascade", exc)
        return None


def _struct_feature_call_cascade(user_prompt: str, _attempt: int = 1) -> Optional[str]:
    """Fallback: first working provider from the general cascade (skips anthropic,
    already tried). Returns raw text or None.

    Uses core/test_generator.py's create_ai_client() — the same client factory
    every other provider call in the codebase goes through — instead of a
    private base_urls mapping. That private copy (code-review finding,
    2026-07-09) omitted the default_headers create_ai_client sends for
    openrouter, and would have silently drifted from the canonical mapping on
    the next provider endpoint change.

    Backoff-and-retry (2026-10-05 fix): confirmed live on a real 26D ingestion
    run that once every fallback provider starts 429/402-ing in the same pass
    (observed for ~111 pages once Groq/OpenRouter rate limits were exhausted
    mid-run), every subsequent page failed instantly with no recovery chance —
    silently surfacing as "this page has zero features" to the caller. One
    retry pass after a real cooldown sleep gives transient 429s a chance to
    clear; a 402 (no credit) will never succeed on retry, but the delay before
    it is negligible next to what it buys back for 429s."""
    saw_rate_limit = False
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
                if "429" in str(exc):
                    saw_rate_limit = True
                logger.debug("[ReleaseIngester] Cascade provider %s failed: %s", prov, exc)
                continue
    except Exception as exc:
        logger.debug("[ReleaseIngester] Cascade fallback unavailable: %s", exc)

    if saw_rate_limit and _attempt < _CASCADE_MAX_ATTEMPTS:
        logger.info("[ReleaseIngester] All cascade providers rate-limited — cooling down %ss "
                    "before retry %d/%d", _CASCADE_BACKOFF_SECONDS, _attempt + 1, _CASCADE_MAX_ATTEMPTS)
        time.sleep(_CASCADE_BACKOFF_SECONDS)
        return _struct_feature_call_cascade(user_prompt, _attempt=_attempt + 1)
    return None


# Sentinel distinguishing "every provider failed" from "the model looked at
# real page text and genuinely found zero features" — _extract_structured_features
# used to return [] for both (confirmed live 2026-10-05: 111 of 180 real 26D
# pages silently lost their extraction result this way once providers started
# rate-limiting mid-run). Callers must check `is _EXTRACTION_FAILED`, not
# truthiness, before concluding a page had no features.
_EXTRACTION_FAILED = object()
_CASCADE_MAX_ATTEMPTS = 2
_CASCADE_BACKOFF_SECONDS = 20


def _extract_structured_features(text: str, module: str, release: str):
    """Best-effort structured extraction — Claude preferred, provider cascade as
    fallback. Returns _EXTRACTION_FAILED (not []) when every provider failed —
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
        return _EXTRACTION_FAILED

    try:
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        records = json.loads(raw)
        if not isinstance(records, list):
            return _EXTRACTION_FAILED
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
        return _EXTRACTION_FAILED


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

    # Never let a web-crawl result replace a catalogue built from the structured
    # register. The register covers every pillar (26D: 643 features / 159 modules)
    # while the crawl only ever reached 2 pillars (141 features); an on-demand or
    # forced re-ingest of a register-built release used to overwrite the complete
    # catalogue with the smaller crawl output — the exact regression 2026-10-05's
    # register build fixed — without any error.
    new_total = sum(len(r) for r in tagged.values())
    prior = _catalog_profile(out_path)
    if prior and prior["register_built"] and new_total < prior["total"]:
        logger.warning(
            "[ReleaseIngester] Not overwriting %s: it was built from the structured register (%d features) "
            "and this web-crawl result has only %d. Rebuild it with build_catalog_from_structured_register() "
            "if the register changed.", out_path.name, prior["total"], new_total)
        return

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
    _atomic_write_text(out_path, json.dumps(payload, indent=2))
    logger.info("[ReleaseIngester] Structural features saved: %s (%d modules)", out_path.name, len(tagged))


# ── Main ingestion function ───────────────────────────────────────────────────

@gated("oracle_readiness")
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
        "extraction_failed_pages": 0,
        "errors": 0,
    }

    discovered_agents: list[dict] = []
    all_module_texts: dict[str, list[str]] = {}
    # Structured features, accumulated PER PAGE as each page is fetched — not
    # one call over all of a module's pages concatenated-then-truncated. See
    # the 2026-09-29 fix note on _extract_structured_features()/this loop below
    # for why the old per-module approach silently dropped almost everything.
    structural: dict[str, list[dict]] = {}
    # Pages where _extract_structured_features() returned _EXTRACTION_FAILED
    # (every provider unavailable, or a parse failure) — NOT the same as a page
    # the model genuinely read and found zero features on. Surfaced in `stats`
    # so a caller can target a narrow retry (see retry_failed_extractions())
    # instead of re-crawling the whole release.
    extraction_failed: list[dict] = []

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
                if feats is _EXTRACTION_FAILED:
                    # Every provider failed (or returned unparseable output) for
                    # this page — record it for a targeted retry. Must NOT be
                    # treated as "page had zero features" (see _EXTRACTION_FAILED
                    # docstring) — doing so silently under-counts real modules.
                    stats["extraction_failed_pages"] += 1
                    extraction_failed.append({"url": page_url, "module": module_code})
                elif feats:
                    structural.setdefault(module_code, []).extend(feats)
                    stats["structured_features_extracted"] = stats.get("structured_features_extracted", 0) + len(feats)
            except Exception as e:
                logger.warning("[ReleaseIngester] Per-page structured extraction failed for %s: %s", page_url, e)
                stats["errors"] += 1
                extraction_failed.append({"url": page_url, "module": module_code})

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

    # Persist the failed-page list to disk (not just in the returned stats)
    # so retry_failed_extractions() can target exactly these pages later in a
    # separate process, without re-crawling the whole release. Lives directly
    # under data/, NOT data/release_features/ — that directory's glob is read
    # by release_whats_new.list_available_releases() as "one file = one real
    # release catalog" (confirmed live 2026-10-05: an earlier version of this
    # fix put the failures file there and it showed up as a fake release code
    # in the What's New picker).
    failures_path = (Path(__file__).parent.parent.parent.parent / "data"
                      / f"_extraction_failures_{release_upper}.json")
    if extraction_failed:
        failures_path.write_text(json.dumps({"release": release_upper, "pages": extraction_failed}, indent=2))
        logger.warning("[ReleaseIngester] %d page(s) had extraction failures (not zero-feature "
                        "results) — see %s", len(extraction_failed), failures_path.name)
    elif failures_path.exists():
        failures_path.unlink()  # a clean force=True re-run supersedes a stale failure list
    stats["extraction_failed_urls"] = extraction_failed

    logger.info(
        "[ReleaseIngester] %s complete — %d pages, %d chunks, %d KB entries, %d AI agents, "
        "%d structured features, %d pages with extraction failures",
        release_upper, stats["pages_fetched"], stats["chunks_created"],
        stats["kb_entries_saved"], stats["ai_agents_discovered"],
        stats["structured_features_extracted"], stats["extraction_failed_pages"],
    )
    stats["success"] = True
    return stats


def retry_failed_extractions(oracle_release: str) -> dict:
    """Targeted recovery for the 2026-10-05 rate-limit finding: re-fetch and
    re-extract ONLY the pages recorded in data/_extraction_failures_{release}.json
    (written by ingest_release() above), then merge any newly-recovered
    features into the existing {release}.json in data/release_features/ —
    never re-crawls pages that already have a real result (success or genuine
    zero).

    Uses a longer per-call delay than the main crawl (_RETRY_DELAY) since this
    function only exists because the main crawl's pace already exhausted every
    fallback provider's rate limit once."""
    release_upper = oracle_release.strip().upper()
    failures_path = (Path(__file__).parent.parent.parent.parent / "data"
                      / f"_extraction_failures_{release_upper}.json")
    if not failures_path.exists():
        return {"success": True, "release": release_upper, "retried": 0, "recovered_pages": 0,
                "still_failed": 0, "note": "no recorded extraction failures for this release"}

    failed = json.loads(failures_path.read_text()).get("pages", [])
    out_path = (Path(__file__).parent.parent.parent.parent / "data" / "release_features"
                / f"{release_upper}.json")
    prior = _catalog_profile(out_path)
    if prior and prior["register_built"]:
        # The structured register is authoritative and complete for this release;
        # merging crawl-shaped features (coarse pillar names, FeatureTaxonomy ids)
        # into it would mix two vocabularies in one file.
        return {"success": True, "release": release_upper, "retried": 0, "recovered_features": 0,
                "still_failed": 0, "note": "catalogue is built from the structured register — crawl "
                                           "retry skipped"}
    existing = json.loads(out_path.read_text()) if out_path.exists() else {"modules": {}}
    module_features: dict[str, list[dict]] = {
        m: list(feats) for m, feats in existing.get("modules", {}).items()
    }

    _RETRY_DELAY = 6.0  # seconds between pages — slower than the main crawl's 2s on purpose
    recovered, still_failed, remaining_failures = 0, 0, []
    with httpx.Client(timeout=_REQUEST_TIMEOUT) as client:
        for entry in failed:
            url, module_code = entry["url"], entry["module"]
            time.sleep(_RETRY_DELAY)
            html, final_url = _fetch_with_final_url(url, client)
            if not html:
                still_failed += 1
                remaining_failures.append(entry)
                continue
            page = _parse_html(html, final_url)
            if not page:
                still_failed += 1
                remaining_failures.append(entry)
                continue
            feats = _extract_structured_features(page["text"], module_code, release_upper)
            if feats is _EXTRACTION_FAILED:
                still_failed += 1
                remaining_failures.append(entry)
                logger.warning("[ReleaseIngester] Retry still failed for %s", url)
            elif feats:
                module_features.setdefault(module_code, []).extend(feats)
                recovered += len(feats)
                logger.info("[ReleaseIngester] Retry recovered %d feature(s) from %s", len(feats), url)
            # feats == [] (genuine zero on retry) needs no further action —
            # the page is resolved either way, just not added to remaining_failures.

    if module_features:
        _save_structural_features(release_upper, module_features)

    if remaining_failures:
        failures_path.write_text(json.dumps({"release": release_upper, "pages": remaining_failures}, indent=2))
    else:
        failures_path.unlink(missing_ok=True)

    logger.info("[ReleaseIngester] Retry complete for %s — %d/%d pages recovered features, "
                "%d still failed", release_upper, recovered, len(failed), still_failed)
    return {
        "success": True, "release": release_upper, "retried": len(failed),
        "recovered_features": recovered, "still_failed": still_failed,
    }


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
    _atomic_write_text(out, json.dumps(combined, indent=2, default=str))
    logger.info("[ReleaseIngester] Saved %d discovered agents for %s → %s", len(new_agents), release, out.name)


# ── Structured-register-backed catalog build (2026-10-05) ──────────────────
#
# Confirmed live: the external change_register.json — already fully ingested
# into the portal's own SQLite release_features table via
# scripts/ingest_release_knowledge.py (see core/release_knowledge.py) — covers
# ALL FIVE Oracle pillars for 26D (643 rows: 272 HCM, 179 SCM, 132 ERP, 37
# Industries, 23 cross-pillar). The web-crawl path above only ever had 9
# configured source URLs spanning 2 of those 5 pillars (ERP + SCM), so no
# amount of retrying it could have reached full coverage — HCM and Industries
# were never in scope for it at all. Rather than crawl docs.oracle.com for
# content the portal already holds locally, build the same data/release_
# features/{release}.json file catalog directly from the already-ingested
# register — zero network calls, zero LLM calls, zero duplication.
#
# Field mapping (every value traced to a real register column — nothing
# invented; see the schema-comparison note in CLAUDE.md for the full table):
#   feature_id      <- change_id (e.g. "26D-F24269") — the same durable key
#                      already used by the KG producer's CHANGE identity_key
#                      and the release_features SQLite table; NOT re-derived
#                      via FeatureTaxonomy (that fuzzy-match path exists for
#                      web-scraped duplicate detection, not needed here since
#                      the register already de-dupes real Oracle features).
#   change_type     <- our_change_nature, mapped onto the file catalog's
#                      existing enum (new / enhanced / removed — confirmed
#                      from 26B.json/26C.json, never "deprecated").
#   description     <- summary (the register's own extracted page summary).
#   opt_in_required <- "Opt In" appearing in oracle_enablement_classification.
#   is_ai_related   <- ai_related.
#   effort/how_to_enable/how_to_use/benefits  <- left null. The register has
#                      no field stating implementation effort or how-to-enable
#                      prose in this vocabulary; oracle_impact_classification
#                      classifies SCALE, not effort, and conflating the two
#                      would be exactly the kind of fabrication the extension_
#                      policy forbids. Grouping by module keeps the register's
#                      own (finer-grained, Oracle-sourced) module names rather
#                      than forcing them into the crawl path's 5 coarse
#                      buckets — a disclosed, deliberate change, not a loss.
_CHANGE_NATURE_TO_TYPE = {
    "new_functionality":       "new",
    "functional_enhancement":  "enhanced",
    "existing_behavior_change": "enhanced",
    "deprecation_removal":     "removed",
    "maintenance_technical":   "enhanced",
    "unclear":                 "enhanced",
}


def build_catalog_from_structured_register(release: str) -> dict:
    """Build data/release_features/{release}.json directly from the already-
    ingested release_features SQLite table (core/release_knowledge.py) —
    no web fetch, no LLM call. Returns the same stats shape ingest_release()
    does (a subset of its keys) so callers can report before/after counts
    the same way."""
    import core.release_knowledge as rk

    release_upper = release.strip().upper()
    rows = rk.list_release_features_sync(release_upper)
    if not rows:
        return {"release": release_upper, "success": False,
                "error": f"No rows in the release_features table for {release_upper} — "
                         f"run scripts/ingest_release_knowledge.py --release {release_upper} first."}

    module_features: dict[str, list[dict]] = {}
    for row in rows:
        module = (row.get("module") or "Other").strip()
        # our_change_nature and summary only exist inside full_row_json — the
        # table's own top-level columns are the classification/taxonomy
        # fields promoted at ingest time (see core/release_knowledge.py).
        try:
            full_row = json.loads(row.get("full_row_json") or "{}")
        except Exception:
            full_row = {}
        nature = full_row.get("our_change_nature", "")
        enablement = (row.get("oracle_enablement_classification") or "")
        module_features.setdefault(module, []).append({
            "feature_name":    row.get("feature_name", ""),
            "change_type":     _CHANGE_NATURE_TO_TYPE.get(nature, "enhanced"),
            "description":     full_row.get("summary", ""),
            "opt_in_required": "Opt In" in enablement,
            "is_ai_related":   bool(row.get("ai_related")),
            "effort":          None,
            "how_to_enable":   None,
            "how_to_use":      None,
            "benefits":        None,
            "feature_id":      row.get("change_id", ""),
            # Additive, real, sourced fields the web-crawl schema never had —
            # kept alongside the standard keys rather than overloading them.
            "pillar":                row.get("pillar", ""),
            "oracle_impact_classification":     row.get("oracle_impact_classification", ""),
            "oracle_enablement_classification": enablement,
            "testing_priority":      row.get("testing_priority", ""),
            "oracle_reference":      row.get("oracle_reference", ""),
        })

    payload = {
        "_meta": {
            "release": release_upper,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": "core.release_knowledge.list_release_features_sync "
                      "(change_register.json, already ingested — no web fetch or LLM call)",
            "extension_policy": (
                "Do NOT add or edit effort / how_to_enable / how_to_use / benefits "
                "from general or training LLM knowledge — the structured register has no "
                "field in this vocabulary; null is correct here, not a gap to backfill."
            ),
        },
        "modules": module_features,
    }
    out_dir = Path(__file__).parent.parent.parent.parent / "data" / "release_features"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{release_upper}.json"
    _atomic_write_text(out_path, json.dumps(payload, indent=2))

    total = sum(len(v) for v in module_features.values())
    logger.info("[ReleaseIngester] Built %s from structured register — %d features across %d modules",
                out_path.name, total, len(module_features))
    return {
        "release": release_upper, "success": True,
        "total_features": total, "modules": len(module_features),
        "source_rows": len(rows),
    }


# ── Local-corpus RAG ingestion (2026-10-05) ─────────────────────────────────
#
# Confirmed by audit (work/26d_local_corpus_audit.md): the externally-held
# Oracle_26D_Release_Notes/ markdown corpus is 93.1% real, referenced content
# (755 of 811 .md files are pointed at by at least one change_register.json
# row's source_files field) — the remaining 56 are pure navigation/rollup
# pages (41 "Feature Summary.md" TOC files + 15 thin umbrella cover pages,
# all read in full during the audit, none contain feature content the
# register missed). This function embeds ONLY the referenced, de-duplicated
# set into the existing COLLECTION_ORACLE ChromaDB collection, using the
# SAME chunk_text()/embed_texts()/upsert_chunks() machinery ingest_release()
# already uses for web-crawled pages — no network fetch, no LLM call (the
# local sentence-transformers embedding model needs neither), and no second
# structured dataset: the change_register.json / release_features SQLite
# table stays the only source of truth for structured 26D fields (Phase 8).
def ingest_local_corpus(release: str, corpus_root: str, force: bool = False) -> dict:
    """Ingest the local, already-downloaded Oracle readiness markdown corpus
    into COLLECTION_ORACLE, and extend data/discovered_agents_{release}.json
    via the existing regex-based _extract_ai_agents() — deterministic, no LLM.

    corpus_root: path to the Oracle_26D_Release_Notes-shaped directory (pillar
    folders at the top level, markdown feature pages at the leaves).

    Excludes (never embedded):
      - any file not referenced by at least one release_features row's
        source_files (navigation/TOC/cover pages — see audit above)
      - duplicate content (same sha256) beyond the first occurrence — the
        register already aggregates a feature's multiple pillar-listings
        under one change_id (confirmed: "listed_more_than_once": true rows),
        so indexing each duplicate separately would just be redundant vectors
        for the same real content, not additional coverage.

    Idempotent: chunk ids are derived from the file's own content hash, so
    re-running with unchanged corpus content upserts the same ids (overwrite,
    not duplicate) rather than growing the collection on every run.
    """
    import core.release_knowledge as rk

    release_upper = release.strip().upper()
    root = Path(corpus_root)
    if not root.is_dir():
        return {"success": False, "error": f"corpus_root does not exist or is not a directory: {corpus_root}"}

    # ── Reverse index: relative source path -> [change_id, ...], and
    # change_id -> {module, pillar, feature_name, oracle_reference} ─────────
    rows = rk.list_release_features_sync(release_upper)
    if not rows:
        return {"success": False,
                "error": f"No rows in the release_features table for {release_upper} — "
                         f"the structured register must be ingested first "
                         f"(scripts/ingest_release_knowledge.py)."}

    path_to_change_ids: dict[str, list[str]] = {}
    change_id_meta: dict[str, dict] = {}
    for row in rows:
        change_id = row.get("change_id", "")
        change_id_meta[change_id] = {
            "module": row.get("module", ""),
            "pillar": row.get("pillar", ""),
            "feature_name": row.get("feature_name", ""),
            "oracle_reference": row.get("oracle_reference", ""),
        }
        try:
            full_row = json.loads(row.get("full_row_json") or "{}")
        except Exception:
            full_row = {}
        for raw_path in (full_row.get("source_files") or "").split(";"):
            p = raw_path.strip()
            if p:
                path_to_change_ids.setdefault(p, []).append(change_id)

    stats = {
        "release": release_upper, "files_total_md": 0, "files_referenced": 0,
        "files_excluded_unreferenced": 0, "files_duplicate_skipped": 0,
        "files_embedded": 0, "chunks_created": 0, "chunks_skipped_existing": 0,
        "agents_discovered_new": 0, "modules_covered": set(), "pillars_covered": set(),
        "errors": 0,
    }

    from core.copilot.embeddings import chunk_text, embed_texts, embeddings_available
    from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE, get_collection

    if not embeddings_available():
        return {"success": False, "error": "No embedding backend available (unexpected — local "
                                            "sentence-transformers should always be available)."}

    seen_content_hashes: dict[str, str] = {}  # content_hash -> canonical relpath (first occurrence)
    all_agents: list[dict] = []
    existing_ids = set()
    try:
        col = get_collection(COLLECTION_ORACLE)
        existing_ids = set(col.get(include=[])["ids"])
    except Exception:
        pass

    md_files = sorted(p for p in root.rglob("*.md"))
    stats["files_total_md"] = len(md_files)

    for path in md_files:
        relpath = str(path.relative_to(root))
        change_ids = path_to_change_ids.get(relpath, [])
        if not change_ids:
            stats["files_excluded_unreferenced"] += 1
            continue
        stats["files_referenced"] += 1

        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            logger.warning("[ReleaseIngester] Could not read local corpus file %s: %s", relpath, e)
            stats["errors"] += 1
            continue

        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if content_hash in seen_content_hashes:
            stats["files_duplicate_skipped"] += 1
            continue
        seen_content_hashes[content_hash] = relpath

        primary_meta = change_id_meta.get(change_ids[0], {})
        module = primary_meta.get("module", "") or "Other"
        pillar = primary_meta.get("pillar", "")
        url = primary_meta.get("oracle_reference", "") or f"local://Oracle_26D_Release_Notes/{relpath}"
        stats["modules_covered"].add(module)
        if pillar:
            stats["pillars_covered"].add(pillar)

        # ── Deterministic AI-agent discovery (existing regex extractor —
        # no LLM) — tagged distinctly from the web-crawl's discoveries so
        # provenance stays traceable (Phase 7/5). ──────────────────────────
        try:
            agents = _extract_ai_agents(text, module, release_upper, url)
            for ag in agents:
                ag["discovered_from"] = "release_ingester_local_corpus"
                ag["source_file"] = relpath
                ag["feature_ids"] = ",".join(change_ids)
            all_agents.extend(agents)
        except Exception as e:
            logger.debug("[ReleaseIngester] Agent extraction failed for %s: %s", relpath, e)

        # ── Chunk + embed + upsert (same machinery as the web-crawl path) ──
        try:
            chunks = chunk_text(text)
            if not chunks:
                continue
            new_chunks = []
            for i, chunk in enumerate(chunks):
                chunk_id = f"localcorpus_{release_upper.lower()}_{content_hash[:16]}_{i}"
                if not force and chunk_id in existing_ids:
                    stats["chunks_skipped_existing"] += 1
                    continue
                new_chunks.append((chunk_id, chunk, i))
            if not new_chunks:
                continue
            embeddings = embed_texts([c for _, c, _ in new_chunks])
            docs = []
            for (chunk_id, chunk, i), emb in zip(new_chunks, embeddings):
                docs.append({
                    "id": chunk_id,
                    "embedding": emb,
                    "text": chunk,
                    "metadata": {
                        "url": url,
                        "title": primary_meta.get("feature_name", "") or path.stem,
                        "module": module,
                        "pillar": pillar,
                        "oracle_release": release_upper,
                        "content_type": "release_notes",
                        "source_type": "oracle_readiness_local_corpus",
                        "feature_ids": ",".join(change_ids),
                        "source_file": relpath,
                        "chunk_index": str(i),
                        "ingested_at": str(int(time.time())),
                    },
                })
            upsert_chunks(COLLECTION_ORACLE, docs)
            stats["files_embedded"] += 1
            stats["chunks_created"] += len(docs)
        except Exception as e:
            logger.warning("[ReleaseIngester] Local-corpus embedding failed for %s: %s", relpath, e)
            stats["errors"] += 1

    if all_agents:
        existing_names = set()
        agents_path = Path(__file__).parent.parent.parent.parent / "data" / f"discovered_agents_{release_upper}.json"
        if agents_path.exists():
            try:
                existing_names = {a["agent_name"].lower() for a in json.loads(agents_path.read_text())}
            except Exception:
                pass
        new_count_before = len([a for a in all_agents if a["agent_name"].lower() not in existing_names])
        _save_discovered_agents(release_upper, all_agents)
        stats["agents_discovered_new"] = new_count_before

    stats["modules_covered"] = sorted(stats["modules_covered"])
    stats["pillars_covered"] = sorted(stats["pillars_covered"])
    stats["success"] = True
    logger.info(
        "[ReleaseIngester] Local corpus ingestion for %s complete — %d/%d referenced files embedded "
        "(%d duplicate-skipped, %d unreferenced-excluded), %d chunks, %d new agents, pillars=%s",
        release_upper, stats["files_embedded"], stats["files_total_md"],
        stats["files_duplicate_skipped"], stats["files_excluded_unreferenced"],
        stats["chunks_created"], stats["agents_discovered_new"], stats["pillars_covered"],
    )
    return stats
