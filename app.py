"""
Oracle Fusion AI Portal — FastAPI Backend
Supports: Test Case Generation, Release Impact Analysis
Providers: Anthropic (Claude), OpenAI (GPT), Oracle GenAI (OCI)
Run with: python3 app.py  (or: uvicorn app:app --reload --port 8000)
"""

import asyncio
import io
import logging
import os
import time
import uuid
import zipfile as _zipfile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import core.database as _db
from core.auth import get_current_user, hash_password, verify_password, create_access_token

from core.document_parser import parse_document
from core.output_builder import build_excel, build_json, build_word
from core.impact_analyzer import analyze_release_impact
from core.impact_output_builder import build_impact_excel, build_impact_json, build_impact_word
from core.test_generator import (
    create_ai_client,
    extract_requirements,
    generate_test_cases,
    get_default_model,
)
from core.video_analyzer import analyze_video
from core.video_output_builder import build_video_excel, build_video_json
from core.knowledge_base import KnowledgeBase
kb = KnowledgeBase()
from core.enterprise_provider import get_enterprise_providers, get_available_provider_names, is_enterprise_available

# ─── Config ───────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"
MAX_FILE_SIZE_MB = 50
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".xlsx", ".xls"}
ALLOWED_PROVIDERS = {"anthropic", "openai", "groq", "openrouter", "gemini", "oci"}
VIDEO_ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
VIDEO_MAX_FILE_SIZE_MB = 500
JOB_EXPIRY_SECONDS = 172800  # 2 days
MAX_JOB_STORE_SIZE = 500

UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# ─── Job Store ────────────────────────────────────────────────────────────────

class JobStatus(str, Enum):
    QUEUED = "queued"
    PARSING = "parsing"
    ANALYZING = "analyzing"
    GENERATING = "generating"
    BUILDING = "building"
    COMPLETE = "complete"
    FAILED = "failed"


class JobType(str, Enum):
    TEST_GENERATION = "test_generation"
    IMPACT_ANALYSIS = "impact_analysis"
    VIDEO_ANALYSIS = "video_analysis"


@dataclass
class Job:
    job_id: str
    job_type: JobType = JobType.TEST_GENERATION
    status: JobStatus = JobStatus.QUEUED
    progress: int = 0
    message: str = "Queued..."
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    output_excel_path: Optional[str] = None
    output_json_path: Optional[str] = None
    output_word_path: Optional[str] = None
    stats: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)


JOB_STORE: dict[str, Job] = {}


@dataclass
class SubJobResult:
    filename: str
    job_id: str
    status: str = "queued"
    error: Optional[str] = None


@dataclass
class BatchJob:
    batch_id: str
    sub_jobs: list = field(default_factory=list)
    status: str = "processing"
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    output_zip_path: Optional[str] = None
    params: dict = field(default_factory=dict)


BATCH_JOB_STORE: dict[str, BatchJob] = {}


def _update_job(job: Job, status: JobStatus, progress: int, message: str):
    job.status = status
    job.progress = progress
    job.message = message
    logger.info(f"[Job {job.job_id[:8]}] {progress}% — {message}")


def _safe_params(params: dict) -> dict:
    """Return params dict with api_key redacted (safe for logging/history)."""
    p = dict(params)
    if "api_key" in p:
        p["api_key"] = "***"
    return p


def _resolve_ai_config(params: dict) -> tuple:
    """Extract provider, api_key, and model from job params (resolves default model)."""
    provider = params.get("provider", "anthropic")
    api_key = params.get("api_key", "")
    model = params.get("model") or get_default_model(provider)
    params["model"] = model
    return provider, api_key, model


def _cleanup_file(path: str) -> None:
    """Delete a temp upload file, logging any unexpected errors."""
    try:
        if os.path.exists(path):
            os.remove(path)
    except FileNotFoundError:
        pass
    except Exception as e:
        logger.warning("Failed to delete temp file %s: %s", path, e)


_ALLOWED_WEBHOOK_SCHEMES = {"https", "http"}
_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _validate_webhook_url(url: str) -> None:
    """Raise HTTPException if webhook URL is invalid or targets a private host."""
    from urllib.parse import urlparse
    try:
        parsed = urlparse(url)
        if parsed.scheme not in _ALLOWED_WEBHOOK_SCHEMES:
            raise HTTPException(400, "Webhook URL must use http or https scheme.")
        hostname = (parsed.hostname or "").lower()
        if hostname in _BLOCKED_HOSTS:
            raise HTTPException(400, "Webhook URL cannot target localhost.")
        # Block private IP ranges (10.x, 172.16-31.x, 192.168.x)
        import ipaddress
        try:
            addr = ipaddress.ip_address(hostname)
            if addr.is_private or addr.is_loopback or addr.is_link_local:
                raise HTTPException(400, "Webhook URL targets a private/internal address.")
        except ValueError:
            pass  # not an IP address — hostname is fine
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Invalid webhook URL.")


async def _send_notifications(job: "Job", params: dict):
    """Send Slack webhook notification on job completion or failure."""
    webhook_url = params.get("notify_webhook")
    if not webhook_url:
        return
    is_complete = job.status == JobStatus.COMPLETE
    stats = job.stats
    if job.job_type == JobType.TEST_GENERATION:
        detail = f"{stats.get('test_cases_count', 0)} test cases generated"
    elif job.job_type == JobType.IMPACT_ANALYSIS:
        detail = f"{stats.get('total_impacted_modules', 0)} modules impacted, risk: {stats.get('overall_risk', '?')}"
    else:
        detail = job.message
    status_emoji = "✅" if is_complete else "❌"
    text = (
        f"{status_emoji} Oracle AI Portal — Job {'Complete' if is_complete else 'Failed'}\n"
        f"Type: {job.job_type} | ID: {job.job_id[:8]}\n"
        f"{detail}\n"
        f"Time: {job.stats.get('elapsed_seconds', 0):.1f}s"
    )
    try:
        import httpx as _httpx
        async with _httpx.AsyncClient(timeout=10.0) as client:
            await client.post(webhook_url, json={"text": text})
        logger.info(f"[Job {job.job_id[:8]}] Slack notification sent.")
    except Exception as e:
        logger.warning(f"[Job {job.job_id[:8]}] Notification failed: {e}")


# ─── Background: Test Generation Job ─────────────────────────────────────────

