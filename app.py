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

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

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

# ─── Config ───────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"
MAX_FILE_SIZE_MB = 50
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".xlsx", ".xls"}
ALLOWED_PROVIDERS = {"anthropic", "openai", "groq", "gemini", "oci"}
VIDEO_ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
VIDEO_MAX_FILE_SIZE_MB = 500
JOB_EXPIRY_SECONDS = 7200  # 2 hours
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

async def run_generation_job(job_id: str, file_path: str, params: dict):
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
        provider = params.get("provider", "anthropic")
        api_key = params.get("api_key", "")
        model = params.get("model") or get_default_model(provider)
        params["model"] = model
        job.params = _safe_params(params)  # refresh with resolved model

        client = await asyncio.to_thread(create_ai_client, provider, api_key)

        # ── Step 3: Extract requirements ──
        _update_job(job, JobStatus.ANALYZING, 30, f"Analyzing document with {model}...")
        requirements = await asyncio.to_thread(
            extract_requirements, client, provider, model, parsed, params
        )

        req_count = len(requirements.get("functional_requirements", []))
        bp_count = len(requirements.get("business_processes", []))
        _update_job(
            job, JobStatus.ANALYZING, 55,
            f"Found {bp_count} business processes, {req_count} requirements. Generating test cases..."
        )

        # ── Step 4: Generate test cases ──
        _update_job(job, JobStatus.GENERATING, 60, "Generating test cases...")
        # Retrieve KB examples for few-shot injection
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
            generate_test_cases, client, provider, model, requirements, params, kb_examples=kb_examples
        )

        tc_count = len(test_data.get("test_cases", []))
        sc_count = len(test_data.get("test_scenarios", []))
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
        await _send_notifications(job, params)
        logger.exception(f"[Job {job_id[:8]}] ❌ Failed: {e}")

    finally:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


# ─── Background: Impact Analysis Job ─────────────────────────────────────────

async def run_impact_job(job_id: str, release_text: str, params: dict):
    job = JOB_STORE[job_id]
    start_time = time.time()

    try:
        # ── Step 1: Create AI client ──
        _update_job(job, JobStatus.ANALYZING, 15, "Connecting to AI provider...")
        provider = params.get("provider", "anthropic")
        api_key = params.get("api_key", "")
        model = params.get("model") or get_default_model(provider)
        params["model"] = model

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
        await _send_notifications(job, params)
        logger.exception(f"[Job {job_id[:8]}] ❌ Impact job failed: {e}")


# ─── Background: Video Analysis Job ──────────────────────────────────────────

async def run_video_job(job_id: str, file_path: str, params: dict):
    job = JOB_STORE[job_id]
    start_time = time.time()
    try:
        _update_job(job, JobStatus.ANALYZING, 5, "Setting up AI client...")
        provider = params.get("provider", "anthropic")
        api_key = params.get("api_key", "")
        model = params.get("model") or get_default_model(provider)
        params["model"] = model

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
        logger.info(f"[Job {job_id[:8]}] Video analysis complete in {elapsed:.1f}s — {steps_count} steps")

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = str(e)
        job.progress = 0
        job.message = f"Failed: {str(e)}"
        logger.exception(f"[Job {job_id[:8]}] Video job failed: {e}")
    finally:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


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
    asyncio.create_task(cleanup_old_jobs())
    logger.info("Oracle Fusion AI Portal started.")
    kb.ensure_dirs()
    yield


app = FastAPI(
    title="Oracle Fusion AI Portal",
    description="AI-powered test case generation and release impact analysis for Oracle Fusion Cloud",
    version="1.0.0",
    lifespan=lifespan,
)


