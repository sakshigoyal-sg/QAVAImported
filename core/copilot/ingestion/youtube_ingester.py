"""
YouTube transcript ingestion for Oracle Fusion Copilot.
Discovers Oracle Fusion videos via search queries, extracts transcripts,
chunks and embeds them, upserts to ChromaDB.
Depends on: youtube-transcript-api, yt-dlp, core/copilot/embeddings.py, core/copilot/vector_store.py
"""
import hashlib, json, logging, re, time
from datetime import datetime, timezone
from typing import Optional
import asyncio

logger = logging.getLogger(__name__)

# ── Oracle module keyword mapping ─────────────────────────────────────────────
MODULE_KEYWORDS = {
    "AP":  ["payables", "invoice", "payment", "supplier invoice", "ap module"],
    "AR":  ["receivables", "customer invoice", "collections", "receipts", "ar module"],
    "GL":  ["general ledger", "journal", "chart of accounts", "period close", "gl module", "ledger"],
    "HCM": ["human capital", "employee", "payroll", "workforce", "absence", "talent", "hcm", "hire to retire"],
    "SCM": ["supply chain", "inventory", "warehouse", "shipping", "logistics", "scm"],
    "PO":  ["purchase order", "procurement", "purchasing", "sourcing", "supplier", "requisition"],
    "FA":  ["fixed assets", "asset lifecycle", "depreciation", "asset management"],
    "CM":  ["cash management", "bank reconciliation", "treasury"],
    "PPM": ["project management", "project costing", "grants", "project billing"],
    "MFG": ["manufacturing", "work order", "production", "bill of materials", "bom"],
    "TAX": ["tax", "vat", "withholding tax", "tax configuration"],
}

# Redwood UI detection keywords
REDWOOD_KEYWORDS = ["redwood", "new ui", "new interface", "redesigned", "redwood design",
                    "work area", "springboard", "panel drawer", "fuse ui replacement"]

# Seed search queries for Oracle Fusion content
SEED_QUERIES = [
    "Oracle Fusion Financials implementation tutorial",
    "Oracle Cloud HCM training",
    "Oracle Fusion Procurement setup",
    "Oracle Redwood UI navigation",
    "Oracle Fusion Payables Receivables configuration",
    "Oracle Cloud ERP implementation guide",
    "Oracle Fusion Redwood interface tutorial",
    "Oracle Fusion General Ledger setup",
    "Oracle Cloud SCM tutorial",
    "Oracle Fusion HCM Redwood navigation",
]

# Priority channels (these rank higher)
PRIORITY_CHANNELS = ["oracle", "oracle university", "oracle cloud", "oracle learning", "oracle cxo"]

# Oracle release version patterns in titles/descriptions
RELEASE_PATTERNS = {
    r"\b(2[4-6][A-D])\b": lambda m: m.group(1).upper(),
    r"\brelease\s+(2[4-6][A-D])\b": lambda m: m.group(1).upper(),
    r"\b(24[A-D]|25[A-D]|26[A-D])\b": lambda m: m.group(1).upper(),
}


def detect_module(text: str) -> str:
    """Detect Oracle module from text. Returns module code or 'GENERAL'."""
    text_lower = text.lower()
    scores = {}
    for mod, keywords in MODULE_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in text_lower)
        if score > 0:
            scores[mod] = score
    return max(scores, key=scores.get) if scores else "GENERAL"


def detect_ui_type(text: str) -> str:
    """Detect if content is Redwood or classic UI."""
    text_lower = text.lower()
    return "redwood" if any(kw in text_lower for kw in REDWOOD_KEYWORDS) else "classic"


def detect_content_type(text: str) -> str:
    """Classify content as navigation, configuration, concept, best_practice, or troubleshooting."""
    text_lower = text.lower()
    if any(w in text_lower for w in ["navigate to", "click", "go to", "open", "menu", "step 1", "step 2", "how to"]):
        return "navigation"
    if any(w in text_lower for w in ["configure", "setup", "enable", "profile option", "lookup", "flexfield"]):
        return "configuration"
    if any(w in text_lower for w in ["error", "issue", "fix", "resolve", "troubleshoot", "problem"]):
        return "troubleshooting"
    if any(w in text_lower for w in ["best practice", "recommend", "should", "avoid", "tip"]):
        return "best_practice"
    return "concept"