async def run_generation_job(job_id: str, file_path: str, params: dict, user_id: int = 0):
    job = JOB_STORE[job_id]
    start_time = time.time()

    try:
        # ── Step 1: Parse document ──
        _update_job(job, JobStatus.PARSING, 10, "Extracting document content...")
        parsed = await asyncio.to_thread(
            parse_document, file_path, params.get("doc_type", "AUTO")
        )

        if not parsed.raw_text.strip():
            raise ValueError(
                "Document appears to be empty or could not be parsed. "
                "Please check the file is not password-protected or corrupted."
            )

        params["filename"] = parsed.filename
        if params.get("doc_type") == "AUTO":
            params["doc_type"] = parsed.doc_type_hint
        job.params = _safe_params(params)  # refresh with resolved filename/doc_type

        logger.info(
            f"[Job {job_id[:8]}] Parsed {parsed.char_count:,} chars, "
            f"{parsed.tables_found} tables, type={parsed.doc_type_hint}"
        )

        # ── Step 2: Create AI client ──
        _update_job(job, JobStatus.ANALYZING, 20, "Connecting to AI provider...")
        provider, api_key, model = _resolve_ai_config(params)
        job.params = _safe_params(params)  # refresh with resolved model

        client = await asyncio.to_thread(create_ai_client, provider, api_key)

        # ── Step 3: Resolve project config ──
        from core.project_config import build_client_config
        client_name = params.get("client_name", "").strip()
        project_context = params.get("project_context", "").strip()
        detected_module_for_cfg = params.get("module", "AUTO")
        project_cfg = build_client_config(
            client_name=client_name,
            module=detected_module_for_cfg,
            context_block=project_context,
        )

        # ── Step 4: Extract requirements ──
        _update_job(job, JobStatus.ANALYZING, 30, f"Analyzing document with {model}...")
        requirements = await asyncio.to_thread(
            extract_requirements, client, provider, model, parsed, params, project_config=project_cfg
        )

        req_count = len(requirements.get("functional_requirements", []))
        bp_count = len(requirements.get("business_processes", []))
        sec_count = len(requirements.get("_doc_sections", []))
        msg = (
            f"Found {sec_count} named sections. Generating test cases per section..."
            if sec_count > 1
            else f"Found {bp_count} business processes, {req_count} requirements. Generating test cases..."
        )
        _update_job(job, JobStatus.ANALYZING, 55, msg)

        # ── Step 5: Generate test cases ──
        _update_job(job, JobStatus.GENERATING, 60, "Generating test cases...")
        kb_examples = []
        try:
            detected_module = requirements.get("module", params.get("module", "AUTO"))
            detected_release = requirements.get("release", params.get("oracle_release", "AUTO"))
            kb_examples = await asyncio.to_thread(
                kb.retrieve_test_examples, detected_module, detected_release, params.get("doc_type", "")
            )
            if kb_examples:
                logger.info(f"[Job {job_id[:8]}] Injecting {len(kb_examples)} KB examples into prompt")
        except Exception as _kb_err:
            logger.warning(f"KB retrieval skipped: {_kb_err}")
        test_data = await asyncio.to_thread(
            generate_test_cases, client, provider, model, requirements, params,
            kb_examples=kb_examples, project_config=project_cfg
        )

        tc_count = len(test_data.get("test_cases", []))
        sc_count = len(test_data.get("test_scenarios", []))

        # ── Guard: no test cases generated ──
        if tc_count == 0:
            elapsed = time.time() - start_time
            job.status = JobStatus.FAILED
            job.progress = 0
            job.error = "no_cases"
            job.message = (
                "0 test cases generated. The AI may have been unable to extract requirements "
                "from this document. Try a different provider or check the document content."
            )

            job.completed_at = time.time()
            job.stats = {
                **test_data.get("generation_stats", {}),
                "elapsed_seconds": round(elapsed, 1),
                "doc_type": params["doc_type"],
                "char_count": parsed.char_count,
                "detected_module": requirements.get("module", ""),
            }
            await _db.upsert_job(job, user_id)
            logger.warning(f"[Job {job_id[:8]}] 0 test cases generated — marking as failed")
            return

        _update_job(
            job, JobStatus.BUILDING, 80,
            f"Generated {sc_count} scenarios, {tc_count} test cases. Building output files..."
        )

        # ── Step 5: Build Excel + JSON + Word concurrently ──
        elapsed = time.time() - start_time
        excel_path, json_path, word_path = await asyncio.gather(
            asyncio.to_thread(build_excel, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_json, requirements, test_data, params, str(OUTPUT_DIR), elapsed),
            asyncio.to_thread(build_word, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
        )

        job.status = JobStatus.COMPLETE
        job.progress = 100
        job.message = f"Complete! {sc_count} scenarios, {tc_count} test cases generated."
        job.completed_at = time.time()
        job.output_excel_path = excel_path
        job.output_json_path = json_path
        job.output_word_path = word_path
        job.stats = {
            **test_data.get("generation_stats", {}),
            "elapsed_seconds": round(elapsed, 1),
            "doc_type": params["doc_type"],
            "char_count": parsed.char_count,
            "tables_found": parsed.tables_found,
            "detected_module": requirements.get("module", ""),
            "detected_release": requirements.get("release", ""),
        }
        try:
            await asyncio.to_thread(kb.save_test_generation, requirements, test_data, params, job.stats)
        except Exception as _kb_err:
            logger.warning(f"[Job {job_id[:8]}] KB save skipped: {_kb_err}")
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.info(
            f"[Job {job_id[:8]}] ✅ Complete in {elapsed:.1f}s — "
            f"{tc_count} test cases, {sc_count} scenarios"
        )

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = str(e)
        job.progress = 0
        job.message = f"Failed: {str(e)}"
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.exception(f"[Job {job_id[:8]}] ❌ Failed: {e}")

    finally:
        _cleanup_file(file_path)


# ─── Background: Impact Analysis Job ─────────────────────────────────────────

async def run_impact_job(job_id: str, release_text: str, params: dict, user_id: int = 0):
    job = JOB_STORE[job_id]
    start_time = time.time()

    try:
        # ── Step 1: Create AI client ──
        _update_job(job, JobStatus.ANALYZING, 15, "Connecting to AI provider...")
        provider, api_key, model = _resolve_ai_config(params)

        client = await asyncio.to_thread(create_ai_client, provider, api_key)

        # ── Step 2: Analyze release impact ──
        _update_job(job, JobStatus.ANALYZING, 30, f"Analyzing release notes with {model}...")
        kb_impact_examples = []
        try:
            kb_impact_examples = await asyncio.to_thread(
                kb.retrieve_impact_examples, params.get("module", "All"), params.get("oracle_release", "AUTO")
            )
            if kb_impact_examples:
                logger.info(f"[Job {job_id[:8]}] Injecting {len(kb_impact_examples)} KB impact examples")
        except Exception as _kb_err:
            logger.warning(f"KB retrieval skipped: {_kb_err}")
        impact_data = await asyncio.to_thread(
            analyze_release_impact, client, provider, model, release_text, params, kb_examples=kb_impact_examples
        )

        stats = impact_data.get("stats", {})
        _update_job(
            job, JobStatus.BUILDING, 75,
            f"Analysis complete: {stats.get('total_impacted_modules', 0)} modules impacted. Building reports..."
        )

        # ── Step 3: Build Excel + JSON + Word concurrently ──
        elapsed = time.time() - start_time
        excel_path, json_path, word_path = await asyncio.gather(
            asyncio.to_thread(build_impact_excel, impact_data, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_impact_json, impact_data, params, str(OUTPUT_DIR), elapsed),
            asyncio.to_thread(build_impact_word, impact_data, params, job_id, str(OUTPUT_DIR)),
        )

        job.status = JobStatus.COMPLETE
        job.progress = 100
        job.message = (
            f"Complete! {stats.get('total_impacted_modules', 0)} modules, "
            f"{stats.get('high_severity_count', 0)} high-severity impacts identified."
        )
        job.completed_at = time.time()
        job.output_excel_path = excel_path
        job.output_json_path = json_path
        job.output_word_path = word_path
        job.stats = {
            **stats,
            "elapsed_seconds": round(elapsed, 1),
            "overall_risk": impact_data.get("overall_risk", "Unknown"),
            "release_version": impact_data.get("release_version", params.get("oracle_release", "")),
            "executive_summary": impact_data.get("executive_summary", ""),
        }
        try:
            await asyncio.to_thread(kb.save_impact_analysis, impact_data, params, job.stats)
        except Exception as _kb_err:
            logger.warning(f"[Job {job_id[:8]}] KB save skipped: {_kb_err}")
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.info(
            f"[Job {job_id[:8]}] ✅ Impact analysis complete in {elapsed:.1f}s — "
            f"{stats.get('total_impacted_modules', 0)} modules"
        )

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = str(e)
        job.progress = 0
        job.message = f"Failed: {str(e)}"
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.exception(f"[Job {job_id[:8]}] ❌ Impact job failed: {e}")


# ─── Background: Video Analysis Job ──────────────────────────────────────────

async def run_video_job(job_id: str, file_path: str, params: dict, user_id: int = 0):
    job = JOB_STORE[job_id]
    start_time = time.time()
    try:
        _update_job(job, JobStatus.ANALYZING, 5, "Setting up AI client...")
        provider, api_key, model = _resolve_ai_config(params)

        client = await asyncio.to_thread(create_ai_client, provider, api_key)

        def progress_fn(stage: str, pct: int, message: str):
            status_map = {
                "extracting": JobStatus.PARSING,
                "analyzing": JobStatus.ANALYZING,
                "consolidating": JobStatus.GENERATING,
            }
            _update_job(job, status_map.get(stage, JobStatus.ANALYZING), pct, message)

        _update_job(job, JobStatus.PARSING, 10, "Extracting video frames...")
        test_case = await asyncio.to_thread(
            analyze_video, client, provider, model, file_path, params, progress_fn
        )

        _update_job(job, JobStatus.BUILDING, 85, "Building output files...")
        elapsed = time.time() - start_time

        excel_path, json_path = await asyncio.gather(
            asyncio.to_thread(build_video_excel, test_case, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_video_json, test_case, params, str(OUTPUT_DIR), elapsed),
        )

        steps_count = len(test_case.get("steps", []))
        job.status = JobStatus.COMPLETE
        job.progress = 100
        job.message = f"Complete! {steps_count} test steps extracted from video."
        job.completed_at = time.time()
        job.output_excel_path = excel_path
        job.output_json_path = json_path
        job.stats = {
            "steps_count": steps_count,
            "raw_steps_count": len(test_case.get("raw_steps", [])),
            "frames_analyzed": test_case.get("frames_analyzed", 0),
            "oracle_module": test_case.get("oracle_module", ""),
            "process_name": test_case.get("process_name", ""),
            "test_case_name": test_case.get("test_case_name", ""),
            "actual_result": test_case.get("actual_result_from_video", ""),
            "elapsed_seconds": round(elapsed, 1),
        }
        try:
            await asyncio.to_thread(kb.save_video_analysis, test_case, params, job.stats)
        except Exception as _kb_err:
            logger.warning(f"[Job {job_id[:8]}] Video KB save skipped: {_kb_err}")
        await _db.upsert_job(job, user_id)
        logger.info(f"[Job {job_id[:8]}] Video analysis complete in {elapsed:.1f}s — {steps_count} steps")

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = str(e)
        job.progress = 0
        job.message = f"Failed: {str(e)}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] Video job failed: {e}")
    finally:
        _cleanup_file(file_path)


