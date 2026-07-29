"""
APScheduler-based ingestion scheduler for Oracle Fusion Copilot.
Runs YouTube + Oracle docs ingestion on cron schedules.
Integrates with the FastAPI app lifespan hook.
Depends on: apscheduler, core/copilot/ingestion/youtube_ingester.py, oracle_doc_scraper.py
"""
import asyncio
import logging
import os
import time

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)

# ── Cron schedules (configurable via env) ─────────────────────────────────────
CRON_FULL          = os.environ.get("INGESTION_CRON_FULL",          "0 2 * * 0")   # Sunday 2am
CRON_INCREMENTAL   = os.environ.get("INGESTION_CRON_INCREMENTAL",   "0 3 * * *")   # Daily 3am
CRON_RELEASE_CHECK = os.environ.get("INGESTION_CRON_RELEASE_CHECK", "0 6 * * 1")   # Monday 6am
CRON_PRODUCT_DOCS  = os.environ.get("INGESTION_CRON_PRODUCT_DOCS",  "0 4 * * 0")   # Sunday 4am
CRON_SOURCE_VERIFY = os.environ.get("INGESTION_CRON_SOURCE_VERIFY", "0 7 * * 1")   # Monday 7am
CRON_READINESS     = os.environ.get("INGESTION_CRON_READINESS",     "0 6 * * 2")   # Tuesday 6am

# Releases to auto-ingest — add new releases here as Oracle publishes them
# 26C included ahead of GA (~Aug 2026): the weekly check retries until Oracle
# publishes the 26C docs, then ingests automatically (0-page runs don't count
# as ingested — see is_release_ingested).
AUTO_INGEST_RELEASES = os.environ.get("AUTO_INGEST_RELEASES", "26B,26C").split(",")

_scheduler: BackgroundScheduler = None
_ingestion_running: bool = False  # Guard: prevent concurrent runs
_release_ingestion_running: bool = False
_product_docs_running: bool = False


def run_full_ingestion():
    """Full ingestion: YouTube discovery + Oracle docs."""
    global _ingestion_running
    if _ingestion_running:
        logger.info("Ingestion already running — skipping scheduled trigger")
        return
    _ingestion_running = True
    start = time.time()
    total_stats = {
        "run_type": "scheduled_full",
        "youtube": {}, "oracle_docs": {},
        "sources_found": 0, "sources_ingested": 0, "chunks_created": 0,
        "redwood_items": 0, "errors": 0,
    }
    try:
        logger.info("Starting full ingestion run...")
        from core.copilot.ingestion.youtube_ingester import run_youtube_ingestion
        yt_stats = run_youtube_ingestion(incremental=False)
        total_stats["youtube"]           = yt_stats
        total_stats["sources_found"]    += yt_stats.get("sources_found", 0)
        total_stats["sources_ingested"] += yt_stats.get("ingested", 0)
        total_stats["chunks_created"]   += yt_stats.get("chunks", 0)
        total_stats["redwood_items"]    += yt_stats.get("redwood_items", 0)
        total_stats["errors"]           += yt_stats.get("errors", 0)
    except Exception as e:
        logger.error("YouTube ingestion failed: %s", e)
        total_stats["errors"] += 1

    try:
        from core.copilot.ingestion.oracle_doc_scraper import run_oracle_doc_ingestion
        doc_stats = run_oracle_doc_ingestion()
        total_stats["oracle_docs"]       = doc_stats
        total_stats["sources_found"]    += doc_stats.get("pages_found", 0)
        total_stats["sources_ingested"] += doc_stats.get("ingested", 0)
        total_stats["chunks_created"]   += doc_stats.get("chunks", 0)
        total_stats["errors"]           += doc_stats.get("errors", 0)
    except Exception as e:
        logger.error("Oracle docs ingestion failed: %s", e)
        total_stats["errors"] += 1

    duration = time.time() - start
    total_stats["duration_seconds"] = duration

    # Log to DB
    try:
        loop = asyncio.new_event_loop()
        from core.database import log_ingestion_run
        loop.run_until_complete(log_ingestion_run(
            run_type="scheduled_full",
            sources_found=total_stats["sources_found"],
            sources_ingested=total_stats["sources_ingested"],
            chunks_created=total_stats["chunks_created"],
            redwood_items=total_stats["redwood_items"],
            errors=total_stats["errors"],
            duration_seconds=duration,
            summary=total_stats,
        ))
        loop.close()
    except Exception as e:
        logger.warning("Could not log ingestion run to DB: %s", e)

    _ingestion_running = False
    logger.info("Full ingestion complete in %.0fs", duration)