def detect_oracle_release(text: str) -> str:
    """Extract Oracle release version from text (e.g. '25B', '26A')."""
    for pattern, extractor in RELEASE_PATTERNS.items():
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return extractor(m)
    return ""


def extract_redwood_navigation(text: str, module: str) -> Optional[dict]:
    """
    Attempt to extract a structured Redwood navigation pattern from transcript text.
    Returns structured dict or None if pattern not found.
    """
    text_lower = text.lower()
    # Look for navigation path patterns: "navigate to X > Y > Z" or "Home > X > Y"
    nav_patterns = [
        r"navigate\s+to\s+([^.]+)",
        r"go\s+to\s+([^.]+)",
        r"(home\s*[>→]\s*[^.]+)",
        r"(payables\s*[>→]\s*[^.]+)",
        r"(receivables\s*[>→]\s*[^.]+)",
    ]
    nav_path = None
    for pattern in nav_patterns:
        m = re.search(pattern, text_lower)
        if m:
            nav_path = m.group(1).strip()
            break

    if not nav_path or "redwood" not in text_lower:
        return None

    return {
        "module":          module,
        "ui_type":         "redwood",
        "navigation_path": nav_path,
        "task":            text[:100],
        "notes":           "Extracted from video transcript",
    }


def search_youtube_videos(query: str, max_results: int = 10) -> list[dict]:
    """
    Search YouTube for Oracle Fusion videos.
    Uses yt-dlp to search and get metadata. Returns list of video dicts.
    """
    try:
        import yt_dlp
        ydl_opts = {
            "quiet":     True,
            "no_warnings": True,
            "extract_flat": True,
            "default_search": "ytsearch",
            "max_downloads": max_results,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{max_results}:{query}", download=False)
            videos = []
            if info and "entries" in info:
                for entry in info["entries"]:
                    if not entry:
                        continue
                    video_id = entry.get("id", "")
                    if not video_id:
                        continue
                    videos.append({
                        "video_id":    video_id,
                        "url":         f"https://www.youtube.com/watch?v={video_id}",
                        "title":       entry.get("title", ""),
                        "channel":     entry.get("channel", entry.get("uploader", "")),
                        "view_count":  entry.get("view_count", 0),
                        "duration":    entry.get("duration", 0),
                        "upload_date": entry.get("upload_date", ""),
                    })
            return videos
    except Exception as e:
        logger.warning("YouTube search failed for query '%s': %s", query, e)
        return []


def get_transcript(video_id: str) -> Optional[str]:
    """
    Fetch transcript for a YouTube video.
    Prefers manual captions, falls back to auto-generated.
    Returns plain text or None.
    """
    try:
        from youtube_transcript_api import YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled
        try:
            # v1.x made list_transcripts an instance method (list()) instead of a
            # classmethod, and fetch() now returns a FetchedTranscript object
            # instead of a plain list of dicts — this silently broke every single
            # video in the pipeline (confirmed live: 48/48 videos failed here,
            # all misleadingly counted as "no_transcript" instead of surfacing
            # as the library-incompatibility error it actually was).
            transcript_list = YouTubeTranscriptApi().list(video_id)
            # Prefer manual English transcript
            try:
                transcript = transcript_list.find_manually_created_transcript(["en", "en-US", "en-GB"])
            except NoTranscriptFound:
                # Fall back to auto-generated
                transcript = transcript_list.find_generated_transcript(["en", "en-US"])
            data = transcript.fetch().to_raw_data()
            # Join entries, strip timestamps
            text = " ".join(entry.get("text", "") for entry in data)
            # Remove filler and clean
            text = re.sub(r"\[.*?\]", "", text)       # Remove [Music], [Applause] etc
            text = re.sub(r"\s+", " ", text).strip()
            return text if len(text) > 200 else None
        except (NoTranscriptFound, TranscriptsDisabled):
            return None
    except Exception as e:
        logger.warning("Transcript fetch failed for video %s: %s", video_id, e)
        return None


def normalize_text(text: str) -> str:
    """Normalize Oracle terminology and clean text for better embedding."""
    replacements = {
        "fte":         "full time equivalent",
        "po ":         "purchase order ",
        "ap ":         "accounts payable ",
        "ar ":         "accounts receivable ",
        "gl ":         "general ledger ",
        "fa ":         "fixed assets ",
        "hcm":         "human capital management",
        "scm":         "supply chain management",
        "erp":         "enterprise resource planning",
        "adf":         "application development framework",
        "otbi":        "oracle transactional business intelligence",
        "bip":         "business intelligence publisher",
        "fbdi":        "file based data import",
        "oic":         "oracle integration cloud",
    }
    text_lower = text.lower()
    for abbr, full in replacements.items():
        text_lower = text_lower.replace(abbr, full)
    return text_lower


def ingest_video(video: dict, already_ingested: set, dry_run: bool = False) -> dict:
    """
    Full pipeline for a single video:
    1. Check dedup
    2. Fetch transcript
    3. Chunk + embed
    4. Upsert to vector DB
    5. Track in DB
    Returns stats dict.
    """
    from core.copilot.embeddings import chunk_text, embed_texts
    from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE, COLLECTION_REDWOOD, url_hash as make_hash

    url       = video["url"]
    vid_hash  = make_hash(url)
    result    = {"url": url, "title": video["title"], "status": "skipped", "chunks": 0, "redwood_items": 0}

    # Dedup check
    if vid_hash in already_ingested:
        result["status"] = "duplicate"
        return result

    # Fetch transcript
    transcript = get_transcript(video["video_id"])
    if not transcript:
        result["status"] = "no_transcript"
        return result

    # Detect tags
    full_text   = f"{video['title']} {transcript}"
    module      = detect_module(full_text)
    ui_type     = detect_ui_type(full_text)
    content_type= detect_content_type(transcript)
    release     = detect_oracle_release(video["title"])
    channel_low = video["channel"].lower()
    is_priority = any(pc in channel_low for pc in PRIORITY_CHANNELS)

    # Normalize text
    normalized  = normalize_text(transcript)

    # Chunk
    chunks      = chunk_text(normalized)
    if not chunks:
        result["status"] = "empty_transcript"
        return result

    if dry_run:
        result["status"] = "dry_run"
        result["chunks"]  = len(chunks)
        return result

    # Embed
    try:
        embeddings = embed_texts(chunks)
    except Exception as e:
        result["status"] = f"embed_error: {e}"
        return result

    # Build upsert docs for oracle collection
    oracle_docs = []
    for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
        doc_id = f"{vid_hash}_{i}"
        oracle_docs.append({
            "id":        doc_id,
            "embedding": emb,
            "text":      chunk,
            "metadata":  {
                "url":          url,
                "url_hash":     vid_hash,
                "title":        video["title"][:200],
                "channel":      video["channel"][:100],
                "module":       module,
                "ui_type":      ui_type,
                "content_type": content_type,
                "oracle_release": release,
                "source_type":  "youtube",
                "is_priority":  str(is_priority),
                "chunk_index":  str(i),
                "ingested_at":  str(int(time.time())),
            }
        })
    upsert_chunks(COLLECTION_ORACLE, oracle_docs)

    # Extract and store Redwood navigation items separately
    redwood_count = 0
    if ui_type == "redwood":
        for chunk in chunks:
            nav = extract_redwood_navigation(chunk, module)
            if nav:
                nav_id  = f"rw_{vid_hash}_{redwood_count}"
                nav_text = json.dumps(nav)
                try:
                    nav_emb = embed_texts([nav_text])[0]
                    upsert_chunks(COLLECTION_REDWOOD, [{
                        "id":        nav_id,
                        "embedding": nav_emb,
                        "text":      nav_text,
                        "metadata":  {
                            "url":       url,
                            "url_hash":  vid_hash,
                            "module":    module,
                            "ui_type":   "redwood",
                            "source_type": "youtube",
                        }
                    }])
                    redwood_count += 1
                except Exception:
                    pass

    result["status"]        = "ingested"
    result["chunks"]        = len(chunks)
    result["redwood_items"] = redwood_count
    result["module"]        = module
    result["ui_type"]       = ui_type
    result["vid_hash"]      = vid_hash
    result["channel"]       = video["channel"]
    result["release"]       = release
    return result


def run_youtube_ingestion(incremental: bool = False, max_per_query: int = 10) -> dict:
    """
    Main ingestion entry point. Called by scheduler or manual trigger.
    incremental=True: only process videos not yet seen.
    Returns summary stats.
    """
    import asyncio
    from core.database import get_ingested_url_hashes

    start     = time.time()
    stats     = {
        "sources_found": 0, "ingested": 0, "duplicate": 0,
        "no_transcript": 0, "errors": 0, "chunks": 0, "redwood_items": 0,
        "by_module": {}
    }

    # Fetch already-ingested hashes synchronously
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                already_ingested = pool.submit(asyncio.run, get_ingested_url_hashes()).result()
        else:
            already_ingested = loop.run_until_complete(get_ingested_url_hashes())
    except Exception:
        already_ingested = set()

    all_videos   = []
    seen_video_ids = set()

    logger.info("Discovering Oracle Fusion videos across %d seed queries...", len(SEED_QUERIES))
    for query in SEED_QUERIES:
        try:
            videos = search_youtube_videos(query, max_results=max_per_query)
            for v in videos:
                if v["video_id"] not in seen_video_ids:
                    seen_video_ids.add(v["video_id"])
                    all_videos.append(v)
        except Exception as e:
            logger.warning("Search query failed: '%s': %s", query, e)

    stats["sources_found"] = len(all_videos)
    logger.info("Found %d unique videos. Processing...", len(all_videos))

    for video in all_videos:
        try:
            result = ingest_video(video, already_ingested)
            status = result["status"]
            if status == "ingested":
                stats["ingested"]      += 1
                stats["chunks"]        += result.get("chunks", 0)
                stats["redwood_items"] += result.get("redwood_items", 0)
                mod = result.get("module", "GENERAL")
                stats["by_module"][mod] = stats["by_module"].get(mod, 0) + 1
                # Async DB tracking (best effort)
                try:
                    from core.copilot.vector_store import url_hash as make_hash
                    from core.database import upsert_knowledge_source, mark_source_ingested
                    vid_hash = make_hash(video["url"])
                    loop = asyncio.new_event_loop()
                    src_id = loop.run_until_complete(upsert_knowledge_source(
                        url=video["url"], url_hash=vid_hash, source_type="youtube",
                        title=video["title"], channel=video["channel"],
                        module_tag=result.get("module", "GENERAL"),
                        ui_type=result.get("ui_type", "classic"),
                        content_type="video",
                        oracle_release=result.get("release", "")
                    ))
                    loop.run_until_complete(mark_source_ingested(src_id, result.get("chunks", 0)))
                    loop.close()
                except Exception as db_err:
                    logger.debug("DB tracking error: %s", db_err)
            elif status == "duplicate":
                stats["duplicate"] += 1
            elif status == "no_transcript":
                stats["no_transcript"] += 1
        except Exception as e:
            stats["errors"] += 1
            logger.warning("Video ingestion error for %s: %s", video.get("url", "?"), e)

    duration = time.time() - start
    # Print summary
    print(f"\n{'='*55}")
    print(f"YouTube Ingestion Complete")
    print(f"{'='*55}")
    print(f"  Videos found:            {stats['sources_found']}")
    print(f"  Ingested:                {stats['ingested']}")
    print(f"  Duplicates skipped:      {stats['duplicate']}")
    print(f"  No captions (skipped):   {stats['no_transcript']}")
    print(f"  Errors:                  {stats['errors']}")
    print(f"  Chunks created:          {stats['chunks']}")
    print(f"  Redwood nav items:       {stats['redwood_items']}")
    print(f"  Time taken:              {duration:.0f}s")
    if stats["by_module"]:
        print(f"  By module:               {stats['by_module']}")
    print(f"{'='*55}\n")

    stats["duration_seconds"] = duration
    return stats