async def run_batch_job(batch_id: str, file_entries: list, params: dict):
    """Process each file in a ZIP batch sequentially. file_entries: list of (filename, bytes)."""
    batch = BATCH_JOB_STORE[batch_id]

    for filename, file_bytes in file_entries:
        job_id = str(uuid.uuid4())
        safe_name = f"{job_id}_{Path(filename).name}"
        file_path = str(UPLOAD_DIR / safe_name)
        with open(file_path, "wb") as fh:
            fh.write(file_bytes)

        file_params = {**params, "original_filename": filename}
        sub_job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(file_params))
        JOB_STORE[job_id] = sub_job

        result = SubJobResult(filename=filename, job_id=job_id)
        batch.sub_jobs.append(result)

        try:
            await run_generation_job(job_id, file_path, file_params)
        except Exception as e:
            logger.warning(f"Batch sub-job {job_id[:8]} ({filename}) failed: {e}")

        result.status = str(sub_job.status)
        result.error = sub_job.error

    # Build ZIP of all Excel outputs
    zip_buffer = io.BytesIO()
    with _zipfile.ZipFile(zip_buffer, "w", _zipfile.ZIP_DEFLATED) as zzip:
        for sub in batch.sub_jobs:
            j = JOB_STORE.get(sub.job_id)
            if j and j.output_excel_path and os.path.exists(j.output_excel_path):
                zzip.write(j.output_excel_path, Path(j.output_excel_path).name)
            if j and j.output_json_path and os.path.exists(j.output_json_path):
                zzip.write(j.output_json_path, Path(j.output_json_path).name)

    zip_buffer.seek(0)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = str(OUTPUT_DIR / f"batch_{batch_id[:8]}_{timestamp}.zip")
    with open(zip_path, "wb") as fh:
        fh.write(zip_buffer.getvalue())

    succeeded = sum(1 for s in batch.sub_jobs if s.status == "complete")
    failed = len(batch.sub_jobs) - succeeded
    batch.output_zip_path = zip_path
    batch.completed_at = time.time()
    batch.status = "complete" if failed == 0 else ("failed" if succeeded == 0 else "partial")
    logger.info(f"Batch {batch_id[:8]} complete: {succeeded} succeeded, {failed} failed.")


# ─── Enterprise: cascade wrapper jobs ─────────────────────────────────────────

async def run_enterprise_generation_job(job_id: str, file_bytes: bytes, original_filename: str, params: dict, user_id: int = 0):
    """Enterprise test generation: tries providers in cascade order, falls back on API failure."""
    providers = get_enterprise_providers()
    if not providers:
        job = JOB_STORE[job_id]
        job.status = JobStatus.FAILED
        job.error = "No enterprise AI provider keys configured on the server."
        job.message = "Enterprise configuration error: no AI provider keys found."
        await _db.upsert_job(job, user_id)
        return

    for attempt, (provider, api_key, model) in enumerate(providers):
        job = JOB_STORE[job_id]
        # Reset job state for each attempt (except first)
        if attempt > 0:
            job.status = JobStatus.QUEUED
            job.error = None
            job.progress = 0
            job.message = f"Retrying with {provider}..."
            logger.info(f"[Enterprise {job_id[:8]}] Trying provider {attempt+1}/{len(providers)}: {provider}")

        # Write bytes to a fresh temp file for this attempt
        attempt_job_id = str(uuid.uuid4())
        safe_name = f"{attempt_job_id}_{Path(original_filename).name}"
        file_path = str(UPLOAD_DIR / safe_name)
        with open(file_path, "wb") as fh:
            fh.write(file_bytes)

        attempt_params = {
            **params,
            "provider": provider,
            "api_key": api_key,
            "model": model,
            "enterprise_provider": provider,
        }

        await run_generation_job(job_id, file_path, attempt_params, user_id)

        job = JOB_STORE.get(job_id)
        if not job:
            return
        if job.status == JobStatus.COMPLETE:
            logger.info(f"[Enterprise {job_id[:8]}] Success with provider: {provider}")
            return
        if job.error == "no_cases":
            logger.info(f"[Enterprise {job_id[:8]}] 0 cases from {provider} — not retrying")
            return
        # API failure — try next provider
        logger.warning(f"[Enterprise {job_id[:8]}] Provider {provider} failed (error={job.error!r}), trying next...")

    logger.error(f"[Enterprise {job_id[:8]}] All providers exhausted")


async def run_enterprise_impact_job(job_id: str, release_text: str, params: dict, user_id: int = 0):
    """Enterprise impact analysis: tries providers in cascade order."""
    providers = get_enterprise_providers()
    if not providers:
        job = JOB_STORE[job_id]
        job.status = JobStatus.FAILED
        job.error = "No enterprise AI provider keys configured."
        job.message = "Enterprise configuration error."
        await _db.upsert_job(job, user_id)
        return

    for attempt, (provider, api_key, model) in enumerate(providers):
        job = JOB_STORE[job_id]
        if attempt > 0:
            job.status = JobStatus.QUEUED
            job.error = None
            job.progress = 0
            job.message = f"Retrying with {provider}..."

        attempt_params = {**params, "provider": provider, "api_key": api_key, "model": model, "enterprise_provider": provider}
        await run_impact_job(job_id, release_text, attempt_params, user_id)

        job = JOB_STORE.get(job_id)
        if not job or job.status == JobStatus.COMPLETE:
            logger.info(f"[Enterprise {job_id[:8]}] Impact success with: {provider}")
            return
        logger.warning(f"[Enterprise {job_id[:8]}] Impact provider {provider} failed, trying next...")

    logger.error(f"[Enterprise {job_id[:8]}] All impact providers exhausted")


async def run_enterprise_video_job(job_id: str, file_bytes: bytes, original_filename: str, params: dict, user_id: int = 0):
    """Enterprise video analysis: tries vision-capable providers in cascade order."""
    providers = get_enterprise_providers(video=True)
    if not providers:
        job = JOB_STORE[job_id]
        job.status = JobStatus.FAILED
        job.error = "No enterprise vision provider keys configured."
        job.message = "Enterprise configuration error: no vision-capable AI keys found."
        await _db.upsert_job(job, user_id)
        return

    for attempt, (provider, api_key, model) in enumerate(providers):
        job = JOB_STORE[job_id]
        if attempt > 0:
            job.status = JobStatus.QUEUED
            job.error = None
            job.progress = 0
            job.message = f"Retrying with {provider}..."

        attempt_job_id = str(uuid.uuid4())
        safe_name = f"{attempt_job_id}_{Path(original_filename).name}"
        file_path = str(UPLOAD_DIR / safe_name)
        with open(file_path, "wb") as fh:
            fh.write(file_bytes)

        attempt_params = {**params, "provider": provider, "api_key": api_key, "model": model, "enterprise_provider": provider}
        await run_video_job(job_id, file_path, attempt_params, user_id)

        job = JOB_STORE.get(job_id)
        if not job or job.status == JobStatus.COMPLETE:
            logger.info(f"[Enterprise {job_id[:8]}] Video success with: {provider}")
            return
        logger.warning(f"[Enterprise {job_id[:8]}] Video provider {provider} failed, trying next...")

    logger.error(f"[Enterprise {job_id[:8]}] All video providers exhausted")


# ─── Periodic Cleanup ─────────────────────────────────────────────────────────

async def cleanup_old_jobs():
    """Remove jobs and output files older than JOB_EXPIRY_SECONDS."""
    while True:
        await asyncio.sleep(1800)  # every 30 minutes
        now = time.time()
        expired = [
            jid for jid, job in list(JOB_STORE.items())
            if now - job.created_at > JOB_EXPIRY_SECONDS
        ]
        for jid in expired:
            job = JOB_STORE.pop(jid, None)
            if job:
                for path in [job.output_excel_path, job.output_json_path, job.output_word_path]:
                    if path:
                        try:
                            os.remove(path)
                        except FileNotFoundError:
                            pass
                        except Exception as e:
                            logger.warning(f"Failed to delete output file {path}: {e}")
        if expired:
            logger.info(f"Cleaned up {len(expired)} expired jobs.")

        # Cleanup expired batch jobs
        batch_expired = [
            bid for bid, batch in list(BATCH_JOB_STORE.items())
            if now - batch.created_at > JOB_EXPIRY_SECONDS
        ]
        for bid in batch_expired:
            batch = BATCH_JOB_STORE.pop(bid, None)
            if batch and batch.output_zip_path:
                try:
                    os.remove(batch.output_zip_path)
                except FileNotFoundError:
                    pass
                except Exception as e:
                    logger.warning(f"Failed to delete batch zip {batch.output_zip_path}: {e}")

        if len(JOB_STORE) > MAX_JOB_STORE_SIZE:
            oldest = sorted(JOB_STORE.items(), key=lambda x: x[1].created_at)
            evict_count = len(JOB_STORE) - MAX_JOB_STORE_SIZE
            for jid, _ in oldest[:evict_count]:
                JOB_STORE.pop(jid, None)
            logger.info(f"Evicted {evict_count} jobs from store (size limit).")


# ─── FastAPI App ──────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    await _db.init_db()
    asyncio.create_task(cleanup_old_jobs())
    logger.info("Oracle Fusion AI Portal started.")
    kb.ensure_dirs()
    yield