def run_incremental_ingestion():
    """Incremental ingestion: only new YouTube videos."""
    global _ingestion_running
    if _ingestion_running:
        return
    _ingestion_running = True
    start = time.time()
    try:
        logger.info("Starting incremental ingestion (new videos only)...")
        from core.copilot.ingestion.youtube_ingester import run_youtube_ingestion
        stats = run_youtube_ingestion(incremental=True, max_per_query=5)
        duration = time.time() - start
        try:
            loop = asyncio.new_event_loop()
            from core.database import log_ingestion_run
            loop.run_until_complete(log_ingestion_run(
                run_type="scheduled_incremental",
                sources_found=stats.get("sources_found", 0),
                sources_ingested=stats.get("ingested", 0),
                chunks_created=stats.get("chunks", 0),
                redwood_items=stats.get("redwood_items", 0),
                errors=stats.get("errors", 0),
                duration_seconds=duration,
                summary=stats,
            ))
            loop.close()
        except Exception:
            pass
    except Exception as e:
        logger.error("Incremental ingestion failed: %s", e)
    finally:
        _ingestion_running = False


def run_product_docs_ingestion_job(pillar_filter: str = "") -> dict:
    """
    Run Oracle product documentation ingestion (all or by pillar).
    Safe to call from cron or API trigger.
    """
    global _product_docs_running
    if _product_docs_running:
        logger.info("[Scheduler] Product docs ingestion already running — skipping")
        return {"skipped": True, "reason": "already_running"}
    _product_docs_running = True
    start = time.time()
    try:
        from core.copilot.ingestion.oracle_product_docs_ingester import run_product_docs_ingestion
        logger.info("[Scheduler] Starting Oracle product docs ingestion (pillar=%s)...", pillar_filter or "all")
        stats = run_product_docs_ingestion(pillar_filter=pillar_filter)
        duration = time.time() - start
        stats["duration_seconds"] = duration
        try:
            loop = asyncio.new_event_loop()
            from core.database import log_ingestion_run
            loop.run_until_complete(log_ingestion_run(
                run_type="product_docs",
                sources_found=stats.get("guides_attempted", 0),
                sources_ingested=stats.get("guides_completed", 0),
                chunks_created=stats.get("chunks_total", 0),
                redwood_items=0,
                errors=stats.get("errors", 0),
                duration_seconds=duration,
                summary=stats,
            ))
            loop.close()
        except Exception as e:
            logger.warning("[Scheduler] Could not log product docs run: %s", e)
        logger.info("[Scheduler] Product docs done in %.0fs — %d guides, %d chapters, %d chunks",
                    duration, stats.get("guides_completed", 0),
                    stats.get("chapters_ingested", 0), stats.get("chunks_total", 0))
        return stats
    except Exception as e:
        logger.error("[Scheduler] Product docs ingestion failed: %s", e)
        return {"success": False, "error": str(e)}
    finally:
        _product_docs_running = False


_readiness_ingestion_running: bool = False


