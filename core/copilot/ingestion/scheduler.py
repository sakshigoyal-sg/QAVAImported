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

_scheduler: BackgroundScheduler = None
_ingestion_running: bool = False  # Guard: prevent concurrent runs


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

    _scheduler.start()
    logger.info("Ingestion scheduler started — full: '%s', incremental: '%s'", CRON_FULL, CRON_INCREMENTAL)
    return _scheduler


def stop_scheduler():
    """Shutdown scheduler cleanly. Call from FastAPI lifespan shutdown."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Ingestion scheduler stopped")


def is_running() -> bool:
    return _ingestion_running


def trigger_manual(run_type: str = "full") -> bool:
    """Manually trigger ingestion in background thread. Returns False if already running."""
    global _ingestion_running
    if _ingestion_running:
        return False
    import threading
    fn = run_full_ingestion if run_type == "full" else run_incremental_ingestion
    t  = threading.Thread(target=fn, daemon=True, name=f"manual_ingestion_{run_type}")
    t.start()
    return True