app = FastAPI(
    title="Oracle Fusion AI Portal",
    description="AI-powered test case generation and release impact analysis for Oracle Fusion Cloud",
    version="1.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── Health ───────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "version": "1.3.0",
        "supported_providers": list(ALLOWED_PROVIDERS),
        "supported_formats": list(ALLOWED_EXTENSIONS),
    }


# ── Auth request models ───────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: str
    username: str
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

# ── Auth endpoints ─────────────────────────────────────────────────────────────

@app.post("/auth/register")
async def auth_register(req: RegisterRequest):
    if len(req.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    existing = await _db.get_user_by_email(req.email)
    if existing:
        raise HTTPException(409, "Email already registered")
    # bcrypt is CPU-bound — run off the event loop
    hashed = await asyncio.to_thread(hash_password, req.password)
    user = await _db.create_user(req.email, req.username, hashed)
    token = create_access_token(user["id"], user["email"])
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/auth/login")
async def auth_login(req: LoginRequest):
    user = await _db.get_user_by_email(req.email)
    # verify_password is CPU-bound — run off the event loop
    pw_ok = user and await asyncio.to_thread(verify_password, req.password, user["hashed_pw"])
    if not pw_ok:
        raise HTTPException(401, "Invalid email or password")
    await _db.update_last_login(user["id"])
    token = create_access_token(user["id"], user["email"])
    saved_keys = await _db.get_api_keys_for_user(user["id"])
    public_user = {"id": user["id"], "email": user["email"], "username": user["username"]}
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": public_user,
        "saved_keys": saved_keys,
    }


@app.get("/auth/me")
async def auth_me(current_user: dict = Depends(get_current_user)):
    saved_keys = await _db.get_api_keys_for_user(current_user["id"])
    return {
        "id":         current_user["id"],
        "email":      current_user["email"],
        "username":   current_user["username"],
        "saved_keys": saved_keys,
    }


@app.post("/auth/logout")
async def auth_logout():
    return {"message": "ok"}


# ─── Test Generation ──────────────────────────────────────────────────────────

@app.post("/upload")
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: str = Form(default="AUTO"),
    oracle_release: str = Form(default="AUTO"),
    module: str = Form(default="AUTO"),
    provider: str = Form(default="anthropic"),
    api_key: str = Form(...),
    model: str = Form(default=""),
    notify_webhook: str = Form(default=""),
    client_name: str = Form(default=""),
    project_context: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    if not api_key or not api_key.strip():
        raise HTTPException(status_code=422, detail="API key is required.")

    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")

    contents = await file.read()
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > MAX_FILE_SIZE_MB:
        raise HTTPException(
            status_code=413,
            detail=f"File too large ({size_mb:.1f}MB). Maximum allowed: {MAX_FILE_SIZE_MB}MB.",
        )
    if len(contents) == 0:
        raise HTTPException(status_code=422, detail="File is empty.")

    job_id = str(uuid.uuid4())
    safe_filename = f"{job_id}_{Path(file.filename).name}"
    file_path = str(UPLOAD_DIR / safe_filename)

    with open(file_path, "wb") as f:
        f.write(contents)

    webhook = notify_webhook.strip() or None
    if webhook:
        _validate_webhook_url(webhook)

    params = {
        "doc_type": doc_type,
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "original_filename": file.filename,
        "notify_webhook": webhook,
        "user_id": current_user["id"],
        "client_name": client_name.strip(),
        "project_context": project_context.strip(),
    }

    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    JOB_STORE[job_id] = job

    background_tasks.add_task(run_generation_job, job_id, file_path, params, current_user["id"])

    logger.info(
        f"[Job {job_id[:8]}] TEST_GEN — file={file.filename}, "
        f"module={module}, release={oracle_release}, provider={provider}"
    )

    return JSONResponse(
        status_code=202,
        content={"job_id": job_id, "status": "queued", "message": "File uploaded. Generation started."},
    )


# ─── Impact Analysis ──────────────────────────────────────────────────────────

@app.post("/impact/analyze")
async def analyze_impact(
    background_tasks: BackgroundTasks,
    provider: str = Form(default="anthropic"),
    api_key: str = Form(...),
    model: str = Form(default=""),
    oracle_release: str = Form(default="26A"),
    module: str = Form(default="All"),
    release_text: str = Form(default=""),
    file: Optional[list[UploadFile]] = File(default=None),
    notify_webhook: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if not api_key or not api_key.strip():
        raise HTTPException(status_code=422, detail="API key is required.")

    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")

    # Get release notes text — either from pasted text or uploaded file(s)
    text_content = release_text.strip()

    upload_files = file if isinstance(file, list) else ([file] if file else [])
    upload_files = [f for f in upload_files if f and f.filename]

    if upload_files:
        parsed_texts = []
        for uploaded in upload_files:
            ext = Path(uploaded.filename).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(status_code=422, detail=f"Unsupported file type '{ext}'.")
            contents = await uploaded.read()
            size_mb = len(contents) / (1024 * 1024)
            if size_mb > MAX_FILE_SIZE_MB:
                raise HTTPException(status_code=413, detail=f"File too large ({size_mb:.1f}MB).")

            job_id_temp = str(uuid.uuid4())
            safe_filename = f"{job_id_temp}_{Path(uploaded.filename).name}"
            file_path = str(UPLOAD_DIR / safe_filename)
            with open(file_path, "wb") as fh:
                fh.write(contents)
            try:
                parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
            finally:
                if os.path.exists(file_path):
                    os.remove(file_path)

        if parsed_texts:
            text_content = "\n\n".join(parsed_texts)

    # text_content may be empty — analyzer handles this by using AI's built-in release knowledge

    job_id = str(uuid.uuid4())
    params = {
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "notify_webhook": notify_webhook.strip() or None,
        "user_id": current_user["id"],
    }

    job = Job(job_id=job_id, job_type=JobType.IMPACT_ANALYSIS, params=_safe_params(params))
    JOB_STORE[job_id] = job

    background_tasks.add_task(run_impact_job, job_id, text_content, params, current_user["id"])

    logger.info(
        f"[Job {job_id[:8]}] IMPACT — release={oracle_release}, module={module}, "
        f"provider={provider}, text_len={len(text_content)}"
    )

    return JSONResponse(
        status_code=202,
        content={"job_id": job_id, "status": "queued", "message": "Impact analysis started."},
    )


# ─── Video Test Capture ───────────────────────────────────────────────────────

@app.post("/video/upload")
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    provider: str = Form(default="anthropic"),
    api_key: str = Form(...),
    model: str = Form(default=""),
    frame_interval: float = Form(default=2.0),
    max_frames: int = Form(default=60),
    current_user: dict = Depends(get_current_user),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in VIDEO_ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=422, detail=f"Unsupported video format '{ext}'. Allowed: {', '.join(VIDEO_ALLOWED_EXTENSIONS)}")

    if not api_key or not api_key.strip():
        raise HTTPException(status_code=422, detail="API key is required.")

    if provider.lower() not in {"anthropic", "openai", "openrouter", "gemini"}:
        raise HTTPException(status_code=422, detail="Video analysis requires Anthropic, OpenAI, OpenRouter, or Google Gemini. Groq and OCI do not support vision.")

    contents = await file.read()
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > VIDEO_MAX_FILE_SIZE_MB:
        raise HTTPException(status_code=413, detail=f"File too large ({size_mb:.0f}MB). Maximum: {VIDEO_MAX_FILE_SIZE_MB}MB.")
    if len(contents) == 0:
        raise HTTPException(status_code=422, detail="File is empty.")

    job_id = str(uuid.uuid4())
    safe_filename = f"{job_id}_{Path(file.filename).name}"
    file_path = str(UPLOAD_DIR / safe_filename)
    with open(file_path, "wb") as fh:
        fh.write(contents)

    params = {
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "frame_interval": frame_interval,
        "max_frames": max_frames,
        "filename": file.filename,
        "user_id": current_user["id"],
    }

    job = Job(job_id=job_id, job_type=JobType.VIDEO_ANALYSIS, params=_safe_params(params))
    JOB_STORE[job_id] = job
    background_tasks.add_task(run_video_job, job_id, file_path, params, current_user["id"])

    logger.info(f"[Job {job_id[:8]}] VIDEO — file={file.filename}, provider={provider}, size={size_mb:.1f}MB")

    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Video uploaded. Analysis started."})


# ─── Enterprise Endpoints ─────────────────────────────────────────────────────

@app.get("/enterprise/status")
async def enterprise_status(current_user: dict = Depends(get_current_user)):
    """Return which enterprise AI providers are available on the server."""
    providers = get_available_provider_names()
    video_providers = get_available_provider_names(video=True)
    return {
        "available": len(providers) > 0,
        "providers": providers,
        "video_providers": video_providers,
        "primary": providers[0] if providers else None,
    }