def run_readiness_ingestion_job(releases: list = None) -> dict:
    """
    Weekly cron: refresh the Oracle Readiness "What's New" guides (the most
    structurally complete per-release/module/feature source the platform has
    — see ADR-017) for AUTO_INGEST_RELEASES. Previously this ingester only
    ever ran once, manually, with its 193 entries embedded into ChromaDB via
    a one-off migration script — never on a schedule, so it went stale as
    soon as Oracle published new guides. Safe to call from cron or API
    trigger; self-guards against overlapping runs.
    """
    global _readiness_ingestion_running
    if _readiness_ingestion_running:
        logger.info("[Scheduler] Readiness ingestion already running — skipping")
        return {"skipped": True, "reason": "already_running"}
    _readiness_ingestion_running = True
    start = time.time()
    try:
        from core.copilot.ingestion.oracle_readiness_ingester import ingest_all_readiness
        target_releases = releases or [r.strip().upper() for r in AUTO_INGEST_RELEASES if r.strip()]
        logger.info("[Scheduler] Starting Oracle Readiness ingestion (releases=%s)...", target_releases)
        stats = ingest_all_readiness(releases=target_releases)
        stats["duration_seconds"] = time.time() - start
        logger.info("[Scheduler] Readiness ingestion done in %.0fs — %s",
                    stats["duration_seconds"], stats)
        return stats
    except Exception as e:
        logger.error("[Scheduler] Readiness ingestion failed: %s", e)
        return {"success": False, "error": str(e)}
    finally:
        _readiness_ingestion_running = False


_source_verify_running: bool = False


def run_source_verification_job() -> dict:
    """
    Weekly governance sweep: re-check every approved/active source in
    data/oracle_source_catalog.json (S01-S12) is still live. A source that
    starts returning 404 is auto-flagged (SourceCatalog.verify_url() demotes
    it to 'deprecated') instead of silently staying 'approved' with a stale
    root_url until someone happens to notice — the same class of drift
    ADR-004 found for release_ingester.py's old /release-guide/ URLs, except
    now caught automatically instead of by accident months later.
    """
    global _source_verify_running
    if _source_verify_running:
        logger.info("[Scheduler] Source verification already running — skipping")
        return {"skipped": True, "reason": "already_running"}
    _source_verify_running = True
    start = time.time()
    stats = {"checked": 0, "newly_deprecated": 0, "errors": 0}
    try:
        from core.source_catalog import SourceCatalog
        catalog = SourceCatalog()
        targets = catalog.list_sources(status="approved") + catalog.list_sources(status="active")
        logger.info("[Scheduler] Starting source verification sweep — %d sources", len(targets))
        # verify_all() batches this into one catalog write at the end instead
        # of one full-file rewrite per source (code-review finding, 2026-07-09).
        result = catalog.verify_all([src["source_id"] for src in targets])
        stats["checked"] = len(result["checked"])
        stats["newly_deprecated"] = len(result["newly_deprecated"])
        stats["errors"] = len(targets) - len(result["checked"])
        for source_id in result["newly_deprecated"]:
            src = catalog.get_source(source_id)
            logger.warning("[Scheduler] Source %s (%s) now returns 404 — auto-deprecated",
                            source_id, src["root_url"] if src else "?")

        duration = time.time() - start
        stats["duration_seconds"] = duration
        try:
            loop = asyncio.new_event_loop()
            from core.database import log_ingestion_run
            loop.run_until_complete(log_ingestion_run(
                run_type="source_verification",
                sources_found=stats["checked"],
                sources_ingested=stats["checked"] - stats["newly_deprecated"],
                chunks_created=0,
                redwood_items=0,
                errors=stats["errors"] + stats["newly_deprecated"],
                duration_seconds=duration,
                summary=stats,
            ))
            loop.close()
        except Exception as e:
            logger.warning("[Scheduler] Could not log source verification run: %s", e)

        logger.info("[Scheduler] Source verification complete in %.0fs — %d checked, %d newly deprecated, %d errors",
                    duration, stats["checked"], stats["newly_deprecated"], stats["errors"])
        return stats
    except Exception as e:
        logger.error("[Scheduler] Source verification sweep failed: %s", e)
        return {"success": False, "error": str(e)}
    finally:
        _source_verify_running = False