# ─── Health ───────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "version": "1.1.0",
        "supported_providers": list(ALLOWED_PROVIDERS),
        "supported_formats": list(ALLOWED_EXTENSIONS),
    }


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

    params = {
        "doc_type": doc_type,
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "original_filename": file.filename,
        "notify_webhook": notify_webhook.strip() or None,
    }

    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    JOB_STORE[job_id] = job

    background_tasks.add_task(run_generation_job, job_id, file_path, params)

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

    if not text_content:
        raise HTTPException(
            status_code=422,
            detail="Please provide release notes — either paste text or upload a file."
        )

    job_id = str(uuid.uuid4())
    params = {
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "notify_webhook": notify_webhook.strip() or None,
    }

    job = Job(job_id=job_id, job_type=JobType.IMPACT_ANALYSIS, params=_safe_params(params))
    JOB_STORE[job_id] = job

    background_tasks.add_task(run_impact_job, job_id, text_content, params)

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
):
    ext = Path(file.filename).suffix.lower()
    if ext not in VIDEO_ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=422, detail=f"Unsupported video format '{ext}'. Allowed: {', '.join(VIDEO_ALLOWED_EXTENSIONS)}")

    if not api_key or not api_key.strip():
        raise HTTPException(status_code=422, detail="API key is required.")

    if provider.lower() not in {"anthropic", "openai", "gemini"}:
        raise HTTPException(status_code=422, detail="Video analysis requires Anthropic (Claude), OpenAI (GPT-4o), or Google Gemini. Groq and OCI do not support vision.")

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
    }

    job = Job(job_id=job_id, job_type=JobType.VIDEO_ANALYSIS, params=_safe_params(params))
    JOB_STORE[job_id] = job
    background_tasks.add_task(run_video_job, job_id, file_path, params)

    logger.info(f"[Job {job_id[:8]}] VIDEO — file={file.filename}, provider={provider}, size={size_mb:.1f}MB")

    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Video uploaded. Analysis started."})


# ─── Status & Download (shared) ───────────────────────────────────────────────

@app.get("/status/{job_id}")
async def get_status(job_id: str):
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


@app.get("/download/{job_id}")
async def download_file(job_id: str, format: str = "excel"):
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
async def get_history():
    """Return a summary of all jobs in the store (api_key redacted)."""
    jobs = []
    for jid, job in sorted(JOB_STORE.items(), key=lambda x: x[1].created_at, reverse=True):
        jobs.append({
            "job_id": jid,
            "job_type": job.job_type,
            "status": job.status,
            "progress": job.progress,
            "message": job.message,
            "created_at": job.created_at,
            "completed_at": job.completed_at,
            "elapsed_seconds": round((job.completed_at or time.time()) - job.created_at, 1),
            "stats": job.stats,
            "params": job.params,  # api_key already redacted at creation time
            "has_excel": bool(job.output_excel_path and os.path.exists(job.output_excel_path)),
            "has_json": bool(job.output_json_path and os.path.exists(job.output_json_path)),
            "has_word": bool(job.output_word_path and os.path.exists(job.output_word_path)),
        })
    return {"jobs": jobs, "total": len(jobs)}


# ─── Knowledge Base API ───────────────────────────────────────────────────────

@app.get("/kb/stats")
async def kb_get_stats():
    return JSONResponse(kb.get_stats())

@app.get("/kb/entries")
async def kb_list(entry_type: Optional[str] = None, module: Optional[str] = None, release: Optional[str] = None):
    entries = kb.list_entries(entry_type)
    if module:
        entries = [e for e in entries if (e.get("meta") or {}).get("module", "").lower() == module.lower()]
    if release:
        entries = [e for e in entries if (e.get("meta") or {}).get("oracle_release", "").lower() == release.lower()]
    return JSONResponse({"entries": entries, "total": len(entries)})

@app.delete("/kb/entries/{kb_id}")
async def kb_delete(kb_id: str):
    if await asyncio.to_thread(kb.delete_entry, kb_id):
        return JSONResponse({"deleted": True})
    raise HTTPException(status_code=404, detail="KB entry not found")

@app.post("/kb/upload")
async def kb_upload(file: UploadFile = File(...), entry_type: str = Form(...)):
    if entry_type not in ("test_generation", "impact_analysis"):
        raise HTTPException(status_code=422, detail="entry_type must be test_generation or impact_analysis")
    ext = Path(file.filename).suffix.lower()
    if ext != ".json":
        raise HTTPException(status_code=422, detail="Only .json files are accepted for Knowledge Base import")
    contents = await file.read()
    try:
        kb_id = await asyncio.to_thread(kb.import_from_json, contents, entry_type)
        return JSONResponse({"kb_id": kb_id, "message": "Entry added to Knowledge Base."})
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Import failed: {e}")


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
async def get_batch_status(batch_id: str):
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
async def batch_download(batch_id: str):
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
async def export_jira(job_id: str, body: JiraExportRequest):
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


@app.post("/oci/test")
async def test_oci_connection(body: OCITestRequest):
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
    print("  Oracle Fusion AI Portal — InfoBeans Technologies")
    print("=" * 60)
    print(f"  Portal:    http://localhost:8080")
    print(f"  API Docs:  http://localhost:8080/docs")
    print("=" * 60 + "\n")
    uvicorn.run("app:app", host="0.0.0.0", port=8080, reload=False)