@app.post("/enterprise/generate")
async def enterprise_generate(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: str = Form(default="AUTO"),
    oracle_release: str = Form(default="AUTO"),
    module: str = Form(default="AUTO"),
    client_name: str = Form(default=""),
    project_context: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(422, f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}")

    contents = await file.read()
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > MAX_FILE_SIZE_MB:
        raise HTTPException(413, f"File too large ({size_mb:.1f}MB). Maximum: {MAX_FILE_SIZE_MB}MB.")
    if len(contents) == 0:
        raise HTTPException(422, "File is empty.")

    job_id = str(uuid.uuid4())
    params = {
        "doc_type": doc_type,
        "oracle_release": oracle_release,
        "module": module,
        "client_name": client_name.strip(),
        "project_context": project_context.strip(),
        "original_filename": file.filename,
        "user_id": current_user["id"],
        "enterprise": True,
    }

    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=params)
    JOB_STORE[job_id] = job

    background_tasks.add_task(
        run_enterprise_generation_job, job_id, contents, file.filename, params, current_user["id"]
    )

    logger.info(f"[Enterprise {job_id[:8]}] TEST_GEN started — file={file.filename}, module={module}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Enterprise generation started."})


@app.post("/enterprise/impact")
async def enterprise_impact(
    background_tasks: BackgroundTasks,
    oracle_release: str = Form(default="26A"),
    module: str = Form(default="All"),
    release_text: str = Form(default=""),
    file: Optional[list[UploadFile]] = File(default=None),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")

    text_content = release_text.strip()

    upload_files = file if isinstance(file, list) else ([file] if file else [])
    upload_files = [f for f in upload_files if f and f.filename]

    if upload_files:
        parsed_texts = []
        for uploaded in upload_files:
            ext = Path(uploaded.filename).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(422, f"Unsupported file type '{ext}'.")
            contents = await uploaded.read()
            size_mb = len(contents) / (1024 * 1024)
            if size_mb > MAX_FILE_SIZE_MB:
                raise HTTPException(413, f"File too large ({size_mb:.1f}MB).")
            job_id_temp = str(uuid.uuid4())
            safe_filename = f"{job_id_temp}_{Path(uploaded.filename).name}"
            file_path = str(UPLOAD_DIR / safe_filename)
            with open(file_path, "wb") as fh:
                fh.write(contents)
            try:
                parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
            finally:
                if os.path.exists(file_path):
                    os.remove(file_path)
        if parsed_texts:
            text_content = "\n\n".join(parsed_texts)

    job_id = str(uuid.uuid4())
    params = {
        "oracle_release": oracle_release,
        "module": module,
        "user_id": current_user["id"],
        "enterprise": True,
    }

    job = Job(job_id=job_id, job_type=JobType.IMPACT_ANALYSIS, params=params)
    JOB_STORE[job_id] = job

    background_tasks.add_task(run_enterprise_impact_job, job_id, text_content, params, current_user["id"])

    logger.info(f"[Enterprise {job_id[:8]}] IMPACT started — release={oracle_release}, module={module}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Enterprise impact analysis started."})


@app.post("/enterprise/video")
async def enterprise_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    frame_interval: float = Form(default=2.0),
    max_frames: int = Form(default=60),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available(video=True):
        raise HTTPException(503, "No enterprise vision AI providers configured on this server.")

    ext = Path(file.filename).suffix.lower()
    if ext not in VIDEO_ALLOWED_EXTENSIONS:
        raise HTTPException(422, f"Unsupported video format '{ext}'. Allowed: {', '.join(VIDEO_ALLOWED_EXTENSIONS)}")

    contents = await file.read()
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > VIDEO_MAX_FILE_SIZE_MB:
        raise HTTPException(413, f"File too large ({size_mb:.0f}MB). Maximum: {VIDEO_MAX_FILE_SIZE_MB}MB.")
    if len(contents) == 0:
        raise HTTPException(422, "File is empty.")

    job_id = str(uuid.uuid4())
    params = {
        "frame_interval": frame_interval,
        "max_frames": max_frames,
        "filename": file.filename,
        "user_id": current_user["id"],
        "enterprise": True,
    }

    job = Job(job_id=job_id, job_type=JobType.VIDEO_ANALYSIS, params=params)
    JOB_STORE[job_id] = job

    background_tasks.add_task(run_enterprise_video_job, job_id, contents, file.filename, params, current_user["id"])

    logger.info(f"[Enterprise {job_id[:8]}] VIDEO started — file={file.filename}, size={size_mb:.1f}MB")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Enterprise video analysis started."})


# ─── Status & Download (shared) ───────────────────────────────────────────────

@app.get("/status/{job_id}")
async def get_status(job_id: str, current_user: dict = Depends(get_current_user)):
    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")

    elapsed = round(time.time() - job.created_at, 1)

    return {
        "job_id": job_id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": job.error,
        "elapsed_seconds": elapsed,
        "stats": job.stats if job.status == JobStatus.COMPLETE else {},
    }


@app.delete("/jobs/{job_id}")
async def cancel_job(job_id: str, current_user: dict = Depends(get_current_user)):
    """Cancel a queued or in-progress job."""
    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status in (JobStatus.COMPLETE, JobStatus.FAILED):
        return JSONResponse({"cancelled": False, "reason": "Job already finished."})
    job.status = JobStatus.FAILED
    job.error = "Cancelled by user."
    job.message = "Cancelled by user."
    logger.info(f"[Job {job_id[:8]}] Cancelled by user {current_user.get('email', '?')}")
    return JSONResponse({"cancelled": True})