def start_scheduler() -> BackgroundScheduler:
    """
    Start the APScheduler with ingestion jobs.
    Call this from the FastAPI app lifespan startup hook.
    """
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler

    _scheduler = BackgroundScheduler(timezone="UTC")

    # Full weekly ingestion
    _scheduler.add_job(
        run_full_ingestion,
        trigger=CronTrigger.from_crontab(CRON_FULL),
        id="full_ingestion",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=3600,
    )

    # Daily incremental
    _scheduler.add_job(
        run_incremental_ingestion,
        trigger=CronTrigger.from_crontab(CRON_INCREMENTAL),
        id="incremental_ingestion",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=3600,
    )

    # Weekly release check — ingest any new Oracle releases not yet ingested
    _scheduler.add_job(
        run_release_check,
        trigger=CronTrigger.from_crontab(CRON_RELEASE_CHECK),
        id="release_check",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=3600,
    )

    # Weekly product docs ingestion (Sunday 4am, after full ingestion completes)
    _scheduler.add_job(
        run_product_docs_ingestion_job,
        trigger=CronTrigger.from_crontab(CRON_PRODUCT_DOCS),
        id="product_docs",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=7200,
    )

    # Weekly KB test-case review (Monday 5am UTC) — flags expired/stale entries,
    # low-quality cases, duplicates, and overdue SME reviews. Read-only report.
    def _run_kb_review():
        from agent.kb_review_agent import run_weekly_kb_review
        run_weekly_kb_review()

    _scheduler.add_job(
        _run_kb_review,
        trigger=CronTrigger.from_crontab(os.environ.get("CRON_KB_REVIEW", "0 5 * * 1")),
        id="kb_review",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=7200,
    )

    # Weekly source-catalog verification sweep (Monday 7am UTC, after the
    # release check runs) — re-checks every approved/active source is still live.
    _scheduler.add_job(
        run_source_verification_job,
        trigger=CronTrigger.from_crontab(CRON_SOURCE_VERIFY),
        id="source_verification",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=3600,
    )

    # Weekly Oracle Readiness "What's New" refresh (Tuesday 6am, after the
    # release check runs) — the most structurally complete per-release source
    # (ADR-017), previously never scheduled.
    _scheduler.add_job(
        run_readiness_ingestion_job,
        trigger=CronTrigger.from_crontab(CRON_READINESS),
        id="readiness_ingestion",
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=7200,
    )

    _scheduler.start()
    logger.info(
        "Ingestion scheduler started — full: '%s', incremental: '%s', release_check: '%s', "
        "source_verify: '%s', readiness: '%s'",
        CRON_FULL, CRON_INCREMENTAL, CRON_RELEASE_CHECK, CRON_SOURCE_VERIFY, CRON_READINESS,
    )

    # On startup: ingest any releases not yet done (non-blocking)
    startup_release_check()

    return _scheduler


def stop_scheduler():
    """Shutdown scheduler cleanly. Call from FastAPI lifespan shutdown."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Ingestion scheduler stopped")


def is_running() -> bool:
    return _ingestion_running


def run_release_ingestion(oracle_release: str = "26B", force: bool = False) -> dict:
    """
    Ingest Oracle Cloud Readiness pages for a specific release.
    Skips automatically if already ingested (unless force=True).
    Safe to call repeatedly — incremental by default.
    """
    global _release_ingestion_running
    if _release_ingestion_running:
        logger.info("[Scheduler] Release ingestion already running — skipping %s", oracle_release)
        return {"skipped": True, "reason": "already_running"}

    _release_ingestion_running = True
    start = time.time()
    try:
        from core.copilot.ingestion.release_ingester import ingest_release, is_release_ingested
        release_upper = oracle_release.strip().upper()

        if not force and is_release_ingested(release_upper):
            logger.info("[Scheduler] %s already ingested — skipping (use force=True to re-run)", release_upper)
            return {"skipped": True, "reason": "already_ingested", "release": release_upper}

        logger.info("[Scheduler] Starting release ingestion for Oracle %s ...", release_upper)
        stats = ingest_release(release_upper, force=force)
        duration = time.time() - start

        # Log to DB
        try:
            loop = asyncio.new_event_loop()
            from core.database import log_ingestion_run
            loop.run_until_complete(log_ingestion_run(
                run_type=f"release_{release_upper}",
                sources_found=stats.get("sources_attempted", 0),
                sources_ingested=stats.get("pages_fetched", 0),
                chunks_created=stats.get("chunks_created", 0),
                redwood_items=0,
                errors=stats.get("errors", 0),
                duration_seconds=duration,
                summary=stats,
            ))
            loop.close()
        except Exception as e:
            logger.warning("[Scheduler] Could not log release ingestion run: %s", e)

        logger.info("[Scheduler] Release %s ingestion done in %.0fs — %s pages, %s chunks, %s KB entries",
                    release_upper, duration, stats.get("pages_fetched", 0),
                    stats.get("chunks_created", 0), stats.get("kb_entries_saved", 0))
        return stats
    except Exception as e:
        logger.error("[Scheduler] Release ingestion failed for %s: %s", oracle_release, e)
        return {"success": False, "error": str(e), "release": oracle_release}
    finally:
        _release_ingestion_running = False


def run_release_check():
    """Weekly cron: check all configured releases — ingest any not yet done."""
    for release in AUTO_INGEST_RELEASES:
        release = release.strip().upper()
        if not release:
            continue
        logger.info("[Scheduler] Weekly release check: %s", release)
        run_release_ingestion(release)


def trigger_manual(run_type: str = "full", oracle_release: str = "26B") -> bool:
    """
    Manually trigger ingestion in background thread. Returns False if already running.
    run_type: "full" | "incremental" | "release"
    """
    global _ingestion_running, _release_ingestion_running
    import threading

    if run_type == "release":
        if _release_ingestion_running:
            return False
        t = threading.Thread(
            target=run_release_ingestion,
            kwargs={"oracle_release": oracle_release},
            daemon=True,
            name=f"release_ingestion_{oracle_release}",
        )
        t.start()
        return True

    if run_type == "product_docs":
        if _product_docs_running:
            return False
        t = threading.Thread(
            target=run_product_docs_ingestion_job,
            kwargs={"pillar_filter": oracle_release},  # repurpose arg as pillar filter
            daemon=True,
            name="product_docs_ingestion",
        )
        t.start()
        return True

    if run_type == "readiness":
        if _readiness_ingestion_running:
            return False
        t = threading.Thread(
            target=run_readiness_ingestion_job,
            daemon=True,
            name="readiness_ingestion",
        )
        t.start()
        return True

    if run_type == "source_verify":
        if _source_verify_running:
            return False
        t = threading.Thread(
            target=run_source_verification_job,
            daemon=True,
            name="source_verification",
        )
        t.start()
        return True

    if _ingestion_running:
        return False
    fn = run_full_ingestion if run_type == "full" else run_incremental_ingestion
    t  = threading.Thread(target=fn, daemon=True, name=f"manual_ingestion_{run_type}")
    t.start()
    return True


def startup_release_check():
    """
    Called on server startup. Triggers release ingestion for any configured
    release that has not yet been ingested. Runs in a background thread — does
    not block server startup.
    """
    import threading

    def _check():
        from core.copilot.ingestion.release_ingester import is_release_ingested
        for release in AUTO_INGEST_RELEASES:
            release = release.strip().upper()
            if not release:
                continue
            if not is_release_ingested(release):
                logger.info("[Scheduler] Startup: %s not yet ingested — starting background ingestion", release)
                run_release_ingestion(release)
            else:
                logger.info("[Scheduler] Startup: %s already ingested — skipping", release)

    t = threading.Thread(target=_check, daemon=True, name="startup_release_check")
    t.start()