@app.get("/download/{job_id}")
async def download_file(job_id: str, format: str = "excel", current_user: dict = Depends(get_current_user)):
    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != JobStatus.COMPLETE:
        raise HTTPException(status_code=400, detail=f"Job is not complete (status: {job.status}).")

    if format == "excel":
        path = job.output_excel_path
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif format == "json":
        path = job.output_json_path
        media_type = "application/json"
    elif format == "word":
        path = job.output_word_path
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        raise HTTPException(status_code=400, detail="format must be 'excel', 'json', or 'word'.")

    if not path or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Output file not found. It may have expired.")

    filename = Path(path).name
    return FileResponse(
        path=path,
        media_type=media_type,
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── Job History ──────────────────────────────────────────────────────────────

@app.get("/history")
async def get_history(
    current_user: dict = Depends(get_current_user),
    limit: int = 50,
    offset: int = 0,
):
    """Return paginated job history for the authenticated user (api_key redacted).
    Merges live in-memory jobs with persisted DB history (deduped by job_id).
    """
    user_id = current_user["id"]

    # Build map of in-memory jobs for this user
    live_jobs = {
        job.job_id: {
            "job_id": job.job_id,
            "job_type": job.job_type,
            "status": job.status,
            "progress": job.progress,
            "message": job.message,
            "created_at": job.created_at,
            "completed_at": job.completed_at,
            "elapsed_seconds": round((job.completed_at or time.time()) - job.created_at, 1),
            "stats": job.stats,
            "params": job.params,
            "has_excel": bool(job.output_excel_path and os.path.exists(job.output_excel_path)),
            "has_json":  bool(job.output_json_path  and os.path.exists(job.output_json_path)),
            "has_word":  bool(job.output_word_path  and os.path.exists(job.output_word_path)),
        }
        for job in JOB_STORE.values()
        if job.params.get("user_id") == user_id
    }

    # Merge with DB history (DB records don't overwrite live in-memory entries)
    try:
        db_jobs = await _db.get_history_for_user(user_id, limit=200)
        for rec in db_jobs:
            if rec["job_id"] not in live_jobs:
                live_jobs[rec["job_id"]] = rec
    except Exception as _db_err:
        logger.warning(f"DB history fetch failed for user {user_id}: {_db_err}")

    all_jobs = sorted(live_jobs.values(), key=lambda j: j.get("created_at", 0), reverse=True)
    page = all_jobs[offset: offset + limit]
    return {"jobs": page, "total": len(all_jobs), "limit": limit, "offset": offset}


# ─── Agent API ────────────────────────────────────────────────────────────────

@app.get("/agent/activity")
async def agent_all_activity(
    current_user: dict = Depends(get_current_user),
    limit: int = 200,
    job_type: str = "",
):
    """
    Return ALL users' activity across every job type (test_generation, impact_analysis,
    video_analysis) plus KB upload events. Used exclusively by the Oracle Autonomous Agent
    to learn from the entire team's portal usage.
    """
    # Pull completed jobs from DB across all users
    try:
        db_jobs = await _db.get_all_activity(limit=limit, job_type=job_type)
    except Exception as e:
        logger.warning("agent_all_activity DB fetch failed: %s", e)
        db_jobs = []

    # Overlay with live in-memory jobs not yet persisted (all users)
    live_map = {}
    for job in JOB_STORE.values():
        if job_type and job.job_type.value != job_type:
            continue
        live_map[job.job_id] = {
            "job_id":          job.job_id,
            "job_type":        job.job_type.value if hasattr(job.job_type, "value") else str(job.job_type),
            "status":          job.status.value if hasattr(job.status, "value") else str(job.status),
            "progress":        job.progress,
            "message":         job.message,
            "created_at":      job.created_at,
            "completed_at":    job.completed_at,
            "elapsed_seconds": round((job.completed_at or time.time()) - job.created_at, 1),
            "stats":           job.stats,
            "params":          job.params,
            "user_email":      "live",
            "user_name":       "live",
            "has_excel": bool(job.output_excel_path and os.path.exists(job.output_excel_path)),
            "has_json":  bool(job.output_json_path  and os.path.exists(job.output_json_path)),
            "has_word":  bool(job.output_word_path  and os.path.exists(job.output_word_path)),
        }

    # Merge: DB records keyed by job_id, live overrides
    merged = {r["job_id"]: r for r in db_jobs}
    merged.update(live_map)

    # KB upload events (all entries across all types)
    kb_entries = kb.list_entries()
    kb_events = [
        {
            "job_id":        e.get("id", ""),
            "job_type":      "kb_upload",
            "status":        "complete",
            "progress":      100,
            "message":       f"KB entry: {e.get('type','?')} — {e.get('meta', {}).get('module', '')}",
            "created_at":    e.get("created_at", 0),
            "completed_at":  e.get("created_at", 0),
            "elapsed_seconds": 0,
            "stats":         e.get("summary", {}),
            "params":        {"module": e.get("meta", {}).get("module", ""), "kb_type": e.get("type", "")},
            "user_email":    "portal",
            "user_name":     "portal",
            "has_excel": False,
            "has_json":  True,
            "has_word":  False,
        }
        for e in kb_entries
    ]

    all_activity = sorted(
        list(merged.values()) + kb_events,
        key=lambda x: x.get("created_at", 0),
        reverse=True,
    )[:limit]

    # Summary counts by type
    type_counts: dict = {}
    for a in all_activity:
        t = a.get("job_type", "unknown")
        type_counts[t] = type_counts.get(t, 0) + 1

    return {
        "activity": all_activity,
        "total": len(all_activity),
        "by_type": type_counts,
    }


# ─── Knowledge Base API ───────────────────────────────────────────────────────

@app.get("/kb/stats")
async def kb_get_stats(current_user: dict = Depends(get_current_user)):
    return JSONResponse(kb.get_stats())

@app.get("/kb/entries")
async def kb_list(entry_type: Optional[str] = None, module: Optional[str] = None, release: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    entries = kb.list_entries(entry_type)
    if module:
        entries = [e for e in entries if (e.get("meta") or {}).get("module", "").lower() == module.lower()]
    if release:
        entries = [e for e in entries if (e.get("meta") or {}).get("oracle_release", "").lower() == release.lower()]
    return JSONResponse({"entries": entries, "total": len(entries)})

@app.delete("/kb/entries/{kb_id}")
async def kb_delete(kb_id: str, current_user: dict = Depends(get_current_user)):
    if await asyncio.to_thread(kb.delete_entry, kb_id):
        return JSONResponse({"deleted": True})
    raise HTTPException(status_code=404, detail="KB entry not found")

@app.post("/kb/upload")
async def kb_upload(
    file: UploadFile = File(...),
    entry_type: str = Form(...),
    module: str = Form(default="All"),
    current_user: dict = Depends(get_current_user),
):
    VALID_TYPES = ("test_generation", "impact_analysis", "test_cases", "business_process")
    if entry_type not in VALID_TYPES:
        raise HTTPException(status_code=422, detail=f"entry_type must be one of: {', '.join(VALID_TYPES)}")

    ext = Path(file.filename).suffix.lower()
    contents = await file.read()

    # ── JSON: existing import path ─────────────────────────────────────────
    if ext == ".json" and entry_type in ("test_generation", "impact_analysis"):
        try:
            kb_id = await asyncio.to_thread(kb.import_from_json, contents, entry_type)
            return JSONResponse({"kb_id": kb_id, "message": "Entry added to Knowledge Base."})
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Import failed: {e}")

    # ── Excel / CSV: parse as test cases ──────────────────────────────────
    if ext in (".xlsx", ".xls", ".csv") or entry_type == "test_cases":
        try:
            test_cases, keywords = await asyncio.to_thread(_parse_excel_test_cases, contents, ext, file.filename)
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Could not parse file: {e}")
        kb_id = await asyncio.to_thread(
            kb.save_training_upload, "test_cases", module, file.filename, test_cases, "", keywords
        )
        return JSONResponse({
            "kb_id": kb_id,
            "message": f"Imported {len(test_cases)} test cases into Knowledge Base.",
            "test_case_count": len(test_cases),
        })

    # ── PDF / DOCX / TXT: parse as business process context ───────────────
    if ext in (".pdf", ".docx", ".doc", ".txt") or entry_type == "business_process":
        try:
            import tempfile, os as _os
            suffix = ext if ext else ".pdf"
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(contents)
                tmp_path = tmp.name
            parsed = await asyncio.to_thread(parse_document, tmp_path, "AUTO")
            _os.unlink(tmp_path)
            process_text = parsed.raw_text
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Could not parse document: {e}")

        # Extract keywords from text
        keywords = list({w.lower() for w in process_text.split() if len(w) > 5})[:30]
        kb_id = await asyncio.to_thread(
            kb.save_training_upload, "business_process", module, file.filename, [], process_text, keywords
        )
        return JSONResponse({
            "kb_id": kb_id,
            "message": f"Business process document added to Knowledge Base ({len(process_text)} chars).",
        })

    raise HTTPException(status_code=422, detail=f"Unsupported file type '{ext}' for entry type '{entry_type}'.")


def _parse_excel_test_cases(contents: bytes, ext: str, filename: str) -> tuple:
    """Parse Excel/CSV into test case dicts. Handles both:
    - Step-per-row format (same as generated output): columns TC ID, Step No., Action, …
    - Flat format (one row per TC): columns TC ID, Test Case Name, Steps (text), …
    Returns (test_cases, keywords).
    """
    import io

    rows = []
    sheet_name = None
    if ext == ".csv":
        import csv
        reader = csv.DictReader(io.StringIO(contents.decode("utf-8", errors="replace")))
        rows = list(reader)
    else:
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(contents), read_only=True, data_only=True)
            # Prefer "Test Cases" sheet if it exists (matches generated output)
            ws = wb["Test Cases"] if "Test Cases" in wb.sheetnames else wb.active
            sheet_name = ws.title
            headers = None
            for row in ws.iter_rows(values_only=True):
                if headers is None:
                    headers = [str(c).strip() if c else "" for c in row]
                else:
                    rows.append(dict(zip(headers, [str(c).strip() if c is not None else "" for c in row])))
        except ImportError:
            raise ImportError("openpyxl not installed. Run: pip install openpyxl")

    if not rows:
        return [], []

    # Detect format by checking headers
    header_keys = {k.lower().strip() for k in rows[0].keys()}
    is_step_format = "step no." in header_keys or "action" in header_keys or "navigation path" in header_keys

    keywords = set()

    if is_step_format:
        # ── Step-per-row format (same as generated Excel output) ──────────────
        # Group rows by TC ID — blank TC ID means continuation of previous TC
        tc_map: dict = {}
        tc_order: list = []
        current_tc_id = None

        for row in rows:
            if not any(str(v).strip() for v in row.values()):
                continue
            raw_id = str(row.get("TC ID", row.get("tc id", ""))).strip()
            if raw_id:
                current_tc_id = raw_id
            if not current_tc_id:
                continue

            if current_tc_id not in tc_map:
                tc_order.append(current_tc_id)
                tc_map[current_tc_id] = {
                    "tc_id":         current_tc_id,
                    "tc_name":       str(row.get("Test Case Name", row.get("tc name", ""))).strip(),
                    "module":        str(row.get("Module", row.get("module", ""))).strip(),
                    "pillar":        str(row.get("Pillar", row.get("pillar", "Functional"))).strip() or "Functional",
                    "test_type":     str(row.get("Test Type", row.get("type", "Positive"))).strip() or "Positive",
                    "priority":      str(row.get("Priority", row.get("priority", "P2"))).strip() or "P2",
                    "preconditions": str(row.get("Preconditions", row.get("preconditions", ""))).strip(),
                    "steps":         [],
                    "actual_result": "",
                    "status":        "Not Executed",
                    "source_file":   filename,
                }

            action    = str(row.get("Action", row.get("action", ""))).strip()
            nav_path  = str(row.get("Navigation Path", row.get("navigation path", ""))).strip()
            ui_elem   = str(row.get("UI Element", row.get("ui element", ""))).strip()
            test_data = str(row.get("Test Data", row.get("test data", ""))).strip()
            exp_res   = str(row.get("Expected Result", row.get("expected result", ""))).strip()
            step_no   = str(row.get("Step No.", row.get("step no", len(tc_map[current_tc_id]["steps"]) + 1))).strip()

            if action:
                tc_map[current_tc_id]["steps"].append({
                    "step_no":        step_no,
                    "action":         action,
                    "navigation_path": nav_path,
                    "ui_element":     ui_elem,
                    "test_data_value": test_data,
                    "expected_result": exp_res,
                })

            # Keywords
            for field in ("tc_name", "module"):
                for word in tc_map[current_tc_id].get(field, "").lower().split():
                    if len(word) > 4:
                        keywords.add(word)

        test_cases = [tc_map[tid] for tid in tc_order]
        for i, tc in enumerate(test_cases):
            tc["s_no"] = i + 1

    else:
        # ── Flat format (one row per test case) ───────────────────────────────
        COL_MAP = {
            "tc id": "tc_id", "test case id": "tc_id", "id": "tc_id",
            "tc name": "tc_name", "test case name": "tc_name", "name": "tc_name", "title": "tc_name",
            "test type": "test_type", "type": "test_type", "category": "test_type",
            "priority": "priority",
            "module": "module", "pillar": "module",
            "sub module": "sub_module", "sub-module": "sub_module",
            "preconditions": "preconditions", "pre-conditions": "preconditions",
            "test steps": "steps_text", "steps": "steps_text", "procedure": "steps_text",
            "expected result": "expected_result", "expected": "expected_result",
            "test data": "test_data_raw",
            "description": "description",
        }
        test_cases = []
        for i, row in enumerate(rows):
            if not any(str(v).strip() for v in row.values()):
                continue
            tc = {}
            for col, val in row.items():
                canonical = COL_MAP.get(col.lower().strip(), col.lower().replace(" ", "_"))
                tc[canonical] = str(val).strip() if val is not None else ""
            tc.setdefault("tc_id", f"TC-{i+1:03d}")
            tc.setdefault("tc_name", tc.get("description", f"Test Case {i+1}"))
            tc.setdefault("test_type", "Positive")
            tc.setdefault("priority", "P2")
            tc.setdefault("status", "Not Executed")
            tc.setdefault("actual_result", "")
            tc["s_no"] = i + 1
            tc["source_file"] = filename
            # Convert flat steps text into step objects
            steps_text = tc.pop("steps_text", "")
            if steps_text:
                tc["steps"] = [{"step_no": j+1, "action": s.strip(), "expected_result": tc.get("expected_result", "")}
                               for j, s in enumerate(steps_text.split("\n")) if s.strip()]
            for field in ("module", "tc_name"):
                for word in tc.get(field, "").lower().split():
                    if len(word) > 4:
                        keywords.add(word)
            test_cases.append(tc)

    return test_cases, list(keywords)[:40]


@app.get("/kb/template")
async def kb_download_template(current_user: dict = Depends(get_current_user)):
    """Download a blank Excel template that matches the generated test case format."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from fastapi.responses import StreamingResponse

    wb = Workbook()
    red_fill  = PatternFill("solid", fgColor="C50034")
    blue_fill = PatternFill("solid", fgColor="1E3C78")
    gray_fill = PatternFill("solid", fgColor="F5F5F5")
    pink_fill = PatternFill("solid", fgColor="FFE8EE")
    thin = Border(
        left=Side(style="thin", color="CCCCCC"), right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),  bottom=Side(style="thin", color="CCCCCC"),
    )

    def hdr(cell, fill=red_fill):
        cell.fill = fill
        cell.font = Font(bold=True, size=9, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin

    def dat(cell, value="", fill=None):
        cell.value = value
        if fill: cell.fill = fill
        cell.font = Font(size=9)
        cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        cell.border = thin

    # ── Sheet 1: Test Cases (step-per-row — matches generated output) ─────────
    ws = wb.active
    ws.title = "Test Cases"
    ws.freeze_panes = "A2"

    headers = [
        "TC ID", "Scenario ID", "Pillar", "Req. ID", "Test Case Name", "Module",
        "Test Type", "Priority", "Preconditions",
        "Step No.", "Action", "Navigation Path", "UI Element",
        "Test Data", "Expected Result", "Actual Result", "Pass / Fail",
        "Executed By", "Execution Date", "Comments",
    ]
    widths = [14, 13, 16, 12, 35, 16, 13, 10, 40, 8, 50, 45, 28, 28, 45, 25, 12, 18, 16, 25]
    for col_idx, (header, width) in enumerate(zip(headers, widths), 1):
        hdr(ws.cell(row=1, column=col_idx, value=header))
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[1].height = 28

    # Sample rows — same structure as generated output
    # Columns: TC ID, Scenario ID, Pillar, Req. ID, TC Name, Module, Test Type, Priority, Preconditions,
    #          Step No., Action, Nav Path, UI Element, Test Data, Expected Result, Actual Result, Pass/Fail, Executed By, Exec Date, Comments
    samples = [
        ("TC-001","TS-001","Functional","FR-001","Procurement - PO - Create Standard PO - Positive","Procurement","Positive","P1",
         "Logged in as Procurement Manager; Supplier ACME Corp exists with status Active; Approval rules configured",
         "1","Log in to Oracle Fusion Cloud as Procurement Manager at https://[instance].fa.oraclecloud.com. Enter username and password, click Sign In.",
         "Oracle Fusion Login Page","Sign In button","Username: proc.manager@company.com",
         "Oracle Fusion homepage loads. Navigator icon visible in top-left.","","","","",""),
        ("","","","","","","","","",
         "2","Click the Navigator icon (grid/hamburger icon) in the top-left corner of the homepage.",
         "","Navigator icon","",
         "Navigator panel slides open showing all modules.","","","","",""),
        ("","","","","","","","","",
         "3","Click 'Procurement' in the Navigator panel, then click 'Purchase Orders'.",
         "Navigator > Procurement > Purchase Orders","Purchase Orders link","",
         "Manage Orders page opens with task panel visible on the right side.","","","","",""),
        ("","","","","","","","","",
         "4","Click 'Create Order' from the Tasks panel on the right side of the page.",
         "Navigator > Procurement > Purchase Orders > Tasks > Create Order","Create Order task link","",
         "Create Order: Purchase Order page opens.","","","","",""),
        ("","","","","","","","","",
         "5","Click the 'Supplier' field and enter 'ACME'. Select 'ACME Supplies Corp' from the results.",
         "Create Order > Header > Supplier","Supplier field","Supplier: ACME Supplies Corp",
         "Supplier field shows 'ACME Supplies Corp'. Payment terms auto-populate as Net 30.","","","","",""),
        ("","","","","","","","","",
         "6","Click 'Add Row' in the Lines section. Enter 'IT-LAPTOP-001' in the Item field on Line 1.",
         "Create Order > Lines","Add Row button / Item field","Item: IT-LAPTOP-001",
         "Item description 'Office Laptop 16GB RAM' auto-populates.","","","","",""),
        ("","","","","","","","","",
         "7","Enter '5' in Quantity and '1200.00' in Unit Price on Line 1.",
         "Create Order > Lines > Line 1","Quantity / Unit Price fields","Quantity: 5 | Unit Price: 1200.00",
         "Line amount shows USD 6,000.00 automatically.","","","","",""),
        ("","","","","","","","","",
         "8","Click 'Save and Close' in the top-right action bar.",
         "Create Order > Action bar","Save and Close button","",
         "Confirmation: 'Order PO-2026-XXXXX has been saved.' Status: Open. PO visible in Manage Orders list.","","","","",""),
    ]
    for row_idx, sample in enumerate(samples, 2):
        fill = pink_fill if row_idx % 2 == 0 else gray_fill
        for col_idx, val in enumerate(sample, 1):
            dat(ws.cell(row=row_idx, column=col_idx), value=val, fill=fill)
        ws.row_dimensions[row_idx].height = 45

    # ── Sheet 2: Instructions ─────────────────────────────────────────────────
    ws2 = wb.create_sheet("Instructions")
    instructions = [
        ("Oracle Fusion Cloud — Test Case Training Template", True, "C50034", 14),
        ("", False, "000000", 9),
        ("PURPOSE", True, "1E3C78", 11),
        ("Upload this file to the Knowledge Base to train the AI model for test case generation.", False, "000000", 9),
        ("The AI will learn your preferred test case format, granularity, and Oracle navigation style.", False, "000000", 9),
        ("", False, "000000", 9),
        ("FORMAT RULES (Test Cases sheet)", True, "1E3C78", 11),
        ("• ONE ROW PER STEP — each test step gets its own row (same format as generated output)", False, "000000", 9),
        ("• Column order: TC ID | Scenario ID | Pillar | Req. ID | Test Case Name | Module | Test Type | Priority | Preconditions | Step No. | Action | Navigation Path | UI Element | Test Data | Expected Result | Actual Result | Pass/Fail | Executed By | Execution Date | Comments", False, "000000", 9),
        ("• TC ID — fill only on the first step row of each test case. Leave blank for continuation rows.", False, "000000", 9),
        ("• Pillar — Functional / Integration / Security / Performance (fill on first row only)", False, "000000", 9),
        ("• Module — e.g. Procurement, Finance, HCM, SCM, Projects, Manufacturing", False, "000000", 9),
        ("• Test Type — Positive / Negative / Boundary / Security", False, "000000", 9),
        ("• Priority — P1 / P2 / P3", False, "000000", 9),
        ("• Navigation Path — full Oracle path e.g. Navigator > Procurement > Purchase Orders > Create Order", False, "000000", 9),
        ("• Action — granular UI action e.g. 'Click the Supplier field and enter ACME Supplies Corp'", False, "000000", 9),
        ("• Test Data — specific values e.g. 'Supplier: ACME Supplies Corp | Quantity: 5 | Unit Price: 1200.00'", False, "000000", 9),
        ("• Expected Result — exact Oracle screen/message/status e.g. 'Order PO-2026-00123 saved. Status: Open'", False, "000000", 9),
        ("", False, "000000", 9),
        ("TIPS FOR BEST AI TRAINING", True, "1E3C78", 11),
        ("• Include at least 5-10 test cases per module for meaningful improvement", False, "000000", 9),
        ("• Mix Positive, Negative, and Boundary test types", False, "000000", 9),
        ("• Use your real Oracle instance navigation paths", False, "000000", 9),
        ("• The more specific your test data values, the better the AI learns", False, "000000", 9),
        ("• You can directly re-upload any generated Excel output from this portal", False, "000000", 9),
    ]
    for row_idx, (text, bold, color_hex, size) in enumerate(instructions, 1):
        c = ws2.cell(row=row_idx, column=1, value=text)
        c.font = Font(bold=bold, size=size, color=color_hex)
        c.alignment = Alignment(wrap_text=True)
        ws2.row_dimensions[row_idx].height = 18 if size <= 9 else 24
    ws2.column_dimensions["A"].width = 100

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=TestCase_Training_Template.xlsx"},
    )


# ─── Batch Processing ─────────────────────────────────────────────────────────

BATCH_MAX_FILES = 20
BATCH_MAX_SIZE_MB = 500

@app.post("/batch/upload")
async def batch_upload(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: str = Form(default="AUTO"),
    oracle_release: str = Form(default="AUTO"),
    module: str = Form(default="AUTO"),
    provider: str = Form(default="anthropic"),
    api_key: str = Form(...),
    model: str = Form(default=""),
    notify_webhook: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=422, detail="Only .zip files are accepted for batch upload.")
    if not api_key or not api_key.strip():
        raise HTTPException(status_code=422, detail="API key is required.")
    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")

    contents = await file.read()
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > BATCH_MAX_SIZE_MB:
        raise HTTPException(status_code=413, detail=f"ZIP too large ({size_mb:.0f}MB). Max: {BATCH_MAX_SIZE_MB}MB.")
    if len(contents) == 0:
        raise HTTPException(status_code=422, detail="File is empty.")

    try:
        zf = _zipfile.ZipFile(io.BytesIO(contents))
    except _zipfile.BadZipFile:
        raise HTTPException(status_code=422, detail="File is not a valid ZIP archive.")

    # Find supported documents
    members = [
        m for m in zf.namelist()
        if Path(m).suffix.lower() in ALLOWED_EXTENSIONS
        and not m.startswith("__MACOSX")
        and not Path(m).name.startswith(".")
    ]
    if not members:
        raise HTTPException(status_code=422, detail=f"No supported documents found in ZIP. Allowed: {', '.join(ALLOWED_EXTENSIONS)}")
    if len(members) > BATCH_MAX_FILES:
        members = members[:BATCH_MAX_FILES]
        logger.warning(f"Batch ZIP truncated to {BATCH_MAX_FILES} files.")

    # Extract to memory
    file_entries = []
    for member_name in members:
        try:
            file_bytes = zf.read(member_name)
            filename = Path(member_name).name
            file_entries.append((filename, file_bytes))
        except Exception as e:
            logger.warning(f"Could not read {member_name} from ZIP: {e}")
    zf.close()

    if not file_entries:
        raise HTTPException(status_code=422, detail="Could not read any files from ZIP.")

    batch_id = str(uuid.uuid4())
    params = {
        "doc_type": doc_type,
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "notify_webhook": notify_webhook.strip() or None,
    }

    batch = BatchJob(batch_id=batch_id, params=_safe_params(params))
    BATCH_JOB_STORE[batch_id] = batch
    background_tasks.add_task(run_batch_job, batch_id, file_entries, params)

    logger.info(f"Batch {batch_id[:8]} started: {len(file_entries)} files, provider={provider}")

    return JSONResponse(
        status_code=202,
        content={
            "batch_id": batch_id,
            "file_count": len(file_entries),
            "filenames": [fe[0] for fe in file_entries],
            "status": "processing",
            "message": f"Batch started. Processing {len(file_entries)} files.",
        }
    )


@app.get("/batch/status/{batch_id}")
async def get_batch_status(batch_id: str, current_user: dict = Depends(get_current_user)):
    batch = BATCH_JOB_STORE.get(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")

    sub_jobs_detail = []
    for sub in batch.sub_jobs:
        job = JOB_STORE.get(sub.job_id)
        sub_jobs_detail.append({
            "filename": sub.filename,
            "job_id": sub.job_id,
            "status": str(job.status) if job else sub.status,
            "progress": job.progress if job else 0,
            "message": job.message if job else sub.error or "",
            "error": job.error if job else sub.error,
            "has_excel": bool(job and job.output_excel_path and os.path.exists(job.output_excel_path)) if job else False,
        })

    return JSONResponse({
        "batch_id": batch_id,
        "status": batch.status,
        "total": len(batch.sub_jobs),
        "succeeded": sum(1 for s in batch.sub_jobs if s.status == "complete"),
        "failed": sum(1 for s in batch.sub_jobs if s.status == "failed"),
        "sub_jobs": sub_jobs_detail,
        "has_zip": bool(batch.output_zip_path and os.path.exists(batch.output_zip_path)),
        "elapsed_seconds": round(time.time() - batch.created_at, 1),
    })


@app.get("/batch/download/{batch_id}")
async def batch_download(batch_id: str, current_user: dict = Depends(get_current_user)):
    batch = BATCH_JOB_STORE.get(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found.")
    if batch.status not in ("complete", "partial"):
        raise HTTPException(status_code=400, detail=f"Batch not complete yet (status: {batch.status}).")
    if not batch.output_zip_path or not os.path.exists(batch.output_zip_path):
        raise HTTPException(status_code=404, detail="Batch ZIP not found. It may have expired.")
    filename = Path(batch.output_zip_path).name
    return FileResponse(
        path=batch.output_zip_path,
        media_type="application/zip",
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── Jira Export ──────────────────────────────────────────────────────────────

class JiraExportRequest(BaseModel):
    jira_url: str
    username: str
    api_token: str
    project_key: str
    issue_type: str = "Task"


@app.post("/export/jira/{job_id}")
async def export_jira(job_id: str, body: JiraExportRequest, current_user: dict = Depends(get_current_user)):
    from core.jira_exporter import export_to_jira
    import json as _json_lib

    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != JobStatus.COMPLETE:
        raise HTTPException(status_code=400, detail=f"Job is not complete (status: {job.status}).")
    if not job.output_json_path or not os.path.exists(job.output_json_path):
        raise HTTPException(status_code=404, detail="Job output not found or expired.")

    with open(job.output_json_path, "r", encoding="utf-8") as f:
        job_data = _json_lib.load(f)
    test_cases = job_data.get("test_cases", [])

    if not test_cases:
        raise HTTPException(status_code=422, detail="No test cases found in this job output.")

    result = await export_to_jira(
        test_cases=test_cases,
        jira_url=body.jira_url,
        username=body.username,
        api_token=body.api_token,
        project_key=body.project_key,
        issue_type=body.issue_type,
    )
    return JSONResponse(result)


# ─── OCI Connection Test ──────────────────────────────────────────────────────

class OCITestRequest(BaseModel):
    oci_config: str


@app.post("/test-oci-connection")
@app.post("/oci/test")
async def test_oci_connection(body: OCITestRequest, current_user: dict = Depends(get_current_user)):
    """Validate OCI config JSON by attempting to create an OCI client."""
    import json as _json_lib
    try:
        config_dict = _json_lib.loads(body.oci_config)
    except Exception:
        raise HTTPException(status_code=422, detail="Invalid JSON in OCI config.")

    required = ["user", "fingerprint", "tenancy", "region"]
    missing = [k for k in required if not config_dict.get(k)]
    if missing:
        return JSONResponse({"success": False, "error": f"Missing required fields: {', '.join(missing)}"})
    if not config_dict.get("key_content") and not config_dict.get("key_file"):
        return JSONResponse({"success": False, "error": "Missing key_content or key_file in OCI config."})

    try:
        await asyncio.to_thread(create_ai_client, "oci", body.oci_config)
        return JSONResponse({
            "success": True,
            "message": "OCI config validated successfully.",
            "region": config_dict.get("region", ""),
            "tenancy_prefix": config_dict.get("tenancy", "")[:40] + "...",
        })
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)})


# ─── Static Frontend ──────────────────────────────────────────────────────────

static_dir = BASE_DIR / "static"
if static_dir.exists():
    app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")


# ─── Entry Point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    print("\n" + "=" * 60)
    print("  Oracle AI Assistant — InfoBeans Technologies")
    print("=" * 60)
    print(f"  Portal:    http://localhost:8000")
    print(f"  API Docs:  http://localhost:8000/docs")
    print("=" * 60 + "\n")
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=False)
