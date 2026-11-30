"""
InfoBeans QAVA — FastAPI Backend
Supports: Test Case Generation, Release Impact Analysis
Providers: Anthropic (Claude), OpenAI (GPT), Oracle GenAI (OCI)
Run with: python3 app.py  (or: uvicorn app:app --reload --port 8000)
"""

import asyncio
import io
import json
import logging
import math
import os
import re
import time
import uuid
import zipfile as _zipfile
from contextlib import asynccontextmanager

import aiofiles
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

# OPS-032: as early as possible, before anything (chromadb, sqlite, the Fernet
# key writer) creates a single file — every store file this process creates
# (data/portal.db, chroma_db/chroma.sqlite3, data/fscr_tokens/*, log files)
# should default to owner-only. core/database.py::write_secret_file() already
# chmods its own files explicitly regardless, but chromadb and sqlite3 create
# files with the process umask, which defaulted to 022 (world-readable 0644)
# unless the OS/shell set something stricter. Existing files are unaffected —
# see scripts/fix_store_permissions.py for those.
os.umask(0o077)

# Configure structured logging as early as possible (before any other imports
# that create module-level loggers).
from core.logging_config import configure_logging
configure_logging()

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from typing import Literal

import core.database as _db
from core.auth import get_current_user, hash_password, verify_password, create_access_token, burn_password_check
import core.auth_store as _auth_store
from core.rbac import Permission, require_permission, require_privileged, is_privileged_user, require_super_admin, is_super_admin

# VAPT-013 (2026-11-10): the viewer role is read-only. Every route that starts an
# LLM job / spends the shared provider budget, and project creation (owning a
# project opens owner-only job routes), requires CREATE_JOB — analyst,
# project_admin, org_admin, super_admin and the legacy "user" role hold it.
# Attached via the decorator's dependencies=[...] so FastAPI reuses the cached
# get_current_user result. tests/test_vapt_batch2_roles_config.py pins the set.
_REQUIRE_CREATE_JOB = Depends(require_permission(Permission.CREATE_JOB))
from core.scope_context import ScopeDeniedError, resolve_scope, visible_project_ids
from core.excel_safety import harden_workbook
from core.settings import settings

from core.document_parser import parse_document
from core.output_builder import build_excel, build_excel_chat, build_json, build_word
from core.impact_analyzer import analyze_release_impact
from core.impact_result_utils import describe_impact_outcome
from core.impact_output_builder import build_impact_excel, build_impact_json, build_impact_word
from core.test_generator import (
    create_ai_client,
    extract_requirements,
    generate_test_cases,
    get_default_model,
    GenerationCancelled,
)
from core.document_parser import DocumentParseError, validate_upload as _validate_upload
from core.testgen_support import friendly_generation_error, reviewable_cases, relevant_starter_cases
from core.video_analyzer import analyze_video
from core.video_output_builder import build_video_excel, build_video_json
from core.config_output_builder import build_config_excel, build_config_word
from core.knowledge_base import KnowledgeBase
kb = KnowledgeBase()
from core.enterprise_provider import get_enterprise_providers, get_available_provider_names, is_enterprise_available

# ─── Config (all constants sourced from core.settings) ────────────────────────

BASE_DIR   = settings.base_dir
UPLOAD_DIR = settings.upload_dir
OUTPUT_DIR = settings.output_dir

MAX_FILE_SIZE_MB       = settings.max_file_size_mb
ALLOWED_EXTENSIONS     = settings.allowed_extensions
ALLOWED_PROVIDERS      = settings.allowed_providers
VIDEO_ALLOWED_EXTENSIONS = settings.video_allowed_extensions
VIDEO_MAX_FILE_SIZE_MB = settings.video_max_file_size_mb
FDD_ALL_EXT            = settings.fdd_all_extensions
FDD_MAX_FILE_SIZE_MB   = settings.fdd_max_file_size_mb
FDD_MAX_FILES          = int(os.environ.get("FDD_MAX_FILES", 15))
JOB_EXPIRY_SECONDS     = settings.job_expiry_seconds
MAX_JOB_STORE_SIZE     = settings.max_job_store_size

UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

logger = logging.getLogger(__name__)

# ─── Request / Response Validation Models ─────────────────────────────────────

_AllowedProvider = Literal[
    "anthropic", "openai", "groq", "openrouter",
    "gemini", "oci", "cerebras", "togetherai",
]
_AllowedDocType = Literal["FDD", "TDD", "EXISTING_TC", "AUTO"]
_AllowedFormat  = Literal["excel", "json", "word", "pdf"]
def _compute_current_release() -> str:
    """The last Oracle release that's actually shipped, per core.release_calendar's
    current_verified_release() (the same function feature_adoption.py's
    default_release() already reuses) — never a hardcoded literal that silently
    goes stale every quarter. Falls back to a fixed literal only if the calendar
    computation itself fails (e.g. corrupt data/release_calendar.json)."""
    try:
        from core.release_calendar import current_verified_release
        verified = current_verified_release()
        if verified:
            return verified["release"]
    except Exception:
        pass
    return "26C"


CURRENT_RELEASE = _compute_current_release()   # computed once at startup from the real calendar


class LoginRequest(BaseModel):
    email: str    = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    email:    str = Field(..., min_length=3,  max_length=255, pattern=r".+@.+\..+")
    password: str = Field(..., min_length=8,  max_length=256)
    username: str = Field(..., min_length=1,  max_length=100)


class ImpactAnalysisBody(BaseModel):
    """Used when release notes are submitted as JSON (non-file path)."""
    provider:       _AllowedProvider = "anthropic"
    api_key:        str               = Field(default="", max_length=512)
    model:          str               = Field(default="", max_length=128)
    oracle_release: str               = Field(default=CURRENT_RELEASE, max_length=10)
    pillar:         str               = Field(default="All",  max_length=50)
    release_text:   str               = Field(default="",     max_length=500_000)

    @field_validator("provider", mode="before")
    @classmethod
    def _lower_provider(cls, v: str) -> str:
        return v.lower()


class SaveApiKeyRequest(BaseModel):
    provider: _AllowedProvider
    api_key:  str = Field(..., min_length=1, max_length=512)

    @field_validator("provider", mode="before")
    @classmethod
    def _lower_provider(cls, v: str) -> str:
        return v.lower()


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
    FDD_GENERATION  = "fdd_generation"
    AUTOMATED_EXECUTION = "automated_execution"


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
    output_pdf_path: Optional[str] = None
    stats: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    result: Optional[dict] = None
    log: list = field(default_factory=list)  # timestamped step log — polled live by the UI
    project_id: Optional[int] = None  # optional copilot_projects link — see core/knowledge_graph/ingestion.py
    cancelled: bool = False  # set by DELETE /jobs/{id} or the stall reaper; running workers poll it and stop spending
    no_retry: bool = False   # failure caused by the user's input (unreadable document): another AI provider cannot help


JOB_STORE: dict[str, Job] = {}


async def _track_job(job: "Job", user_id: int) -> None:
    """Wave 1 Packet 1.5 (ADR-056): the one place a new job gets registered.
    Adds JOB_STORE (unchanged — still the live source of truth for progress/
    log/results) and, when ENABLE_DURABLE_JOB_QUEUE is on, a durable envelope
    row (core/job_queue.py) so a process killed mid-job can be recovered as a
    clean 'failed' entry on next startup instead of silently vanishing from
    /history. Every job-creating route in this file must
    `await _track_job(job, user_id)` BEFORE scheduling the job body
    (background_tasks.add_task), never assign JOB_STORE directly.

    ADR-091 fix (2026-11-07): the envelope write is awaited here, not
    fire-and-forget via asyncio.create_task — so by the time this returns the
    row is committed (or the failure has been logged), and a process kill
    after scheduling can no longer drop the orphan-recovery row. If the
    PostgreSQL write fails, a marked non-terminal job_history row (SQLite) is
    written instead, which _recover_orphaned_jobs() fails at next startup. If
    that also fails, the job is logged CRITICAL as unrecoverable. The job still
    runs in every case: the durable queue is a recovery aid layered on top of
    JOB_STORE/job_history, not a precondition for doing the work."""
    JOB_STORE[job.job_id] = job
    if not settings.enable_durable_job_queue:
        return
    from core.job_queue import mark_job_running
    job_type_str = job.job_type.value if hasattr(job.job_type, "value") else str(job.job_type)
    try:
        written = await mark_job_running(job.job_id, job_type_str, user_id, job.params)
    except Exception:
        logger.exception(
            "DURABLE JOB QUEUE: envelope write raised for job %s (%s) — this job will NOT be "
            "recovered as 'failed' if the process dies before it finishes", job.job_id, job_type_str,
        )
        written = False
    if written:
        return
    logger.error(
        "DURABLE JOB QUEUE: envelope row NOT written for job %s (%s) — falling back to a "
        "SQLite job_history recovery marker; check PostgreSQL connectivity", job.job_id, job_type_str,
    )
    if await _db.insert_job_history_recovery_marker(job, user_id):
        _job_log(job, "Durable job envelope unavailable; crash recovery falls back to job history", "warning")
        return
    logger.critical(
        "DURABLE JOB QUEUE: job %s (%s) has NO crash-recovery record (envelope and SQLite "
        "fallback both failed) — if this process dies before the job finishes it will not "
        "appear in /history", job.job_id, job_type_str,
    )
    _job_log(job, "No crash-recovery record could be written for this job", "error")


_ORPHAN_ERROR_MESSAGE = "Interrupted by server restart"


async def _recover_orphaned_jobs() -> List[str]:
    """Startup-only (called from lifespan before any job can be created):
    marks 'failed' in job_history every job the previous process was killed
    in the middle of. Never raises. Returns the recovered job ids.

    Three sources, in order:
      1. The durable PostgreSQL envelope (ADR-056, only when
         ENABLE_DURABLE_JOB_QUEUE is on) — backfills a job_history row for a
         job that has none yet.
      2. The SQLite fallback marker _track_job writes when the envelope write
         failed (ADR-091) — narrow, only rows carrying ENVELOPE_FALLBACK_MARKER.
      3. OPS-006: a catch-all sweep of every job_history row STILL
         non-terminal after 1 and 2. JOB_STORE is an in-memory dict wiped on
         every restart, so by the time this runs (before any job can be
         created this process) any row still 'queued'/'running' belongs to
         no live process, marker or not — (2) alone missed any such row
         written before ADR-091 existed, which is exactly how one job_history
         row stayed 'queued' for about 3,064 hours (OPS-006) despite (1)/(2)
         both already existing. (3) is deliberately run last and is a strict
         superset of what (2) already caught, so nothing is double-counted
         in the returned list."""
    recovered: List[str] = []
    if settings.enable_durable_job_queue:
        try:
            from core.job_queue import reclaim_orphaned_jobs
            for _o in await reclaim_orphaned_jobs():
                await _db.insert_orphaned_job_history(
                    job_id=_o["job_id"], user_id=_o["user_id"], job_type=_o["job_type"],
                    params=_o["params"], error_message=_ORPHAN_ERROR_MESSAGE,
                )
                recovered.append(_o["job_id"])
        except Exception as _orphan_err:
            logger.error("Orphaned-job recovery from the durable envelope failed: %s", _orphan_err)
    try:
        recovered.extend(await _db.fail_marked_orphaned_job_history(_ORPHAN_ERROR_MESSAGE))
    except Exception as _orphan_err:
        logger.error("Orphaned-job recovery from job_history fallback markers failed: %s", _orphan_err)
    try:
        catch_all = await _db.fail_unmarked_orphaned_job_history(_ORPHAN_ERROR_MESSAGE)
        new_ids = [jid for jid in catch_all if jid not in recovered]
        if new_ids:
            logger.warning(
                "OPS-006: %d job_history row(s) reclaimed by the catch-all sweep that neither the "
                "durable envelope nor the fallback marker caught (likely pre-dates ADR-091): %s",
                len(new_ids), new_ids,
            )
        recovered.extend(new_ids)
    except Exception as _orphan_err:
        logger.error("Orphaned-job catch-all recovery sweep failed: %s", _orphan_err)
    if recovered:
        logger.warning("Reclaimed %d job(s) orphaned by a prior process kill: %s", len(recovered), recovered)
    return recovered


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


_JOB_LOG_CAP = 200  # bounded so a stalled/looping job can't grow this unbounded


def _job_log(job: Job, message: str, level: str = "info"):
    """Append a timestamped line to the job's live log, polled by the UI
    alongside progress — lets the user watch what's actually happening
    (which provider, which chunk, what error) instead of guessing at a
    stalled progress bar."""
    job.log.append({"ts": time.time(), "level": level, "message": message})
    if len(job.log) > _JOB_LOG_CAP:
        del job.log[: len(job.log) - _JOB_LOG_CAP]


async def _revalidate_job_scope(job: Job, user_id: int) -> None:
    """G1-1 Step 2 — re-check, right before a background job's next
    sensitive KB/DB read-or-write phase, that the job's owning user can
    still see its project. Catches revocation that happened mid-job (e.g.
    project membership/org changed after the job started) — job creation
    alone only proves scope held at that instant. No-op if the job carries
    no project_id (nothing project-scoped to re-check). Raises
    ScopeDeniedError to abort the job on failure; callers must let this
    propagate into the job's own try/except (which marks it FAILED), never
    log-and-continue past it."""
    if not job.project_id:
        return
    user = await _db.get_user_by_id(user_id)
    if user is None:
        raise ScopeDeniedError(f"job owner user_id={user_id} no longer exists")
    await resolve_scope(user, job.project_id)


async def _revalidate_execution_scope(project_id, user_id: int) -> None:
    """G1-1 for execution jobs (Automation Studio Phase 0 defect G3): the same
    check as _revalidate_job_scope, for jobs whose project is a function
    argument rather than job.project_id. Raises ScopeDeniedError."""
    if not project_id:
        return
    user = await _db.get_user_by_id(user_id)
    if user is None:
        raise ScopeDeniedError(f"job owner user_id={user_id} no longer exists")
    await resolve_scope(user, project_id)


def _update_job(job: Job, status: JobStatus, progress: int, message: str):
    if job.cancelled:
        # A cancelled job's FAILED/"Cancelled by user." state is final. The
        # worker is still running (cancel is cooperative) and used to flip the
        # job back to ANALYZING/GENERATING/COMPLETE on its next update.
        return
    job.status = status
    # Never let progress regress on an existing job. A provider-cascade retry
    # (see _call_with_provider_fallback) re-runs this exact phase sequence
    # from the top on the SAME job object after real progress was already
    # made — without this guard, job.progress snaps back down (e.g. 55 -> 30)
    # while the frontend's bar (which only ever grows, portal.js tgUpdateProgress)
    # stays at its old peak, so the bar and the "NN%" label visibly disagree.
    # Every Job starts at progress=0 (see Job dataclass default), so this never
    # blocks legitimate forward progress on a fresh job or a fresh retry job.
    job.progress = max(job.progress, progress)
    job.message = message
    _job_log(job, message)
    logger.info(f"[Job {job.job_id[:8]}] {job.progress}% — {message}")


# ─── SEC-080: in-job cost checkpoints ────────────────────────────────────────
# cost_and_rate_gate checks MAX_DAILY_COST_USD once, when the job is submitted.
# Long jobs then made dozens of model calls unchecked. Every LLM call is now
# guarded at the call site (core/test_generator.py::call_ai →
# cost_tracker.check_call_budget), and the job workers below poll
# _job_should_stop() at the same checkpoints DELETE /jobs/{id} already uses
# (cancel_check / progress callbacks / between phases). On exhaustion the job is
# stopped, marked FAILED with a clear message, flagged cancelled + no_retry so
# neither _update_job nor the enterprise provider cascade can resurrect or
# retry it, and it is never marked complete.

COST_LIMIT_ERROR_CODE = "cost_limit"


def _halt_job_for_budget(job: Job, reason: str) -> None:
    """Stop *job* for a cost limit. Idempotent; never overrides a user cancel."""
    if job.cancelled:
        return
    job.cancelled = True
    job.no_retry = True
    job.status = JobStatus.FAILED
    job.progress = 0
    job.error = COST_LIMIT_ERROR_CODE
    job.message = f"Failed: {reason}"
    job.completed_at = time.time()
    _job_log(job, reason, level="error")
    logger.warning(f"[Job {job.job_id[:8]}] stopped at a checkpoint: {reason}")


def _job_should_stop(job: Job) -> bool:
    """Checkpoint: True when the job was cancelled or the platform's daily AI
    cost limit is exhausted (the job is then halted as above)."""
    if job.cancelled:
        return True
    try:
        from core.cost_tracker import cost_tracker as _ct
        reason = _ct.budget_exhausted()
    except Exception:  # noqa: BLE001 — a broken tracker must not kill a job
        reason = None
    if reason:
        _halt_job_for_budget(job, reason)
        return True
    return False


def _halt_if_cost_error(job: Job, exc: BaseException) -> bool:
    """For a worker's catch-all: if *exc* is (or was caused by) a cost-limit
    refusal from the call site, halt the job with the right message and return
    True. Also halts when the daily budget is exhausted by now (a refusal
    wrapped by an analyzer into its own error type)."""
    from core.cost_tracker import CostLimitError, CallTooLarge
    cur, seen = exc, 0
    while cur is not None and seen < 5:
        if isinstance(cur, CallTooLarge):
            _halt_job_for_budget(job, (
                "An AI request for this job was larger than the platform's per-call token limit "
                "(MAX_TOKENS_PER_CALL), so it was not sent. Split the input into smaller parts or ask an "
                "administrator to review the limit."))
            return True
        if isinstance(cur, CostLimitError):
            break
        cur, seen = (cur.__cause__ or cur.__context__), seen + 1
    return _job_should_stop(job) and job.error == COST_LIMIT_ERROR_CODE


def _content_disposition(filename: str) -> str:
    """VAPT-040: a download filename can come from a path parameter or stored
    name; only plain filename characters reach the header, so a quote or
    semicolon cannot add header parameters."""
    safe = re.sub(r"[^A-Za-z0-9._ ()\-]", "_", str(filename or "download")).strip(" .") or "download"
    return f'attachment; filename="{safe[:200]}"'


DIAGNOSTICS_DIR = BASE_DIR / "logs" / "diagnostics"


def _save_diagnostics_file(job_id: str, filename: str, job_type: str, job_stats: dict,
                            test_cases: Optional[list] = None) -> Optional[str]:
    """Write one self-contained JSON file per job — the cross-machine
    support pattern this exists for: same document, different local machine
    (different git commit, .env flags, or locally-accumulated knowledge_base/
    JSON), wildly different case counts. A teammate can just send this one
    file rather than trying to describe what happened. Never raises —
    diagnostics are best-effort and must not break a job that otherwise
    succeeded.

    `test_cases` is trimmed to id/name/type/requirement/source per case —
    enough to diff WHICH requirements got covered between two runs, without
    duplicating the full step-by-step Excel output in every diagnostics file."""
    try:
        DIAGNOSTICS_DIR.mkdir(parents=True, exist_ok=True)
        case_summary = [
            {
                "tc_id": tc.get("tc_id", ""),
                "tc_name": tc.get("tc_name", ""),
                "test_type": tc.get("test_type", ""),
                "requirement_id": tc.get("requirement_id", ""),
                "kb_reuse_mode": tc.get("kb_reuse_mode", ""),
                "source": tc.get("source", "AI_GENERATED"),
                "quality_gate_verdict": tc.get("quality_gate_verdict", ""),
            }
            for tc in (test_cases or [])
        ]
        payload = {
            "job_id": job_id,
            "job_type": job_type,
            "filename": filename,
            "saved_at": datetime.now().isoformat(),
            "stats": job_stats,
            "test_case_summary": case_summary,
        }
        path = DIAGNOSTICS_DIR / f"{job_id}.json"
        path.write_text(json.dumps(payload, indent=2, default=str))
        logger.info(f"[Job {job_id[:8]}] Diagnostics saved to {path} — share this file for cross-machine comparison")
        return str(path)
    except Exception as e:
        logger.warning(f"[Job {job_id[:8]}] Diagnostics save failed (non-fatal): {e}")
        return None


_SENSITIVE_PARAM_KEYS = {"api_key", "password", "secret", "token", "fernet_key", "notify_webhook", "oci_config"}
_API_KEY_RE = re.compile(
    r'sk-ant-api\S+|sk-ant-\S+|gsk_\S+|sk-or-v1-\S+|AIza\S+',
    re.IGNORECASE
)
# Pre-push hardening: known-provider key prefixes above only redact a
# credential the codebase recognizes by shape. An HTTP client exception
# (requests/httpx/an SDK's own error string) commonly embeds the request's
# actual Authorization header verbatim — "Authorization: Bearer <token>" or
# "Authorization: Basic <credentials>" — regardless of which provider or
# token shape it is. This pattern redacts the credential portion of any
# such header found in error text, independent of _API_KEY_RE's provider
# allowlist.
_AUTH_HEADER_RE = re.compile(
    r'(authorization["\']?\s*[:=]\s*["\']?)(bearer|basic|token)\s+[^\s"\',)}]+',
    re.IGNORECASE
)


_SCOPE_PROVENANCE_MAX_ITEMS = 25   # reasonable item-count limit per bucket
_SCOPE_PROVENANCE_MAX_LEN = 80      # reasonable per-value length limit — every
                                     # real Oracle module/alias name is well
                                     # under this (longest canonical entries in
                                     # data/oracle_module_registry.json are
                                     # ~30 chars)
_SCOPE_PROVENANCE_PATH_RE = re.compile(r"[\\/]")
_SCOPE_PROVENANCE_CREDENTIAL_RE = re.compile(
    r"(sk-|gsk_|AKIA|Bearer\s|authorization|api[_-]?key|apikey|secret|password|token)",
    re.IGNORECASE,
)


def _classify_scope_candidate(raw: str):
    """Packet 1E correction (independent-review finding #2) — classifies
    ONE raw scope-input token as either a verified canonical Oracle module
    (resolved through core.knowledge_service.resolve_module(), the SAME
    governed module/alias registry _apply_client_context already relies on
    elsewhere in this pipeline — never a bespoke mapping) or an unverified
    label, or drops it outright. Returns (canonical_module_or_None,
    unverified_label_or_None) — never both non-None. Blank, oversized,
    path-shaped (contains / or \\), or credential/secret-shaped values are
    dropped entirely — not even kept as an 'unverified label' — since
    those shapes indicate the value never belonged in a module-scope field
    at all, not merely that it failed to resolve."""
    value = (raw or "").strip()
    if not value or len(value) > _SCOPE_PROVENANCE_MAX_LEN:
        return None, None
    if _SCOPE_PROVENANCE_PATH_RE.search(value) or _SCOPE_PROVENANCE_CREDENTIAL_RE.search(value):
        return None, None
    from core.knowledge_service import resolve_module
    canonical, _pillar = resolve_module(value)
    if canonical:
        return canonical, None
    return None, value


def _sanitize_scope_modules(raw_values) -> dict:
    """Fail-closed sanitization for one scope-input bucket (the user-typed
    active_modules field, or a workbook's detected module tags). Never
    persists a raw value verbatim as a 'verified module' — only a name the
    governed registry actually resolves ends up in verified_modules;
    anything else that's at least shape-safe (not blank/oversized/path
    -shaped/credential-shaped) is kept separately in unverified_labels,
    explicitly NOT presented as a confirmed Oracle module. Case
    -insensitively deduplicated, alphabetically capped at
    _SCOPE_PROVENANCE_MAX_ITEMS per bucket."""
    verified: dict = {}
    unverified: dict = {}
    for raw in raw_values:
        canonical, label = _classify_scope_candidate(raw)
        if canonical:
            verified.setdefault(canonical.lower(), canonical)
        elif label:
            unverified.setdefault(label.lower(), label)
    return {
        "verified_modules": sorted(verified.values())[:_SCOPE_PROVENANCE_MAX_ITEMS],
        "unverified_labels": sorted(unverified.values())[:_SCOPE_PROVENANCE_MAX_ITEMS],
    }


def _compute_scope_provenance(
    active_modules_raw: str,
    config_derived_modules: set,
    project_modules_scope: Optional[list] = None,
) -> dict:
    """Packet 1E — pure, stateless split of the two module-scope inputs
    that /impact/analyze and /enterprise/impact are about to union together
    into one active_modules string. Called BEFORE that union (never after —
    once merged, the two provenances are no longer separable). Every
    candidate is routed through _sanitize_scope_modules() (independent
    -review finding #2 correction): only names the governed Oracle module
    registry actually resolves are ever labeled a verified module; anything
    else shape-safe is kept as an explicitly unverified label; anything
    path-shaped or credential/secret-shaped is dropped outright. By
    construction this can never contain file paths, credentials, API keys,
    authorization values, or raw workbook cell content — every value is
    independently validated here, not merely inherited from callers that
    happen not to pass those today. Does not affect active_modules,
    active_modules_source, or any analysis computation — purely additive
    metadata for the Impact Analysis Detail page.

    Wave 3 Packet 1F — third, independent provenance source:
    `project_modules_scope` is the CALLER's already-authorized project
    record's `modules_scope` list (fetched once via `get_project_for_user()`
    at the route layer — this function never fetches it itself, and never
    performs its own lookup by project_id alone). Reuses the identical
    `_sanitize_scope_modules()` gate as the other two sources — a DB-sourced
    value gets no less scrutiny than a form field. Kept as
    `project_selected_modules`/`project_selected_unverified_labels` — these
    exact names, never `project_derived_modules` or any other variant —
    and never merged into `active_modules`/the union below; it is consumed
    only by the Packet 1F evidence-classification pass."""
    user_input = _sanitize_scope_modules(m.strip() for m in active_modules_raw.split(",") if m.strip())
    workbook_input = _sanitize_scope_modules(config_derived_modules)
    project_input = _sanitize_scope_modules(project_modules_scope or [])
    return {
        "user_selected_modules": user_input["verified_modules"],
        "user_selected_unverified_labels": user_input["unverified_labels"],
        "workbook_detected_modules": workbook_input["verified_modules"],
        "workbook_detected_unverified_labels": workbook_input["unverified_labels"],
        "project_selected_modules": project_input["verified_modules"],
        "project_selected_unverified_labels": project_input["unverified_labels"],
    }


def _build_persisted_job_params(params: dict, scope_provenance: dict) -> dict:
    """Packet 1E correction (independent-review finding #1) — the RAW
    `active_modules` form-field text was still landing verbatim in the
    persisted Job.params (and therefore job_history.params_json) even
    though scope_provenance itself was already sanitized: `_safe_params()`
    only redacts values for KEY names that look sensitive (key/token/
    secret/password), it does nothing to the CONTENTS of a plain field
    like `active_modules` — so a user pasting a real API key or a
    filesystem path directly into that field persisted it unsanitized
    forever, in a field nothing else was ever scrubbing.

    Returns a COPY of `params` for persistence only — `active_modules` is
    replaced with a display string reconstructed exclusively from
    scope_provenance's already-sanitized lists (verified modules AND
    shape-safe unverified labels — never the raw text), or the key is
    dropped entirely if nothing safe survived sanitization. The caller's
    own `params` dict (passed separately to run_impact_job for the actual
    analysis) is never touched — analyzer runtime behavior is unchanged."""
    persisted = dict(params)
    safe_names = sorted({
        *scope_provenance.get("user_selected_modules", []),
        *scope_provenance.get("user_selected_unverified_labels", []),
        *scope_provenance.get("workbook_detected_modules", []),
        *scope_provenance.get("workbook_detected_unverified_labels", []),
    })
    if safe_names:
        persisted["active_modules"] = ", ".join(safe_names)
    else:
        persisted.pop("active_modules", None)
    return persisted


def _safe_params(params: dict) -> dict:
    """Return params dict with all sensitive fields redacted (safe for logging/history)."""
    p = dict(params)
    for k in list(p.keys()):
        if k.lower() in _SENSITIVE_PARAM_KEYS or any(s in k.lower() for s in ("key", "token", "secret", "password")):
            p[k] = "***"
    return p


def _sanitize_error(msg: str) -> str:
    """Strip API key and Authorization-header patterns from error strings
    before storing or returning them. Used for job.error/job.message
    everywhere, and — per the pre-push hardening review — for every write
    to execution_runs.observed_message (see run_execution_job and
    run_flow_execution_job below), which previously stored raw exception
    text (str(e)) unsanitized even though the parallel job.error field on
    the same exception was already redacted."""
    if not msg:
        return msg
    s = _API_KEY_RE.sub("[REDACTED]", str(msg))
    s = _AUTH_HEADER_RE.sub(lambda m: f"{m.group(1)}{m.group(2)} [REDACTED]", s)
    return s


def _resolve_release_phase(project: dict) -> Optional[str]:
    """Resolved once at execution_runs row creation time (Phase 9) — 'pre_release'
    if now is before the project's go_live_date, 'post_release' if on/after it.
    None when the project has no go_live_date, so the Release Assurance cycle
    view shows an honest 'not applicable' state instead of guessing."""
    go_live_date = (project or {}).get("go_live_date")
    if not go_live_date:
        return None
    try:
        go_live_ts = datetime.strptime(go_live_date[:10], "%Y-%m-%d").timestamp()
    except (ValueError, TypeError):
        return None
    return "post_release" if time.time() >= go_live_ts else "pre_release"


def _resolve_ai_config(params: dict) -> tuple:
    """Extract provider, api_key, and model from job params (resolves default model)."""
    provider = params.get("provider", "anthropic")
    api_key = params.get("api_key", "")
    model = params.get("model") or get_default_model(provider)
    params["model"] = model
    return provider, api_key, model


async def _read_upload_limited(file: UploadFile, max_mb: float) -> bytes:
    """Read an upload in 1 MB chunks and stop with a 413 as soon as it passes
    max_mb, instead of buffering an arbitrarily large body first."""
    limit = int(max_mb * 1024 * 1024)
    chunks, total = [], 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=413, detail=f"File too large. Maximum allowed: {max_mb:g}MB.")
        chunks.append(chunk)
    return b"".join(chunks)


def _server_error(status: int, public_msg: str) -> HTTPException:
    """Log the active exception in full, return a client-safe HTTPException.
    Raw exception text (paths, SQL, provider responses, config values) stays
    in the server log instead of being sent to the browser."""
    logger.exception(public_msg)
    return HTTPException(status_code=status, detail=public_msg)


def _server_error_body(public_msg: str) -> dict:
    logger.exception(public_msg)
    return {"error": public_msg}


def _cleanup_file(path: str) -> None:
    """Delete a temp upload file, logging any unexpected errors."""
    try:
        if os.path.exists(path):
            os.remove(path)
    except FileNotFoundError:
        pass
    except Exception as e:
        logger.warning("Failed to delete temp file %s: %s", path, e)


def _validate_webhook_url(url: str) -> None:
    """Raise HTTPException(400) unless the URL is safe for the server to call:
    http(s) only, and the host must not be or resolve to a private, loopback,
    link-local or metadata address (core/url_safety.py)."""
    from core.url_safety import validate_outbound_url, UnsafeURLError
    try:
        validate_outbound_url(url, label="Webhook URL")
    except UnsafeURLError as e:
        raise HTTPException(400, str(e))


def _clean_webhook(raw: str) -> Optional[str]:
    """Form value → validated webhook URL or None. Every route that accepts
    notify_webhook goes through this (previously only /upload validated)."""
    url = (raw or "").strip()
    if not url:
        return None
    _validate_webhook_url(url)
    return url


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
        f"{status_emoji} QAVA — Job {'Complete' if is_complete else 'Failed'}\n"
        f"Type: {job.job_type} | ID: {job.job_id[:8]}\n"
        f"{detail}\n"
        f"Time: {job.stats.get('elapsed_seconds', 0):.1f}s"
    )
    try:
        # Re-checked at send time too: covers jobs queued before validation
        # existed and hostnames whose DNS changed since submission. Pinned to
        # the validated IP so a DNS record that changes between this check
        # and the connect can't retarget the request (DNS rebinding).
        from core.url_safety import resolve_pinned_target
        pinned = await asyncio.to_thread(resolve_pinned_target, webhook_url, label="Webhook URL")
        import httpx as _httpx
        async with _httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            await client.post(pinned.request_url, json={"text": text},
                               headers=pinned.extra_headers, extensions=pinned.extensions)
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
            raise DocumentParseError(
                "No readable text was found in this document. If it is a scan or an image-only file, "
                "run OCR or export a text version; if it is password-protected, remove the password; "
                "then upload it again."
            )
        for _parse_warning in parsed.warnings:
            _job_log(job, _parse_warning, level="warning")
        if parsed.char_count > 400_000:
            _job_log(job, (
                f"Large document ({parsed.char_count:,} characters): expect roughly "
                f"{parsed.char_count // 28_000 + 1} extraction calls followed by generation — this can take "
                f"a long time and use a lot of API quota. Consider uploading it in smaller parts."), level="warning")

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
            include_test_data_catalog=bool(params.get("test_data_catalog_allowed")),   # VAPT-009
        )

        # ── Step 4: Extract requirements ──
        _update_job(job, JobStatus.ANALYZING, 30, "Analyzing document...")

        def _progress_cb(msg, frac=None):
            # Perf finding (2026-07-13): this used to only append to the log
            # (list.append is GIL-safe from a worker thread) — job.progress
            # itself stayed frozen at whatever _update_job last set for the
            # entire extraction/generation phase (often the majority of real
            # wall-clock time on a multi-section/multi-chunk document), so
            # the numeric bar had no relationship to real completion. `frac`
            # (0.0-1.0 completion within the CURRENT phase, passed by
            # extract_requirements/generate_test_cases's per-section/
            # per-chunk completion loops) is now mapped into that phase's
            # percentage band based on job.status, which _update_job already
            # set correctly before each of these calls (ANALYZING before
            # extract_requirements, GENERATING before generate_test_cases).
            if job.cancelled:
                return      # cancelled: workers are winding down, don't touch the job's final state
            _job_log(job, msg)
            if frac is None:
                return
            if job.status == JobStatus.ANALYZING:
                pct = 20 + int(35 * frac)  # extraction section-loop band
            elif job.status == JobStatus.GENERATING:
                pct = 62 + int(18 * frac)  # chunk/section generation band
            else:
                return
            if pct > job.progress:
                job.progress = pct
                job.message = msg

        requirements = await asyncio.to_thread(
            extract_requirements, client, provider, model, parsed, params,
            project_config=project_cfg, progress_cb=_progress_cb,
            cancel_check=lambda: _job_should_stop(job),
        )
        if _job_should_stop(job):
            raise GenerationCancelled()

        req_count = len(requirements.get("functional_requirements", []))
        bp_count = len(requirements.get("business_processes", []))
        sec_count = len(requirements.get("_doc_sections", []))
        msg = (
            f"Found {sec_count} named sections. Generating test cases per section..."
            if sec_count > 1
            else f"Found {bp_count} business processes, {req_count} requirements. Generating test cases..."
        )
        _update_job(job, JobStatus.ANALYZING, 55, msg)

        # ── Step 5: Generate test cases (KB-first approach) ──
        # G1-1 Step 2 — revalidate scope right before the job's main KB
        # read/write phase (KB retrieval below, KB save at job completion),
        # not just at job creation.
        await _revalidate_job_scope(job, user_id)
        _update_job(job, JobStatus.GENERATING, 58, "Checking internal knowledge base for existing test cases...")
        kb_examples = []
        similar_tcs = []
        kb_sourced_tcs = []  # TCs pulled directly from KB with full steps

        detected_module = requirements.get("module", params.get("module", "AUTO"))
        detected_release = requirements.get("release", params.get("oracle_release", "AUTO"))
        try:
            kb_examples = await asyncio.to_thread(
                kb.retrieve_test_examples, detected_module, detected_release, params.get("doc_type", ""),
                caller_project_id=params.get("project_id"),
            )
            if kb_examples:
                logger.info(f"[Job {job_id[:8]}] Injecting {len(kb_examples)} KB examples into prompt")
        except Exception as _kbe_ex:
            logger.warning(f"[Job {job_id[:8]}] KB examples retrieval skipped: {_kbe_ex}")

        # ── KB-FIRST: static starter-library fallback for THIN documents only ──
        # Production Readiness plan, Step 3: the static per-module library
        # (knowledge_base/test_steps/{module}.json) is now indexed into
        # kb_tc_index (scripts/index_starter_library.py) and discoverable
        # through the same embedding-based, context-aware match engine every
        # real KB entry goes through (core/knowledge_base.py::
        # find_matches_for_requirements, called per-FR inside
        # generate_test_cases() below) — REUSE_AS_IS/ADAPT_TO_IMPLEMENTATION/
        # OPTIONAL_STANDARD_FUSION/NO_KB_MATCH decided per FR, not a blanket
        # per-module dump. That makes this wholesale block redundant for any
        # document with real extracted FRs to match against.
        #
        # The one case that engine can't help with is a document so thin it
        # extracts too few FRs to match against at all — nothing to look up.
        # This block now only fires then, as day-one/cold-start coverage,
        # still relevance-filtered and honestly tagged as before.
        import json as _json
        import re as _re
        from pathlib import Path as _Path
        _steps_dir = _Path(__file__).parent / "knowledge_base" / "test_steps"
        from core.knowledge_base import resolve_test_steps_file
        _fr_count = len(requirements.get("functional_requirements", []) or [])
        _steps_file = resolve_test_steps_file(detected_module, _steps_dir) if _fr_count < 3 else None
        if _fr_count >= 3:
            logger.info(f"[Job {job_id[:8]}] KB-first bulk load skipped — {_fr_count} FRs extracted, relying on the FR-based match engine instead")

        _STOPWORDS = {
            "with", "from", "that", "this", "into", "when", "have", "will",
            "shall", "must", "should", "system", "oracle", "fusion", "cloud",
            "process", "management", "manage", "test", "case", "user", "field",
        }

        def _keywords(text: str) -> set:
            return {
                w for w in _re.findall(r"[a-z]{4,}", (text or "").lower())
                if w not in _STOPWORDS
            }

        # Production Readiness plan, Step 1 — match against the document's own
        # NAMED business processes specifically, not the full pool of FR
        # description/business-rule text. The broader pool overlapped with
        # almost any document in the same module (confirmed live: 52/103
        # cases in a real Manufacturing run were quarterly release-feature
        # announcements — "workstation"/"work order"/"production" are common
        # enough to pass against any Manufacturing FR text). Named business
        # processes are what this document actually says it does, so they're
        # a much tighter relevance signal.
        _bp_name_keywords = set()
        for _bp in requirements.get("business_processes", []) or []:
            _bp_name_keywords |= _keywords(_bp.get("name", "") if isinstance(_bp, dict) else str(_bp))

        _doc_keywords = set(_bp_name_keywords)
        for _bp in requirements.get("business_processes", []) or []:
            if isinstance(_bp, dict):
                _doc_keywords |= _keywords(_bp.get("description", ""))
        for _fr in requirements.get("functional_requirements", []) or []:
            _doc_keywords |= _keywords(_fr.get("description", ""))
            _doc_keywords |= _keywords(" ".join(_fr.get("business_rules", []) or []))
        _doc_context_type = requirements.get("business_context_type", "")

        if _steps_file:
            try:
                _steps_data = _json.loads(_steps_file.read_text())
                for _tc_name, _step_info in _steps_data.items():
                    if not isinstance(_step_info, dict):
                        continue
                    _entry_keywords = _keywords(_tc_name) | _keywords(_step_info.get("sub_module", ""))
                    # Require 2+ shared terms, not just 1 — a single common inventory
                    # word (e.g. "item", "receive") overlaps almost everything in this
                    # module's library and filters out nothing.
                    #
                    # Primary gate: overlap with the document's own NAMED business
                    # processes (tight signal — what this document actually says it
                    # does). Only fall back to the broader FR-text pool when the
                    # document has no extracted business processes to match against
                    # at all, so a thin/sparse document isn't left with zero KB-first
                    # coverage just because process names weren't extracted.
                    _relevance_pool = _bp_name_keywords if _bp_name_keywords else _doc_keywords
                    if _relevance_pool and len(_entry_keywords & _relevance_pool) < 2:
                        # Not grounded in anything this document actually discusses —
                        # drop rather than pad the suite with unrelated generic content.
                        continue
                    _steps_raw = _step_info.get("steps", [])
                    _preconds  = _step_info.get("preconditions", [])
                    _expected  = _step_info.get("expected_final_outcome", "")
                    _test_data_raw = _step_info.get("test_data", {})
                    # Keep steps as list of dicts for output_builder compatibility
                    if isinstance(_steps_raw, list):
                        _steps_out = [
                            {"step_no": s.get("step_no", i+1),
                             "action": s.get("action", ""),
                             "navigation_path": s.get("navigation", s.get("navigation_path", "")),
                             "expected_result": s.get("expected_result", "")}
                            if isinstance(s, dict)
                            else {"step_no": i+1, "action": str(s), "expected_result": ""}
                            for i, s in enumerate(_steps_raw)
                        ]
                    else:
                        _steps_out = [{"step_no": 1, "action": str(_steps_raw), "expected_result": ""}]
                    _precond_str = "; ".join(_preconds) if isinstance(_preconds, list) else str(_preconds)
                    _test_data_str = "\n".join(f"{k}: {v}" for k,v in _test_data_raw.items() if v) if isinstance(_test_data_raw, dict) else str(_test_data_raw)
                    kb_sourced_tcs.append({
                        "tc_name":              _tc_name,
                        "steps":                _steps_out,
                        "preconditions":        _precond_str,
                        "expected_result":      _expected,
                        "test_data":            _test_data_str,
                        "module":               detected_module,
                        "sub_module":           _step_info.get("sub_module", ""),
                        "test_type":            "Positive",
                        "priority":             "Medium",
                        "source":               "KB",
                        "coverage_status":      "KB_VALIDATED",
                        "oracle_release":       detected_release,
                        "status":               "Not Executed",
                        "actual_result":        "",
                        "pillar":               "Functional",
                        "client_specific":      "NO",
                        # Honest classification: this is generic standard-library
                        # content, not grounded in this document's own requirements —
                        # never present it as equivalent to an FDD-traced CORE case.
                        "requirement_id":                  "",
                        "implementation_applicability":    "OPTIONAL_STANDARD",
                        "oracle_fusion_validity":          "VALID",
                        "kb_reuse_mode":                   "OPTIONAL_STANDARD_FUSION",
                        "synthetic_test_data":              True,
                        "business_context_type":           _doc_context_type,
                        "business_context_value":          "",
                        "applicability_rule": (
                            "Sourced from the generic Oracle Fusion standard-library "
                            "starter set, keyword-matched to this document's own "
                            "business processes/requirements but not confirmed as this "
                            "customer's specific implementation — review before treating "
                            "as customer-specific coverage."
                        ),
                    })
                if kb_sourced_tcs:
                    logger.info(f"[Job {job_id[:8]}] KB-first: loaded {len(kb_sourced_tcs)} pre-validated TCs for {detected_module} (matched {_steps_file.stem})")
            except Exception as _kbe:
                logger.warning(f"KB-first load failed: {_kbe}")

        # Per-TC retrieval: build query from FR descriptions
        try:
            fr_query = " ".join(
                str(fr.get("description", ""))
                for fr in requirements.get("functional_requirements", [])[:20]
            )
            if not fr_query.strip():
                fr_query = requirements.get("process_name", "") or params.get("module", "")
            if fr_query.strip():
                similar_tcs = await asyncio.to_thread(
                    kb.retrieve_relevant_test_cases, fr_query, detected_module, 10,
                    caller_project_id=params.get("project_id"),
                )
                if similar_tcs:
                    logger.info(f"[Job {job_id[:8]}] Found {len(similar_tcs)} similar TCs from library")
        except Exception as _kb_err:
            logger.warning(f"KB retrieval skipped: {_kb_err}")

        _update_job(job, JobStatus.GENERATING, 62, f"KB-first: {len(kb_sourced_tcs)} validated TCs loaded. Generating AI test cases for gaps...")
        try:
            test_data = await asyncio.to_thread(
                generate_test_cases, client, provider, model, requirements, params,
                kb_examples=kb_examples, similar_tcs=similar_tcs, project_config=project_cfg,
                progress_cb=_progress_cb, cancel_check=lambda: _job_should_stop(job),
            )
            ai_degraded = False
        except GenerationCancelled:
            raise       # not a provider failure: don't degrade to KB-only output, stop the job
        except Exception as _gen_err:
            if _halt_if_cost_error(job, _gen_err):
                raise GenerationCancelled()     # cost limit: stop honestly, never degrade to a "complete" KB-only result
            # Graceful degradation: when all AI providers are exhausted but we have
            # KB-validated test cases, return those rather than failing the whole job.
            if kb_sourced_tcs:
                logger.warning(
                    f"[Job {job_id[:8]}] AI generation failed ({_gen_err}); "
                    f"falling back to {len(kb_sourced_tcs)} KB-validated TCs only."
                )
                test_data = {"test_cases": [], "test_scenarios": [],
                             "generation_stats": {"ai_generation_failed": True}}
                ai_degraded = True
            else:
                raise

        if _job_should_stop(job):
            raise GenerationCancelled()

        # ── Merge KB-sourced TCs at the front of the output ──────────────────
        if kb_sourced_tcs:
            from datetime import date as _date
            _today = _date.today().strftime("%Y-%m-%d")
            module_prefix = (detected_module[:3] if detected_module and detected_module != "AUTO" else "KB").upper()
            for _i, _tc in enumerate(kb_sourced_tcs):
                _tc["s_no"]        = _i + 1
                _tc["tc_id"]       = f"{module_prefix}-KB-{_i+1:03d}"
                _tc["created_date"] = _today
                _tc.setdefault("summary", _tc.get("tc_name",""))
                _tc.setdefault("l2_process", detected_module)
                _tc.setdefault("tpl_applicable", "YES")
            # Re-number AI TCs to start after KB TCs
            ai_tcs = test_data.get("test_cases", [])
            for _j, _tc in enumerate(ai_tcs):
                _tc["s_no"]  = len(kb_sourced_tcs) + _j + 1
                _tc["tc_id"] = f"{module_prefix}-{len(kb_sourced_tcs)+_j+1:03d}"
            test_data["test_cases"] = kb_sourced_tcs + ai_tcs
            test_data.setdefault("generation_stats", {})["kb_sourced_count"] = len(kb_sourced_tcs)

        tc_count = len(test_data.get("test_cases", []))
        sc_count = len(test_data.get("test_scenarios", []))

        # ── Guard: no test cases generated ──
        if tc_count == 0:
            elapsed = time.time() - start_time
            # Distinguish "every extraction/generation call errored out"
            # (provider outage, exhausted billing, rate-limit) from "the AI
            # ran fine and genuinely found nothing" — these used to be
            # reported identically as "no_cases", which made the enterprise
            # cascade give up instead of retrying with the next provider,
            # even though the document itself was never actually analyzed.
            provider_outage = (
                requirements.get("_extraction_all_failed")
                or test_data.get("generation_stats", {}).get("_generation_all_failed")
            )
            job.status = JobStatus.FAILED
            job.progress = 0
            job.error = "provider_error" if provider_outage else "no_cases"
            job.message = (
                "The AI provider failed on every call for this document (outage, rate-limit, "
                "or billing issue) — retrying with another provider." if provider_outage else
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
            await asyncio.to_thread(_save_diagnostics_file, job_id, params.get("filename", ""), job.job_type,
                                    job.stats, test_cases=test_data.get("test_cases", []))
            await _db.upsert_job(job, user_id)
            logger.warning(f"[Job {job_id[:8]}] 0 test cases generated — marking as failed")
            return

        if ai_degraded:
            test_data.setdefault("generation_stats", {})["kb_only_fallback"] = True
        _update_job(
            job, JobStatus.BUILDING, 80,
            (f"AI unavailable — returning {tc_count} KB-validated test cases. Building output files..."
             if ai_degraded else
             f"Generated {sc_count} scenarios, {tc_count} test cases. Building output files...")
        )

        # ── Step 5: Build Excel + JSON + Word concurrently ──
        elapsed = time.time() - start_time
        excel_path, json_path, word_path = await asyncio.gather(
            asyncio.to_thread(build_excel, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_json, requirements, test_data, params, str(OUTPUT_DIR), elapsed),
            asyncio.to_thread(build_word, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
        )

        gen_stats = test_data.get("generation_stats", {})
        chunks_failed = gen_stats.get("chunks_failed", 0)
        chunks_attempted = gen_stats.get("chunks_attempted", 0)
        _gen_warnings = [w for w in (gen_stats.get("warnings") or []) if w]

        if job.cancelled:
            raise GenerationCancelled()      # cancelled while the files were building: don't resurrect the job
        job.status = JobStatus.COMPLETE
        job.progress = 100
        for _w in _gen_warnings:
            _job_log(job, _w, level="warning")
        if chunks_failed and chunks_attempted:
            # Some requirement groups never got a successful AI call (provider
            # rate-limit, token-size cap, transient error) — tc_count is still
            # > 0 so this isn't the "no_cases" failure path, but reporting a
            # plain "Complete!" here would hide that real coverage is missing.
            job.message = (
                f"Completed with gaps: {tc_count} test cases generated, but "
                f"{chunks_failed}/{chunks_attempted} requirement group(s) failed during "
                f"generation (rate limits or provider errors) and have no test cases. "
                f"Check the Traceability Matrix for uncovered requirements — consider "
                f"re-running to fill the gaps."
            )
            _job_log(job, job.message, level="warning")
        elif _gen_warnings:
            # e.g. document sections that could not be analysed, or a section
            # longer than the generation window — previously a clean "Complete!".
            job.message = (f"Complete with warnings: {sc_count} scenarios, {tc_count} test cases generated. "
                           + " ".join(_gen_warnings[:2]))
        else:
            job.message = f"Complete! {sc_count} scenarios, {tc_count} test cases generated."
        job.completed_at = time.time()
        job.output_excel_path = excel_path
        job.output_json_path = json_path
        job.output_word_path = word_path
        _final_tcs = test_data.get("test_cases", [])
        job.stats = {
            **test_data.get("generation_stats", {}),
            # Override, not just spread: every count below was computed
            # inside generate_test_cases() BEFORE the KB-first merge above
            # (line ~598) appended kb_sourced_tcs to test_data["test_cases"]
            # — spreading alone left the portal's stat cards showing the
            # pre-merge AI-only counts (e.g. 51 test cases, Positive/Validation/
            # Boundary/Security summing to only the AI-generated subset) while
            # the actual Excel/JSON output correctly had more (e.g. 103, with
            # every KB-first case hardcoded test_type="Positive"). Not
            # duplicates — a stale stats snapshot. Recomputed here from the
            # final merged list so the UI matches the downloaded files.
            "test_cases_count":      tc_count,
            "scenarios_count":       sc_count,
            "positive_count":        sum(1 for tc in _final_tcs if tc.get("test_type") == "Positive"),
            "negative_count":        sum(1 for tc in _final_tcs if tc.get("test_type") == "Validation"),
            "boundary_count":        sum(1 for tc in _final_tcs if tc.get("test_type") == "Boundary"),
            "security_count":        sum(1 for tc in _final_tcs if tc.get("test_type") == "Security"),
            "integration_count":     sum(1 for tc in _final_tcs if tc.get("test_type") == "Integration"),
            "reconciliation_count":  sum(1 for tc in _final_tcs if tc.get("test_type") == "Reconciliation"),
            "resilience_count":      sum(1 for tc in _final_tcs if tc.get("test_type") == "Resilience"),
            "requirements_covered":  len(set(tc.get("requirement_id", "") for tc in _final_tcs if tc.get("requirement_id"))),
            "elapsed_seconds": round(elapsed, 1),
            "doc_type": params["doc_type"],
            "char_count": parsed.char_count,
            "tables_found": parsed.tables_found,
            "detected_module": requirements.get("module", ""),
            "detected_release": requirements.get("release", ""),
        }
        # SME review gate: new cases go to the approval queue, not straight into
        # the live KB. Dedup runs inside queue_for_review — cases matching an
        # existing KB case are dropped. KB entry/KG/index happen on approval.
        try:
            # Cases the quality gate found unusable (no steps / expected results,
            # unadapted other-customer data, literal template text) stay in the
            # job's files but are not queued for SME approval.
            _queue_data, _unreviewable = reviewable_cases(test_data)
            if _unreviewable:
                job.stats["review_excluded"] = _unreviewable
            rq = await asyncio.to_thread(kb.queue_for_review, requirements, _queue_data, params, job.stats,
                                          project_id=params.get("project_id"))
            if rq.get("queued"):
                job.stats["review_queued"] = rq["queued"]
                job.stats["duplicates_skipped"] = rq.get("duplicates_skipped", 0)
                logger.info(f"[Job {job_id[:8]}] {rq['queued']} cases queued for SME review "
                            f"({rq.get('duplicates_skipped', 0)} duplicates skipped)")
        except Exception as _kb_err:
            logger.warning(f"[Job {job_id[:8]}] Review queue save skipped: {_kb_err}")
        # Knowledge-graph ingestion: additive, best-effort — a graph write failure
        # must never fail the job itself, same posture as the review-queue save
        # above. Only fires when this job is attached to a project; the common
        # case today (no project chosen) intentionally writes nothing, since
        # there's no project-scoped graph to attach a one-off job's knowledge to.
        if job.project_id is not None:
            try:
                from core.knowledge_graph.graph import KnowledgeGraph
                from core.knowledge_graph.ingestion import submit_observations
                from core.knowledge_graph.producers.test_generation import build_observation_batch
                _batch = build_observation_batch(str(job.project_id), job_id, requirements, test_data.get("test_cases", []))
                _ing = await asyncio.to_thread(submit_observations, KnowledgeGraph(), _batch)
                logger.info(f"[Job {job_id[:8]}] KG ingest: +{_ing.entities_created} new, "
                            f"{_ing.entities_merged} merged, {_ing.edges_written} edges"
                            + (f", {len(_ing.errors)} errors" if _ing.errors else ""))
            except Exception as _kg_err:
                logger.warning(f"[Job {job_id[:8]}] KG ingestion skipped: {_kg_err}")
        # (file write off the event loop: the diagnostics payload carries the
        # whole LLM call trace and can be large)
        await asyncio.to_thread(_save_diagnostics_file, job_id, params.get("filename", ""), job.job_type,
                                job.stats, test_cases=_final_tcs)
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.info(
            f"[Job {job_id[:8]}] ✅ Complete in {elapsed:.1f}s — "
            f"{tc_count} test cases, {sc_count} scenarios"
        )

    except GenerationCancelled:
        # DELETE /jobs/{id} (or a SEC-080 cost checkpoint) already set FAILED and
        # the reason; nothing more is spent and no output is built. Persist so
        # history shows it.
        await _db.upsert_job(job, user_id)
        logger.info(f"[Job {job_id[:8]}] stopped ({job.error or 'cancelled'})")

    except Exception as e:
        _halt_if_cost_error(job, e)
        if job.cancelled:
            await _db.upsert_job(job, user_id)      # a late error in a job the user already cancelled
            logger.info(f"[Job {job_id[:8]}] error after cancellation ignored: {e}")
        else:
            job.status = JobStatus.FAILED
            # job.error keeps the sanitized raw text on purpose: the enterprise
            # cascade matches provider-failure signatures in it (circuit breaker).
            job.error = _sanitize_error(str(e))[:500]
            job.progress = 0
            job.no_retry = isinstance(e, DocumentParseError)
            # What the user reads: what failed + what to try (core/testgen_support.py).
            job.message = f"Failed: {friendly_generation_error(e)}"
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
        # G1-1 Step 2 — revalidate scope right before the job's main KB
        # read/write phase (KB retrieval below, KB save at job completion),
        # not just at job creation.
        await _revalidate_job_scope(job, user_id)
        _update_job(job, JobStatus.ANALYZING, 30, "Analyzing release notes...")
        kb_impact_examples = []
        try:
            kb_impact_examples = await asyncio.to_thread(
                kb.retrieve_impact_examples, params.get("module", "All"), params.get("oracle_release", "AUTO"),
                caller_project_id=params.get("project_id"),
            )
            if kb_impact_examples:
                logger.info(f"[Job {job_id[:8]}] Injecting {len(kb_impact_examples)} KB impact examples")
        except Exception as _kb_err:
            logger.warning(f"KB retrieval skipped: {_kb_err}")

        # Wave 3 Packet 1F — fetch the platform-wide integration catalog
        # (grounded=true rows only feed the classification pass; see
        # core/integration_status.py's own docstring — this is NOT
        # per-project despite accepting a project_id param, stated honestly
        # rather than implying a per-project fetch that doesn't exist).
        project_integration_rows = []
        try:
            from core.integration_status import get_integration_status_dashboard
            _dashboard = await asyncio.to_thread(get_integration_status_dashboard)
            project_integration_rows = [
                r for r in _dashboard.get("integrations", []) if r.get("grounded")
            ]
        except Exception as _integ_err:
            logger.debug("[Job %s] Integration catalog fetch skipped: %s", job_id[:8], _integ_err)

        if _job_should_stop(job):       # SEC-080 checkpoint before the analysis passes
            await _db.upsert_job(job, user_id)
            return
        impact_data = await asyncio.to_thread(
            analyze_release_impact, client, provider, model, release_text, params,
            kb_examples=kb_impact_examples,
            scope_provenance=params.get("scope_provenance"),
            project_integration_rows=project_integration_rows,
            stop_check=lambda: _job_should_stop(job),    # polled between passes / excerpts
        )
        if job.cancelled:
            # Cancelled, or a cost checkpoint fired mid-run: the job is already
            # FAILED with its reason. Remaining passes were never started; the
            # partial result is not built, linked or saved to the KB.
            await _db.upsert_job(job, user_id)
            return

        stats = impact_data.get("stats", {})
        _update_job(
            job, JobStatus.BUILDING, 75,
            f"Analysis complete: {stats.get('total_impacted_modules', 0)} modules impacted. Building reports..."
        )

        # Packet 1E — pass the request-time scope-provenance capture through
        # into the persisted analysis dict (build_impact_json wraps this
        # verbatim), so the Impact Analysis Detail page can read it back for
        # any historical job, not just the in-session one. Purely additive:
        # every other key in impact_data is exactly what analyze_release_impact
        # returned, unchanged.
        if params.get("scope_provenance"):
            impact_data["scope_provenance"] = params["scope_provenance"]

        # ── Step 3: Build Excel + JSON + Word concurrently ──
        elapsed = time.time() - start_time
        excel_path, json_path, word_path = await asyncio.gather(
            asyncio.to_thread(build_impact_excel, impact_data, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_impact_json, impact_data, params, str(OUTPUT_DIR), elapsed),
            asyncio.to_thread(build_impact_word, impact_data, params, job_id, str(OUTPUT_DIR)),
        )

        job.status = JobStatus.COMPLETE
        job.progress = 100
        # Honest about incomplete analyses: a partial / empty result never reads
        # "Complete! 0 modules" (core.impact_result_utils.describe_impact_outcome).
        job.message = describe_impact_outcome(impact_data)
        _analysis_complete = impact_data.get("analysis_complete", True) is not False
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
            "ai_capabilities_count": stats.get("ai_capabilities_count", 0),
            "critical_count": stats.get("critical_count", 0),
            "opt_in_required_count": stats.get("opt_in_required_count", 0),
            "redwood_changes_count": stats.get("redwood_changes_count", 0),
            "coverage_gaps": len(impact_data.get("coverage_gaps", [])),
        }
        # A partial / not-assessed analysis is NEVER published as the project's
        # release assessment (it overwrote a real 26C result with a 0-finding 26D
        # one in the 2026-10-05 incident) and never saved to the KB as a future
        # few-shot example; it stays reachable from job history only.
        if job.project_id is not None and _analysis_complete:
            try:
                from core.project_config import save_presentation_config
                await asyncio.to_thread(
                    save_presentation_config, job.project_id,
                    {"latest_release_assessment_job_id": job_id},
                )
            except Exception as _link_err:
                logger.warning(f"[Job {job_id[:8]}] Release-assurance linkage skipped: {_link_err}")
        elif job.project_id is not None:
            logger.warning(f"[Job {job_id[:8]}] Incomplete analysis ({impact_data.get('analysis_status')}) — "
                           f"not linked as the project's release assessment")
        if _analysis_complete:
            try:
                await asyncio.to_thread(kb.save_impact_analysis, impact_data, params, job.stats,
                                         project_id=params.get("project_id"))
            except Exception as _kb_err:
                logger.warning(f"[Job {job_id[:8]}] KB save skipped: {_kb_err}")
        # 2026-07-30 — same cross-machine diagnostics file the test-generation
        # job already writes (logs/diagnostics/{job_id}.json); impact-analysis
        # jobs previously never wrote one at all. job.stats already carries
        # the "diagnostics" sub-dict built in analyze_release_impact() (env
        # fingerprint, KB state, per-pillar-group trace, full LLM call trace).
        _save_diagnostics_file(job_id, params.get("filename", "release_notes"), job.job_type, job.stats)
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.info(
            f"[Job {job_id[:8]}] ✅ Impact analysis complete in {elapsed:.1f}s — "
            f"{stats.get('total_impacted_modules', 0)} modules"
        )

    except Exception as e:
        _halt_if_cost_error(job, e)
        if job.cancelled:       # cancelled / cost limit: keep the reason already recorded
            await _db.upsert_job(job, user_id)
            logger.info(f"[Job {job_id[:8]}] impact job stopped ({job.error}): {e}")
            return
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(e))}"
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
            # Called before each frame batch and before consolidation, outside the
            # analyzer's per-batch try: raising here stops further vision calls (SEC-080).
            if _job_should_stop(job):
                raise GenerationCancelled()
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

        if job.cancelled:
            raise GenerationCancelled()
        steps_count = len(test_case.get("steps", []))
        _video_warnings = list(test_case.get("analysis_warnings") or [])
        job.status = JobStatus.COMPLETE
        job.progress = 100
        job.message = (f"Complete! {steps_count} test steps extracted from video."
                       + (f" {len(_video_warnings)} note(s) on what could not be covered — see the Excel summary."
                          if _video_warnings else ""))
        job.completed_at = time.time()
        job.output_excel_path = excel_path
        job.output_json_path = json_path
        job.stats = {
            "analysis_warnings": _video_warnings,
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
            await asyncio.to_thread(kb.save_video_analysis, test_case, params, job.stats,
                                     project_id=params.get("project_id"))
        except Exception as _kb_err:
            logger.warning(f"[Job {job_id[:8]}] Video KB save skipped: {_kb_err}")
        # Knowledge-graph ingestion: additive, best-effort — same posture as the
        # test-generation job's KG hook above. Only fires when this job is
        # attached to a project.
        if job.project_id is not None:
            try:
                from core.knowledge_graph.graph import KnowledgeGraph
                from core.knowledge_graph.ingestion import submit_observations
                from core.knowledge_graph.producers.video_discovery import build_observation_batch
                _batch = build_observation_batch(str(job.project_id), job_id, test_case)
                _ing = await asyncio.to_thread(submit_observations, KnowledgeGraph(), _batch)
                logger.info(f"[Job {job_id[:8]}] KG ingest: +{_ing.entities_created} new, "
                            f"{_ing.entities_merged} merged, {_ing.edges_written} edges"
                            + (f", {len(_ing.errors)} errors" if _ing.errors else ""))
            except Exception as _kg_err:
                logger.warning(f"[Job {job_id[:8]}] KG ingest skipped: {_kg_err}")
        await _db.upsert_job(job, user_id)
        logger.info(f"[Job {job_id[:8]}] Video analysis complete in {elapsed:.1f}s — {steps_count} steps")

    except Exception as e:
        _halt_if_cost_error(job, e)
        if job.cancelled:       # cancelled / cost limit: keep the reason already recorded
            await _db.upsert_job(job, user_id)
            logger.info(f"[Job {job_id[:8]}] video job stopped ({job.error})")
            return
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(e))}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] Video job failed: {e}")
    finally:
        _cleanup_file(file_path)


# ─── Background: Automated Execution Job (Phase 4) ───────────────────────────

async def run_execution_job(job_id: str, run_id: str, project_id: int, tc_entity_id: str,
                             definition: dict, environment: str, user_id: int = 0):
    """Loads the approved ExecutableTest, runs it through automation/runner.py
    with the real Fusion adapter, writes execution_runs/execution_steps,
    appends a test_execution_records row (source='automated'), and pushes
    both the new execution_run producer and the existing execution_feedback
    producer so the process-level rollup and the Process Map pick up the
    result — same best-effort KG posture as every other job type."""
    job = JOB_STORE[job_id]
    start_time = time.time()
    try:
        _update_job(job, JobStatus.ANALYZING, 10, "Preparing execution environment...")

        from automation.executable_step import ExecutableTest
        from automation.runner import run_execution

        executable_test = ExecutableTest.from_dict(definition)
        artifact_dir = str(OUTPUT_DIR / "execution_runs" / run_id)

        # Adapter selection: the real Playwright/Fusion adapter when this server is
        # actually configured for it (ENABLE_FUSION_EXECUTION + real credentials);
        # otherwise MockAdapter — still a real execution through this exact
        # pipeline (real DB rows, real KG updates, real evidence engine
        # classification), just without a real browser target. The adapter
        # identity is recorded on execution_runs.adapter for logs/diagnostics only
        # — never the client-facing execution label (Phase 5 plan §9/§18).
        if settings.enable_fusion_execution:
            from automation.fusion_playwright_adapter import FusionPlaywrightAdapter
            adapter = FusionPlaywrightAdapter(run_id=run_id, artifact_dir=artifact_dir)
        else:
            from automation.mock_adapter import MockAdapter
            adapter = MockAdapter(
                force_fail_step=int(definition.get("force_fail_step") or 0),
                force_fail_message=definition.get("force_fail_message") or "",
            )

        # Wave 2 Packet 2.2 (ADR-043/060): environment capability-ceiling
        # enforcement — gated behind ENABLE_ENVIRONMENT_CAPABILITY_GATE
        # (default false: no environment_profiles rows exist yet for any
        # live project, so enforcing before profiles are seeded would
        # reject every real execution). When on: resolve the environment
        # profile this run is bound to, and reject BEFORE dispatching the
        # adapter if the effective capability level doesn't clear L3 — this
        # route's own EXECUTE_AUTOMATION RBAC dependency already ran before
        # this background task was even scheduled, so caller_can_execute is
        # always True here; the gate still models it explicitly for
        # defense-in-depth and so the check reads the same at every call site.
        if settings.enable_environment_capability_gate:
            from core.audit import audit_log, AuditEvent
            from core.capability_gate import authorize_execution
            env_profile = await _db.get_environment_profile_by_name(project_id, environment)
            if not env_profile:
                _update_job(job, JobStatus.FAILED, 100, f"No environment profile named '{environment}' for this project.")
                job.error = f"No active environment profile named '{environment}' is configured for this project."
                job.result = {"run_id": run_id, "overall_status": "ABORTED"}
                await _db.upsert_job(job, user_id)
                audit_log(AuditEvent.PERMISSION_DENIED, user_id=user_id, project_id=str(project_id),
                          resource_id=run_id, metadata={"reason": "no matching environment profile", "environment": environment})
                return
            descriptor = adapter.discover_capabilities()
            from dataclasses import asdict as _asdict
            gate_result = authorize_execution(
                environment_profile=env_profile,
                adapter_descriptor=_asdict(descriptor),
                caller_can_execute=True,
                action_class=definition.get("action_class", "default"),
                fusion_execution_enabled=settings.enable_fusion_execution,
            )
            if not gate_result.ok:
                _update_job(job, JobStatus.FAILED, 100, f"Execution blocked by capability gate: {gate_result.reason}")
                job.error = gate_result.reason
                job.result = {"run_id": run_id, "overall_status": "ABORTED"}
                await _db.upsert_job(job, user_id)
                audit_log(AuditEvent.PERMISSION_DENIED, user_id=user_id, project_id=str(project_id),
                          resource_id=run_id, metadata={"reason": gate_result.reason, "environment": environment})
                return

        _update_job(job, JobStatus.ANALYZING, 30, "Running automated test steps...")
        await _revalidate_execution_scope(project_id, user_id)
        result = await asyncio.to_thread(run_execution, run_id, executable_test, adapter, artifact_dir,
                                          None, str(project_id))
        await _revalidate_execution_scope(project_id, user_id)
        # Pre-push hardening: automation/runner.py can set observed_message
        # from a raw caught exception (str(e)) or a step's error_message,
        # either of which may embed request/auth details. Sanitize once
        # here so every downstream use (complete_execution_run below AND
        # create_execution_record's notes=) gets the redacted value.
        result["observed_message"] = _sanitize_error(result.get("observed_message", ""))

        _update_job(job, JobStatus.BUILDING, 80, "Recording evidence...")
        for sr in result["step_results"]:
            await _db.create_execution_step(
                run_id=run_id, step_no=sr.step_no, action=executable_test.steps[sr.step_no - 1].action,
                target_description=executable_test.steps[sr.step_no - 1].target, status=sr.status,
                started_at=sr.started_at, completed_at=sr.completed_at,
                error_message=sr.error_message, screenshot_path=sr.screenshot_path, page_url=sr.page_url,
            )
        await _db.complete_execution_run(
            run_id=run_id, overall_status=result["overall_status"], page_url=result["page_url"],
            observed_message=result["observed_message"], failure_classification=result["failure_classification"],
            failure_classification_source=result["failure_classification_source"],
            trace_path=result["trace_path"], log_path=result["log_path"],
        )

        _STATUS_TO_RESULT = {"PASSED": "pass", "FAILED": "fail"}
        exec_result = _STATUS_TO_RESULT.get(result["overall_status"], "blocked")  # ABORTED/ERROR → blocked
        await _db.create_execution_record(
            project_id=project_id, job_id=definition.get("job_id", ""), tc_id=definition.get("tc_id", ""),
            tc_name=definition.get("tc_name", ""), bp_key="", result=exec_result,
            notes=result["observed_message"], executed_by=user_id,
            failure_type=result["failure_classification"] or "", source="automated", run_id=run_id,
        )

        # Best-effort KG update: new EXECUTION_RUN entity + EXECUTED edge, then
        # the existing execution_feedback rollup — same posture as every other
        # KG hook in this file (never fails the job itself).
        try:
            from core.knowledge_graph.graph import KnowledgeGraph
            from core.knowledge_graph.ingestion import submit_observations
            from core.knowledge_graph.entity_types import EntityType
            from core.knowledge_graph.relations import Relation
            kg = KnowledgeGraph()
            tc_entity = kg.get_entity(tc_entity_id)
            if tc_entity:
                run_row = await _db.get_execution_run(run_id)
                from core.knowledge_graph.producers.execution_run import build_observation_batch as build_run_batch
                tc_source_ref = (tc_entity.get("props") or {}).get("_meta", {}).get("source_ref", "")
                _batch = build_run_batch(str(project_id), run_row, tc_entity_id, tc_entity["name"], tc_source_ref)
                await asyncio.to_thread(submit_observations, kg, _batch)

                processes = kg.traverse(tc_entity_id, Relation.TESTS, direction="outgoing", depth=1)
                bp_key = None
                direct_process = next((e for e in processes if e["type"] == EntityType.PROCESS.value), None)
                if direct_process:
                    bp_key = direct_process["id"]
                else:
                    requirement = next((e for e in processes if e["type"] == EntityType.REQUIREMENT.value), None)
                    if requirement:
                        parents = kg.traverse(requirement["id"], Relation.PART_OF, direction="outgoing",
                                               depth=1, entity_type_filter=EntityType.PROCESS)
                        if parents:
                            bp_key = parents[0]["id"]
                if bp_key:
                    bp_entity = kg.get_entity(bp_key)
                    if bp_entity:
                        summary = await _db.get_execution_summary_for_project(project_id)
                        from core.knowledge_graph.producers.execution_feedback import build_observation_batch as build_feedback_batch
                        _fb_batch = build_feedback_batch(str(project_id), bp_key, bp_entity["name"],
                                                          summary.get(bp_key, {}), definition.get("job_id", ""))
                        await asyncio.to_thread(submit_observations, kg, _fb_batch)
        except Exception as _kg_err:
            logger.warning(f"[Job {job_id[:8]}] Execution KG update skipped: {_kg_err}")

        elapsed = time.time() - start_time
        job.status = JobStatus.COMPLETE
        job.progress = 100
        job.message = f"Execution {result['overall_status']} in {elapsed:.1f}s"
        job.completed_at = time.time()
        job.result = {"run_id": run_id, "overall_status": result["overall_status"]}
        job.stats = {"overall_status": result["overall_status"], "elapsed_seconds": round(elapsed, 1),
                     "step_count": len(result["step_results"]),
                     "failure_classification": result["failure_classification"]}
        await _db.upsert_job(job, user_id)
        logger.info(f"[Job {job_id[:8]}] Automated execution {result['overall_status']} — run {run_id[:8]}")

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(e))}"
        await _db.complete_execution_run(run_id=run_id, overall_status="ERROR",
                                          observed_message=_sanitize_error(str(e)))
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] Automated execution job failed: {e}")


async def run_flow_execution_job(job_id: str, run_id: str, project_id: int, version_id: int,
                                  environment: str, user_id: int):
    """Wave 3 Packet 3.6 (ADR-070) — background wrapper around
    core.flow_execution_engine.execute_flow_version(), mirroring
    run_execution_job's exact shape (Job/JOB_STORE tracking here in app.py;
    authorize+run+persist business logic lives in core/). Deliberately does
    NOT post to the Knowledge Graph or test_execution_records — those are
    tc_entity-centric today and a flow version isn't a tc_entity; wiring
    flow executions into the KG is out of scope for this packet (see
    docs/DECISIONS.md ADR-070) and can be added later without touching this
    function's persistence contract."""
    job = JOB_STORE[job_id]
    start_time = time.time()
    try:
        _update_job(job, JobStatus.ANALYZING, 20, "Authorizing and running flow version...")
        from core.flow_execution_engine import execute_flow_version
        await _revalidate_execution_scope(project_id, user_id)
        result = await execute_flow_version(
            project_id=project_id, version_id=version_id, run_id=run_id,
            triggered_by=user_id, environment=environment,
        )
        await _revalidate_execution_scope(project_id, user_id)
        # Pre-push hardening: same rationale as run_execution_job above —
        # sanitize once here so every downstream use of observed_message
        # gets the redacted value.
        result["observed_message"] = _sanitize_error(result.get("observed_message", ""))

        _update_job(job, JobStatus.BUILDING, 80, "Recording evidence...")
        steps_by_no = {s["step_no"]: s for s in result.get("steps", [])}
        for sr in result.get("step_results", []):
            step_def = steps_by_no.get(sr.step_no, {})
            await _db.create_execution_step(
                run_id=run_id, step_no=sr.step_no, action=step_def.get("action", ""),
                target_description=step_def.get("target", ""), status=sr.status,
                started_at=sr.started_at, completed_at=sr.completed_at,
                error_message=sr.error_message, screenshot_path=sr.screenshot_path, page_url=sr.page_url,
            )
        await _db.complete_execution_run(
            run_id=run_id, overall_status=result["overall_status"], page_url=result.get("page_url", ""),
            observed_message=result.get("observed_message", ""),
            failure_classification=result.get("failure_classification"),
            failure_classification_source=result.get("failure_classification_source", "SYSTEM"),
            trace_path=result.get("trace_path", ""), log_path=result.get("log_path", ""),
        )

        elapsed = time.time() - start_time
        job.status = JobStatus.COMPLETE
        job.progress = 100
        job.message = f"Flow execution {result['overall_status']} in {elapsed:.1f}s"
        job.completed_at = time.time()
        job.result = {"run_id": run_id, "overall_status": result["overall_status"]}
        job.stats = {"overall_status": result["overall_status"], "elapsed_seconds": round(elapsed, 1),
                     "step_count": len(result.get("step_results", [])),
                     "failure_classification": result.get("failure_classification")}
        await _db.upsert_job(job, user_id)
        logger.info(f"[Job {job_id[:8]}] Flow execution {result['overall_status']} — run {run_id[:8]}")

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(e))}"
        await _db.complete_execution_run(run_id=run_id, overall_status="ERROR",
                                          observed_message=_sanitize_error(str(e)))
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] Flow execution job failed: {e}")


async def run_batch_job(batch_id: str, file_entries: list, params: dict):
    """Process each file in a ZIP batch sequentially. file_entries: list of (filename, file_path)."""
    batch = BATCH_JOB_STORE[batch_id]

    for filename, file_path in file_entries:
        job_id = str(uuid.uuid4())

        file_params = {**params, "original_filename": filename}
        sub_job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(file_params))
        await _track_job(sub_job, params.get("user_id", 0))

        result = SubJobResult(filename=filename, job_id=job_id)
        batch.sub_jobs.append(result)

        if _job_should_stop(sub_job):
            # SEC-080: daily AI cost limit reached — don't start the remaining files.
            _cleanup_file(file_path)
            await _db.upsert_job(sub_job, params.get("user_id", 0))
            result.status = str(sub_job.status)
            result.error = sub_job.error
            continue

        try:
            # user_id was not passed, so every sub-job was persisted to history
            # under user 0 — invisible to the person who uploaded the batch.
            await run_generation_job(job_id, file_path, file_params, params.get("user_id", 0))
        except Exception as e:
            logger.warning(f"Batch sub-job {job_id[:8]} ({filename}) failed: {e}")

        result.status = str(sub_job.status)
        result.error = sub_job.error

    # Build ZIP of all Excel outputs — in a worker thread, straight to disk (it
    # was built in an in-memory buffer on the event loop), and guarded: an
    # exception here used to leave the batch "processing" forever.
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = str(OUTPUT_DIR / f"batch_{batch_id[:8]}_{timestamp}.zip")

    def _build_batch_zip() -> None:
        with _zipfile.ZipFile(zip_path, "w", _zipfile.ZIP_DEFLATED) as zzip:
            for sub in batch.sub_jobs:
                j = JOB_STORE.get(sub.job_id)
                if j and j.output_excel_path and os.path.exists(j.output_excel_path):
                    zzip.write(j.output_excel_path, Path(j.output_excel_path).name)
                if j and j.output_json_path and os.path.exists(j.output_json_path):
                    zzip.write(j.output_json_path, Path(j.output_json_path).name)

    succeeded = sum(1 for s in batch.sub_jobs if s.status == "complete")
    failed = len(batch.sub_jobs) - succeeded
    try:
        await asyncio.to_thread(_build_batch_zip)
        batch.output_zip_path = zip_path
    except Exception as e:
        logger.exception(f"Batch {batch_id[:8]}: could not build the result ZIP: {e}")
        succeeded = 0       # nothing downloadable as a batch; per-file results are still in each job
    batch.completed_at = time.time()
    batch.status = "complete" if failed == 0 and batch.output_zip_path else ("failed" if succeeded == 0 else "partial")
    logger.info(f"Batch {batch_id[:8]} complete: {succeeded} succeeded, {failed} failed.")


# ─── Enterprise: cascade wrapper helper ───────────────────────────────────────

async def _reject_zip_bomb(data: bytes) -> None:
    """422 if *data* is a ZIP container (.docx/.xlsx/.xlsm/.pptx/.zip) that would
    expand to an unsafe size. Call it on every upload before anything parses
    it (VAPT-007); _write_temp_file already does."""
    from core.security_utils import UnsafeUploadError, check_zip_bomb
    try:
        await asyncio.to_thread(check_zip_bomb, data)
    except UnsafeUploadError as _e:
        raise HTTPException(status_code=422, detail=str(_e))


async def _reject_unsafe_content(data: bytes, filename: str = "") -> None:
    """422 on a content-scan hit (G2-13: EICAR signature always, ClamAV when
    ENABLE_CLAMAV_SCAN=true and installed). _write_temp_file already does
    this for every upload that goes through it."""
    from core.upload_scan import UnsafeUploadContentError, scan_upload
    try:
        await asyncio.to_thread(scan_upload, data, filename=filename)
    except UnsafeUploadContentError as _e:
        raise HTTPException(status_code=422, detail=str(_e))


async def _write_temp_file(filename: str, data: bytes) -> str:
    """Write *data* to a uniquely-named temp file under UPLOAD_DIR and return its path."""
    # .docx/.xlsx/.zip are ZIP containers: refuse decompression bombs before any parser opens them
    await _reject_zip_bomb(data)
    await _reject_unsafe_content(data, filename)
    safe_name = f"{uuid.uuid4()}_{Path(filename).name}"
    file_path = str(UPLOAD_DIR / safe_name)
    async with aiofiles.open(file_path, "wb") as fh:
        await fh.write(data)
    return file_path


async def _run_enterprise_cascade(
    job_id: str,
    runner,
    providers: list,
    user_id: int,
    label: str = "Enterprise",
) -> None:
    """
    Generic cascade driver: try each (provider, api_key, model) in *providers*
    calling *runner(job_id, provider, api_key, model, user_id)* until one succeeds.

    *runner* is a coroutine factory — a callable that returns a coroutine.
    The job is marked FAILED if all providers are exhausted.
    """
    if not providers:
        job = JOB_STORE[job_id]
        job.status = JobStatus.FAILED
        job.error = "No enterprise AI provider keys configured on the server."
        job.message = "Enterprise configuration error: no AI provider keys found."
        await _db.upsert_job(job, user_id)
        return

    for attempt, (provider, api_key, model) in enumerate(providers):
        job = JOB_STORE.get(job_id)
        if not job:
            return

        if attempt > 0:
            job.status = JobStatus.QUEUED
            job.error = None
            job.progress = 0
            job.message = "Retrying..."
            _job_log(job, f"Trying provider {attempt + 1}/{len(providers)}: {provider}")
            logger.info(f"[{label} {job_id[:8]}] Trying provider {attempt + 1}/{len(providers)}: {provider}")

        await runner(provider, api_key, model)

        job = JOB_STORE.get(job_id)
        if not job:
            return
        if job.cancelled:
            return          # user cancelled: never resurrect the job on the next provider
        if job.status == JobStatus.COMPLETE:
            _job_log(job, f"Succeeded with provider: {provider}")
            logger.info(f"[{label} {job_id[:8]}] Success with: {provider}")
            return
        if job.no_retry:
            logger.info(f"[{label} {job_id[:8]}] failed on the input document, not the provider — not retrying")
            return
        if job.error == "no_cases":
            _job_log(job, f"{provider} found no extractable content — not retrying other providers.", level="warning")
            logger.info(f"[{label} {job_id[:8]}] 0 cases from {provider} — not retrying")
            return
        from core.enterprise_provider import mark_provider_failure
        mark_provider_failure(provider, job.error or "")
        _job_log(job, f"Provider {provider} failed ({job.error}) — trying next provider...", level="warning")
        logger.warning(f"[{label} {job_id[:8]}] Provider {provider} failed (error={job.error!r}), trying next...")

    _job_log(job, "All configured providers failed.", level="error")
    logger.error(f"[{label} {job_id[:8]}] All providers exhausted")


# ─── Enterprise: cascade wrapper jobs ─────────────────────────────────────────

async def run_enterprise_generation_job(job_id: str, file_bytes: bytes, original_filename: str, params: dict, user_id: int = 0):
    """Enterprise test generation: tries providers in cascade order, falls back on API failure."""
    providers = get_enterprise_providers()

    async def _runner(provider: str, api_key: str, model: str):
        file_path = await _write_temp_file(original_filename, file_bytes)
        attempt_params = {**params, "provider": provider, "api_key": api_key,
                          "model": model, "enterprise_provider": provider}
        await run_generation_job(job_id, file_path, attempt_params, user_id)

    await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="Enterprise")


async def run_enterprise_impact_job(job_id: str, release_text: str, params: dict, user_id: int = 0):
    """Enterprise impact analysis: tries providers in cascade order."""
    providers = get_enterprise_providers()

    async def _runner(provider: str, api_key: str, model: str):
        attempt_params = {**params, "provider": provider, "api_key": api_key,
                          "model": model, "enterprise_provider": provider}
        await run_impact_job(job_id, release_text, attempt_params, user_id)

    await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="Enterprise-Impact")


async def run_enterprise_video_job(job_id: str, file_bytes: bytes, original_filename: str, params: dict, user_id: int = 0):
    """Enterprise video analysis: tries vision-capable providers in cascade order."""
    providers = get_enterprise_providers(video=True)

    async def _runner(provider: str, api_key: str, model: str):
        file_path = await _write_temp_file(original_filename, file_bytes)
        attempt_params = {**params, "provider": provider, "api_key": api_key,
                          "model": model, "enterprise_provider": provider}
        await run_video_job(job_id, file_path, attempt_params, user_id)

    await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="Enterprise-Video")

    logger.error(f"[Enterprise {job_id[:8]}] All video providers exhausted")


# ─── Background: FDD Generation Job ──────────────────────────────────────────

async def run_fdd_job(job_id: str, file_entries: list, params: dict, user_id: int = 0):
    """
    FDD generation background job.
    file_entries: list of {"filename": str, "path": str}
    """
    from generators.fdd_generator import generate_fdd
    from generators.fdd_docx_export import build_fdd_docx
    from generators.fdd_pdf_export import build_fdd_pdf
    from generators.fdd_excel_export import build_fdd_excel

    job = JOB_STORE[job_id]
    start_time = time.time()

    try:
        _update_job(job, JobStatus.ANALYZING, 5, "Setting up AI provider...")
        provider, api_key, model = _resolve_ai_config(params)
        client = await asyncio.to_thread(create_ai_client, provider, api_key)

        def progress_fn(stage: str, pct: int, message: str):
            # Called between generate_fdd's LLM stages, outside its try blocks:
            # raising here stops further calls (SEC-080 cost checkpoint / cancel).
            if _job_should_stop(job):
                raise GenerationCancelled()
            status_map = {
                "extracting":    JobStatus.PARSING,
                "synthesizing":  JobStatus.ANALYZING,
                "generating":    JobStatus.GENERATING,
                "testcases":     JobStatus.GENERATING,
                "building":      JobStatus.BUILDING,
            }
            _update_job(job, status_map.get(stage, JobStatus.ANALYZING), pct, message)

        fdd_data = await asyncio.to_thread(
            generate_fdd, client, provider, model, file_entries, params, progress_fn
        )

        _update_job(job, JobStatus.BUILDING, 92, "Building DOCX, PDF and Excel...")
        elapsed = time.time() - start_time

        # Each export format is independent — a single format failing (e.g. an
        # optional dependency like reportlab missing) must not take down an
        # otherwise-successful job when Word/Excel generation worked fine.
        # return_exceptions=True + per-result handling keeps the job COMPLETE
        # with whichever formats actually built, instead of raising and
        # discarding a real FDD/test-case result over a PDF-only failure.
        _export_names = ["Word", "PDF", "Excel"]
        _export_results = await asyncio.gather(
            asyncio.to_thread(build_fdd_docx,  fdd_data, str(OUTPUT_DIR), job_id),
            asyncio.to_thread(build_fdd_pdf,   fdd_data, str(OUTPUT_DIR), job_id),
            asyncio.to_thread(build_fdd_excel, fdd_data, str(OUTPUT_DIR), job_id),
            return_exceptions=True,
        )
        word_path, pdf_path, excel_path = _export_results
        for _name, _result in zip(_export_names, _export_results):
            if isinstance(_result, Exception):
                logger.warning(f"[FDD {job_id[:8]}] {_name} export failed (continuing without it): {_result}")
        _failed_exports = [_n for _n, _r in zip(_export_names, _export_results) if isinstance(_r, Exception)]
        word_path  = None if isinstance(word_path, Exception) else word_path
        pdf_path   = None if isinstance(pdf_path, Exception) else pdf_path
        excel_path = None if isinstance(excel_path, Exception) else excel_path

        if job.cancelled:
            raise GenerationCancelled()
        stats = fdd_data.get("stats", {})

        # SME approval gate: surface which sections the model itself flagged
        # low-confidence (sparse/absent source material) so a reviewer knows
        # exactly what to check before the document goes to a client, rather
        # than treating a synthetic FDD as finished the moment it downloads.
        low_conf_sections = [
            f"{sec_id}. {sec.get('title', '')}"
            for sec_id, sec in fdd_data.get("sections", {}).items()
            if isinstance(sec, dict) and sec.get("confidence") == "LOW"
        ]
        fdd_data["sme_approved"] = False
        fdd_data["low_confidence_sections"] = low_conf_sections

        job.status             = JobStatus.COMPLETE
        job.progress           = 100
        job.message            = (
            f"Complete! {stats.get('functional_requirements_count', 0)} FRs, "
            f"{stats.get('test_cases_count', 0)} test cases, "
            f"{stats.get('source_files_count', 0)} source files."
            + (f" — {len(low_conf_sections)} section(s) need SME review before finalizing."
               if low_conf_sections else "")
            + (f" {len(fdd_data.get('warnings') or [])} generation note(s) — see the title page." if fdd_data.get("warnings") else "")
            + (f" {' and '.join(_failed_exports)} export failed; the other formats are available." if _failed_exports else "")
        )
        job.completed_at       = time.time()
        job.output_word_path   = word_path
        job.output_pdf_path    = pdf_path
        job.output_excel_path  = excel_path
        job.stats              = {**stats, "elapsed_seconds": round(elapsed, 1),
                                  "low_confidence_sections": low_conf_sections,
                                  "failed_exports": _failed_exports,
                                  "sme_approved": False}
        job.result             = fdd_data
        await _db.upsert_job(job, user_id)
        logger.info(f"[FDD {job_id[:8]}] Complete in {elapsed:.1f}s — "
                    f"{len(low_conf_sections)} low-confidence section(s)")

    except Exception as exc:
        _halt_if_cost_error(job, exc)
        if job.cancelled:       # cancelled / cost limit: keep the reason already recorded
            await _db.upsert_job(job, user_id)
            logger.info(f"[FDD {job_id[:8]}] stopped ({job.error})")
            return
        job.status  = JobStatus.FAILED
        job.error   = _sanitize_error(str(exc))
        job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(exc))}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[FDD {job_id[:8]}] Failed: {exc}")

    finally:
        for entry in file_entries:
            _cleanup_file(entry.get("path", ""))


async def run_enterprise_fdd_job(
    job_id: str, file_bytes_list: list, params: dict, user_id: int = 0
):
    """Enterprise FDD: tries providers in cascade order. file_bytes_list: list of (filename, bytes)."""
    providers = get_enterprise_providers()

    async def _runner(provider: str, api_key: str, model: str):
        attempt_entries = [
            {"filename": fn, "path": await _write_temp_file(fn, fb)}
            for fn, fb in file_bytes_list
        ]
        attempt_params = {**params, "provider": provider, "api_key": api_key,
                          "model": model, "enterprise_provider": provider}
        await run_fdd_job(job_id, attempt_entries, attempt_params, user_id)

    await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="Enterprise-FDD")


# ─── Periodic Cleanup ─────────────────────────────────────────────────────────

def _job_last_activity(job: "Job") -> float:
    """When the job last showed any sign of life: its newest log line, else its creation."""
    if job.log:
        try:
            return float(job.log[-1].get("ts") or job.created_at)
        except (TypeError, ValueError, AttributeError):
            pass
    return job.created_at


def _stalled_job_ids(jobs: dict, now: float, stall_seconds: float) -> list:
    """Ids of jobs that are not finished and have logged nothing for stall_seconds.
    (The previous check compared job.status to "processing", which JobStatus does
    not have, so it never matched and a job whose background task died was polled
    forever. Inactivity, not total age, is the signal: long documents legitimately
    run for a long time but keep logging.)"""
    return [jid for jid, job in list(jobs.items())
            if job.status not in (JobStatus.COMPLETE, JobStatus.FAILED)
            and now - _job_last_activity(job) > stall_seconds]


_UPLOAD_TEMP_NAME = re.compile(r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|cp_\d+)_")


def _sweep_stale_uploads(upload_dir: Path, now: float, max_age_seconds: float) -> int:
    """Delete temp upload files (uuid_<name> / cp_<project>_<name>) older than
    max_age_seconds. A crash or restart skips the job's own finally-cleanup, which
    left customer documents on disk indefinitely. Only direct child FILES with the
    temp-name pattern are touched, so uploads/studio/<project>/ is never affected."""
    removed = 0
    try:
        for p in upload_dir.iterdir():
            try:
                if (p.is_file() and not p.is_symlink() and _UPLOAD_TEMP_NAME.match(p.name)
                        and now - p.stat().st_mtime > max_age_seconds):
                    p.unlink()
                    removed += 1
            except OSError as e:
                logger.warning("[cleanup] could not remove stale upload %s: %s", p.name, e)
    except OSError as e:
        logger.warning("[cleanup] could not scan %s: %s", upload_dir, e)
    return removed


def _diagnostics_retention_seconds() -> float:
    """VAPT-019: per-job diagnostics files (logs/diagnostics/*.json) are kept
    DIAGNOSTICS_RETENTION_DAYS days (default 30; 0 keeps them forever)."""
    try:
        return max(0.0, float(os.environ.get("DIAGNOSTICS_RETENTION_DAYS", "30") or 0)) * 86400
    except ValueError:
        return 30 * 86400.0


def _sweep_old_diagnostics(diag_dir: Path, now: float, max_age_seconds: float) -> int:
    """Delete diagnostics JSON files older than max_age_seconds. Only direct
    child *.json files are touched."""
    if max_age_seconds <= 0 or not diag_dir.is_dir():
        return 0
    removed = 0
    try:
        for p in diag_dir.iterdir():
            try:
                if (p.is_file() and not p.is_symlink() and p.suffix == ".json"
                        and now - p.stat().st_mtime > max_age_seconds):
                    p.unlink()
                    removed += 1
            except OSError as e:
                logger.warning("[cleanup] could not remove diagnostics file %s: %s", p.name, e)
    except OSError as e:
        logger.warning("[cleanup] could not scan %s: %s", diag_dir, e)
    return removed


async def cleanup_old_jobs():
    """Remove jobs and output files older than JOB_EXPIRY_SECONDS.
    Also auto-fails jobs that have shown no activity for settings.job_stall_seconds —
    prevents users from polling indefinitely when a background task silently dies —
    and removes stale temp upload files.
    """
    JOB_STALL_SECONDS = settings.job_stall_seconds
    while True:
        await asyncio.sleep(settings.cleanup_interval_seconds)
        now = time.time()

        # Auto-fail stalled jobs (no log activity within the stall window)
        stalled = _stalled_job_ids(JOB_STORE, now, JOB_STALL_SECONDS)
        for jid in stalled:
            job = JOB_STORE.get(jid)
            if job:
                job.cancelled = True        # a worker that is merely slow stops at its next checkpoint
                job.status  = JobStatus.FAILED
                job.error   = "Job stopped responding and was automatically cancelled. Please run it again."
                job.message = (f"Failed: this job made no progress for {int(JOB_STALL_SECONDS // 60)} minutes and was stopped. "
                               "Retry it; if it happens again, try a different AI provider or a smaller document.")
                logger.warning(f"[cleanup] Auto-failed stalled job {jid[:8]} (no activity for >{JOB_STALL_SECONDS}s)")
                try:
                    await _db.upsert_job(job, job.params.get("user_id") or 0)
                except Exception as _e:
                    logger.warning(f"[cleanup] could not persist stalled job {jid[:8]}: {_e}")

        removed_uploads = await asyncio.to_thread(
            _sweep_stale_uploads, UPLOAD_DIR, now, settings.upload_retention_seconds)
        if removed_uploads:
            logger.info(f"[cleanup] Removed {removed_uploads} stale temp upload file(s).")
        removed_diag = await asyncio.to_thread(
            _sweep_old_diagnostics, DIAGNOSTICS_DIR, now, _diagnostics_retention_seconds())
        if removed_diag:
            logger.info(f"[cleanup] Removed {removed_diag} diagnostics file(s) past retention.")

        # PRIV-009: purge KB entries past their expires_at. UNSET by default
        # (the retention period is a pending legal decision) — see CLAUDE.md.
        kb_purge_days = os.environ.get("KB_PURGE_EXPIRED_AFTER_DAYS", "").strip()
        if kb_purge_days:
            try:
                result = await asyncio.to_thread(
                    kb.purge_expired, float(kb_purge_days), dry_run=False)
                if result["deleted"]:
                    logger.info(f"[cleanup] Purged {result['deleted']} expired KB entr(y/ies).")
            except Exception as e:
                logger.warning(f"[cleanup] KB expired-entry purge failed: {e}")

        # PRIV-010: job history / chat / client-document sweeps. Each needs its
        # own RETENTION_*_DAYS var AND RETENTION_ENABLED=true (core/data_retention.py);
        # both unset by default = keep everything, same as the policies above.
        try:
            from core.data_retention import run_lifecycle_sweep
            lifecycle_report = await asyncio.to_thread(run_lifecycle_sweep, dry_run=False)
            for table, entry in lifecycle_report.get("tables", {}).items():
                if entry.get("status") == "purged" and entry.get("deleted_rows"):
                    logger.info(f"[cleanup] Retention sweep: {table} removed {entry['deleted_rows']} row(s).")
        except Exception as e:
            logger.warning(f"[cleanup] Lifecycle retention sweep failed: {e}")

        # G2-4: reclaim project_members rows past their time-bound expiry
        # (support access). Always on, no flag — access checks already
        # exclude an expired row in real time; this just keeps the stored
        # rows from accumulating forever.
        try:
            swept_members = await _db.sweep_expired_project_members()
            if swept_members:
                logger.info(f"[cleanup] Swept {swept_members} expired project_members grant(s).")
        except Exception as e:
            logger.warning(f"[cleanup] Expired project_members sweep failed: {e}")

        expired = [
            jid for jid, job in list(JOB_STORE.items())
            if now - job.created_at > JOB_EXPIRY_SECONDS
        ]
        for jid in expired:
            job = JOB_STORE.pop(jid, None)
            if job:
                for path in [job.output_excel_path, job.output_json_path, job.output_word_path, job.output_pdf_path]:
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
            # Finished jobs go first: evicting a still-running job makes its /status 404.
            oldest = sorted(JOB_STORE.items(),
                            key=lambda x: (x[1].status not in (JobStatus.COMPLETE, JobStatus.FAILED), x[1].created_at))
            evict_count = len(JOB_STORE) - MAX_JOB_STORE_SIZE
            for jid, old_job in oldest[:evict_count]:
                for path in [old_job.output_excel_path, old_job.output_json_path, old_job.output_word_path]:
                    if path and os.path.exists(path):
                        try:
                            os.remove(path)
                        except Exception:
                            pass
                JOB_STORE.pop(jid, None)
            logger.info(f"Evicted {evict_count} jobs from store (size limit).")


# ─── Agent Daily Retraining Loop ─────────────────────────────────────────────

async def _daily_retrain_loop():
    """
    Background task: every 24 h, scan all KB JSON directories and index any quality
    test cases from entries not yet in kb_tc_index.  This ensures the agent learns
    from every completed job automatically without manual intervention.
    """
    from core.knowledge_base import SUBDIR_TG, SUBDIR_TR, SUBDIR_VA
    while True:
        await asyncio.sleep(settings.retrain_interval_seconds)
        try:
            logger.info("Daily agent retraining started — scanning KB JSON files...")
            new_count = await asyncio.to_thread(
                _db.retrain_from_kb_json_dirs, [SUBDIR_TG, SUBDIR_TR, SUBDIR_VA]
            )
            total = await asyncio.to_thread(_db.count_indexed_test_cases)
            logger.info(
                f"Daily agent retraining complete: +{new_count} new TCs indexed "
                f"({total} total in library)"
            )
        except Exception as _e:
            logger.warning(f"Daily agent retraining failed: {_e}")


# ─── FastAPI App ──────────────────────────────────────────────────────────────

# asyncio keeps only a weak reference to tasks: a fire-and-forget create_task() can be
# garbage-collected mid-flight, and an exception in it is only logged at GC time. The
# long-lived maintenance loops are therefore held here and restarted if they crash.
_BG_TASKS: set = set()


async def _supervise(factory, name: str, restart_delay: float = 30.0):
    while True:
        try:
            await factory()
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("[%s] background loop crashed; restarting in %.0fs", name, restart_delay)
            await asyncio.sleep(restart_delay)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _db.init_db()
    # 2026-11-24: prime the in-memory platform-keys cache (core/enterprise_provider.py)
    # so the provider cascade sees an admin-configured key immediately on startup,
    # not only on the next set/delete via the admin routes.
    from core.enterprise_provider import set_platform_keys_cache
    set_platform_keys_cache(await _db.get_platform_api_keys())
    # A configuration write interrupted by a restart is never resumed: it
    # becomes OUTCOME_UNKNOWN and must be reconciled (core/config_execution.py).
    from core.config_execution import recover_interrupted_executions
    _recovered = await asyncio.to_thread(recover_interrupted_executions)
    if _recovered:
        logger.warning("%d configuration change(s) were mid-execution at shutdown; marked OUTCOME_UNKNOWN", _recovered)
    # Wave 3 Packet 1A (ADR-076): fail CLOSED, not open. If enforcement is
    # requested (ENFORCE_KB_ELIGIBILITY=true) but legacy kb_tc_index content
    # hasn't been classified yet, refuse to start rather than silently
    # serving unfiltered (possibly quarantined) retrieval under a flag that
    # claims enforcement is on. Must run after init_db() (tables must
    # exist) and before anything else that could serve a request.
    if settings.enforce_kb_eligibility:
        from core.kb_eligibility import check_eligibility_readiness
        _readiness = await asyncio.to_thread(check_eligibility_readiness)
        if not _readiness["ready"]:
            raise RuntimeError(
                f"ENFORCE_KB_ELIGIBILITY=true but {_readiness['pending_review_count']} "
                f"kb_tc_index row(s) are still PENDING_REVIEW/unclassified "
                f"(modules: {list(_readiness['pending_by_module'].keys())}). "
                f"Run scripts/backfill_kb_eligibility.py --dry-run, resolve every "
                f"flagged module, then --apply before enabling enforcement. "
                f"Refusing to start rather than silently serving unfiltered retrieval."
            )
        logger.info("KB eligibility enforcement readiness verified — 0 unclassified rows.")
    # Module-scoped enforcement (KB_ELIGIBILITY_ENFORCED_MODULES) — same
    # fail-closed posture as the global gate above, scoped per module. Runs
    # even when the global flag is off; ignored (no-op) when the global
    # flag is on, since global already covers every module.
    if not settings.enforce_kb_eligibility and settings.kb_eligibility_enforced_modules:
        from core.kb_eligibility import get_enforced_modules, check_module_eligibility_readiness
        _canonical_enforced = sorted(get_enforced_modules())
        _not_ready = []
        for _m in _canonical_enforced:
            _mr = await asyncio.to_thread(check_module_eligibility_readiness, _m)
            if not _mr["ready"]:
                _not_ready.append((_m, _mr["pending_review_count"]))
        if _not_ready:
            raise RuntimeError(
                f"KB_ELIGIBILITY_ENFORCED_MODULES lists module(s) that are not yet ready: "
                f"{_not_ready}. Run scripts/backfill_kb_eligibility.py --dry-run / --apply for "
                f"each module before enabling module-scoped enforcement. Refusing to start "
                f"rather than enforcing a module that hasn't been fully classified."
            )
        logger.info("KB eligibility module-scoped enforcement readiness verified for: %s", _canonical_enforced)
    # Ensure the fixed internal-user account set exists on THIS machine's DB —
    # portal.db is gitignored runtime state, so every dev machine and every
    # future cloud instance starts empty. Non-destructive upsert; see
    # core/seed_accounts.py for why this runs on every boot rather than once.
    try:
        from core.seed_accounts import ensure_core_accounts
        await ensure_core_accounts()
    except Exception as _seed_err:
        logger.warning("Core account seeding failed (non-fatal): %s", _seed_err)
    # Wave 1 Packet 1.5 (ADR-056): reclaim jobs orphaned by a process kill
    # mid-execution. Must run before any new job can be created — nothing
    # can legitimately be 'running' the instant this fresh process boots, so
    # every such row belongs to the previous process. Best-effort: a no-op
    # (empty list) if the durable job queue is disabled or PostgreSQL is
    # unreachable.
    await _recover_orphaned_jobs()
    for _bg_name, _bg_factory in (("cleanup_old_jobs", cleanup_old_jobs), ("daily_retrain", _daily_retrain_loop)):
        _bg_task = asyncio.create_task(_supervise(_bg_factory, _bg_name), name=_bg_name)
        _BG_TASKS.add(_bg_task)
        _bg_task.add_done_callback(_BG_TASKS.discard)
    # Automation Studio: execution runs in its own worker process
    # (python -m core.automation_studio.worker). STUDIO_EMBEDDED_WORKER=true starts
    # one inside this process for local development only.
    if os.environ.get("STUDIO_EMBEDDED_WORKER", "false").lower() == "true":
        import threading as _threading
        from core.automation_studio.worker import start_embedded as _studio_worker
        _studio_worker(_threading.Event())
        logger.warning("Automation Studio embedded worker started (development mode)")
    logger.info("InfoBeans QAVA started.")
    kb.ensure_dirs()
    # Seed default prompts into the prompt store (idempotent)
    try:
        from core.prompt_store.store import seed_default_prompts
        await asyncio.to_thread(seed_default_prompts)
    except Exception as _ps_err:
        logger.warning("Prompt store seed failed (non-fatal): %s", _ps_err)
    # Load built-in plugins (Jira, Slack, etc.)
    try:
        from plugins.registry import load_builtin_plugins
        load_builtin_plugins()
    except Exception as _plug_err:
        logger.warning("Plugin loader failed (non-fatal): %s", _plug_err)
    # Phase 4: Initialize Agent Mesh
    try:
        from agent.mesh.mesh import get_default_mesh
        get_default_mesh()
        logger.info("Agent Mesh initialized with built-in agents.")
    except Exception as _mesh_err:
        logger.warning("Agent Mesh initialization failed (non-fatal): %s", _mesh_err)
    # Start copilot ingestion scheduler (auto-runs YouTube + Oracle docs on cron)
    try:
        from core.copilot.ingestion.scheduler import start_scheduler as _start_copilot_scheduler
        _start_copilot_scheduler()
        logger.info("Copilot ingestion scheduler started.")
    except Exception as _sched_err:
        logger.warning("Copilot scheduler failed to start (non-fatal): %s", _sched_err)
    # Build semantic test-case index if empty (RAG over KG test cases)
    try:
        from core.tc_semantic_index import get_index_stats, reindex_kg_test_cases
        from core.database import DB_PATH
        if get_index_stats().get("indexed_test_cases", 0) == 0:
            import asyncio as _asyncio
            async def _bg_index():
                try:
                    n = await _asyncio.to_thread(reindex_kg_test_cases, str(DB_PATH))
                    logger.info("Semantic TC index built: %d test cases", n)
                except Exception as _e:
                    logger.warning("Semantic TC index build failed (non-fatal): %s", _e)
            _asyncio.create_task(_bg_index())
        else:
            logger.info("Semantic TC index already present.")
    except Exception as _idx_err:
        logger.warning("Semantic TC index init skipped (non-fatal): %s", _idx_err)
    yield
    # Shutdown copilot scheduler on app stop
    try:
        from core.copilot.ingestion.scheduler import stop_scheduler as _stop_copilot_scheduler
        _stop_copilot_scheduler()
    except Exception:
        pass


app = FastAPI(
    title=settings.app_title,
    description=settings.app_description,
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs" if settings.api_docs_enabled else None,
    redoc_url="/api/redoc" if settings.api_docs_enabled else None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    # VAPT-037: authentication is a Bearer header, never a cookie, so credentialed
    # CORS is not needed; a wildcard origin is dropped rather than honoured.
    allow_origins=[o for o in settings.allowed_origins if o and o.strip() != "*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


# Security headers: core/security_headers.py's SecurityHeadersMiddleware, added
# below as the OUTERMOST middleware (VAPT-033) so request-guard 401/413, cost-gate
# 429 and unhandled 500 responses carry CSP / framing headers too.
from core.security_headers import (  # noqa: E402
    SecurityHeadersMiddleware, _VIDEO_BUNDLE_PREFIXES, _is_video_bundle_path,  # noqa: F401
)


# P0: Rate-limit + cost-gate middleware.
# Previously only POST /api/jobs/* was gated, so every route that actually
# starts LLM work (/upload, /impact/analyze, /fdd/generate, /video/upload,
# copilot chat, …) bypassed MAX_DAILY_COST_USD and RATE_LIMIT_RPM entirely.
# Now every POST that can start model calls is gated: the global daily-cost
# and RPM limits (core/cost_tracker.py) plus a per-user RPM limit
# (RATE_LIMIT_RPM_PER_USER, default 20) so one account can't use up the
# whole shared budget.
import re as _re_gate
# Configuration execution platform routes (core/config_platform/routes.py)
from core.config_platform.routes import router as _config_platform_router  # noqa: E402
app.include_router(_config_platform_router)

# QAVA Automation Studio routes (core/automation_studio/routes.py)
from core.automation_studio.routes import router as _studio_router  # noqa: E402
app.include_router(_studio_router)

_LLM_ROUTE_PATTERNS = [_re_gate.compile(p) for p in (
    r"^/api/jobs/",
    r"^/upload$", r"^/impact/analyze$", r"^/video/upload$", r"^/fdd/generate$",
    r"^/enterprise/(generate|impact|video|fdd/generate|scenario/generate|nextgen/generate-from-release)$",
    r"^/scenario/generate$", r"^/nextgen/generate-from-release$",
    r"^/batch/upload$",
    r"^/kb/upload$", r"^/api/kb/smart-ingest$",
    r"^/api/review-config$",
    r"^/api/copilot/chat$", r"^/api/test-chat/(message|upload)$",
    r"^/api/copilot/projects/[^/]+/upload$",
    r"^/api/copilot/projects/[^/]+/flow-versions/[^/]+/generate-",
    r"^/api/scenarios/build$", r"^/api/evaluation/score$",
    r"^/api/agents/mesh/dispatch$", r"^/api/v1/workflows/run$",
    # Starts up to 10 sequential generations with the SERVER's enterprise provider keys.
    r"^/api/taxonomy/coverage/close-gaps$",
    # Configuration execution platform: design-document extraction and the planning assistant
    r"^/api/config-platform/projects/[^/]+/design-documents$",
    r"^/api/config-platform/projects/[^/]+/assistant/chat$",
    # VAPT-020: each of these starts an FSCR agent session (up to FSCR_SESSION_MAX_TURNS model turns)
    r"^/api/config-platform/projects/[^/]+/snapshots$",
    r"^/api/config-platform/projects/[^/]+/change-requests/[^/]+/prepare$",
    r"^/api/config-platform/projects/[^/]+/connections/[^/]+/preflight$",
    # Automation Studio test intelligence (optional AI paths; the rules paths share the route)
    r"^/api/studio/projects/[^/]+/(discovery/run|test-cases/generate|runs/[^/]+/analysis/ai)$",
)]
_PER_USER_RPM = int(os.environ.get("RATE_LIMIT_RPM_PER_USER", "20") or 20)
_user_request_times: dict = {}


def _is_llm_route(path: str) -> bool:
    return any(p.search(path) for p in _LLM_ROUTE_PATTERNS)


def _gate_user_key(request: Request) -> str:
    """Rate-limit key: the token's user id when it decodes, else client IP.
    Only used for counting — authentication still happens in the route."""
    from core.auth import decode_token
    authz = request.headers.get("authorization", "")
    tok = authz[7:].strip() if authz.lower().startswith("bearer ") else request.query_params.get("token", "")
    payload = decode_token(tok) if tok else None
    if payload and payload.get("sub") and payload.get("scope") != "download":
        return f"user:{payload['sub']}"
    return f"ip:{request.client.host if request.client else '?'}"


@app.middleware("http")
async def cost_and_rate_gate(request: Request, call_next):
    if request.method == "POST" and _is_llm_route(request.url.path):
        key = _gate_user_key(request)
        if key.startswith("ip:"):
            # No valid session token: the route will answer 401. Such requests must
            # not consume the shared RATE_LIMIT_RPM / MAX_DAILY_COST_USD budget, or an
            # anonymous caller could starve every signed-in user (confirmed: 18
            # anonymous POSTs took 18 of the 60 global slots).
            return await call_next(request)
        now = time.time()
        recent = [t for t in _user_request_times.get(key, []) if t > now - 60]
        if len(recent) >= _PER_USER_RPM:
            _user_request_times[key] = recent
            return JSONResponse(status_code=429, content={
                "detail": f"Too many requests: limit is {_PER_USER_RPM} per minute per user. Please wait a moment and try again."})
        try:
            from core.cost_tracker import cost_tracker, CostLimitError
        except Exception:
            cost_tracker, CostLimitError = None, None
        if cost_tracker is not None:
            try:
                # Estimate tokens conservatively (actual count unknown at middleware level)
                cost_tracker.pre_flight(provider="anthropic", estimated_tokens=4000)
            except CostLimitError as _ce:
                # Only this specific, controlled-message exception reaches the client -
                # the old broad `except Exception` + "limit" in str(e) heuristic could
                # leak an unrelated internal exception's raw text whenever its message
                # happened to contain the word "limit".
                return JSONResponse(status_code=429, content={"detail": str(_ce)})
        recent.append(now)
        _user_request_times[key] = recent
        if len(_user_request_times) > 5000:  # bound memory: drop idle keys
            for k in [k for k, v in _user_request_times.items() if not v or v[-1] < now - 60]:
                _user_request_times.pop(k, None)
    return await call_next(request)


# Pre-authentication body guard (core/request_guard.py). Added last = outermost, so
# anonymous multipart uploads and oversized bodies are refused before FastAPI parses
# (and spools to disk) anything - it parses bodies before it resolves auth.
# Text-like responses (SPA js/css, JSON, CSV) are gzipped; binary downloads and partial content are
# not touched (core/http_compression.py). Registered before the guard below so the guard stays outermost.
from core.http_compression import SelectiveGZipMiddleware  # noqa: E402
app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024, compresslevel=5)

from core.request_guard import RequestGuardMiddleware  # noqa: E402
app.add_middleware(RequestGuardMiddleware)
# Must stay the LAST add_middleware call: last added = outermost (VAPT-033).
app.add_middleware(SecurityHeadersMiddleware)


# ─── Health ───────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    """Unauthenticated infrastructure health check — deliberately minimal.
    Pre-push hardening: this route previously also returned KB-eligibility
    governance internals (which modules are unready, pending-review counts,
    the full affected-module list) to ANY unauthenticated caller. That
    detail now lives behind GET /api/admin/kb/eligibility-health (RBAC:
    Permission.MANAGE_INGESTION), the same gate every other KB admin route
    in this file uses. A basic infra check doesn't need that detail anyway:
    lifespan() already refuses to boot the process at all (see below) if
    enforcement is on for an unready scope, so a 200 here already implies
    eligibility was fine at startup.

    VAPT-017 (2026-11-10): liveness only. The provider list, accepted upload
    formats and a (stale) version string were fingerprinting data for any
    anonymous caller; they now live behind GET /api/admin/platform-info
    (super_admin). Every consumer (scripts/ops_healthcheck.py,
    agent/portal_client.py, orchestration/workflow_loader.py) reads only
    the HTTP status / "status" field."""
    return {"status": "ok"}


@app.get("/api/admin/platform-info")
async def admin_platform_info(current_user: dict = Depends(require_super_admin())):
    """Super-admin-only: the platform detail GET /health used to disclose to
    anonymous callers (VAPT-017). Used by the Platform Settings page to list
    the configurable LLM providers."""
    return {
        "current_release": CURRENT_RELEASE,
        "supported_providers": list(ALLOWED_PROVIDERS),
        "supported_formats": list(ALLOWED_EXTENSIONS),
    }


@app.get("/api/config/current-release")
async def get_current_release():
    """Return the current Oracle release so the UI can auto-set dropdowns."""
    return {"current_release": CURRENT_RELEASE}


@app.get("/api/impact/release-diff")
async def get_release_diff(
    from_release: str = "26B",
    to_release: str = "26C",
    current_user: dict = Depends(get_current_user),
):
    """
    Compare two Oracle releases using only ingested data — module documentation
    coverage, curated + discovered AI agents, and deprecation-keyword signal.
    Never fabricates a comparison for a release with no ingested content.
    """
    from core.release_diff import compare_releases
    try:
        return await asyncio.to_thread(compare_releases, from_release, to_release)
    except ValueError as exc:  # malformed release code (core.release_diff._validate_release)
        raise HTTPException(status_code=422, detail=str(exc))


# P0: Cost & rate telemetry endpoint
@app.get("/api/cost-stats")
async def cost_stats(_user=Depends(get_current_user)):
    """Return live cost tracker stats (daily spend, tokens, RPM). Auth required."""
    from core.cost_tracker import cost_tracker
    from agent.redis_memory import redis_layer
    return {
        **cost_tracker.stats(),
        "redis_available": redis_layer.is_available,
        "limits": {
            "max_tokens_per_request": settings.max_tokens_per_request,
            "max_daily_cost_usd":     settings.max_daily_cost_usd,
            "rate_limit_rpm":         settings.rate_limit_rpm,
        },
    }


# P2: Workflow Engine endpoint
class WorkflowRunRequest(BaseModel):
    workflow: str
    context: dict = Field(default_factory=dict)

@app.post("/api/v1/workflows/run", dependencies=[_REQUIRE_CREATE_JOB])
async def run_workflow(req: WorkflowRunRequest, _user=Depends(get_current_user)):
    """Execute a named workflow. Existing APIs unchanged. Auth required."""
    # G1-1 Step 2 — req.context is a fully client-supplied dict merged
    # straight into the workflow's execution context with no validation;
    # any task node reading a project_id out of it today would be trusting
    # an unverified claim. Verify it up front, before any task runs, rather
    # than leaving each task author to remember to check it themselves.
    if req.context.get("project_id"):
        try:
            await resolve_scope(_user, req.context["project_id"])
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")
    try:
        from orchestration.workflow_engine import WorkflowEngine
        from orchestration.workflow_loader import load_workflow
        wf = load_workflow(req.workflow)
        engine = WorkflowEngine()
        result = await engine.run(wf, context={**req.context, "_user": _user})
        return result
    except KeyError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise _server_error(500, 'Workflow failed.')

@app.get("/api/v1/workflows")
async def list_workflows(_user=Depends(get_current_user)):
    """List available workflows."""
    from orchestration.workflow_loader import list_workflows
    return {"workflows": list_workflows()}


# ── Auth endpoints ─────────────────────────────────────────────────────────────
# Request models (LoginRequest, RegisterRequest) are defined at module level above.

@app.post("/auth/register")
async def auth_register(req: RegisterRequest):
    # Closed (2026-07-27): this deployment publishes to a fixed set of named
    # internal accounts provisioned by scripts/seed_users.py, not self-service
    # signup. Kept as a 403 rather than deleting the route/model so re-opening
    # registration later (if ever) is a one-line revert, not a rebuild — the
    # route, RegisterRequest validation, and the UI's Register tab are still
    # intact below this gate. New accounts: run scripts/seed_users.py by hand.
    raise HTTPException(403, "Self-registration is disabled. Contact your administrator for access.")
    # min_length=8 on the model already validates this, but keep for a friendly message:
    if len(req.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    existing = await _db.get_user_by_email(req.email)
    if existing:
        raise HTTPException(409, "Email already registered")
    # bcrypt is CPU-bound — run off the event loop
    hashed = await asyncio.to_thread(hash_password, req.password)
    user = await _db.create_user(req.email, req.username, hashed)
    token = create_access_token(user["id"], user["email"])
    return {"access_token": token, "token_type": "bearer", "user": user}


def _mask_api_key(raw: str) -> str:
    """Return a masked version of an API key for display (last 4 chars visible)."""
    if not raw or len(raw) < 8:
        return "***"
    return f"{'*' * (len(raw) - 4)}{raw[-4:]}"


async def _resolve_api_key(api_key: str, provider: str, user_id: int) -> str:
    """Return the API key to use: an explicit one-off value typed for this single
    request (never persisted), else the admin-configured platform key for this
    provider, else that provider's env var. No key is ever stored per user —
    see /api/admin/platform-keys and core/database.py's platform_api_keys table.

    PRIV-004: every caller of this function sends customer content. When
    ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT is set, a provider explicitly
    chosen outside that list is refused here with a clear error, rather than
    being silently used (unset = every provider, no behaviour change)."""
    from core.enterprise_provider import is_provider_allowed_for_customer_content
    if not is_provider_allowed_for_customer_content(provider):
        raise HTTPException(
            422,
            f"Provider '{provider}' is not on the approved list for customer content "
            f"(ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT). Choose an approved provider."
        )
    if api_key and api_key.strip():
        return api_key.strip()
    platform_keys = await _db.get_platform_api_keys()
    key = platform_keys.get(provider.lower(), "").strip()
    if key:
        return key
    from core.enterprise_provider import _API_KEY_ENVS
    return os.environ.get(_API_KEY_ENVS.get(provider.lower(), ""), "").strip()


def _lockout_message(locked_until: float) -> str:
    from datetime import datetime as _dt
    until = _dt.fromtimestamp(locked_until).strftime("%d %b %Y, %H:%M")
    return (f"This account is locked after {_auth_store.MAX_FAILED_ATTEMPTS} failed sign-in attempts. "
            f"It will unlock in 24 hours (at {until}). Contact your administrator if you need access sooner.")


_LOGIN_IP_RATE_LIMIT_PER_MIN = int(os.environ.get("LOGIN_RATE_LIMIT_PER_IP_PER_MIN", "10") or 10)
_login_ip_attempt_times: dict = {}
_LOGIN_IP_RATE_LIMIT_MAX_KEYS = 5000


def _check_login_ip_rate_limit(ip: str) -> bool:
    """SEC-114: a per-IP ceiling on /auth/login, independent of the existing
    per-account 24h lockout (core/auth_store.py) — that policy is unchanged.
    Without this, one IP could lock an unlimited number of known accounts for
    24 hours each, 3 requests at a time. Purely additive; same sliding-window
    pattern as core.event_catalogue.LeadRateLimiter."""
    now = time.time()
    store = _login_ip_attempt_times
    if len(store) > _LOGIN_IP_RATE_LIMIT_MAX_KEYS:
        for k in [k for k, v in store.items() if not v or v[-1] < now - 300]:
            store.pop(k, None)
    hits = [t for t in store.get(ip, []) if t > now - 60]
    hits.append(now)
    store[ip] = hits
    return len(hits) <= _LOGIN_IP_RATE_LIMIT_PER_MIN


@app.post("/auth/login")
async def auth_login(req: LoginRequest, request: Request):
    from core.event_catalogue import client_ip, trusted_proxy_networks
    ip = client_ip(request.client.host if request.client else None,
                    request.headers.get("x-forwarded-for"), trusted_proxy_networks())
    from core.audit import AuditEvent as _AE
    from core.security_events import log_security_event
    if not _check_login_ip_rate_limit(ip):
        # VAPT-027: throttling, lockouts and failed sign-ins are security events
        # (WARNING line on qava.security + audit row). Never the password.
        log_security_event("login_throttled", request, audit_event=_AE.LOGIN_THROTTLED,
                           email=req.email, detail=f"limit={_LOGIN_IP_RATE_LIMIT_PER_MIN}/min")
        raise HTTPException(429, f"Too many login attempts from this address. "
                                 f"Limit is {_LOGIN_IP_RATE_LIMIT_PER_MIN} per minute; please wait.")
    # 3 failed attempts → 24-hour lock (core/auth_store.py). A locked account is
    # refused before the password is even checked, so guessing can't continue.
    # The attempt is counted atomically BEFORE the password is checked
    # (reserve_login_attempt): concurrent guesses can no longer all slip past
    # the "not locked yet" check and each get a free password verification.
    attempt = await _auth_store.reserve_login_attempt(req.email)
    if not attempt["allowed"]:
        log_security_event("login_locked_attempt", request, audit_event=_AE.LOGIN_LOCKED_ATTEMPT,
                           email=req.email, detail="account locked")
        raise HTTPException(423, _lockout_message(attempt["locked_until"]))
    user = await _db.get_user_by_email(req.email)
    # verify_password is CPU-bound — run off the event loop. An unknown email
    # still pays the bcrypt cost, so timing doesn't reveal which emails exist.
    if user:
        pw_ok = await asyncio.to_thread(verify_password, req.password, user["hashed_pw"])
    else:
        await asyncio.to_thread(burn_password_check, req.password)
        pw_ok = False
    if not pw_ok:
        state = attempt  # already counted by reserve_login_attempt()
        _uid = (user or {}).get("id") or 0
        log_security_event("login_failed", request, audit_event=_AE.LOGIN_FAILED, user_id=_uid,
                           email=req.email, detail="bad credentials",
                           extra={"locked": state["locked"], "known_account": bool(user)})
        if state["locked"]:
            log_security_event("account_locked", request, audit_event=_AE.ACCOUNT_LOCKED, user_id=_uid,
                               email=req.email, detail="failed-attempt threshold reached; locked 24h")
            raise HTTPException(423, _lockout_message(state["locked_until"]))
        n = state["remaining"]
        raise HTTPException(401, f"Invalid email or password. {n} attempt{'s' if n != 1 else ''} "
                                 f"left before this account is locked for 24 hours.")
    await _auth_store.clear_failed_logins(req.email)
    await _db.update_last_login(user["id"])
    token = create_access_token(user["id"], user["email"])
    platform_providers = list((await _db.list_platform_api_key_status()).keys())
    public_user = {
        "id": user["id"], "email": user["email"], "username": user["username"],
        "role": user.get("role", "user"),
        "client_name": user.get("client_name", ""),
        "allowed_features": [f for f in (user.get("allowed_features") or "").split(",") if f],
        "theme_variant": user.get("theme_variant") or "",
    }
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.LOGIN, user_id=user["id"])  # PRIV-022: the id only, never the email
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": public_user,
        # Providers with an admin-configured platform key — no secret material,
        # and no per-user key exists any more (see /api/admin/platform-keys).
        "saved_providers": platform_providers,
    }


@app.get("/auth/me")
async def auth_me(current_user: dict = Depends(get_current_user)):
    platform_providers = list((await _db.list_platform_api_key_status()).keys())
    return {
        "id":              current_user["id"],
        "email":           current_user["email"],
        "username":        current_user["username"],
        "role":            current_user.get("role", "user"),
        "client_name":     current_user.get("client_name", ""),
        "allowed_features": [f for f in (current_user.get("allowed_features") or "").split(",") if f],
        "theme_variant":   current_user.get("theme_variant") or "",
        "saved_providers": platform_providers,
    }


@app.get("/api/admin/platform-keys")
async def list_platform_keys(current_user: dict = Depends(require_super_admin())):
    """Super-admin-only: which providers have a platform-wide key configured.
    Shows a masked (last-4-chars) preview, never the full secret."""
    status = await _db.list_platform_api_key_status()
    keys = await _db.get_platform_api_keys()
    for provider, info in status.items():
        info["masked_key"] = _mask_api_key(keys.get(provider, ""))
    return status


@app.post("/api/admin/platform-keys")
async def set_platform_key(
    provider: str = Form(...),
    api_key: str = Form(...),
    current_user: dict = Depends(require_super_admin()),
):
    """Super-admin-only: set the platform-wide key used for every LLM call
    against this provider, for every user. Replaces per-user self-service key
    storage entirely — see CLAUDE.md's Security Controls."""
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")
    if not api_key.strip():
        raise HTTPException(400, "API key cannot be empty.")
    await _db.upsert_platform_api_key(provider, api_key.strip(), current_user["id"])
    from core.enterprise_provider import set_platform_key_cache_entry
    set_platform_key_cache_entry(provider, api_key.strip())
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.PLATFORM_API_KEY_SET, user_id=current_user["id"], metadata={"provider": provider})
    return {"saved": True, "provider": provider}


@app.delete("/api/admin/platform-keys/{provider}")
async def delete_platform_key(provider: str, current_user: dict = Depends(require_super_admin())):
    """Super-admin-only: remove the platform-wide key for a provider (calls
    then fall back to that provider's env var, if any)."""
    await _db.delete_platform_api_key(provider)
    from core.enterprise_provider import clear_platform_key_cache_entry
    clear_platform_key_cache_entry(provider)
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.PLATFORM_API_KEY_REMOVED, user_id=current_user["id"], metadata={"provider": provider})
    return {"deleted": True, "provider": provider}


@app.post("/auth/logout")
async def auth_logout(request: Request):
    """Revokes the presented session token (it was previously a no-op, so a
    copied token kept working for its full lifetime after sign-out)."""
    from core.auth import decode_token
    authz = request.headers.get("authorization", "")
    if authz.lower().startswith("bearer "):
        payload = decode_token(authz[7:].strip())
        if payload and payload.get("jti"):
            await _auth_store.revoke_token(payload["jti"], float(payload.get("exp") or 0))
            from core.audit import audit_log, AuditEvent
            try:
                audit_log(AuditEvent.LOGOUT, user_id=int(payload.get("sub") or 0))
            except (TypeError, ValueError):
                pass
    return {"message": "ok"}


class DownloadTokenRequest(BaseModel):
    path: str = ""


@app.post("/auth/download-token")
async def auth_download_token(request: Request, req: Optional[DownloadTokenRequest] = None,
                              current_user: dict = Depends(get_current_user)):
    """Short-lived (5 min), GET-only token for browser downloads, so a full
    session token never has to be put in a URL. SEC-116: the body names the
    path to download (``{"path": "/download/<id>?format=excel"}``) and the
    token opens that path only (the query string is not part of the binding)."""
    from core.auth import create_download_token, normalize_download_path
    path = normalize_download_path(req.path if req else "")
    if not path:
        raise HTTPException(422, "path is required: the route this download token is for.")
    return {"token": create_download_token(current_user["id"], current_user["email"],
                                           getattr(request.state, "token_jti", ""), path)}


@app.post("/auth/logout-all")
async def auth_logout_all(request: Request, current_user: dict = Depends(get_current_user)):
    """VAPT-016: end every session of the signed-in user, on every device,
    including this one and any outstanding download tokens."""
    await _auth_store.revoke_all_user_tokens(current_user["id"])
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.LOGOUT, user_id=current_user["id"], metadata={"all_sessions": True})
    return {"message": "ok", "all_sessions": True}


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


_MIN_PASSWORD_LENGTH = 12


@app.post("/auth/change-password")
async def auth_change_password(req: ChangePasswordRequest, request: Request,
                               current_user: dict = Depends(get_current_user)):
    """PRE-008: a signed-in user changes their own password. Needs the current
    password, ends every other session, and returns a fresh token for this one.
    Wrong current passwords count toward the same lockout as failed sign-ins."""
    new = req.new_password or ""
    if len(new) < _MIN_PASSWORD_LENGTH or len(new) > 256:
        raise HTTPException(422, f"The new password must be {_MIN_PASSWORD_LENGTH} to 256 characters.")
    if new == req.current_password:
        raise HTTPException(422, "The new password must differ from the current one.")
    if new.lower() in {current_user["email"].lower(), (current_user.get("username") or "").lower()}:
        raise HTTPException(422, "The new password must not be your email or username.")
    attempt = await _auth_store.reserve_login_attempt(current_user["email"])
    if not attempt["allowed"]:
        raise HTTPException(423, _lockout_message(attempt["locked_until"]))
    stored = await _db.get_user_password_hash(current_user["id"])
    ok = bool(stored) and await asyncio.to_thread(verify_password, req.current_password, stored)
    if not ok:
        from core.audit import AuditEvent as _AE
        from core.security_events import log_security_event
        log_security_event("login_failed", request, audit_event=_AE.LOGIN_FAILED, user_id=current_user["id"],
                           email=current_user["email"], detail="bad current password on change-password")
        if attempt["locked"]:
            raise HTTPException(423, _lockout_message(attempt["locked_until"]))
        raise HTTPException(401, "The current password is not correct.")
    await _auth_store.clear_failed_logins(current_user["email"])
    from core.auth import hash_password
    await _db.update_user_password(current_user["id"], await asyncio.to_thread(hash_password, new))
    await _auth_store.revoke_all_user_tokens(current_user["id"])
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.PASSWORD_CHANGED, user_id=current_user["id"])
    await asyncio.sleep(0.002)  # the new token must be issued strictly after the cut-off
    return {"message": "Password changed. Other sessions were signed out.",
            "access_token": create_access_token(current_user["id"], current_user["email"]),
            "token_type": "bearer"}


class AdminResetPasswordRequest(BaseModel):
    new_password: str


@app.post("/api/admin/users/{user_id}/reset-password")
async def admin_reset_password(user_id: int, req: AdminResetPasswordRequest,
                               current_user: dict = Depends(require_super_admin())):
    """PRE-008: a super_admin sets a new password for another user (same length
    rule as change-password), ends every session of that user and clears a
    sign-in lockout. The password is never logged or written to the audit row.
    An admin's own password goes through /auth/change-password, which needs the
    current one."""
    if user_id == current_user["id"]:
        raise HTTPException(422, "Use change-password for your own account.")
    target = await _db.get_user_by_id(user_id)
    if not target:
        raise HTTPException(404, "User not found.")
    new = req.new_password or ""
    if len(new) < _MIN_PASSWORD_LENGTH or len(new) > 256:
        raise HTTPException(422, f"The new password must be {_MIN_PASSWORD_LENGTH} to 256 characters.")
    if new.lower() in {(target.get("email") or "").lower(), (target.get("username") or "").lower()}:
        raise HTTPException(422, "The new password must not be the user's email or username.")
    from core.auth import hash_password
    await _db.update_user_password(user_id, await asyncio.to_thread(hash_password, new))
    await _auth_store.revoke_all_user_tokens(user_id)
    await _auth_store.clear_failed_logins(target.get("email") or "")
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.PASSWORD_RESET_BY_ADMIN, user_id=current_user["id"], resource_id=str(user_id),
              metadata={"target_user_id": user_id, "target_email": target.get("email") or ""})
    return {"message": "Password reset. The user's sessions were signed out.", "user_id": user_id}


# ─── Test Generation ──────────────────────────────────────────────────────────

@app.post("/upload", dependencies=[_REQUIRE_CREATE_JOB])
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: str = Form(default="AUTO"),
    oracle_release: str = Form(default="AUTO"),
    module: str = Form(default="AUTO"),
    provider: str = Form(default="anthropic"),
    api_key: str = Form(default=""),
    model: str = Form(default=""),
    notify_webhook: str = Form(default=""),
    client_name: str = Form(default=""),
    project_context: str = Form(default=""),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    if project_id is not None:
        project = await _db.get_project(project_id, current_user["id"])
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")

    api_key = await _resolve_api_key(api_key, provider, current_user["id"])
    if not api_key:
        raise HTTPException(status_code=422, detail="API key is required. Please enter a key or save one in settings.")

    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")

    # Chunked read that stops at the limit: file.read() buffered the entire body
    # (however large) before the size check ever ran.
    contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
    if len(contents) == 0:
        raise HTTPException(status_code=422, detail="File is empty.")
    # Fail an unreadable file (scan, password-protected, legacy .doc/.xls, wrong
    # extension) NOW with what to do about it, not a minute later as a queued job.
    try:
        _validate_upload(file.filename, contents)
    except DocumentParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    job_id = str(uuid.uuid4())
    file_path = await _write_temp_file(file.filename, contents)

    webhook = _clean_webhook(notify_webhook)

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
        # VAPT-009: the job loads this client_name's test-data catalog only if
        # the caller may read it (run_generation_job fails closed without it).
        "test_data_catalog_allowed": await _catalog_access_allowed(current_user, client_name),
        "project_context": project_context.strip(),
        # G1-1 Step 1 — lets core/test_generator.py's KB match engine scope
        # few-shot retrieval to this project instead of seeing every tenant's
        # KB content (see core/knowledge_base.py::find_matches_for_requirements).
        "project_id": project_id,
    }

    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params), project_id=project_id)
    await _track_job(job, current_user["id"])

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

@app.post("/impact/analyze", dependencies=[_REQUIRE_CREATE_JOB])
async def analyze_impact(
    background_tasks: BackgroundTasks,
    provider: str = Form(default="anthropic"),
    api_key: str = Form(default=""),
    model: str = Form(default=""),
    oracle_release: str = Form(default=CURRENT_RELEASE),
    module: str = Form(default="All"),
    release_text: str = Form(default=""),
    file: Optional[list[UploadFile]] = File(default=None),
    notify_webhook: str = Form(default=""),
    active_modules: str = Form(default=""),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    api_key = await _resolve_api_key(api_key, provider, current_user["id"])
    if not api_key:
        raise HTTPException(status_code=422, detail="API key is required. Please enter a key or save one in settings.")

    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")
    # Free-text form fields that are echoed into every LLM prompt and the output file names.
    if len(oracle_release.strip()) > 20 or len(module.strip()) > 60:
        raise HTTPException(status_code=422, detail="oracle_release / module value is too long.")

    _authorized_project = None
    if project_id is not None:
        _authorized_project = await _db.get_project(project_id, current_user["id"])
        if not _authorized_project:
            raise HTTPException(status_code=404, detail="Project not found.")

    # Get release notes text — either from pasted text or uploaded file(s)
    text_content = release_text.strip()

    upload_files = file if isinstance(file, list) else ([file] if file else [])
    upload_files = [f for f in upload_files if f and f.filename]

    # Config file upload used to only trigger a "go review this on the Config
    # Review page" handoff banner (portal.js iaCheckConfigHandoff) — the file
    # itself was still just generic-text-extracted here, so its structured
    # module/completeness data never reached this analysis. Now an .xlsx/.xls
    # upload is parsed with the same deterministic ConfigWorkbookReviewer
    # engine that page uses (unchanged, reused as-is) right here in the same
    # job — its confirmed module list feeds active_modules (so
    # impact_confidence can classify DIRECT instead of just POTENTIAL) and a
    # derived summary grounds the LLM narrative. Config Workbook Reviewer's
    # own standalone page/route is untouched; this is an additional input
    # mode on the Impact page, not a replacement.
    config_derived_modules: set = set()
    config_summary_blocks: list = []

    if upload_files:
        parsed_texts = []
        for uploaded in upload_files:
            ext = Path(uploaded.filename).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(status_code=422, detail=f"Unsupported file type '{ext}'.")
            contents = await _read_upload_limited(uploaded, MAX_FILE_SIZE_MB)
            size_mb = len(contents) / (1024 * 1024)
            if size_mb > MAX_FILE_SIZE_MB:
                raise HTTPException(status_code=413, detail=f"File too large ({size_mb:.1f}MB).")

            file_path = await _write_temp_file(uploaded.filename, contents)
            try:
                if ext in (".xlsx", ".xls", ".xlsm"):
                    try:
                        from agent.config_workbook_reviewer import ConfigWorkbookReviewer
                        reviewer = ConfigWorkbookReviewer()
                        wb_data = await asyncio.to_thread(reviewer.parse_workbook, file_path)
                        if wb_data.get("success"):
                            completeness = await asyncio.to_thread(reviewer.validate_completeness, wb_data)
                            distinct_modules = sorted({
                                i["module"] for i in wb_data.get("config_items", [])
                                if i.get("module") and i["module"] != "General"
                            })
                            config_derived_modules.update(distinct_modules)
                            config_summary_blocks.append(
                                f"=== Config Workbook: {uploaded.filename} ===\n"
                                f"Modules configured: {', '.join(distinct_modules) or 'None detected'}\n"
                                f"Config items: {wb_data.get('config_items_count', 0)}\n"
                                f"Completeness score: {completeness.get('completeness_score', 'n/a')}\n"
                                f"Missing mandatory fields: {len(completeness.get('missing_fields', []))}\n"
                                f"High-risk/TBD items: {len(completeness.get('high_risk_tbd', []))}"
                            )
                            parsed_texts.append(config_summary_blocks[-1])
                        else:
                            # Not a real config workbook (or unparseable) —
                            # fall back to generic text extraction rather
                            # than dropping the file's content entirely.
                            parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                            parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
                    except Exception as _cfg_err:
                        logger.warning(f"Config workbook parse failed for {uploaded.filename}, "
                                       f"falling back to text extraction: {_cfg_err}")
                        parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                        parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
                else:
                    parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                    parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
            finally:
                _cleanup_file(file_path)

        if parsed_texts:
            text_content = "\n\n".join(parsed_texts)

    # text_content may be empty — analyzer handles this by using AI's built-in release knowledge

    # Packet 1E (ADR pending) — capture scope provenance BEFORE the merge
    # below collapses it into one string. Purely additive metadata for the
    # Impact Analysis Detail page's "Analysis Scope" card: which modules
    # came from the user's own typed active_modules field vs. which were
    # detected in an uploaded config workbook. Never fed back into
    # active_modules_source/_apply_client_context/_classify_impact_confidence
    # — those remain exactly as before. Only ever module-name strings, never
    # file paths, credentials, or workbook cell content.
    scope_provenance = _compute_scope_provenance(
        active_modules, config_derived_modules,
        project_modules_scope=(_authorized_project or {}).get("modules_scope"),
    )

    # Merge config-derived modules into the explicit active_modules field
    # (union, never overwrites what the user already typed) — this is what
    # lets _apply_client_context's "explicit" source path classify these
    # modules as impact_confidence=DIRECT instead of just POTENTIAL.
    if config_derived_modules:
        existing = {m.strip() for m in active_modules.split(",") if m.strip()}
        active_modules = ", ".join(sorted(existing | config_derived_modules))

    job_id = str(uuid.uuid4())
    params = {
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "notify_webhook": _clean_webhook(notify_webhook),
        "active_modules": active_modules.strip(),
        "scope_provenance": scope_provenance,
        "user_id": current_user["id"],
        "project_id": project_id,
    }

    persisted_params = _build_persisted_job_params(params, scope_provenance)
    job = Job(job_id=job_id, job_type=JobType.IMPACT_ANALYSIS, params=_safe_params(persisted_params), project_id=project_id)
    await _track_job(job, current_user["id"])

    background_tasks.add_task(run_impact_job, job_id, text_content, params, current_user["id"])

    logger.info(
        f"[Job {job_id[:8]}] IMPACT — release={oracle_release}, module={module}, "
        f"provider={provider}, text_len={len(text_content)}, project_id={project_id}"
    )

    return JSONResponse(
        status_code=202,
        content={"job_id": job_id, "status": "queued", "message": "Impact analysis started."},
    )


# ─── Video Test Capture ───────────────────────────────────────────────────────

@app.post("/video/upload", dependencies=[_REQUIRE_CREATE_JOB])
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    provider: str = Form(default="anthropic"),
    api_key: str = Form(default=""),
    model: str = Form(default=""),
    frame_interval: float = Form(default=2.0, ge=0.5, le=60.0),
    max_frames: int = Form(default=60, ge=1, le=120),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in VIDEO_ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=422, detail=f"Unsupported video format '{ext}'. Allowed: {', '.join(VIDEO_ALLOWED_EXTENSIONS)}")

    if project_id is not None:
        project = await _db.get_project(project_id, current_user["id"])
        if not project:
            raise HTTPException(404, "Project not found")

    api_key = await _resolve_api_key(api_key, provider, current_user["id"])
    if not api_key:
        raise HTTPException(status_code=422, detail="API key is required. Please enter a key or save one in settings.")

    if provider.lower() not in {"anthropic", "openai", "openrouter", "gemini"}:
        raise HTTPException(status_code=422, detail="Video analysis requires Anthropic, OpenAI, OpenRouter, or Google Gemini. Groq and OCI do not support vision.")

    contents = await _read_upload_limited(file, VIDEO_MAX_FILE_SIZE_MB)
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > VIDEO_MAX_FILE_SIZE_MB:
        raise HTTPException(status_code=413, detail=f"File too large ({size_mb:.0f}MB). Maximum: {VIDEO_MAX_FILE_SIZE_MB}MB.")
    if len(contents) == 0:
        raise HTTPException(status_code=422, detail="File is empty.")

    job_id = str(uuid.uuid4())
    file_path = await _write_temp_file(file.filename, contents)

    params = {
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "frame_interval": frame_interval,
        "max_frames": max_frames,
        "filename": file.filename,
        "user_id": current_user["id"],
        # G1-1 Step 1 — see /upload's identical params["project_id"] comment.
        "project_id": project_id,
    }

    job = Job(job_id=job_id, job_type=JobType.VIDEO_ANALYSIS, params=_safe_params(params), project_id=project_id)
    await _track_job(job, current_user["id"])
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


@app.post("/enterprise/generate", dependencies=[_REQUIRE_CREATE_JOB])
async def enterprise_generate(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_type: str = Form(default="AUTO"),
    oracle_release: str = Form(default="AUTO"),
    module: str = Form(default="AUTO"),
    client_name: str = Form(default=""),
    project_context: str = Form(default=""),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(422, f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}")

    if project_id is not None:
        project = await _db.get_project(project_id, current_user["id"])
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")

    contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
    if len(contents) == 0:
        raise HTTPException(422, "File is empty.")
    try:
        _validate_upload(file.filename, contents)
    except DocumentParseError as exc:
        raise HTTPException(422, str(exc))

    job_id = str(uuid.uuid4())
    params = {
        "doc_type": doc_type,
        "oracle_release": oracle_release,
        "module": module,
        "client_name": client_name.strip(),
        "test_data_catalog_allowed": await _catalog_access_allowed(current_user, client_name),   # VAPT-009
        "project_context": project_context.strip(),
        "original_filename": file.filename,
        "user_id": current_user["id"],
        "enterprise": True,
        # Same as /upload: the generator's KB match engine and the review queue
        # scope by params["project_id"]. It was missing here, so an enterprise
        # job attached to a project never saw (or contributed to) that
        # project's own knowledge base.
        "project_id": project_id,
    }

    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params), project_id=project_id)
    await _track_job(job, current_user["id"])

    background_tasks.add_task(
        run_enterprise_generation_job, job_id, contents, file.filename, params, current_user["id"]
    )

    logger.info(f"[Enterprise {job_id[:8]}] TEST_GEN started — file={file.filename}, module={module}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Enterprise generation started."})


@app.post("/enterprise/impact", dependencies=[_REQUIRE_CREATE_JOB])
async def enterprise_impact(
    background_tasks: BackgroundTasks,
    oracle_release: str = Form(default=CURRENT_RELEASE),
    module: str = Form(default="All"),
    release_text: str = Form(default=""),
    file: Optional[list[UploadFile]] = File(default=None),
    active_modules: str = Form(default=""),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")
    if len(oracle_release.strip()) > 20 or len(module.strip()) > 60:
        raise HTTPException(status_code=422, detail="oracle_release / module value is too long.")

    # Wave 3 Packet 1F correction — the enterprise entry point must support
    # project-derived scope on the same terms as /impact/analyze: the SAME
    # owner-scoped authorization check, never an unscoped lookup by
    # project_id alone.
    _authorized_project = None
    if project_id is not None:
        _authorized_project = await _db.get_project(project_id, current_user["id"])
        if not _authorized_project:
            raise HTTPException(status_code=404, detail="Project not found.")

    text_content = release_text.strip()

    upload_files = file if isinstance(file, list) else ([file] if file else [])
    upload_files = [f for f in upload_files if f and f.filename]

    # Same config-workbook-inline routing as /impact/analyze (see comment
    # there) — kept in sync since this is the same feature's enterprise path.
    config_derived_modules: set = set()

    if upload_files:
        parsed_texts = []
        for uploaded in upload_files:
            ext = Path(uploaded.filename).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(422, f"Unsupported file type '{ext}'.")
            contents = await _read_upload_limited(uploaded, MAX_FILE_SIZE_MB)
            size_mb = len(contents) / (1024 * 1024)
            if size_mb > MAX_FILE_SIZE_MB:
                raise HTTPException(413, f"File too large ({size_mb:.1f}MB).")
            file_path = await _write_temp_file(uploaded.filename, contents)
            try:
                if ext in (".xlsx", ".xls", ".xlsm"):
                    try:
                        from agent.config_workbook_reviewer import ConfigWorkbookReviewer
                        reviewer = ConfigWorkbookReviewer()
                        wb_data = await asyncio.to_thread(reviewer.parse_workbook, file_path)
                        if wb_data.get("success"):
                            completeness = await asyncio.to_thread(reviewer.validate_completeness, wb_data)
                            distinct_modules = sorted({
                                i["module"] for i in wb_data.get("config_items", [])
                                if i.get("module") and i["module"] != "General"
                            })
                            config_derived_modules.update(distinct_modules)
                            parsed_texts.append(
                                f"=== Config Workbook: {uploaded.filename} ===\n"
                                f"Modules configured: {', '.join(distinct_modules) or 'None detected'}\n"
                                f"Config items: {wb_data.get('config_items_count', 0)}\n"
                                f"Completeness score: {completeness.get('completeness_score', 'n/a')}\n"
                                f"Missing mandatory fields: {len(completeness.get('missing_fields', []))}\n"
                                f"High-risk/TBD items: {len(completeness.get('high_risk_tbd', []))}"
                            )
                        else:
                            parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                            parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
                    except Exception as _cfg_err:
                        logger.warning(f"Config workbook parse failed for {uploaded.filename}, "
                                       f"falling back to text extraction: {_cfg_err}")
                        parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                        parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
                else:
                    parsed = await asyncio.to_thread(parse_document, file_path, "AUTO")
                    parsed_texts.append(f"=== File: {uploaded.filename} ===\n{parsed.raw_text}")
            finally:
                _cleanup_file(file_path)
        if parsed_texts:
            text_content = "\n\n".join(parsed_texts)

    # Packet 1E — same scope-provenance capture as /impact/analyze, before
    # the same kind of merge, so the Impact Analysis Detail page behaves
    # identically for both entry points (they share run_impact_job). Packet
    # 1F correction — third provenance source (project_selected_modules)
    # sourced from the SAME already-authorized project record above, never
    # a fresh lookup, matching /impact/analyze exactly.
    scope_provenance = _compute_scope_provenance(
        active_modules, config_derived_modules,
        project_modules_scope=(_authorized_project or {}).get("modules_scope"),
    )

    if config_derived_modules:
        existing = {m.strip() for m in active_modules.split(",") if m.strip()}
        active_modules = ", ".join(sorted(existing | config_derived_modules))

    job_id = str(uuid.uuid4())
    params = {
        "oracle_release": oracle_release,
        "module": module,
        "user_id": current_user["id"],
        "enterprise": True,
        "active_modules": active_modules.strip(),
        "scope_provenance": scope_provenance,
        "project_id": project_id,
    }

    persisted_params = _build_persisted_job_params(params, scope_provenance)
    job = Job(job_id=job_id, job_type=JobType.IMPACT_ANALYSIS, params=_safe_params(persisted_params), project_id=project_id)
    await _track_job(job, current_user["id"])

    background_tasks.add_task(run_enterprise_impact_job, job_id, text_content, params, current_user["id"])

    logger.info(f"[Enterprise {job_id[:8]}] IMPACT started — release={oracle_release}, module={module}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Enterprise impact analysis started."})


@app.post("/enterprise/video", dependencies=[_REQUIRE_CREATE_JOB])
async def enterprise_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    frame_interval: float = Form(default=2.0, ge=0.5, le=60.0),
    max_frames: int = Form(default=60, ge=1, le=120),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available(video=True):
        raise HTTPException(503, "No enterprise vision AI providers configured on this server.")

    ext = Path(file.filename).suffix.lower()
    if ext not in VIDEO_ALLOWED_EXTENSIONS:
        raise HTTPException(422, f"Unsupported video format '{ext}'. Allowed: {', '.join(VIDEO_ALLOWED_EXTENSIONS)}")

    if project_id is not None:
        project = await _db.get_project(project_id, current_user["id"])
        if not project:
            raise HTTPException(404, "Project not found")

    contents = await _read_upload_limited(file, VIDEO_MAX_FILE_SIZE_MB)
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

    job = Job(job_id=job_id, job_type=JobType.VIDEO_ANALYSIS, params=_safe_params(params), project_id=project_id)
    await _track_job(job, current_user["id"])

    background_tasks.add_task(run_enterprise_video_job, job_id, contents, file.filename, params, current_user["id"])

    logger.info(f"[Enterprise {job_id[:8]}] VIDEO started — file={file.filename}, size={size_mb:.1f}MB")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued", "message": "Enterprise video analysis started."})


# ─── FDD Generation ───────────────────────────────────────────────────────────

@app.post("/fdd/generate", dependencies=[_REQUIRE_CREATE_JOB])
async def fdd_generate(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    provider: str = Form(default="anthropic"),
    api_key: str = Form(default=""),
    model: str = Form(default=""),
    project_name: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    """Accept multiple files, start FDD generation job."""
    api_key = await _resolve_api_key(api_key, provider, current_user["id"])
    if not api_key:
        raise HTTPException(422, "API key is required. Please enter a key or save one in settings.")
    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(422, f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")

    upload_files = [f for f in (files or []) if f and f.filename]
    if not upload_files:
        raise HTTPException(422, "At least one file is required.")
    if len(upload_files) > FDD_MAX_FILES:
        raise HTTPException(422, f"Too many files ({len(upload_files)}). Maximum: {FDD_MAX_FILES} per FDD.")

    file_entries = []
    try:
        for uploaded in upload_files:
            ext = Path(uploaded.filename).suffix.lower()
            if ext not in FDD_ALL_EXT:
                raise HTTPException(422,
                    f"Unsupported file type '{ext}' in {uploaded.filename}. "
                    f"Supported: {', '.join(sorted(FDD_ALL_EXT))}")
            contents = await _read_upload_limited(uploaded, FDD_MAX_FILE_SIZE_MB)
            size_mb = len(contents) / (1024 * 1024)
            if size_mb > FDD_MAX_FILE_SIZE_MB:
                raise HTTPException(413, f"{uploaded.filename} too large ({size_mb:.1f}MB). Max: {FDD_MAX_FILE_SIZE_MB}MB.")
            if len(contents) == 0:
                raise HTTPException(422, f"{uploaded.filename} is empty.")

            fpath = await _write_temp_file(uploaded.filename, contents)
            file_entries.append({"filename": uploaded.filename, "path": fpath})
    except BaseException:
        # A later file was rejected: the earlier ones were already written to disk and nothing
        # else would ever delete them.
        for entry in file_entries:
            _cleanup_file(entry["path"])
        raise

    job_id = str(uuid.uuid4())
    params = {
        "provider":     provider.lower(),
        "api_key":      api_key.strip(),
        "model":        model.strip() or None,
        "project_name": project_name.strip() or "Oracle Fusion Cloud Implementation",
        "user_id":      current_user["id"],
    }

    job = Job(job_id=job_id, job_type=JobType.FDD_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])
    background_tasks.add_task(run_fdd_job, job_id, file_entries, params, current_user["id"])

    logger.info(f"[FDD {job_id[:8]}] Started — {len(file_entries)} files, provider={provider}")
    return JSONResponse(status_code=202, content={
        "job_id": job_id, "status": "queued",
        "message": f"FDD generation started for {len(file_entries)} file(s).",
    })


@app.post("/enterprise/fdd/generate", dependencies=[_REQUIRE_CREATE_JOB])
async def enterprise_fdd_generate(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    project_name: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    """Enterprise FDD generation — uses server-side cascade providers."""
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")

    upload_files = [f for f in (files or []) if f and f.filename]
    if not upload_files:
        raise HTTPException(422, "At least one file is required.")
    if len(upload_files) > FDD_MAX_FILES:
        raise HTTPException(422, f"Too many files ({len(upload_files)}). Maximum: {FDD_MAX_FILES} per FDD.")

    file_bytes_list = []
    for uploaded in upload_files:
        ext = Path(uploaded.filename).suffix.lower()
        if ext not in FDD_ALL_EXT:
            raise HTTPException(422, f"Unsupported file type '{ext}' in {uploaded.filename}.")
        contents = await _read_upload_limited(uploaded, FDD_MAX_FILE_SIZE_MB)
        size_mb = len(contents) / (1024 * 1024)
        if size_mb > FDD_MAX_FILE_SIZE_MB:
            raise HTTPException(413, f"{uploaded.filename} too large ({size_mb:.1f}MB).")
        if len(contents) == 0:
            raise HTTPException(422, f"{uploaded.filename} is empty.")
        await _reject_zip_bomb(contents)  # VAPT-007: 422 now, not a failed background job later
        file_bytes_list.append((uploaded.filename, contents))

    job_id = str(uuid.uuid4())
    params = {
        "project_name": project_name.strip() or "Oracle Fusion Cloud Implementation",
        "user_id":      current_user["id"],
        "enterprise":   True,
    }

    job = Job(job_id=job_id, job_type=JobType.FDD_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])
    background_tasks.add_task(
        run_enterprise_fdd_job, job_id, file_bytes_list, params, current_user["id"]
    )

    logger.info(f"[Enterprise FDD {job_id[:8]}] Started — {len(file_bytes_list)} files")
    return JSONResponse(status_code=202, content={
        "job_id": job_id, "status": "queued",
        "message": f"Enterprise FDD generation started for {len(file_bytes_list)} file(s).",
    })


# ─── Status & Download (shared) ───────────────────────────────────────────────

def _assert_job_owner(job: "Job", current_user: dict) -> None:
    """Raise 403 if the job does not belong to the requesting user. Used by
    every job-mutation route (cancel, retry, approve, ...) — deliberately
    UNCHANGED and NOT reused for the two read routes below, which have a
    broader, project-visibility-aware rule (see _authorize_job_artifact_read).
    Widening mutation authorization is out of scope for that correction."""
    if job.params.get("user_id") != current_user["id"]:
        raise HTTPException(status_code=403, detail="Access denied: this job belongs to another user.")


async def _assert_job_project_access(project_id, current_user: dict) -> None:
    """PRE-006 / SEC-045: owning a job is not enough once it belongs to a
    project. The owner must still be able to see that project (owner, explicit
    member or super_admin), so a member removed from a project loses the
    project's job artifacts with it. Jobs with no project stay owner-only."""
    if project_id is None or project_id == "":
        return
    try:
        pid = int(project_id)
    except (TypeError, ValueError):
        return
    if not await _db.get_project_for_user(pid, current_user):
        raise HTTPException(status_code=403,
                            detail="Access denied: you no longer have access to this job's project.")


async def _drop_jobs_of_lost_projects(records: list, current_user: dict) -> list:
    """SEC-045: a job LISTING follows the same rule as _assert_job_project_access.
    Records (dicts with ``project_id``) whose project the caller can no longer
    see are dropped, the caller's own included; records with no project stay."""
    visible = await visible_project_ids(current_user)
    if visible is None:   # super_admin
        return records
    allowed = set(visible)
    return [r for r in records
            if r.get("project_id") in (None, "") or str(r.get("project_id")) in allowed]


async def _authorize_job_artifact_read(job_id: str, current_user: dict) -> dict:
    """Packet 1E correction — the ONE shared authorization + normalization
    point for reading a persisted job's artifacts, used by BOTH
    GET /api/jobs/{job_id}/summary and GET /download/{job_id}. Previously
    each route re-implemented its own plain owner-only check, which didn't
    account for the SAME project-visibility rule
    GET /api/copilot/projects/{id}/jobs (a project's Analysis History
    listing) already grants org_admin/super_admin — so an org_admin could
    see a "View Details" button for a job whose project they can legally
    view, then get a bare 403 on click. This closes that gap by applying
    the identical rule the Analysis History listing already uses
    (core.database.get_project_for_user), rather than inventing a new one.

    Rule:
      1. The job's own owner may always read it.
      2. If the job has a project_id, any user who can view that project
         via get_project_for_user() (owner, same-org org_admin, or
         super_admin — see core/database.py::_project_visibility_where)
         may also read it. Cross-organization users get None back from
         get_project_for_user() and fall through to the 403 below —
         exactly the same block get_project_for_user() already enforces
         everywhere else it's used.
      3. A job with NO project_id stays owner-only, full stop — there is
         no project-visibility rule to extend to it, and this deliberately
         does NOT add a blanket super_admin bypass for that case (no
         existing platform policy grants one; see docs/DECISIONS.md).

    Returns one normalized dict regardless of whether the job is still
    in-memory (JOB_STORE) or only in the durable job_history table:
    {job_id, job_type, status, project_id, output_excel_path,
     output_json_path, output_word_path, output_pdf_path, stats}.
    Raises 404 if the job doesn't exist at all, 403 if it exists but this
    user may not read it — the caller (either route) never needs to
    duplicate either check."""
    job = JOB_STORE.get(job_id)
    if job:
        owner_id = job.params.get("user_id")
        project_id = job.project_id
        normalized = {
            "job_id": job_id, "job_type": job.job_type, "status": job.status,
            "project_id": project_id,
            "output_excel_path": job.output_excel_path, "output_json_path": job.output_json_path,
            "output_word_path": job.output_word_path, "output_pdf_path": job.output_pdf_path,
            "stats": _public_stats(job.stats) if job.status == JobStatus.COMPLETE else {},
        }
    else:
        row = await _db.get_job_by_id(job_id)
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        owner_id = row["user_id"]
        project_id = row["project_id"]
        normalized = {
            "job_id": job_id, "job_type": row["job_type"], "status": row["status"],
            "project_id": project_id,
            "output_excel_path": row["output_excel_path"], "output_json_path": row["output_json_path"],
            "output_word_path": row["output_word_path"], "output_pdf_path": row["output_pdf_path"],
            "stats": _public_stats(json.loads(row["stats_json"] or "{}")),
        }

    if project_id is not None:
        # PRE-006: for a project job, current project visibility decides, for
        # the job's owner too (a removed member no longer reads its artifacts).
        project = await _db.get_project_for_user(project_id, current_user)
        if project:
            return normalized
    elif owner_id == current_user["id"]:
        return normalized
    raise HTTPException(status_code=403, detail="Access denied: you do not have permission to view this job.")


def _public_stats(stats) -> dict:
    """SEC-081: job stats as returned to a browser — without the server-side
    `diagnostics` block (hostname, git commit, KB state, LLM call trace with
    prompt previews) or any source-text field. The full stats still go to
    logs/diagnostics/ and job_history."""
    from core.export_helpers import strip_internal_fields
    return strip_internal_fields(stats) if isinstance(stats, dict) else (stats or {})


def _failed_message(job: "Job") -> Optional[str]:
    """The human-readable reason for a FAILED job (None otherwise)."""
    if job.status != JobStatus.FAILED:
        return None
    msg = job.message or ""
    return msg[len("Failed: "):] if msg.startswith("Failed: ") else msg


@app.get("/status/{job_id}")
async def get_status(job_id: str, current_user: dict = Depends(get_current_user)):
    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    _assert_job_owner(job, current_user)
    await _assert_job_project_access(job.project_id, current_user)

    elapsed = round(time.time() - job.created_at, 1)

    resp = {
        "job_id": job_id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": job.error,
        "elapsed_seconds": elapsed,
        "stats": _public_stats(job.stats) if job.status == JobStatus.COMPLETE else {},
        "log": job.log[-_JOB_LOG_CAP:],
        # What a person should read when the job failed: what went wrong + what
        # to try. `error` stays the machine value ("no_cases", "provider_error",
        # sanitized provider text) that the portal and the provider cascade key on.
        "error_message": _failed_message(job),
    }
    if job.status == JobStatus.COMPLETE and job.result is not None:
        resp["result"] = job.result
    return resp


@app.delete("/jobs/{job_id}")
async def cancel_job(job_id: str, current_user: dict = Depends(get_current_user)):
    """Cancel a queued or in-progress job."""
    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    _assert_job_owner(job, current_user)
    await _assert_job_project_access(job.project_id, current_user)
    if job.status in (JobStatus.COMPLETE, JobStatus.FAILED):
        return JSONResponse({"cancelled": False, "reason": "Job already finished."})
    # Cancellation is cooperative: this flag is what the running worker polls
    # (between chunks / sections / provider calls) to stop spending. Before it
    # existed the background task ran on regardless — spending the full LLM budget —
    # and its final `job.status = COMPLETE` silently overwrote "Cancelled".
    job.cancelled = True
    job.status = JobStatus.FAILED
    job.error = "Cancelled by user."
    job.message = "Cancelled by user."
    logger.info(f"[Job {job_id[:8]}] Cancelled by user id {current_user.get('id', '?')}")
    await _db.upsert_job(job, current_user["id"])
    return JSONResponse({"cancelled": True})


@app.post("/api/jobs/{job_id}/retry-failed", dependencies=[_REQUIRE_CREATE_JOB])
async def retry_failed_chunks(
    job_id: str,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
):
    """
    Re-run generation for ONLY the requirement groups that failed in a prior
    job (provider rate-limit, token-size cap, transient error) instead of
    re-running the whole document and re-spending quota on FRs that already
    succeeded. Requires the original job to have recorded failed_requirements
    (see generate_test_cases()'s chunks_failed/failed_requirements stats).
    """
    orig = JOB_STORE.get(job_id)
    if not orig:
        raise HTTPException(404, "Original job not found.")
    _assert_job_owner(orig, current_user)
    await _assert_job_project_access(orig.project_id, current_user)

    failed_frs = (orig.stats or {}).get("failed_requirements") or []
    if not failed_frs:
        raise HTTPException(422, "This job has no recorded failed requirement groups to retry.")

    new_job_id = str(uuid.uuid4())
    retry_params = {
        **{k: v for k, v in (orig.params or {}).items() if k != "api_key"},
        "module": (orig.stats or {}).get("detected_module") or orig.params.get("module", "AUTO"),
        "oracle_release": (orig.stats or {}).get("detected_release") or orig.params.get("oracle_release", "AUTO"),
        "retry_of": job_id,
    }
    job = Job(job_id=new_job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(retry_params))
    await _track_job(job, current_user["id"])

    background_tasks.add_task(run_retry_failed_job, new_job_id, failed_frs, retry_params, current_user["id"])

    logger.info(f"[Job {new_job_id[:8]}] Retry-failed started for {len(failed_frs)} requirement group(s) from job {job_id[:8]}")
    return JSONResponse(status_code=202, content={
        "job_id": new_job_id, "status": "queued",
        "message": f"Retrying {len(failed_frs)} failed requirement group(s) from job {job_id[:8]}.",
    })


def _merge_retry_into_original(orig: "Job", retry_test_data: dict, retried_frs: list,
                                retry_job_id: str, elapsed_seconds: float):
    """Fold a successful retry's test cases into the original job's output
    files in place — same tc_id sequence, one Excel/Word/JSON set — instead
    of leaving the recovered cases in a separate, unmerged file. Returns
    (excel_path, json_path, word_path) on success; raises on any failure so
    the caller can fall back to the old standalone-output behavior."""
    orig_doc = json.loads(Path(orig.output_json_path).read_text())
    orig_tcs = orig_doc.get("test_cases", [])
    orig_scenarios = orig_doc.get("test_scenarios", [])
    orig_analysis = orig_doc.get("analysis", {}) or {}

    m = re.match(r"^([A-Za-z]+)-(\d+)$", orig_tcs[-1]["tc_id"]) if orig_tcs else None
    prefix = m.group(1) if m else "TC"
    width = len(m.group(2)) if m else 3
    next_num = int(m.group(2)) + 1 if m else len(orig_tcs) + 1

    new_tcs = retry_test_data.get("test_cases", [])
    for i, tc in enumerate(new_tcs):
        tc["tc_id"] = f"{prefix}-{str(next_num + i).zfill(width)}"

    retried_ids = {fr.get("id") for fr in retried_frs}
    merged_stats = {
        **(orig.stats or {}),
        **retry_test_data.get("generation_stats", {}),
        "test_cases_count": len(orig_tcs) + len(new_tcs),
        "failed_requirements": [
            fr for fr in (orig.stats or {}).get("failed_requirements", [])
            if fr.get("id") not in retried_ids
        ],
        "elapsed_seconds": round((orig.stats or {}).get("elapsed_seconds", 0) + elapsed_seconds, 1),
    }
    merged_stats["chunks_failed"] = max(0, (orig.stats or {}).get("chunks_failed", 0) - 1)

    merged_test_data = {
        "test_cases": orig_tcs + new_tcs,
        "test_scenarios": orig_scenarios + retry_test_data.get("test_scenarios", []),
        "generation_stats": merged_stats,
    }
    requirements = orig_analysis or {"functional_requirements": retried_frs, "business_processes": []}

    excel_path = build_excel(requirements, merged_test_data, orig.params, orig.job_id, str(OUTPUT_DIR))
    json_path = build_json(requirements, merged_test_data, orig.params, str(OUTPUT_DIR), merged_stats["elapsed_seconds"])
    word_path = build_word(requirements, merged_test_data, orig.params, orig.job_id, str(OUTPUT_DIR))

    orig.stats = merged_stats
    orig.output_excel_path = excel_path
    orig.output_json_path = json_path
    orig.output_word_path = word_path
    logger.info(f"[Job {retry_job_id[:8]}] Merged {len(new_tcs)} recovered case(s) into original "
                f"job {orig.job_id[:8]} — now {merged_stats['test_cases_count']} total.")
    return excel_path, json_path, word_path


async def run_retry_failed_job(job_id: str, failed_frs: list, params: dict, user_id: int = 0):
    """Background runner for retry-failed-chunks — generates test cases for
    exactly the FRs that failed previously, through the same provider
    cascade as a normal job.

    Incident (2026-07-24): a job that lost a large FR-chunk to a provider
    failure got "recovered" via retry-failed, but the recovered cases landed
    in a brand-new, separately-numbered job/file — the user still had to
    manually stitch two Excel/Word/JSON sets together to get one complete
    deliverable. This now merges the recovered cases back into the ORIGINAL
    job's output (same tc_id sequence, same files) whenever that job's JSON
    output is still on disk, so retry-failed converges to one complete set
    instead of leaving the split in place. Falls back to a standalone output
    (the old behavior) only if the original job's output can't be read.
    """
    job = JOB_STORE[job_id]
    start_time = time.time()
    orig = JOB_STORE.get(params.get("retry_of", ""))
    try:
        _update_job(job, JobStatus.GENERATING, 10, f"Retrying {len(failed_frs)} failed requirement group(s)...")

        requirements = {
            "module": params.get("module", "AUTO"),
            "release": params.get("oracle_release", "AUTO"),
            "process_name": f"Retry of failed chunks from job {params.get('retry_of', '')[:8]}",
            "business_processes": [],
            "functional_requirements": failed_frs,
        }

        providers = get_enterprise_providers()
        if not providers:
            raise RuntimeError("No enterprise AI provider keys configured on the server.")

        async def _runner(provider: str, api_key: str, model: str):
            attempt_params = {**params, "provider": provider, "api_key": api_key, "model": model}
            client = await asyncio.to_thread(create_ai_client, provider, api_key)
            test_data = await asyncio.to_thread(
                generate_test_cases, client, provider, model, requirements, attempt_params
            )

            tc_count = len(test_data.get("test_cases", []))
            if tc_count == 0:
                job.status = JobStatus.FAILED
                job.error = ("provider_error" if test_data.get("generation_stats", {}).get("_generation_all_failed")
                             else "no_cases")
                job.message = "Retry produced no test cases with this provider."
                return

            elapsed = time.time() - start_time
            merged_paths = None
            if orig and orig.output_json_path and Path(orig.output_json_path).exists():
                try:
                    merged_paths = await asyncio.to_thread(
                        _merge_retry_into_original, orig, test_data, failed_frs, job_id, elapsed
                    )
                except Exception as merge_err:
                    logger.warning(f"[Job {job_id[:8]}] Could not merge into original job "
                                    f"{orig.job_id[:8]}: {merge_err}")

            if merged_paths:
                excel_path, json_path, word_path = merged_paths
                job.message = f"Retry complete! {tc_count} test case(s) merged into job {orig.job_id[:8]}."
                await _db.upsert_job(orig, user_id)
            else:
                excel_path, json_path, word_path = await asyncio.gather(
                    asyncio.to_thread(build_excel, requirements, test_data, attempt_params, job_id, str(OUTPUT_DIR)),
                    asyncio.to_thread(build_json, requirements, test_data, attempt_params, str(OUTPUT_DIR), elapsed),
                    asyncio.to_thread(build_word, requirements, test_data, attempt_params, job_id, str(OUTPUT_DIR)),
                )
                job.message = f"Retry complete! {tc_count} test case(s) recovered."
            job.status = JobStatus.COMPLETE
            job.progress = 100
            job.completed_at = time.time()
            job.output_excel_path = excel_path
            job.output_json_path = json_path
            job.output_word_path = word_path
            job.stats = {
                **test_data.get("generation_stats", {}),
                "elapsed_seconds": round(elapsed, 1),
                "retry_of": params.get("retry_of", ""),
                "merged_into_original": bool(merged_paths),
            }
            try:
                rq = await asyncio.to_thread(kb.queue_for_review, requirements, test_data, attempt_params, job.stats,
                                              project_id=attempt_params.get("project_id"))
                if rq.get("queued"):
                    job.stats["review_queued"] = rq["queued"]
            except Exception as _kb_err:
                logger.warning(f"[Job {job_id[:8]}] Review queue save skipped: {_kb_err}")
            await _db.upsert_job(job, user_id)

        await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="Retry")

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.message = f"Retry failed: {_sanitize_error(str(e))}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] Retry failed: {e}")


@app.get("/api/jobs/{job_id}/process-map")
async def get_process_map(job_id: str, current_user: dict = Depends(get_current_user)):
    """Node/edge graph for a completed test-generation job's extracted
    business_processes + functional_requirements, with per-node test
    coverage — see core/process_map.py for exactly what's derived vs. real
    (no invented process flow or coverage numbers). Reads the job's
    persisted JSON output on disk, same as /download/{job_id}?format=json —
    same JOB_STORE-then-DB fallback as download_file() above, so this still
    works for a job older than the current server process (JOB_STORE is
    wiped on every restart; job_history + the output file on disk are not)."""
    job = JOB_STORE.get(job_id)
    if job:
        _assert_job_owner(job, current_user)
        await _assert_job_project_access(job.project_id, current_user)
        if job.status != JobStatus.COMPLETE:
            raise HTTPException(status_code=400, detail="Job is not complete yet.")
        json_path = job.output_json_path
    else:
        row = await _db.get_job_by_id(job_id)
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        if row["user_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Access denied: this job belongs to another user.")
        await _assert_job_project_access(row["project_id"], current_user)
        if row["status"] != JobStatus.COMPLETE.value:
            raise HTTPException(status_code=400, detail="Job is not complete yet.")
        json_path = row["output_json_path"]

    if not json_path or not os.path.exists(json_path):
        raise HTTPException(status_code=404, detail="No process map available for this job (output file missing).")

    from core.process_map import build_process_map
    def _load():
        with open(json_path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        return build_process_map(doc.get("analysis") or {}, doc.get("test_cases") or [])
    return await asyncio.to_thread(_load)


@app.post("/api/jobs/{job_id}/process-map/generate", dependencies=[_REQUIRE_CREATE_JOB])
async def generate_from_process_map(
    job_id: str,
    background_tasks: BackgroundTasks,
    body: dict = {},
    current_user: dict = Depends(get_current_user),
):
    """Generate test cases for exactly the FRs behind the node(s) a user
    selected on the Process Map view — a scoped, on-demand top-up, not a
    full re-run. Reuses generate_for_scope() (core/chat_test_generator.py,
    already the scoped-generation engine behind the test-gen chat feature)
    for the actual generation call, and the same queue_for_review SME-gate
    every other generation path in this app goes through (see
    run_generation_job/run_retry_failed_job above) — new cases land in the
    review queue, never straight into the live KB."""
    orig = JOB_STORE.get(job_id)
    if orig:
        _assert_job_owner(orig, current_user)
        await _assert_job_project_access(orig.project_id, current_user)
        if orig.status != JobStatus.COMPLETE:
            raise HTTPException(status_code=400, detail="Original job is not complete yet.")
        orig_params = orig.params or {}
        orig_stats = orig.stats or {}
        orig_project_id = orig.project_id
    else:
        # JOB_STORE is wiped on restart — same DB fallback as /download and
        # GET .../process-map above, so process-map generation still works
        # against a job from before the current server process.
        row = await _db.get_job_by_id(job_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        if row["user_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Access denied: this job belongs to another user.")
        await _assert_job_project_access(row["project_id"], current_user)
        if row["status"] != JobStatus.COMPLETE.value:
            raise HTTPException(status_code=400, detail="Original job is not complete yet.")
        orig_params = json.loads(row["params_json"]) if row.get("params_json") else {}
        orig_stats = json.loads(row["stats_json"]) if row.get("stats_json") else {}
        orig_project_id = row.get("project_id")

    fr_ids = (body or {}).get("fr_ids") or []
    if not fr_ids or not isinstance(fr_ids, list):
        raise HTTPException(status_code=422, detail="fr_ids (non-empty list) is required.")

    new_job_id = str(uuid.uuid4())
    gen_params = {
        **{k: v for k, v in orig_params.items() if k != "api_key"},
        "module": orig_stats.get("detected_module") or orig_params.get("module", "AUTO"),
        "oracle_release": orig_stats.get("detected_release") or orig_params.get("oracle_release", "AUTO"),
        "process_map_of": job_id,
        # Explicit, not inherited: _assert_job_owner reads this new job's OWN
        # params, so ownership must never depend on orig_params happening to
        # carry it (e.g. a legacy/incomplete params_json on the original job).
        "user_id": current_user["id"],
    }
    job = Job(job_id=new_job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(gen_params), project_id=orig_project_id)
    await _track_job(job, current_user["id"])

    background_tasks.add_task(run_process_map_generate_job, new_job_id, job_id, fr_ids, gen_params, current_user["id"])

    logger.info(f"[Job {new_job_id[:8]}] Process-map generate started for {len(fr_ids)} FR(s) from job {job_id[:8]}")
    return JSONResponse(status_code=202, content={
        "job_id": new_job_id, "status": "queued",
        "message": f"Generating test cases for {len(fr_ids)} selected requirement(s).",
    })


async def run_process_map_generate_job(job_id: str, source_job_id: str, fr_ids: list, params: dict, user_id: int = 0):
    """Background runner for the process-map "generate selected" action.
    Modeled directly on run_retry_failed_job above — same provider cascade,
    same output-building, same review-queue gate — just scoped to
    caller-selected fr_ids via generate_for_scope() instead of a whole
    failed chunk."""
    job = JOB_STORE[job_id]
    start_time = time.time()
    source_job = JOB_STORE.get(source_job_id)
    source_json_path = source_job.output_json_path if source_job else None
    if not source_json_path:
        # Source job fell out of JOB_STORE (server restarted since it ran) —
        # same DB fallback as /download and GET .../process-map above.
        row = await _db.get_job_by_id(source_job_id)
        source_json_path = row["output_json_path"] if row else None

    try:
        _update_job(job, JobStatus.GENERATING, 10, f"Generating test cases for {len(fr_ids)} selected requirement(s)...")

        if not source_json_path or not Path(source_json_path).exists():
            raise RuntimeError("Source job's output is no longer available on disk.")
        # (the job JSON embeds the whole source text: several MB — read off the event loop)
        source_doc = await asyncio.to_thread(lambda: json.loads(Path(source_json_path).read_text()))
        requirements = source_doc.get("analysis") or {}
        if not requirements.get("functional_requirements"):
            raise RuntimeError("Source job has no extracted requirements to generate from.")

        providers = get_enterprise_providers()
        if not providers:
            raise RuntimeError("No enterprise AI provider keys configured on the server.")

        from core.chat_test_generator import generate_for_scope

        async def _runner(provider: str, api_key: str, model: str):
            attempt_params = {**params, "provider": provider, "api_key": api_key, "model": model}
            client = await asyncio.to_thread(create_ai_client, provider, api_key)
            result = await asyncio.to_thread(
                generate_for_scope, client, provider, model, requirements, attempt_params,
                fr_ids=fr_ids,
            )

            tcs = result.get("tcs", [])
            if not result.get("ok") or not tcs:
                job.status = JobStatus.FAILED
                job.error = "no_cases"
                job.message = "Generation produced no test cases for the selected requirements."
                return

            elapsed = time.time() - start_time
            test_data = {
                "test_cases": tcs, "test_scenarios": result.get("scenarios", []),
                "generation_stats": {"elapsed_seconds": round(elapsed, 1)},
            }
            scoped_requirements = {
                **requirements,
                "functional_requirements": [fr for fr in requirements.get("functional_requirements", [])
                                             if fr.get("id") in set(fr_ids)],
            }
            excel_path, json_path, word_path = await asyncio.gather(
                asyncio.to_thread(build_excel, scoped_requirements, test_data, attempt_params, job_id, str(OUTPUT_DIR)),
                asyncio.to_thread(build_json, scoped_requirements, test_data, attempt_params, str(OUTPUT_DIR), elapsed),
                asyncio.to_thread(build_word, scoped_requirements, test_data, attempt_params, job_id, str(OUTPUT_DIR)),
            )
            job.status = JobStatus.COMPLETE
            job.progress = 100
            job.completed_at = time.time()
            job.output_excel_path = excel_path
            job.output_json_path = json_path
            job.output_word_path = word_path
            job.message = f"Generated {len(tcs)} test case(s) for {len(fr_ids)} selected requirement(s)."
            job.stats = {
                "test_cases_count": len(tcs),
                "elapsed_seconds": round(elapsed, 1),
                "process_map_of": source_job_id,
                "fr_ids": fr_ids,
            }
            try:
                rq = await asyncio.to_thread(kb.queue_for_review, scoped_requirements, test_data, attempt_params, job.stats,
                                              project_id=attempt_params.get("project_id"))
                if rq.get("queued"):
                    job.stats["review_queued"] = rq["queued"]
                    job.stats["duplicates_skipped"] = rq.get("duplicates_skipped", 0)
            except Exception as _kb_err:
                logger.warning(f"[Job {job_id[:8]}] Review queue save skipped: {_kb_err}")
            if job.project_id is not None:
                try:
                    from core.knowledge_graph.graph import KnowledgeGraph
                    from core.knowledge_graph.ingestion import submit_observations
                    from core.knowledge_graph.producers.test_generation import build_observation_batch
                    _batch = build_observation_batch(str(job.project_id), job_id, scoped_requirements, tcs)
                    _ing = await asyncio.to_thread(submit_observations, KnowledgeGraph(), _batch)
                    logger.info(f"[Job {job_id[:8]}] KG ingest: +{_ing.entities_created} new, "
                                f"{_ing.entities_merged} merged, {_ing.edges_written} edges"
                                + (f", {len(_ing.errors)} errors" if _ing.errors else ""))
                except Exception as _kg_err:
                    logger.warning(f"[Job {job_id[:8]}] KG ingestion skipped: {_kg_err}")
            await _db.upsert_job(job, user_id)

        await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="ProcessMapGenerate")

    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.message = f"Generation failed: {_sanitize_error(str(e))}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] Process-map generate failed: {e}")


_DOWNLOAD_MEDIA_TYPES = {
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json":  "application/json",
    "word":  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf":   "application/pdf",
}
_DOWNLOAD_PATH_ATTRS = {
    "excel": "output_excel_path", "json": "output_json_path",
    "word": "output_word_path", "pdf": "output_pdf_path",
}


@app.get("/download/{job_id}")
async def download_file(job_id: str, format: str = "excel", current_user: dict = Depends(get_current_user)):
    if format not in _DOWNLOAD_MEDIA_TYPES:
        raise HTTPException(status_code=400, detail="format must be 'excel', 'json', 'word', or 'pdf'.")

    artifact = await _authorize_job_artifact_read(job_id, current_user)
    if artifact["status"] not in (JobStatus.COMPLETE, JobStatus.COMPLETE.value):
        raise HTTPException(status_code=400, detail=f"Job is not complete (status: {artifact['status']}).")
    path = artifact[_DOWNLOAD_PATH_ATTRS[format]]

    if not path or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Output file not found. It may have expired.")

    filename = Path(path).name
    if format == "json":
        # SEC-081: files written before the export builders were minimised still
        # embed the full source document (_raw_text) and internal diagnostics —
        # serve every JSON download through the same field filter.
        from core.export_helpers import strip_internal_fields

        def _load_minimised() -> bytes:
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            return json.dumps(strip_internal_fields(doc), indent=2, ensure_ascii=False, default=str).encode("utf-8")
        try:
            body = await asyncio.to_thread(_load_minimised)
        except (OSError, ValueError):
            raise HTTPException(status_code=404, detail="Output file not found or unreadable. It may have expired.")
        return Response(content=body, media_type="application/json",
                        headers={"Content-Disposition": _content_disposition(filename)})
    return FileResponse(
        path=path,
        media_type=_DOWNLOAD_MEDIA_TYPES[format],
        filename=filename,
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@app.get("/api/jobs/{job_id}/summary")
async def get_job_summary(job_id: str, current_user: dict = Depends(get_current_user)):
    """Packet 1E — durable, self-contained data source for the Impact
    Analysis Detail page: the same shared authorization + dual JOB_STORE/
    job_history lookup download_file() above uses, exposing only
    already-persisted, already-computed fields (stats/has_json) — no new
    computation. Lets the detail page refresh its stat tiles from a
    durable source even when called with no caller-supplied context (e.g.
    a direct link, or a session where the row's in-memory stats were never
    cached)."""
    artifact = await _authorize_job_artifact_read(job_id, current_user)
    return {
        "job_id": artifact["job_id"],
        "job_type": artifact["job_type"],
        "status": artifact["status"],
        "stats": artifact["stats"],
        "has_json": bool(artifact["output_json_path"] and os.path.exists(artifact["output_json_path"])),
        # Wave 3 Packet 1G — the Impact Analysis Detail page needs the
        # job's own project_id (when it has one) to offer the "Build/Review
        # Regression Suite" action, which is itself project-scoped. Additive
        # field; None for a legacy/no-project job, same as everywhere else.
        "project_id": artifact.get("project_id"),
    }


@app.post("/api/fdd/{job_id}/approve")
async def approve_fdd(
    job_id: str,
    body: dict = {},
    current_user: dict = Depends(get_current_user),
):
    """
    SME sign-off on a generated FDD. Advisory, not a download block — a
    reviewer typically needs to open the draft before approving it — but it
    records who reviewed the document and surfaces any sections the model
    itself flagged LOW-confidence, so approval means something specific
    rather than "a file exists." Written to job.result and audit-logged.
    """
    from core.rbac import Permission, has_permission
    if not has_permission(current_user, Permission.APPROVE_KB):
        raise HTTPException(status_code=403, detail="Insufficient permissions to approve an FDD")

    job = JOB_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    _assert_job_owner(job, current_user)
    await _assert_job_project_access(job.project_id, current_user)
    if job.status != JobStatus.COMPLETE or not job.result:
        raise HTTPException(status_code=400, detail="FDD job is not complete yet.")

    job.result["sme_approved"] = True
    job.result["approved_by"] = current_user.get("email", current_user.get("id"))
    job.result["approved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    job.result["approval_notes"] = (body or {}).get("notes", "")
    job.stats = {**(job.stats or {}), "sme_approved": True}
    await _db.upsert_job(job, current_user.get("id", 0))

    try:
        from core.audit import audit_log, AuditEvent
        audit_log(AuditEvent.KB_APPROVE, user_id=current_user.get("id", 0),
                  resource_id=job_id, metadata={"type": "fdd", "notes": (body or {}).get("notes", "")[:200]})
    except Exception as e:
        logger.debug(f"[FDD {job_id[:8]}] Audit log skipped: {e}")

    logger.info(f"[FDD {job_id[:8]}] Approved by user id {current_user.get('id', '?')}")
    return JSONResponse({"success": True, "job_id": job_id, "sme_approved": True,
                         "low_confidence_sections": job.result.get("low_confidence_sections", [])})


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
            "project_id": job.project_id,
            "job_type": job.job_type,
            "status": job.status,
            "progress": job.progress,
            "message": job.message,
            "created_at": job.created_at,
            "completed_at": job.completed_at,
            "elapsed_seconds": round((job.completed_at or time.time()) - job.created_at, 1),
            "stats": _public_stats(job.stats),
            "params": job.params,
            "has_excel": bool(job.output_excel_path and os.path.exists(job.output_excel_path)),
            "has_json":  bool(job.output_json_path  and os.path.exists(job.output_json_path)),
            "has_word":  bool(job.output_word_path  and os.path.exists(job.output_word_path)),
            "has_pdf":   bool(job.output_pdf_path    and os.path.exists(job.output_pdf_path)),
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

    # SEC-045: a project job is listed only while its owner can still see the project.
    visible_jobs = await _drop_jobs_of_lost_projects(list(live_jobs.values()), current_user)
    all_jobs = sorted(visible_jobs, key=lambda j: j.get("created_at", 0), reverse=True)
    page = [{**j, "stats": _public_stats(j.get("stats"))} for j in all_jobs[offset: offset + limit]]
    return {"jobs": page, "total": len(all_jobs), "limit": limit, "offset": offset}


# ─── Agent API ────────────────────────────────────────────────────────────────

def _activity_ts(value) -> float:
    """Epoch seconds for a job's float timestamp or a KB entry's ISO-8601 string. The
    two were sorted together directly, so the first job next to a KB entry raised
    TypeError and /agent/activity answered 500."""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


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

    Platform administrators (is_privileged_user: the super_admin role only)
    get the cross-user view. Everyone else gets only their OWN jobs: this route used
    to return every user's jobs - e-mail, file names, project context, stats - to any
    signed-in account, i.e. across tenants.
    """
    privileged = is_privileged_user(current_user)
    limit = max(1, min(limit, 1000))
    # Pull completed jobs from DB across all users
    try:
        db_jobs = await _db.get_all_activity(limit=limit, job_type=job_type)
    except Exception as e:
        logger.warning("agent_all_activity DB fetch failed: %s", e)
        db_jobs = []
    if not privileged:
        db_jobs = [r for r in db_jobs if r.get("user_email") == current_user.get("email")]

    # Overlay with live in-memory jobs not yet persisted (all users)
    live_map = {}
    for job in JOB_STORE.values():
        if job_type and job.job_type.value != job_type:
            continue
        if not privileged and job.params.get("user_id") != current_user["id"]:
            continue
        live_map[job.job_id] = {
            "job_id":          job.job_id,
            "project_id":      job.project_id,
            "job_type":        job.job_type.value if hasattr(job.job_type, "value") else str(job.job_type),
            "status":          job.status.value if hasattr(job.status, "value") else str(job.status),
            "progress":        job.progress,
            "message":         job.message,
            "created_at":      job.created_at,
            "completed_at":    job.completed_at,
            "elapsed_seconds": round((job.completed_at or time.time()) - job.created_at, 1),
            "stats":           _public_stats(job.stats),
            "params":          job.params,
            "user_email":      "live",
            "user_name":       "live",
            "has_excel": bool(job.output_excel_path and os.path.exists(job.output_excel_path)),
            "has_json":  bool(job.output_json_path  and os.path.exists(job.output_json_path)),
            "has_word":  bool(job.output_word_path  and os.path.exists(job.output_word_path)),
            "has_pdf":   bool(job.output_pdf_path    and os.path.exists(job.output_pdf_path)),
        }

    # Merge: DB records keyed by job_id, live overrides
    merged = {r["job_id"]: {**r, "stats": _public_stats(r.get("stats"))} for r in db_jobs}
    merged.update(live_map)
    if not privileged:
        # SEC-045: own jobs of a project the caller can no longer see are not listed.
        merged = {r["job_id"]: r for r in await _drop_jobs_of_lost_projects(list(merged.values()), current_user)}

    # KB upload events. Review fixes: (1) scoped to the caller's visible projects
    # (this fed EVERY tenant's KB entry metadata to any signed-in user); (2) KB
    # entries carry ISO-string timestamps while jobs carry epoch floats — sorting
    # the two together below raised TypeError, so convert; (3) list_entries()
    # rows are keyed kb_id/entry_type, not id/type, so these events were blank.
    def _kb_epoch(value) -> float:
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return 0.0

    kb_entries = await asyncio.to_thread(kb.list_entries, None, await visible_project_ids(current_user))
    kb_events = [
        {
            "job_id":        e.get("kb_id", ""),
            "job_type":      "kb_upload",
            "status":        "complete",
            "progress":      100,
            "message":       f"KB entry: {e.get('entry_type','?')} — {(e.get('meta') or {}).get('module', '')}",
            "created_at":    _kb_epoch(e.get("created_at")),
            "completed_at":  _kb_epoch(e.get("created_at")),
            "elapsed_seconds": 0,
            "stats":         e.get("summary") or {},
            "params":        {"module": (e.get("meta") or {}).get("module", ""), "kb_type": e.get("entry_type", "")},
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
        key=lambda x: _activity_ts(x.get("created_at")),  # jobs: epoch floats; KB entries: ISO strings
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
    # Tenant scope: platform admins see everything (None); everyone else only
    # entries their own projects (or shared global entries) may read — this
    # listing used to return every tenant's entries to any signed-in user.
    # Off the event loop: it scans the whole KB directory.
    entries = await asyncio.to_thread(kb.list_entries, entry_type, await visible_project_ids(current_user))
    if module:
        entries = [e for e in entries if (e.get("meta") or {}).get("module", "").lower() == module.lower()]
    if release:
        entries = [e for e in entries if (e.get("meta") or {}).get("oracle_release", "").lower() == release.lower()]
    return JSONResponse({"entries": entries, "total": len(entries)})

# KB writes change the grounding every tenant's generation uses, so they're
# limited to platform admins plus the demo accounts (core/rbac.py::
# is_privileged_user), not any signed-in user or any tenant's project_admin.
@app.delete("/kb/entries/{kb_id}")
async def kb_delete(kb_id: str, current_user: dict = Depends(require_privileged())):
    if await asyncio.to_thread(kb.delete_entry, kb_id):
        from core.audit import audit_log, AuditEvent
        audit_log(AuditEvent.KB_DELETE, user_id=current_user.get("id", 0), resource_id=kb_id)
        return JSONResponse({"deleted": True})
    raise HTTPException(status_code=404, detail="KB entry not found")

async def _resolve_kb_upload_scope(current_user: dict, project_id: Optional[str]) -> tuple:
    """SEC-082 — where a KB upload is stored. Returns (project_id, scope_level).

    Uploads used to be saved with no project, so under tenant scoping no tenant
    could ever retrieve them. Now:
      * project_id given → it must resolve via resolve_scope (owner / member /
        super_admin; 403 otherwise) and the caller needs CREATE_KB (viewers
        cannot write). The entry is stored for that project only.
      * no project_id → allowed only for a privileged user (is_privileged_user),
        stored explicitly as a global entry; anyone else gets 422.
    """
    from core.rbac import has_permission
    pid = str(project_id).strip() if project_id not in (None, "") else ""
    if pid:
        try:
            scope = await resolve_scope(current_user, pid)
        except ScopeDeniedError:
            raise HTTPException(status_code=403, detail="You are not a member of that project.")
        if not (is_privileged_user(current_user) or has_permission(current_user, Permission.CREATE_KB)):
            raise HTTPException(status_code=403, detail="Your role cannot add Knowledge Base entries.")
        return scope.project_id or pid, "project"
    if is_privileged_user(current_user):
        return None, "global"
    raise HTTPException(status_code=422, detail=(
        "Choose a project for this upload. Only platform administrators can add global (all-projects) "
        "Knowledge Base entries."))


@app.post("/kb/upload")
async def kb_upload(
    file: UploadFile = File(...),
    entry_type: str = Form(...),
    module: str = Form(default="All"),
    project_id: Optional[str] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    VALID_TYPES = ("test_generation", "impact_analysis", "test_cases", "business_process")
    if entry_type not in VALID_TYPES:
        raise HTTPException(status_code=422, detail=f"entry_type must be one of: {', '.join(VALID_TYPES)}")

    ext = Path(file.filename).suffix.lower()

    # ── JSON: existing import path ─────────────────────────────────────────
    if ext == ".json" and entry_type in ("test_generation", "impact_analysis"):
        # Unchanged: a JSON import is always quarantined pending review, and stays
        # a platform-admin action — checked before SEC-082's scope resolution so a
        # non-privileged caller gets the same 403 regardless of project_id.
        if not is_privileged_user(current_user):
            raise HTTPException(status_code=403, detail="Importing Knowledge Base JSON files is limited to platform administrators.")
        contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
        try:
            kb_id = await asyncio.to_thread(kb.import_from_json, contents, entry_type)
            from core.audit import audit_log, AuditEvent
            audit_log(AuditEvent.KB_CREATE, user_id=current_user.get("id", 0), resource_id=kb_id,
                      metadata={"entry_type": entry_type, "filename": file.filename})
            # Honest about the outcome: scope fields inside an uploaded file are
            # ignored, so the entry is held out of retrieval until reviewed.
            return JSONResponse({
                "kb_id": kb_id,
                "provenance_status": "quarantined",
                "message": "Entry imported and held in quarantine: it is not used for retrieval "
                           "until it has been reviewed and given a project scope.",
            })
        except Exception as e:
            raise _server_error(422, 'Import failed: the file could not be read as a Knowledge Base entry.')

    # SEC-082: decide (and authorize) the entry's scope before reading the body,
    # for every remaining (non-JSON-import) upload kind.
    kb_project_id, kb_scope_level = await _resolve_kb_upload_scope(current_user, project_id)
    _scope_note = ("for this project only" if kb_scope_level == "project" else "as a global entry for all projects")

    contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
    await _reject_zip_bomb(contents)  # VAPT-007: before openpyxl / python-docx inflate it

    # ── Excel / CSV: parse as test cases ──────────────────────────────────
    if ext in (".xlsx", ".xls", ".csv") or entry_type == "test_cases":
        try:
            test_cases, keywords = await asyncio.to_thread(_parse_excel_test_cases, contents, ext, file.filename)
        except Exception as e:
            raise _server_error(422, 'Could not parse the file.')
        kb_id = await asyncio.to_thread(
            kb.save_training_upload, "test_cases", module, file.filename, test_cases, "", keywords,
            project_id=kb_project_id, scope_level=kb_scope_level,
        )
        from core.audit import audit_log, AuditEvent
        audit_log(AuditEvent.KB_CREATE, user_id=current_user.get("id", 0), resource_id=kb_id,
                  project_id=kb_project_id or "",
                  metadata={"entry_type": "test_cases", "filename": file.filename, "scope_level": kb_scope_level})
        return JSONResponse({
            "kb_id": kb_id,
            "message": f"Imported {len(test_cases)} test cases into Knowledge Base {_scope_note}.",
            "test_case_count": len(test_cases),
            "project_id": kb_project_id,
            "scope_level": kb_scope_level,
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
            raise _server_error(422, 'Could not parse the document.')

        # Extract keywords from text
        keywords = list({w.lower() for w in process_text.split() if len(w) > 5})[:30]
        kb_id = await asyncio.to_thread(
            kb.save_training_upload, "business_process", module, file.filename, [], process_text, keywords,
            project_id=kb_project_id, scope_level=kb_scope_level,
        )
        from core.audit import audit_log, AuditEvent
        audit_log(AuditEvent.KB_CREATE, user_id=current_user.get("id", 0), resource_id=kb_id,
                  project_id=kb_project_id or "",
                  metadata={"entry_type": "business_process", "filename": file.filename, "scope_level": kb_scope_level})
        return JSONResponse({
            "kb_id": kb_id,
            "message": f"Business process document added to Knowledge Base {_scope_note} ({len(process_text)} chars).",
            "project_id": kb_project_id,
            "scope_level": kb_scope_level,
        })

    raise HTTPException(status_code=422, detail=f"Unsupported file type '{ext}' for entry type '{entry_type}'.")


@app.post("/api/kb/smart-ingest")
async def kb_smart_ingest(
    file: UploadFile = File(...),
    module: str = Form(default=""),
    oracle_release: str = Form(default=""),
    project_id: Optional[str] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    """
    AI-powered document ingestion. Accepts PDF, DOCX, XLSX, CSV, TXT.
    Uses LLM to extract test cases, best practices, navigator paths, and module context.
    Stores the result in knowledge_base/training/ as a smart_upload entry.
    """
    SUPPORTED_EXT = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".csv", ".txt"}
    ext = Path(file.filename).suffix.lower()
    if ext not in SUPPORTED_EXT:
        raise HTTPException(status_code=422, detail=f"Unsupported file type '{ext}'. Use: {', '.join(sorted(SUPPORTED_EXT))}")
    # SEC-082: scope decided and authorized before any LLM spend.
    kb_project_id, kb_scope_level = await _resolve_kb_upload_scope(current_user, project_id)

    contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
    await _reject_zip_bomb(contents)  # VAPT-007
    suffix = ext if ext else ".tmp"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(contents)
            tmp_path = tmp.name

        from agent.document_memory_agent import DocumentMemoryAgent

        # Resolve provider + key from settings (same as test_generator)
        from core.enterprise_provider import get_enterprise_providers
        providers = get_enterprise_providers()
        provider = providers[0]["provider"] if providers else "anthropic"
        api_key = ""
        if provider == "anthropic":
            api_key = settings.anthropic_api_key or ""
        elif provider == "groq":
            api_key = settings.groq_api_key or ""
        elif provider == "openai":
            api_key = settings.openai_api_key or ""

        agent = DocumentMemoryAgent()
        analysis = await asyncio.to_thread(
            agent.analyze_document,
            tmp_path,
            module_hint=module,
            provider=provider,
            api_key=api_key,
        )
    except Exception as e:
        logger.exception("smart-ingest failed for %s", file.filename)
        raise _server_error(500, 'Document analysis failed.')
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    if not analysis.get("success"):
        raise HTTPException(status_code=422, detail=analysis.get("error", "Extraction failed"))

    # Override release if user supplied one
    if oracle_release:
        analysis["oracle_release"] = oracle_release
    analysis["filename"] = file.filename

    kb_id = await asyncio.to_thread(kb.save_smart_upload, analysis,
                                    project_id=kb_project_id, scope_level=kb_scope_level)

    tc_count = analysis.get("test_case_count", 0)
    bp_count = len(analysis.get("best_practices", []))
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.KB_SMART_INGEST, user_id=current_user.get("id", 0), resource_id=kb_id,
              project_id=kb_project_id or "",
              metadata={"filename": file.filename, "test_case_count": tc_count, "best_practices_count": bp_count,
                        "scope_level": kb_scope_level})
    return JSONResponse({
        "kb_id": kb_id,
        "message": f"AI extracted {tc_count} test case(s) and {bp_count} best practice(s) from '{file.filename}'.",
        "module": analysis.get("module"),
        "oracle_release": analysis.get("oracle_release"),
        "document_type": analysis.get("document_type"),
        "test_case_count": tc_count,
        "best_practices_count": bp_count,
        "navigator_paths": analysis.get("navigator_paths", [])[:5],
        "chars_extracted": analysis.get("chars_extracted", 0),
        "project_id": kb_project_id,
        "scope_level": kb_scope_level,
    })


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
        ("• Test Type — Positive / Validation / Boundary / Security", False, "000000", 9),
        ("• Priority — P1 / P2 / P3", False, "000000", 9),
        ("• Navigation Path — full Oracle path e.g. Navigator > Procurement > Purchase Orders > Create Order", False, "000000", 9),
        ("• Action — granular UI action e.g. 'Click the Supplier field and enter ACME Supplies Corp'", False, "000000", 9),
        ("• Test Data — specific values e.g. 'Supplier: ACME Supplies Corp | Quantity: 5 | Unit Price: 1200.00'", False, "000000", 9),
        ("• Expected Result — exact Oracle screen/message/status e.g. 'Order PO-2026-00123 saved. Status: Open'", False, "000000", 9),
        ("", False, "000000", 9),
        ("TIPS FOR BEST AI TRAINING", True, "1E3C78", 11),
        ("• Include at least 5-10 test cases per module for meaningful improvement", False, "000000", 9),
        ("• Mix Positive, Validation, and Boundary test types", False, "000000", 9),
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
    harden_workbook(wb)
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
BATCH_MAX_UNCOMPRESSED_MB = 1000   # total extracted size cap (zip-bomb guard)


def _assert_batch_owner(batch: "BatchJob", current_user: dict) -> None:
    """Batch status/download were readable by ANY logged-in user who knew a
    batch id; they now follow the same owner rule as single jobs."""
    if batch.params.get("user_id") != current_user["id"]:
        raise HTTPException(status_code=403, detail="Access denied: this batch belongs to another user.")

@app.post("/batch/upload", dependencies=[_REQUIRE_CREATE_JOB])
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
    if not file.filename.lower().endswith((".zip", ".apk")):
        raise HTTPException(status_code=422, detail="Only .zip or .apk files are accepted for batch upload.")
    if not api_key or not api_key.strip():
        raise HTTPException(status_code=422, detail="API key is required.")
    if provider.lower() not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"Provider must be one of: {', '.join(ALLOWED_PROVIDERS)}.")

    contents = await _read_upload_limited(file, BATCH_MAX_SIZE_MB)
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
    # Everything NOT processed is reported back to the user, with the reason —
    # files over the cap used to be dropped with only a server-log line.
    skipped: list = []
    if len(members) > BATCH_MAX_FILES:
        skipped.extend(f"{Path(m).name}: over the {BATCH_MAX_FILES}-file batch limit" for m in members[BATCH_MAX_FILES:])
        members = members[:BATCH_MAX_FILES]
        logger.warning(f"Batch ZIP truncated to {BATCH_MAX_FILES} files.")

    # Extract to disk (streaming) — avoids loading all files into RAM at once.
    # Zip-bomb guard: a few hundred KB of ZIP can declare (and, via forged
    # headers, deliver) gigabytes, so both the declared AND the actually-written
    # size are capped per file and in total.
    max_member_bytes = int(MAX_FILE_SIZE_MB * 1024 * 1024)
    budget = int(BATCH_MAX_UNCOMPRESSED_MB * 1024 * 1024)
    file_entries = []
    for member_name in members:
        filename = Path(member_name).name
        dest_path = None
        try:
            info = zf.getinfo(member_name)
            if info.file_size > max_member_bytes:
                skipped.append(f"{filename}: larger than the {MAX_FILE_SIZE_MB} MB per-file limit")
                continue
            if info.file_size > budget:
                skipped.append(f"{filename}: the batch would exceed {BATCH_MAX_UNCOMPRESSED_MB} MB in total")
                continue
            budget -= info.file_size
            safe_name = f"{uuid.uuid4()}_{filename}"
            dest_path = str(UPLOAD_DIR / safe_name)
            written = 0
            with zf.open(member_name) as src, open(dest_path, "wb") as dst:
                while chunk := src.read(65536):
                    written += len(chunk)
                    if written > max_member_bytes:
                        raise ValueError("expands beyond the per-file size limit")
                    dst.write(chunk)
            # Reject an unreadable document (scan, password-protected, legacy
            # .doc/.xls, nested ZIP) up front instead of creating a sub-job that fails.
            with open(dest_path, "rb") as head_fh:
                try:
                    _validate_upload(filename, head_fh.read(2048))
                except DocumentParseError as exc:
                    _cleanup_file(dest_path)
                    skipped.append(f"{filename}: {exc}")
                    continue
            # VAPT-007: a .docx/.xlsx inside the batch ZIP is itself a ZIP — the
            # outer caps above bound its compressed bytes, not what openpyxl /
            # python-docx would inflate it to, so check its own central directory.
            try:
                from core.security_utils import UnsafeUploadError, check_zip_bomb_file
                check_zip_bomb_file(dest_path)
            except UnsafeUploadError as exc:
                _cleanup_file(dest_path)
                skipped.append(f"{filename}: {exc}")
                continue
            # G2-13: the head-only validate_upload() call above scanned only the
            # first 2KB for content, same reason the zip-bomb check above needs
            # its own full-file pass — scan the whole member now that it's on disk.
            try:
                from core.upload_scan import UnsafeUploadContentError, scan_upload_file
                scan_upload_file(dest_path, filename=filename)
            except UnsafeUploadContentError as exc:
                _cleanup_file(dest_path)
                skipped.append(f"{filename}: {exc}")
                continue
            file_entries.append((filename, dest_path))
        except Exception as e:
            logger.warning(f"Could not extract {member_name} from ZIP: {e}")
            if dest_path:
                _cleanup_file(dest_path)
            skipped.append(f"{filename}: could not be extracted from the ZIP")
    zf.close()
    del contents  # Release the in-memory ZIP bytes

    if not file_entries:
        raise HTTPException(
            status_code=422,
            detail="No readable documents could be taken from this ZIP. " + " ".join(skipped[:5]) if skipped
            else "Could not read any files from ZIP.",
        )

    batch_id = str(uuid.uuid4())
    params = {
        "doc_type": doc_type,
        "oracle_release": oracle_release,
        "module": module,
        "provider": provider.lower(),
        "api_key": api_key.strip(),
        "model": model.strip() or None,
        "notify_webhook": _clean_webhook(notify_webhook),
        "user_id": current_user["id"],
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
            "skipped": skipped,
            "status": "processing",
            "message": f"Batch started. Processing {len(file_entries)} files."
                       + (f" {len(skipped)} file(s) in the ZIP were skipped: {'; '.join(skipped[:3])}"
                          + (" …" if len(skipped) > 3 else "") if skipped else ""),
        }
    )


@app.get("/batch/status/{batch_id}")
async def get_batch_status(batch_id: str, current_user: dict = Depends(get_current_user)):
    batch = BATCH_JOB_STORE.get(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
    _assert_batch_owner(batch, current_user)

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
    _assert_batch_owner(batch, current_user)
    if batch.status not in ("complete", "partial"):
        raise HTTPException(status_code=400, detail=f"Batch not complete yet (status: {batch.status}).")
    if not batch.output_zip_path or not os.path.exists(batch.output_zip_path):
        raise HTTPException(status_code=404, detail="Batch ZIP not found. It may have expired.")
    filename = Path(batch.output_zip_path).name
    return FileResponse(
        path=batch.output_zip_path,
        media_type="application/zip",
        filename=filename,
        headers={"Content-Disposition": _content_disposition(filename)},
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

    from core.url_safety import validate_outbound_url, UnsafeURLError

    # Same ownership check as /download (it was missing here, so any user
    # could export any other user's job by id), and the Jira URL must be a
    # public host so this route can't be used to reach internal services.
    artifact = await _authorize_job_artifact_read(job_id, current_user)
    if artifact["status"] != JobStatus.COMPLETE:
        raise HTTPException(status_code=400, detail=f"Job is not complete (status: {artifact['status']}).")
    output_path = artifact["output_json_path"]
    if not output_path or not os.path.exists(output_path):
        raise HTTPException(status_code=404, detail="Job output not found or expired.")
    try:
        await asyncio.to_thread(validate_outbound_url, body.jira_url, label="Jira URL")
    except UnsafeURLError as e:
        raise HTTPException(status_code=400, detail=str(e))

    with open(output_path, "r", encoding="utf-8") as f:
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
    except ValueError as e:  # our own config-validation messages
        return JSONResponse({"success": False, "error": str(e)})
    except Exception:
        logger.exception("OCI connection test failed")
        return JSONResponse({"success": False, "error": "Could not create an OCI client with this configuration."})


# ─── Per-Client Test Data Catalog ─────────────────────────────────────────────
# Lets a project define real reference values (actual suppliers, BUs, employee
# IDs, item numbers) so generation uses them instead of inventing generic
# placeholders like "ABC Corp". Stored per client_name, auto-loaded by
# build_client_config() wherever test generation already resolves a project config.

async def _catalog_access_allowed(current_user: dict, client_name: str) -> bool:
    """VAPT-009: who may read/write/delete (or have a job load) the test-data
    catalog for a free-text client_name.

    The catalog is keyed by client_name alone, and any user may create a
    project carrying any client_name, so "has a visible project with that
    client_name" (the 2026-11-05 rule) let a stranger in by creating a
    same-named project. The catalog is now bound to the user who first created
    it and that user's organization (sidecar ownership record,
    core/project_config.py::get_test_data_catalog_owner). Allowed:
      (a) privileged users (core/rbac.py::is_privileged_user);
      (b) the catalog's creator;
      (c) a user in the creator's organization who also has a visible project
          with exactly this client_name.
    No ownership record yet: a NEW catalog may be created (and an empty one
    read/deleted) by anyone with a visible project of that client_name, who
    becomes its owner. A legacy catalog file with no ownership record is
    privileged-only until an admin re-saves it (fail closed — the first
    non-privileged writer must not be able to claim it)."""
    from core.project_config import get_test_data_catalog_owner, test_data_catalog_exists
    if is_privileged_user(current_user):
        return True
    client_name = (client_name or "").strip()
    if not client_name:
        return False
    owner = get_test_data_catalog_owner(client_name)
    if owner is not None:
        if owner.get("creator_user_id") is not None and owner.get("creator_user_id") == current_user.get("id"):
            return True
        org_id = owner.get("org_id")
        if org_id is None or org_id != current_user.get("org_id"):
            return False
    elif test_data_catalog_exists(client_name):
        return False
    projects = await _db.get_visible_projects(current_user)
    return any((p.get("client_name") or "").strip() == client_name for p in projects)


async def _require_client_name_access(current_user: dict, client_name: str) -> None:
    if not await _catalog_access_allowed(current_user, client_name):
        raise HTTPException(status_code=404, detail="No accessible project found for this client_name.")


@app.get("/api/project-config/test-data-catalog")
async def get_test_data_catalog(client_name: str, current_user: dict = Depends(get_current_user)):
    from core.project_config import load_test_data_catalog
    if not client_name.strip():
        raise HTTPException(422, "client_name is required")
    await _require_client_name_access(current_user, client_name.strip())
    return {"client_name": client_name, "catalog": load_test_data_catalog(client_name)}


@app.post("/api/project-config/test-data-catalog")
async def set_test_data_catalog(body: dict, current_user: dict = Depends(get_current_user)):
    """
    body: {"client_name": str, "catalog": {"Supplier": ["Acme Corp", ...], ...}}
    Overwrites any existing catalog for this client_name.
    """
    from core.project_config import save_test_data_catalog
    client_name = (body or {}).get("client_name", "").strip()
    catalog = (body or {}).get("catalog", {})
    if not client_name:
        raise HTTPException(422, "client_name is required")
    if not isinstance(catalog, dict):
        raise HTTPException(422, "catalog must be an object of {field_name: [values]}")
    await _require_client_name_access(current_user, client_name)
    try:
        # First creation records the owner (VAPT-009); later saves keep it.
        save_test_data_catalog(client_name, catalog, owner={
            "creator_user_id": current_user.get("id"), "org_id": current_user.get("org_id")})
    except Exception as e:
        raise _server_error(400, 'Could not save the test data catalog.')
    return {"success": True, "client_name": client_name,
            "fields_saved": len({k: v for k, v in catalog.items() if v})}


@app.delete("/api/project-config/test-data-catalog")
async def remove_test_data_catalog(client_name: str, current_user: dict = Depends(get_current_user)):
    from core.project_config import delete_test_data_catalog
    if not client_name.strip():
        raise HTTPException(422, "client_name is required")
    await _require_client_name_access(current_user, client_name.strip())
    deleted = delete_test_data_catalog(client_name)
    return {"success": True, "deleted": deleted}


# ─── Config Workbook Review ───────────────────────────────────────────────────

def _build_config_diff_section(version_diff: dict, test_impact: dict) -> str:
    """Markdown section appended to the config review report when a previous
    workbook version was supplied — what changed, and which test scripts it puts at risk."""
    lines = [
        "\n\n## Version Comparison — Changes Since Last Sign-Off\n",
        f"Comparing `{version_diff.get('old_filename','previous')}` -> `{version_diff.get('new_filename','current')}` "
        f"&middot; Overall Risk: **{version_diff.get('overall_risk','LOW')}**\n",
        f"| Added | Removed | Modified | Total |\n|---|---|---|---|\n"
        f"| {version_diff.get('added_count',0)} | {version_diff.get('removed_count',0)} | "
        f"{version_diff.get('modified_count',0)} | {version_diff.get('total_changes',0)} |\n",
    ]
    if version_diff.get("removed"):
        lines.append("\n**Removed config items (CRITICAL — may break existing test scripts):**\n")
        for i in version_diff["removed"][:10]:
            lines.append(f"- `{i.get('parameter')}` (Sheet: {i.get('sheet')}) — was `{i.get('old_value')}`\n")
    if version_diff.get("modified"):
        lines.append("\n**Modified config items:**\n")
        for i in version_diff["modified"][:10]:
            lines.append(f"- `{i.get('parameter')}` (Sheet: {i.get('sheet')}): "
                        f"`{i.get('old_value')}` -> `{i.get('new_value')}`\n")
    if version_diff.get("added"):
        lines.append("\n**New config items:**\n")
        for i in version_diff["added"][:10]:
            lines.append(f"- `{i.get('parameter')}` (Sheet: {i.get('sheet')}) = `{i.get('new_value')}`\n")

    if test_impact:
        lines.append(f"\n### Test Script Impact\n")
        lines.append(f"- **Must retest:** {test_impact.get('must_retest_count',0)} script(s)\n")
        lines.append(f"- **Should review:** {test_impact.get('should_review_count',0)} script(s)\n")
        lines.append(f"- **Low impact:** {test_impact.get('low_impact_count',0)} script(s)\n")
        if test_impact.get("must_retest"):
            lines.append("\n**Must retest (high-risk / removed):**\n")
            for i in test_impact["must_retest"][:10]:
                areas = ", ".join(i.get("affected_test_areas", []))
                lines.append(f"- `{i.get('config_parameter')}` — {i.get('test_action')} (areas: {areas})\n")
        if test_impact.get("recommendations"):
            lines.append("\n**Recommendations:**\n")
            for r in test_impact["recommendations"]:
                lines.append(f"- {r}\n")
    return "".join(lines)


@app.post("/api/review-config", dependencies=[_REQUIRE_CREATE_JOB])
async def review_config_workbook(
    file: UploadFile = File(...),
    previous_file: Optional[UploadFile] = File(None),
    module: str = Form(default=""),
    oracle_release: str = Form(default=CURRENT_RELEASE),
    release_notes: str = Form(default=""),
    generate_tests: str = Form(default="true"),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    """
    Parse and review an Oracle Fusion config workbook.
    Returns completeness score, validation issues, impact analysis, and optionally
    generated test cases — all synchronously (no job queue needed).

    If previous_file is supplied (an earlier signed-off version of the same
    workbook), also runs ConfigDiffEngine: what changed since last sign-off,
    and which existing test scripts that change puts at risk.

    Optional project_id links this review to a project's Release Assurance cycle —
    persists a compact summary via project_config.save_presentation_config (same
    merge-on-write pattern as latest_release_assessment_job_id), not a job_history
    row, since this route is synchronous/stateless by design.
    """
    ext = Path(file.filename).suffix.lower()
    if ext not in (".xlsx", ".xls", ".xlsm"):
        raise HTTPException(422, "Config Review requires an Excel file (.xlsx, .xls, or .xlsm).")

    # A review may only be linked to a project the caller can see. This used to be
    # checked only for the full-result save further down, AFTER the compact summary
    # had already been written into the project's Release Assurance record.
    _linked_project = None
    if project_id is not None:
        _linked_project = await _db.get_project_for_user(project_id, current_user)
        if not _linked_project:
            raise HTTPException(404, "Project not found")
        _scope = (_linked_project.get("modules_scope") or [])
        if not module.strip() and len(_scope) == 1:
            module = str(_scope[0])

    # VAPT-025: chunked read that stops at the limit instead of buffering the whole body first.
    contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
    if len(contents) == 0:
        raise HTTPException(422, "File is empty.")
    await _reject_zip_bomb(contents)  # VAPT-007: before openpyxl inflates it

    # Write to temp path so openpyxl can open it
    import tempfile, json as _json_lib
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(contents)
        tmp_path = tmp.name

    prev_tmp_path = None
    if previous_file is not None and previous_file.filename:
        prev_ext = Path(previous_file.filename).suffix.lower()
        if prev_ext in (".xlsx", ".xls", ".xlsm"):
            prev_contents = await _read_upload_limited(previous_file, MAX_FILE_SIZE_MB)
            await _reject_zip_bomb(prev_contents)
            if prev_contents:
                with tempfile.NamedTemporaryFile(delete=False, suffix=prev_ext) as ptmp:
                    ptmp.write(prev_contents)
                    prev_tmp_path = ptmp.name

    try:
        from agent.config_workbook_reviewer import ConfigWorkbookReviewer
        reviewer = ConfigWorkbookReviewer()

        workbook_data = await asyncio.to_thread(reviewer.parse_workbook, tmp_path)
        if not workbook_data.get("success"):
            raise HTTPException(422, workbook_data.get("error", "Failed to parse workbook."))

        # Apply overrides
        if module.strip():
            workbook_data["module_detected"] = module.strip()
        workbook_data["oracle_release"] = oracle_release.strip() or CURRENT_RELEASE
        # Reports and the saved review name the uploaded workbook, not the temp copy it was parsed from.
        workbook_data["filename"] = Path(file.filename).name
        scope_labels: list = []
        if project_id is not None:
            from core.config_review_scope import project_module_labels
            scope_labels = await asyncio.to_thread(project_module_labels, project_id)

        # Validation
        validation = await asyncio.to_thread(reviewer.validate_completeness, workbook_data)

        # Impact analysis — always run; release notes add extra prioritisation
        impact = await asyncio.to_thread(
            reviewer.analyze_release_impact, workbook_data, release_notes.strip()
        )
        impact["oracle_release"] = workbook_data["oracle_release"]
        if scope_labels:
            from core.config_review_scope import scope_impact
            impact = scope_impact(impact, scope_labels)

        # Test case generation
        test_cases = []
        if generate_tests.lower() in ("true", "1", "yes"):
            test_cases = await asyncio.to_thread(reviewer.generate_config_test_cases, workbook_data)

        # Version diff — only when a previous workbook was supplied
        version_diff, test_impact = None, None
        if prev_tmp_path:
            try:
                prev_data = await asyncio.to_thread(reviewer.parse_workbook, prev_tmp_path)
                if prev_data.get("success"):
                    from agent.config_diff_engine import ConfigDiffEngine
                    diff_engine = ConfigDiffEngine()
                    version_diff = await asyncio.to_thread(
                        diff_engine.diff_workbook_versions, prev_data, workbook_data
                    )
                    test_impact = await asyncio.to_thread(
                        diff_engine.identify_test_script_impact, version_diff
                    )
                else:
                    logger.warning("[ConfigReview] Previous workbook failed to parse: %s",
                                   prev_data.get("error"))
            except Exception as ex:
                logger.warning("[ConfigReview] Version diff skipped: %s", ex)

        # Build markdown report
        report = await asyncio.to_thread(
            reviewer.build_config_report, workbook_data, validation, impact
        )
        if version_diff:
            report += await asyncio.to_thread(
                _build_config_diff_section, version_diff, test_impact
            )

        # What's New in this release (features + AI capabilities) — reuses the
        # existing release_whats_new.py catalog (data/release_features/{release}.json
        # + KNOWN_AI_AGENTS_BY_RELEASE), never a fresh LLM call. Whole-release
        # scope, not filtered to this workbook's module, since a config change
        # in one area can be affected by mandatory features anywhere. Computed
        # before the Excel build so that output can include the same sheet.
        release_whats_new = None
        try:
            from core.release_whats_new import get_release_catalog
            release_whats_new = await asyncio.to_thread(
                get_release_catalog, workbook_data["oracle_release"]
            )
            if scope_labels:
                from core.config_review_scope import scope_release_catalog
                _change_ids: set = set()
                try:
                    from core.project_config import load_presentation_config
                    _jid = load_presentation_config(project_id).get("latest_release_assessment_job_id")
                    _jrow = await _db.get_job_by_id(_jid) if _jid else None
                    if _jrow and _jrow.get("output_json_path") and os.path.exists(_jrow["output_json_path"]):
                        with open(_jrow["output_json_path"]) as _jf:
                            _ia = json.load(_jf).get("analysis", {})
                        _change_ids = {c for m in _ia.get("impacted_modules", []) for c in (m.get("change_ids") or [])}
                except Exception as _ia_err:
                    logger.warning("[ConfigReview] impact change ids unavailable: %s", _ia_err)
                release_whats_new = scope_release_catalog(release_whats_new, scope_labels, _change_ids)
        except Exception as _rwn_err:
            logger.warning("[ConfigReview] Release What's New lookup skipped: %s", _rwn_err)

        # Build Excel + Word output files
        import traceback as _tb
        excel_path, word_path = None, None
        excel_error, word_error = None, None
        try:
            excel_path = await asyncio.to_thread(
                build_config_excel, workbook_data, validation, test_cases, impact, str(OUTPUT_DIR),
                release_whats_new,
            )
        except Exception as ex:
            excel_error = "The Excel report could not be generated. The review results above are still valid."
            logger.error("[ConfigReview] Excel build failed: %s\n%s", ex, _tb.format_exc())
        try:
            word_path = await asyncio.to_thread(
                build_config_word, workbook_data, validation, test_cases, impact, str(OUTPUT_DIR)
            )
        except Exception as ex:
            word_error = "The Word report could not be generated. The review results above are still valid."
            logger.error("[ConfigReview] Word build failed: %s\n%s", ex, _tb.format_exc())

        logger.info(
            "[ConfigReview] user=%s file=%s module=%s score=%d tcs=%d excel=%s word=%s",
            current_user.get("id"), file.filename,
            workbook_data.get("module_detected"), validation.get("completeness_score", 0),
            len(test_cases), Path(excel_path).name if excel_path else None,
            Path(word_path).name if word_path else None,
        )

        if project_id is not None:
            try:
                from core.project_config import save_presentation_config
                await asyncio.to_thread(save_presentation_config, project_id, {
                    "latest_config_review": {
                        "completeness_score": validation.get("completeness_score"),
                        "missing_fields_count": len(validation.get("missing_mandatory_fields", [])),
                        "high_risk_tbd_count": len(validation.get("high_risk_tbd_items", [])),
                        "overall_risk": (impact.get("overall_risk") or impact.get("overall_risk_level", "")).title(),
                        "module": workbook_data.get("module_detected"),
                        "oracle_release": workbook_data.get("oracle_release"),
                        "filename": file.filename,
                        "reviewed_at": time.time(),
                    }
                })
            except Exception as _link_err:
                logger.warning("[ConfigReview] Release-assurance linkage skipped: %s", _link_err)

        # Record who generated each output so /api/config-download can refuse
        # anyone else (the filenames are predictable: module + timestamp).
        for _out in (excel_path, word_path):
            if _out:
                try:
                    Path(str(_out) + ".owner").write_text(str(current_user["id"]))
                except OSError as _own_err:
                    logger.warning("[ConfigReview] could not record output owner: %s", _own_err)

        payload = {
            "success": True,
            "filename": file.filename,
            "module": workbook_data.get("module_detected", "General"),
            "oracle_release": workbook_data.get("oracle_release", CURRENT_RELEASE),
            "is_config_workbook": workbook_data.get("is_config_workbook", False),
            "config_items_count": workbook_data.get("config_items_count", 0),
            "sheet_names": workbook_data.get("sheet_names", []),
            "validation": validation,
            "impact": impact,
            "test_cases": test_cases,
            "test_cases_count": len(test_cases),
            "report": report,
            "excel_file": Path(excel_path).name if excel_path else None,
            "word_file": Path(word_path).name if word_path else None,
            "excel_error": excel_error,
            "word_error": word_error,
            "version_diff": version_diff,
            "test_impact": test_impact,
            "release_whats_new": release_whats_new,
        }
        if project_id is not None:
            # Release Assurance's Config book tile reopens this exact review
            # (its high-risk decisions included), so the full result is kept,
            # not just the compact summary above.
            try:
                if not await _db.get_project_for_user(project_id, current_user):
                    raise PermissionError(f"project {project_id} not visible to this user")
                await asyncio.to_thread(
                    _save_config_workbook_review, project_id,
                    {**payload, "reviewed_at": time.time()},
                )
            except Exception as _save_err:
                logger.warning("[ConfigReview] Full review not saved: %s", _save_err)
        return JSONResponse(payload)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("[ConfigReview] Error: %s", e, exc_info=True)
        raise _server_error(500, 'Configuration review failed.')
    finally:
        _cleanup_file(tmp_path)
        if prev_tmp_path:
            _cleanup_file(prev_tmp_path)


_CONFIG_WORKBOOK_REVIEW_DIR = OUTPUT_DIR / "config_workbook_reviews"


def _config_workbook_review_path(project_id: int) -> Path:
    return _CONFIG_WORKBOOK_REVIEW_DIR / f"project_{int(project_id)}_latest.json"


def _save_config_workbook_review(project_id: int, payload: dict) -> None:
    path = _config_workbook_review_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, default=str))
    tmp.replace(path)


@app.get("/api/copilot/projects/{project_id}/config-workbook-review/latest")
async def config_workbook_review_latest(project_id: int, current_user: dict = Depends(get_current_user)):
    """The last config workbook review run against this project, in full — the
    same payload /api/review-config returned. 404 when none has been saved."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Not found")
    path = _config_workbook_review_path(project_id)
    if not path.exists():
        raise HTTPException(404, "No saved workbook review for this project")
    try:
        return JSONResponse(json.loads(path.read_text()))
    except (OSError, ValueError) as exc:
        logger.error("Saved workbook review for project %s could not be read: %s", project_id, exc)
        raise HTTPException(500, "The saved workbook review could not be read.")


@app.get("/api/config-download")
async def config_download(filename: str, current_user: dict = Depends(get_current_user)):
    """Download a generated config review output file (Excel or Word)."""
    # Sanitise: only allow basenames that live in OUTPUT_DIR, and only
    # Configuration Review outputs — every other generated file has its own
    # owner-checked download route (/download/{job_id}).
    safe_name = Path(filename).name
    file_path = OUTPUT_DIR / safe_name
    if not safe_name.startswith("ConfigReview_") or not file_path.exists():
        raise HTTPException(404, "File not found or has expired.")
    # Only the user who generated it (recorded in a .owner sidecar by
    # /api/review-config) or an admin may download it. Files from before the
    # sidecar existed have no owner on record, so only admins can fetch them.
    owner_file = Path(str(file_path) + ".owner")
    owner = owner_file.read_text().strip() if owner_file.exists() else ""
    if owner != str(current_user["id"]) and not is_privileged_user(current_user):
        raise HTTPException(404, "File not found or has expired.")

    suffix = file_path.suffix.lower()
    if suffix == ".xlsx":
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif suffix in (".docx", ".doc"):
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        raise HTTPException(400, "Unsupported file type.")

    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        filename=safe_name,
        headers={"Content-Disposition": _content_disposition(safe_name)},
    )


# ─── Scenario Builder ─────────────────────────────────────────────────────────

def _build_scenario_context(params: dict) -> str:
    parts = ["=== TEST SCENARIO DEFINITION ==="]
    if params.get("objective", "").strip():
        parts.append(f"Test Case Objective: {params['objective']}")
    hierarchy = []
    for level, label in [("l0", "L0"), ("l1", "L1"), ("l2", "L2"), ("l3", "L3")]:
        val = params.get(level, "").strip()
        if val:
            hierarchy.append(f"  {label}: {val}")
    if hierarchy:
        parts.append("Process Hierarchy:\n" + "\n".join(hierarchy))
    if params.get("user_role", "").strip():
        parts.append(f"User Role: {params['user_role']}")
    if params.get("module", "").strip():
        parts.append(f"Module: {params['module']}")
    if params.get("oracle_release", "").strip():
        parts.append(f"Oracle Release: {params['oracle_release']}")
    if params.get("expected_result", "").strip():
        parts.append(f"Expected Result: {params['expected_result']}")
    if params.get("test_steps", "").strip():
        parts.append(f"Test Steps (user-provided hints):\n{params['test_steps']}")
    return "\n\n".join(parts)


async def run_scenario_job(job_id: str, params: dict, user_id: int = 0):
    job = JOB_STORE[job_id]
    start_time = time.time()
    try:
        _update_job(job, JobStatus.ANALYZING, 15, "Connecting to AI provider...")
        provider, api_key, model = _resolve_ai_config(params)
        job.params = _safe_params(params)
        client = await asyncio.to_thread(create_ai_client, provider, api_key)
        module = params.get("module", "").strip() or "Oracle Fusion"
        oracle_release = params.get("oracle_release", "").strip() or CURRENT_RELEASE
        scenario_context = _build_scenario_context(params)
        # Expand scenario into multiple FRs so the AI generates diverse, specific test cases.
        # A single FR-001 = 5 near-identical variations; 3-5 FRs = rich, varied coverage.
        objective   = params.get("objective", "").strip()
        expected    = params.get("expected_result", "").strip()
        user_steps  = params.get("test_steps", "").strip()
        l1_val      = params.get("l1", "").strip()
        l2_val      = params.get("l2", "").strip()
        l3_val      = params.get("l3", "").strip()

        _scenario_frs = []
        if objective:
            _scenario_frs.append({"id": "FR-001", "process_id": "BP-001",
                "description": f"Happy path: {objective}",
                "acceptance_criteria": expected or f"{module} transaction completes successfully",
                "test_types_needed": ["Positive"]})
        if expected:
            _scenario_frs.append({"id": "FR-002", "process_id": "BP-001",
                "description": f"Data validation and mandatory field enforcement for: {objective or module}",
                "acceptance_criteria": "System enforces mandatory fields, rejects invalid values with specific Oracle error messages",
                "test_types_needed": ["Validation"]})
        if l2_val or l3_val:
            _scenario_frs.append({"id": "FR-003", "process_id": "BP-001",
                "description": f"Business rule and approval workflow validation for {l2_val or l3_val or module}",
                "acceptance_criteria": "Approval routing correct, business rules enforced, status transitions verified",
                "test_types_needed": ["Positive", "Validation"]})
        if user_steps:
            _scenario_frs.append({"id": "FR-004", "process_id": "BP-001",
                "description": f"User-specified test scope: {user_steps[:200]}",
                "acceptance_criteria": expected or "Steps execute as specified",
                "test_types_needed": ["Positive", "Validation"]})
        # Always ensure at least one FR
        if not _scenario_frs:
            _scenario_frs.append({"id": "FR-001", "process_id": "BP-001",
                "description": f"{module} core functionality verification",
                "acceptance_criteria": "Transaction completes and data is persisted correctly",
                "test_types_needed": ["Positive", "Validation"]})

        requirements = {
            "module": module, "release": oracle_release,
            "process_name": l1_val or l2_val or module,
            "functional_requirements": _scenario_frs,
            "business_processes": [{"id": "BP-001", "name": l2_val or l1_val or objective or module,
                "description": objective or f"{module} test scenario",
                "roles": [params.get("user_role", "Functional User")],
                "navigation_path": f"Navigator > {module}",
                "workflow_steps": user_steps.split("\n") if user_steps else [],
                "complexity": "Medium", "priority": "P1"}],
            "_raw_text": scenario_context,
            "_doc_sections": [], "source": "scenario_builder",
        }
        _update_job(job, JobStatus.ANALYZING, 35, "Analyzing scenario...")
        kb_examples = []
        similar_tcs = []
        try:
            kb_examples = await asyncio.to_thread(kb.retrieve_test_examples, module, oracle_release, "FDD",
                                                  caller_project_id=params.get("project_id"))
            sc_query = f"{params.get('objective','')} {params.get('expected_result','')} {params.get('l1','')} {params.get('l2','')}"
            if sc_query.strip():
                similar_tcs = await asyncio.to_thread(
                    kb.retrieve_relevant_test_cases, sc_query, module, 8,
                    caller_project_id=params.get("project_id"),
                )
                if similar_tcs:
                    logger.info(f"[Job {job_id[:8]}] Found {len(similar_tcs)} similar TCs for scenario")
        except Exception as _kb_err:
            logger.warning(f"KB retrieval skipped: {_kb_err}")
        from core.project_config import build_client_config
        project_cfg = build_client_config(client_name="", module=module, context_block=scenario_context)
        _update_job(job, JobStatus.GENERATING, 55, "Generating test cases from scenario...")

        # ── KB-first: load pre-validated steps for this module ─────────────────
        import json as _json_sc
        from pathlib import Path as _Path_sc
        _sc_steps_dir = _Path_sc(__file__).parent / "knowledge_base" / "test_steps"
        from core.knowledge_base import resolve_test_steps_file as _resolve_sc_steps_file
        _sc_steps_file = _resolve_sc_steps_file(module, _sc_steps_dir)
        kb_scenario_tcs = []
        if _sc_steps_file:
            try:
                _sc_steps_data = _json_sc.loads(_sc_steps_file.read_text())
                # Keep only starter-library cases that relate to THIS scenario
                # (core/testgen_support.py). The whole module library — dozens of
                # unrelated "KB_VALIDATED" rows — used to be prepended to the one
                # scenario the user actually asked for.
                _sc_steps_data = relevant_starter_cases(
                    _sc_steps_data, f"{objective} {expected} {user_steps} {l1_val} {l2_val} {l3_val}")
                from datetime import date as _sc_date
                _sc_today = _sc_date.today().strftime("%Y-%m-%d")
                _sc_prefix = (module[:3]).upper()
                for _sc_i, (_sc_name, _sc_info) in enumerate(_sc_steps_data.items()):
                    if not isinstance(_sc_info, dict): continue
                    _sc_raw = _sc_info.get("steps", [])
                    _sc_steps_out = [
                        {"step_no": s.get("step_no", i+1), "action": s.get("action", ""),
                         "navigation_path": s.get("navigation", s.get("navigation_path", "")),
                         "expected_result": s.get("expected_result", "")}
                        if isinstance(s, dict) else {"step_no": i+1, "action": str(s), "expected_result": ""}
                        for i, s in enumerate(_sc_raw)
                    ] if isinstance(_sc_raw, list) else [{"step_no": 1, "action": str(_sc_raw), "expected_result": ""}]
                    _sc_preconds = _sc_info.get("preconditions", [])
                    kb_scenario_tcs.append({
                        "s_no": _sc_i + 1, "tc_id": f"{_sc_prefix}-SC-{_sc_i+1:03d}",
                        "tc_name": _sc_name, "summary": _sc_name,
                        "steps": _sc_steps_out,
                        "preconditions": "; ".join(_sc_preconds) if isinstance(_sc_preconds, list) else str(_sc_preconds),
                        "expected_result": _sc_info.get("expected_final_outcome", ""),
                        "test_data": "\n".join(f"{k}: {v}" for k, v in _sc_info.get("test_data", {}).items()),
                        "module": module, "sub_module": _sc_info.get("sub_module", ""),
                        "test_type": "Positive", "priority": "Medium",
                        "source": "KB", "coverage_status": "KB_VALIDATED",
                        "oracle_release": oracle_release, "status": "Not Executed",
                        "actual_result": "", "pillar": "Functional",
                        "client_specific": "NO", "created_date": _sc_today,
                        "l2_process": module, "tpl_applicable": "YES",
                    })
                if kb_scenario_tcs:
                    logger.info(f"[Job {job_id[:8]}] Scenario KB-first: loaded {len(kb_scenario_tcs)} steps for {module} (matched {_sc_steps_file.stem})")
            except Exception as _sc_kbe:
                logger.warning(f"Scenario KB-first load failed: {_sc_kbe}")

        try:
            test_data = await asyncio.to_thread(
                generate_test_cases, client, provider, model, requirements, params,
                kb_examples=kb_examples, similar_tcs=similar_tcs, project_config=project_cfg
            )
            # Prepend KB TCs to AI-generated ones
            if kb_scenario_tcs:
                test_data.setdefault("test_cases", [])
                test_data["test_cases"] = kb_scenario_tcs + test_data["test_cases"]
        except Exception as _sc_gen_err:
            if kb_scenario_tcs or similar_tcs:
                logger.warning(f"[Job {job_id[:8]}] AI scenario gen failed ({_sc_gen_err}); using KB TCs")
                _fallback_tcs = kb_scenario_tcs or [
                    {"s_no": i+1, "tc_id": f"SC-{i+1:03d}", "tc_name": tc.get("tc_name", ""),
                     "summary": tc.get("summary", ""),
                     "steps": [{"step_no": j+1, "action": s.strip(), "expected_result": ""}
                               for j, s in enumerate((tc.get("steps_text") or "").split("|")) if s.strip()]
                              or tc.get("steps", []),
                     "preconditions": tc.get("preconditions", ""),
                     "expected_result": tc.get("expected_result", ""),
                     "test_data": tc.get("test_data", ""), "module": module,
                     "test_type": "Positive", "priority": "Medium",
                     "source": "KB", "coverage_status": "KB_VALIDATED",
                     "oracle_release": oracle_release, "status": "Not Executed",
                     "actual_result": "", "pillar": "Functional",
                     "client_specific": "NO", "created_date": "",
                     "l2_process": module, "tpl_applicable": "YES",
                    }
                    for i, tc in enumerate(similar_tcs[:20])
                ]
                test_data = {"test_cases": _fallback_tcs, "test_scenarios": [],
                             "generation_stats": {"scenario_kb_fallback": True}}
            else:
                raise

        tc_count = len(test_data.get("test_cases", []))
        sc_count = len(test_data.get("test_scenarios", []))
        if tc_count == 0:
            elapsed = time.time() - start_time
            job.status = JobStatus.FAILED; job.progress = 0; job.error = "no_cases"
            job.message = "0 test cases generated. Please refine the objective or expected result."
            job.completed_at = time.time()
            job.stats = {"elapsed_seconds": round(elapsed, 1), "module": module, "source": "scenario_builder"}
            await _db.upsert_job(job, user_id); return
        _update_job(job, JobStatus.BUILDING, 80, f"Generated {tc_count} test cases. Building output files...")
        elapsed = time.time() - start_time
        excel_path, json_path, word_path = await asyncio.gather(
            asyncio.to_thread(build_excel, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_json, requirements, test_data, params, str(OUTPUT_DIR), elapsed),
            asyncio.to_thread(build_word, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
        )
        job.status = JobStatus.COMPLETE; job.progress = 100
        job.message = f"Complete! {sc_count} scenarios, {tc_count} test cases generated."
        job.completed_at = time.time()
        job.output_excel_path = excel_path; job.output_json_path = json_path; job.output_word_path = word_path
        job.stats = {**test_data.get("generation_stats", {}), "elapsed_seconds": round(elapsed, 1),
                     "detected_module": module, "source": "scenario_builder"}
        # SME review gate: queue new cases for approval; dedup inside
        try:
            rq = await asyncio.to_thread(kb.queue_for_review, requirements, test_data, params, job.stats,
                                          project_id=params.get("project_id"))
            if rq.get("queued"):
                job.stats["review_queued"] = rq["queued"]
                job.stats["duplicates_skipped"] = rq.get("duplicates_skipped", 0)
                logger.info(f"[Job {job_id[:8]}] {rq['queued']} cases queued for SME review "
                            f"({rq.get('duplicates_skipped', 0)} duplicates skipped)")
        except Exception as _kb_err:
            logger.warning(f"Review queue save skipped: {_kb_err}")
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.info(f"[Job {job_id[:8]}] ✅ Scenario gen complete — {tc_count} test cases")
    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e))
        job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(e))}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] ❌ Scenario gen failed: {e}")


async def run_scenario_job_with_fallback(job_id: str, params: dict, user_id: int = 0):
    """Try user's provider first; cascade through enterprise providers on failure."""
    await run_scenario_job(job_id, params, user_id)
    job = JOB_STORE.get(job_id)
    if not job or job.status == JobStatus.COMPLETE:
        return
    providers = get_enterprise_providers()
    if not providers:
        return
    for provider, api_key, model in providers:
        job = JOB_STORE[job_id]
        job.status = JobStatus.QUEUED; job.error = None; job.progress = 0
        job.message = f"Retrying with {provider}..."
        logger.info(f"[Job {job_id[:8]}] Scenario fallback → {provider}")
        fallback_params = {**params, "provider": provider, "api_key": api_key, "model": model}
        await run_scenario_job(job_id, fallback_params, user_id)
        job = JOB_STORE.get(job_id)
        if not job or job.status == JobStatus.COMPLETE:
            return
        logger.warning(f"[Job {job_id[:8]}] {provider} failed ({job.error}), trying next...")
    logger.error(f"[Job {job_id[:8]}] All scenario providers exhausted")


async def run_enterprise_scenario_job(job_id: str, params: dict, user_id: int = 0):
    """Enterprise cascade: exhausts all configured providers."""
    providers = get_enterprise_providers()
    if not providers:
        job = JOB_STORE[job_id]; job.status = JobStatus.FAILED
        job.error = "No enterprise AI provider keys configured."
        job.message = "Enterprise configuration error: no AI provider keys found."
        await _db.upsert_job(job, user_id); return
    for attempt, (provider, api_key, model) in enumerate(providers):
        job = JOB_STORE[job_id]
        if attempt > 0:
            job.status = JobStatus.QUEUED; job.error = None; job.progress = 0
            job.message = "Retrying..."
            logger.info(f"[Enterprise {job_id[:8]}] Trying {attempt+1}/{len(providers)}: {provider}")
        attempt_params = {**params, "provider": provider, "api_key": api_key, "model": model}
        await run_scenario_job(job_id, attempt_params, user_id)
        job = JOB_STORE.get(job_id)
        if not job: return
        if job.status == JobStatus.COMPLETE:
            logger.info(f"[Enterprise {job_id[:8]}] Scenario success with: {provider}"); return
        logger.warning(f"[Enterprise {job_id[:8]}] {provider} failed ({job.error}), trying next...")
    logger.error(f"[Enterprise {job_id[:8]}] All providers exhausted")


# ─── Release-knowledge test generation (no file required) ────────────────────

async def run_generation_from_release_job(job_id: str, params: dict, impact_context: str = "", user_id: int = 0):
    job = JOB_STORE[job_id]; start_time = time.time()
    try:
        _update_job(job, JobStatus.ANALYZING, 15, "Connecting to AI provider...")
        provider, api_key, model = _resolve_ai_config(params)
        job.params = _safe_params(params)
        client = await asyncio.to_thread(create_ai_client, provider, api_key)
        oracle_release = params.get("oracle_release", CURRENT_RELEASE)
        module = params.get("module", "All")
        requirements = {"module": module, "release": oracle_release,
            "functional_requirements": [], "business_processes": [],
            "_raw_text": impact_context, "_doc_sections": [], "source": "release_knowledge"}
        _update_job(job, JobStatus.ANALYZING, 35, f"Analyzing {oracle_release} {module}...")
        kb_examples = []
        similar_tcs = []
        try:
            kb_examples = await asyncio.to_thread(kb.retrieve_test_examples, module, oracle_release, "RELEASE",
                                                  caller_project_id=params.get("project_id"))
            rel_query = f"{module} {oracle_release} {params.get('impact_context','')}"
            if rel_query.strip():
                similar_tcs = await asyncio.to_thread(
                    kb.retrieve_relevant_test_cases, rel_query, module, 8,
                    caller_project_id=params.get("project_id"),
                )
        except Exception as _kb_err:
            logger.warning(f"KB retrieval skipped: {_kb_err}")
        _update_job(job, JobStatus.GENERATING, 55, "Generating test cases from release knowledge...")
        test_data = await asyncio.to_thread(generate_test_cases, client, provider, model, requirements, params, kb_examples=kb_examples, similar_tcs=similar_tcs)
        tc_count = len(test_data.get("test_cases", []))
        sc_count = len(test_data.get("test_scenarios", []))
        if tc_count == 0:
            elapsed = time.time() - start_time
            job.status = JobStatus.FAILED; job.progress = 0; job.error = "no_cases"
            job.message = "0 test cases generated. Try a more specific module or add release notes."
            job.completed_at = time.time()
            job.stats = {"elapsed_seconds": round(elapsed, 1), "oracle_release": oracle_release, "module": module}
            await _db.upsert_job(job, user_id); return
        _update_job(job, JobStatus.BUILDING, 80, f"Generated {tc_count} test cases. Building output files...")
        elapsed = time.time() - start_time
        excel_path, json_path, word_path = await asyncio.gather(
            asyncio.to_thread(build_excel, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
            asyncio.to_thread(build_json, requirements, test_data, params, str(OUTPUT_DIR), elapsed),
            asyncio.to_thread(build_word, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
        )
        job.status = JobStatus.COMPLETE; job.progress = 100
        job.message = f"Complete! {sc_count} scenarios, {tc_count} test cases generated."
        job.completed_at = time.time()
        job.output_excel_path = excel_path; job.output_json_path = json_path; job.output_word_path = word_path
        job.stats = {**test_data.get("generation_stats", {}), "elapsed_seconds": round(elapsed, 1),
                     "oracle_release": oracle_release, "detected_module": module, "source": "release_knowledge"}
        # SME review gate: queue new cases for approval; dedup inside
        try:
            rq = await asyncio.to_thread(kb.queue_for_review, requirements, test_data, params, job.stats,
                                          project_id=params.get("project_id"))
            if rq.get("queued"):
                job.stats["review_queued"] = rq["queued"]
                job.stats["duplicates_skipped"] = rq.get("duplicates_skipped", 0)
                logger.info(f"[Job {job_id[:8]}] {rq['queued']} cases queued for SME review "
                            f"({rq.get('duplicates_skipped', 0)} duplicates skipped)")
        except Exception as _kb_err:
            logger.warning(f"Review queue save skipped: {_kb_err}")
        await _db.upsert_job(job, user_id)
        await _send_notifications(job, params)
        logger.info(f"[Job {job_id[:8]}] ✅ Release-knowledge gen complete — {tc_count} test cases")
    except Exception as e:
        job.status = JobStatus.FAILED
        job.error = _sanitize_error(str(e)); job.progress = 0
        job.message = f"Failed: {_sanitize_error(str(e))}"
        await _db.upsert_job(job, user_id)
        logger.exception(f"[Job {job_id[:8]}] ❌ Failed: {e}")


async def run_enterprise_generation_from_release_job(job_id: str, params: dict, impact_context: str = "", user_id: int = 0):
    providers = get_enterprise_providers()
    if not providers:
        job = JOB_STORE[job_id]; job.status = JobStatus.FAILED
        job.error = "No enterprise AI provider keys configured."
        job.message = "Enterprise configuration error: no AI provider keys found."
        await _db.upsert_job(job, user_id); return
    for attempt, (provider, api_key, model) in enumerate(providers):
        job = JOB_STORE[job_id]
        if attempt > 0:
            job.status = JobStatus.QUEUED; job.error = None; job.progress = 0
            job.message = "Retrying..."
            logger.info(f"[Enterprise {job_id[:8]}] Trying {attempt+1}/{len(providers)}: {provider}")
        attempt_params = {**params, "provider": provider, "api_key": api_key, "model": model, "enterprise_provider": provider}
        await run_generation_from_release_job(job_id, attempt_params, impact_context, user_id)
        job = JOB_STORE.get(job_id)
        if not job: return
        if job.status == JobStatus.COMPLETE:
            logger.info(f"[Enterprise {job_id[:8]}] Release-knowledge gen success with: {provider}"); return
        if job.error == "no_cases": return
        logger.warning(f"[Enterprise {job_id[:8]}] {provider} failed, trying next...")
    logger.error(f"[Enterprise {job_id[:8]}] All providers exhausted")


# ─── Scenario endpoints ────────────────────────────────────────────────────────

@app.post("/scenario/generate", dependencies=[_REQUIRE_CREATE_JOB])
async def scenario_generate(
    background_tasks: BackgroundTasks,
    api_key: str = Form(default=""),
    provider: str = Form(default="anthropic"),
    model: str = Form(default=""),
    module: str = Form(default=""),
    oracle_release: str = Form(default=""),
    l0: str = Form(default=""), l1: str = Form(default=""),
    l2: str = Form(default=""), l3: str = Form(default=""),
    user_role: str = Form(default=""),
    objective: str = Form(...),
    expected_result: str = Form(...),
    test_steps: str = Form(default=""),
    notify_webhook: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")
    api_key = await _resolve_api_key(api_key, provider, current_user["id"])
    if not api_key:
        raise HTTPException(400, "API key is required. Please enter a key or save one in settings.")
    if not objective.strip():
        raise HTTPException(400, "Test case objective is required.")
    if not expected_result.strip():
        raise HTTPException(400, "Expected result is required.")
    job_id = str(uuid.uuid4())
    params = {"api_key": api_key.strip(), "provider": provider, "model": model.strip(),
              "module": module.strip(), "oracle_release": oracle_release.strip(),
              "l0": l0.strip(), "l1": l1.strip(), "l2": l2.strip(), "l3": l3.strip(),
              "user_role": user_role.strip(), "objective": objective.strip(),
              "expected_result": expected_result.strip(), "test_steps": test_steps.strip(),
              "doc_type": "SCENARIO_BUILDER", "notify_webhook": _clean_webhook(notify_webhook),
              "user_id": current_user["id"]}
    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])
    await _db.upsert_job(job, current_user["id"])
    background_tasks.add_task(run_scenario_job_with_fallback, job_id, params, current_user["id"])
    logger.info(f"[Job {job_id[:8]}] SCENARIO started — module={module}, objective={objective[:60]}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued"})


@app.post("/enterprise/scenario/generate", dependencies=[_REQUIRE_CREATE_JOB])
async def enterprise_scenario_generate(
    background_tasks: BackgroundTasks,
    module: str = Form(default=""), oracle_release: str = Form(default=""),
    l0: str = Form(default=""), l1: str = Form(default=""),
    l2: str = Form(default=""), l3: str = Form(default=""),
    user_role: str = Form(default=""),
    objective: str = Form(...), expected_result: str = Form(...),
    test_steps: str = Form(default=""),
    notify_webhook: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")
    if not objective.strip():
        raise HTTPException(400, "Test case objective is required.")
    if not expected_result.strip():
        raise HTTPException(400, "Expected result is required.")
    job_id = str(uuid.uuid4())
    params = {"module": module.strip(), "oracle_release": oracle_release.strip(),
              "l0": l0.strip(), "l1": l1.strip(), "l2": l2.strip(), "l3": l3.strip(),
              "user_role": user_role.strip(), "objective": objective.strip(),
              "expected_result": expected_result.strip(), "test_steps": test_steps.strip(),
              "doc_type": "SCENARIO_BUILDER", "notify_webhook": _clean_webhook(notify_webhook),
              "user_id": current_user["id"], "enterprise": True}
    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])
    await _db.upsert_job(job, current_user["id"])
    background_tasks.add_task(run_enterprise_scenario_job, job_id, params, current_user["id"])
    logger.info(f"[Enterprise {job_id[:8]}] SCENARIO started — module={module}, objective={objective[:60]}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued"})


# ─── Next Gen: release-knowledge test generation endpoints ────────────────────

@app.post("/nextgen/generate-from-release", dependencies=[_REQUIRE_CREATE_JOB])
async def nextgen_generate_from_release(
    background_tasks: BackgroundTasks,
    api_key: str = Form(default=""), provider: str = Form(default="anthropic"),
    model: str = Form(default=""), oracle_release: str = Form(default=CURRENT_RELEASE),
    module: str = Form(default="All"), impact_context: str = Form(default=""),
    notify_webhook: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")
    api_key = await _resolve_api_key(api_key, provider, current_user["id"])
    if not api_key:
        raise HTTPException(400, "API key is required. Please enter a key or save one in settings.")
    job_id = str(uuid.uuid4())
    params = {"api_key": api_key.strip(), "provider": provider, "model": model.strip(),
              "oracle_release": oracle_release, "module": module,
              "doc_type": "RELEASE_KNOWLEDGE", "notify_webhook": _clean_webhook(notify_webhook),
              "user_id": current_user["id"]}
    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])
    await _db.upsert_job(job, current_user["id"])
    background_tasks.add_task(run_generation_from_release_job, job_id, params, impact_context.strip(), current_user["id"])
    logger.info(f"[Job {job_id[:8]}] RELEASE_TC started — release={oracle_release}, module={module}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued"})


@app.post("/enterprise/nextgen/generate-from-release", dependencies=[_REQUIRE_CREATE_JOB])
async def enterprise_nextgen_generate_from_release(
    background_tasks: BackgroundTasks,
    oracle_release: str = Form(default=CURRENT_RELEASE), module: str = Form(default="All"),
    impact_context: str = Form(default=""), notify_webhook: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")
    job_id = str(uuid.uuid4())
    params = {"oracle_release": oracle_release, "module": module,
              "doc_type": "RELEASE_KNOWLEDGE", "notify_webhook": _clean_webhook(notify_webhook),
              "user_id": current_user["id"], "enterprise": True}
    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])
    await _db.upsert_job(job, current_user["id"])
    background_tasks.add_task(run_enterprise_generation_from_release_job, job_id, params, impact_context.strip(), current_user["id"])
    logger.info(f"[Enterprise {job_id[:8]}] RELEASE_TC started — release={oracle_release}, module={module}")
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued"})


# ─── Test Estimation Engine ───────────────────────────────────────────────────

from pydantic import BaseModel as _BaseModel

class _EstimationRequest(_BaseModel):
    selected_scope:      dict
    phases:              list
    coverage:            str  = "full"
    oic_flows:           int  = 0
    fbdi_objects:        int  = 0
    ai_assisted:         bool = True
    team_experience:     str  = "experienced"
    uat_personas:        int  = 5
    sme_availability:    str  = "good"
    uat_cycles:          int  = 1
    manual_script_count: int  = 0


@app.get("/api/estimation/taxonomy")
async def estimation_taxonomy(current_user: dict = Depends(get_current_user)):
    """Return the Oracle Fusion process taxonomy for the estimation module selector."""
    from core.estimation_engine import get_taxonomy_summary
    return JSONResponse(content=await asyncio.to_thread(get_taxonomy_summary))


@app.post("/api/estimation/calculate")
async def estimation_calculate(
    payload: _EstimationRequest,
    current_user: dict = Depends(get_current_user),
):
    """Run the estimation engine and return results as JSON (no job queue — pure calculation)."""
    if not payload.selected_scope:
        raise HTTPException(422, "selected_scope must not be empty.")
    valid_phases = {"sit", "e2e", "uat"}
    bad = [p for p in payload.phases if p not in valid_phases]
    if bad:
        raise HTTPException(422, f"Unknown phases: {bad}. Must be sit, e2e, or uat.")
    from core.estimation_engine import calculate_estimation, EstimationInputError
    try:
        result = await asyncio.to_thread(
            calculate_estimation,
            payload.selected_scope,
            payload.phases,
            payload.coverage,
            payload.oic_flows,
            payload.fbdi_objects,
            payload.ai_assisted,
            payload.team_experience,
            payload.uat_personas,
            payload.sme_availability,
            payload.uat_cycles,
            payload.manual_script_count,
        )
        return JSONResponse(content=result)
    except EstimationInputError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:
        logger.error("[Estimation] Calculation error: %s", exc)
        raise _server_error(500, 'Estimation failed.')


@app.post("/api/estimation/export")
async def estimation_export(
    payload: dict,
    current_user: dict = Depends(get_current_user),
):
    """Generate and return an Excel workbook from a previously calculated estimation result."""
    if not isinstance(payload, dict) or "combined" not in payload:
        raise HTTPException(422, "Invalid estimation result payload.")
    from core.estimation_output_builder import build_estimation_excel
    from core.estimation_engine import recalculate_from_result, EstimationInputError
    try:
        # Re-derive every figure from the recorded inputs rather than trusting
        # the numbers the client posted back.
        payload = await asyncio.to_thread(recalculate_from_result, payload)
    except EstimationInputError as exc:
        raise HTTPException(422, str(exc))
    try:
        out_path = await asyncio.to_thread(build_estimation_excel, payload, str(OUTPUT_DIR))
        filename = Path(out_path).name
        return FileResponse(
            path=out_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=filename,
            headers={"Content-Disposition": _content_disposition(filename)},
        )
    except Exception as exc:
        logger.error("[Estimation] Excel export error: %s", exc)
        raise _server_error(500, 'Export failed.')


# ─── Oracle Fusion Implementation Copilot ─────────────────────────────────────
# Endpoints: projects, chat sessions, messages, RAG query, admin dashboard,
#            knowledge ingestion triggers, client document upload.

# ── Pydantic models ───────────────────────────────────────────────────────────

class CopilotProjectCreate(BaseModel):
    name:          str  = Field(..., min_length=1, max_length=200)
    client_name:   str  = Field(..., min_length=1, max_length=200)
    modules_scope: list[str] = Field(default_factory=list)
    go_live_date:  Optional[str] = Field(None, max_length=20)


class CopilotChatRequest(BaseModel):
    message:    str = Field(..., min_length=1, max_length=10_000)
    role:       str = Field(default="functional_consultant", max_length=50)
    project_id: Optional[int] = None
    session_id: Optional[int] = None   # if None, creates a new session
    # Both optional and None by default: the deployment's configured provider
    # (COPILOT_LLM_PROVIDER / COPILOT_LLM_MODEL, read by query_engine) is the
    # source of truth. Kept on the wire so an older client that still sends
    # them keeps working, but nothing in the portal sends them any more.
    provider:   Optional[str] = Field(default=None, max_length=30)
    model:      Optional[str] = Field(default=None, max_length=80)


class CopilotSessionCreate(BaseModel):
    project_id: Optional[int] = None
    title:      str = Field(default="New Conversation", max_length=200)


class MessageFeedback(BaseModel):
    feedback: str = Field(..., pattern="^(up|down)$")


# ── Helper: verify session belongs to user ────────────────────────────────────

async def _get_session_or_404(session_id: int, user_id: int) -> dict:
    """Return session dict or raise 404 if not found / not owned by user."""
    sessions = await _db.get_chat_sessions(user_id, limit=500)
    for s in sessions:
        if s["id"] == session_id:
            return s
    raise HTTPException(404, "Session not found")


# ── Project endpoints ─────────────────────────────────────────────────────────

@app.get("/api/copilot/projects")
async def copilot_list_projects(current_user: dict = Depends(get_current_user)):
    """List all copilot projects for the authenticated user."""
    return await _db.get_visible_projects(current_user)


@app.post("/api/copilot/projects", status_code=201, dependencies=[_REQUIRE_CREATE_JOB])
async def copilot_create_project(
    body: CopilotProjectCreate,
    current_user: dict = Depends(get_current_user),
):
    """Create a new copilot implementation project."""
    project = await _db.create_project(
        user_id=current_user["id"],
        name=body.name,
        client_name=body.client_name,
        modules_scope=body.modules_scope,
        go_live_date=body.go_live_date,
        org_id=current_user.get("org_id"),
    )
    return project


@app.get("/api/copilot/projects/{project_id}")
async def copilot_get_project(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Get a specific project's details, merged with its optional Phase 5
    presentation display fields (application/release/test_cycle/environment/
    latest_release_assessment_job_id) if any have been saved for it — see
    core/project_config.py's per-project JSON store. Additive: projects with
    no presentation config saved simply omit these keys, unaffected."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    from core.project_config import load_presentation_config
    presentation = load_presentation_config(project_id)
    if presentation:
        project["presentation"] = presentation
    return project


@app.get("/api/copilot/projects/{project_id}/process-map")
async def copilot_project_process_map(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Graph-native Process Map aggregated across every job ingested into this
    project's knowledge graph — the project-scoped counterpart to
    GET /api/jobs/{job_id}/process-map (which stays job-scoped, unchanged)."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    from core.knowledge_graph import KnowledgeGraph
    from core.knowledge_graph.project_process_map import build_project_process_map
    return build_project_process_map(KnowledgeGraph(), str(project_id))


@app.get("/api/releases")
async def list_releases(current_user: dict = Depends(get_current_user)):
    """Release codes with a What's New catalog on disk, newest first. Backs
    the release picker so 'What's New' is reachable without any project
    having already run an Impact Analysis job for that release — the catalog
    is release-level reference data, not project-scoped output."""
    from core.release_whats_new import list_available_releases
    return {"releases": list_available_releases()}


@app.get("/api/releases/{release}/whats-new")
async def release_whats_new(
    release: str,
    module: str = "",
    opt_in_only: bool = False,
    ai_only: bool = False,
    project_id: Optional[int] = None,
    current_user: dict = Depends(get_current_user),
):
    """Canonical per-release 'What's New' catalog — new/enhanced features,
    opt-in vs. mandatory, AI-capability highlights, and (where the source doc
    stated them) effort / how-to-enable / how-to-use / benefits. Release-level,
    not project-scoped: requires auth like every other route, but this data
    isn't owned by any tenant, so there is no project-ownership check. Reads
    the one canonical data/release_features/{release}.json (never re-derived
    per job). See core/release_whats_new.py."""
    from core.release_whats_new import get_release_catalog
    catalog = await asyncio.to_thread(get_release_catalog, release, module=module,
                                      opt_in_only=opt_in_only, ai_only=ai_only)
    if project_id is not None:
        # With a project, the catalog is limited to the modules that project implements.
        if not await _db.get_project_for_user(project_id, current_user):
            raise HTTPException(404, "Project not found")
        from core.config_review_scope import project_module_labels, scope_release_catalog
        catalog = scope_release_catalog(catalog, project_module_labels(project_id))
    return catalog


@app.get("/api/release-explorer/{release}")
async def release_explorer_changes(release: str, project_id: Optional[int] = None, current_user: dict = Depends(get_current_user)):
    """Every change in one release as compact rows (type, enablement, testing priority, AI,
    Redwood, geography and tax signals) for the Release Explorer to filter in the browser.
    Release-level reference data, like /api/releases: authenticated, not project-scoped.
    See core/release_explorer.py."""
    from core.release_explorer import get_changes
    data = await asyncio.to_thread(get_changes, release)  # cold read parses a ~600 KB file
    if data is None:
        raise HTTPException(404, "No explorer data for that release")
    if project_id is not None:
        if not await _db.get_project_for_user(project_id, current_user):
            raise HTTPException(404, "Project not found")
        from core.config_review_scope import project_module_labels, _matches
        labels = project_module_labels(project_id)
        if labels:
            rows = [r for r in data["rows"] if _matches(r.get("m", ""), labels)]
            data = {**data, "rows": rows, "count": len(rows)}
    return data


@app.get("/api/release-explorer/{release}/changes/{change_id}")
async def release_explorer_change(release: str, change_id: str, current_user: dict = Depends(get_current_user)):
    """One change in full: Oracle's write-up split into sections, its screenshots, matched
    tests from our library, and our analysis of it."""
    from core.release_explorer import get_change
    data = await asyncio.to_thread(get_change, release, change_id)  # cold read parses a 1-1.5 MB shard
    if data is None:
        raise HTTPException(404, "Change not found")
    return data


@app.get("/api/release-explorer/{release}/changes/{change_id}/images/{name}")
async def release_explorer_image(release: str, change_id: str, name: str, current_user: dict = Depends(get_current_user)):
    """One of Oracle's own screenshots for a change. Behind login, so the SPA fetches it with
    its Authorization header and shows it from a blob URL (the session token never goes in a URL)."""
    from core.release_explorer import image_path
    path = image_path(release, change_id, name)
    if not path:
        raise HTTPException(404, "Image not found")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})



# ─── Event booth: Oracle 26D Release Impact page (Oracle AI World, 2026-10-25) ──
# Public, no-login routes for static/marketing/oracle-ai-site/event-26d-impact/,
# served at /event-26d-impact/ (see _MARKETING_ROOT_SLUGS below). See
# docs/architecture/event-26d-impact.md for the full design, the data
# pipeline (scripts/export_26d_event_catalogue.py), and what's still needed to
# wire up a real CRM. The controlled vocabulary below must match the frontend's
# own copy of it (static/marketing/oracle-ai-site/event-26d-impact/app.js) —
# small, fixed, event-specific reference data, intentionally duplicated rather
# than fetched, so the booth page has no extra round-trip before Step 1 renders.
_EVENT_INDUSTRIES = {"Manufacturing", "Retail and Distribution", "Financial Services", "Healthcare",
                     "Professional Services", "Technology", "Other"}
_EVENT_PILLARS = {"ERP", "SCM", "HCM", "CX", "EPM", "Platform, AI Agents and Redwood"}
# 2026-10-26: expanded from a handful of curated buckets to one entry per
# real Oracle 26D product area (see scripts/export_26d_event_catalogue.py's
# MODULE_MAP for the source of truth this list is hand-copied from), in
# response to "ensure every module show up in list" — Step 3's picker no
# longer collapses most real modules behind a generic "Other" catch-all.
_EVENT_MODULES = {
    # ERP
    "Financials", "Procurement", "Risk Management (Redwood)", "Self Service Procurement",
    "Project Management", "Manufacturing", "Risk Management (Classic)", "Resource Management",
    "Maintenance", "Inventory Management", "E-Signatures and E-Records",
    "Planning, Scheduling, and Forecasting", "Pricing", "Asset Acquisition, Maintenance, and Lease",
    "Supply Chain Financial Orchestration", "AI Agent Studio", "Ledger Agent",
    # SCM (several names overlap with ERP's own set above, intentionally — same real product area)
    "Demand Management", "Order Management", "Common Technologies and User Experience",
    "Product Lifecycle Management", "Supply Planning", "WMS Common", "Outbound Logistics",
    "Inventory Operations", "Inbound Logistics", "Redwood Mobile WMS", "Sales and Operations Planning",
    "Sourcing", "Cloud SCM Integration", "Purchasing", "Smart Operations", "Discrete Manufacturing",
    "Quality Inspection Management", "Common Procurement", "Supplier Portal",
    # HCM
    "Human Resources", "Payroll", "Recruiting", "Compensation", "Learning and Development",
    "Oracle Me Employee Experience", "Workforce Scheduling", "Time and Labor", "Help Desk",
    "Absence Management", "Benefits", "HCM Common", "Global Human Resources",
    "Opportunity Marketplace", "Dynamic Skills", "Employment", "Human Capital Management for Peru",
    "Payroll for India", "Learning Administrators", "Learners", "Learning Connect", "Global Payroll",
    "Workforce Modeling", "Workforce Directory Management", "HCM Data Loader", "HCM Extracts",
    # CX / EPM (unverified pillars, kept for completeness)
    "Sales", "Service and Enterprise Contracts",
    "Planning", "Financial Consolidation and Account Reconciliation",
    # Platform, AI Agents and Redwood (cross-cutting)
    "Redwood UX", "Reporting and Analytics", "Applications Security",
    # Catch-alls
    "Other ERP changes", "Other SCM changes", "Other HCM changes",
}


class EventLeadRequest(BaseModel):
    # Step 4 only asks for a work email — full_name/company stay as optional,
    # empty-by-default columns in event_leads rather than a schema change, in
    # case a later request wants them back.
    full_name: str = Field(default="", max_length=200)
    company: str = Field(default="", max_length=200)
    work_email: str = Field(..., min_length=3, max_length=255, pattern=r".+@.+\..+")
    industries: list = Field(default_factory=list, max_length=10)
    pillars: list = Field(default_factory=list, max_length=10)
    # Raised from 30 (2026-10-26): module buckets are now 1-per-real-product-area
    # (see _EVENT_MODULES above), so a visitor selecting several pillars can
    # legitimately pick well past the old cap.
    modules: list = Field(default_factory=list, max_length=120)
    consent: bool = Field(...)
    shown_change_ids: list = Field(default_factory=list, max_length=200)

    @field_validator("industries")
    @classmethod
    def _valid_industries(cls, v):
        bad = set(v) - _EVENT_INDUSTRIES
        if bad:
            raise ValueError(f"Unknown industries: {sorted(bad)}")
        return v

    @field_validator("pillars")
    @classmethod
    def _valid_pillars(cls, v):
        bad = set(v) - _EVENT_PILLARS
        if bad:
            raise ValueError(f"Unknown pillars: {sorted(bad)}")
        return v

    @field_validator("modules")
    @classmethod
    def _valid_modules(cls, v):
        bad = set(v) - _EVENT_MODULES
        if bad:
            raise ValueError(f"Unknown modules: {sorted(bad)}")
        return v


_event_lead_times: dict = {}  # shared sliding-window store for LeadRateLimiter (SEC-083)
_EVENT_LEAD_DEDUP_WINDOW_S = 120


@app.get("/api/event/26d-impact/catalogue")
async def event_catalogue(request: Request):
    """The public 26D change catalogue for the event booth page. No login —
    every field in it is Oracle's own published content or InfoBeans' own
    disclosed curation; nothing internal. See core/event_catalogue.py.
    Served gzip-compressed with an ETag and a short cache lifetime."""
    from core.event_catalogue import http_parts
    parts = http_parts("catalogue", request.headers.get("accept-encoding", ""), request.headers.get("if-none-match", ""))
    if parts is None:
        raise HTTPException(404, "Event catalogue not built yet — run scripts/export_26d_event_catalogue.py")
    status, body, headers = parts
    return Response(content=body, status_code=status, media_type="application/json", headers=headers)


@app.get("/api/event/26d-impact/industry-relevance")
async def event_industry_relevance(request: Request):
    """The InfoBeans-authored industry relevance notes shown per module group."""
    from core.event_catalogue import http_parts
    parts = http_parts("relevance", request.headers.get("accept-encoding", ""), request.headers.get("if-none-match", ""))
    if parts is None:
        raise HTTPException(404, "Industry relevance map not found")
    status, body, headers = parts
    return Response(content=body, status_code=status, media_type="application/json", headers=headers)


@app.post("/api/event/26d-impact/leads")
async def event_lead_capture(body: EventLeadRequest, request: Request):
    """Store one visitor lead from the event booth page. No login — this is the
    public lead-capture form. Real server-side validation (Pydantic above),
    a real success-only-after-storage contract, a small per-IP rate limit, and
    a short dedup window for an accidental double-tap of the submit button."""
    if not body.consent:
        raise HTTPException(400, "Consent is required before your details can be stored")

    # SEC-083: per-device / per-IP / global limits plus a per-email cap
    # (core/event_catalogue.LeadRateLimiter). X-Forwarded-For counts only when
    # the direct peer is listed in EVENT_TRUSTED_PROXIES (empty by default).
    from core.event_catalogue import LeadRateLimiter, client_ip, clean_device_id
    ip = client_ip(request.client.host if request.client else None, request.headers.get("x-forwarded-for"))
    device = clean_device_id(request.headers.get("x-event-device"))
    now = time.time()
    limiter = LeadRateLimiter(_event_lead_times)
    refusal = limiter.check_request(ip, device, now)
    if refusal:
        raise HTTPException(429, refusal)

    # PRIV-021: keyed HMAC-SHA256, not a bare SHA-256 (which is reversible by
    # brute force over the IPv4 space). Rows stored before this change keep
    # their old unsalted hash until event_leads retention removes them.
    from core.pseudonym import ip_pseudonym
    ip_hash = ip_pseudonym(ip)

    from core.database import create_event_lead, find_recent_duplicate_lead
    dup = await find_recent_duplicate_lead(body.work_email, now - _EVENT_LEAD_DEDUP_WINDOW_S)
    if dup:
        return {"success": True, "lead_id": dup["id"], "deduped": True}
    refusal = limiter.check_email(body.work_email, now)
    if refusal:
        raise HTTPException(429, refusal)

    try:
        lead = await create_event_lead(
            full_name=body.full_name.strip(), company=body.company.strip(),
            work_email=body.work_email.strip().lower(), industries=body.industries,
            pillars=body.pillars, modules=body.modules, consent=body.consent,
            shown_change_ids=body.shown_change_ids, campaign_source="oracle-ai-world-2026",
            ip_hash=ip_hash,
        )
    except Exception:
        raise HTTPException(500, "Could not save your details — please try again")

    from core.audit import audit_log, AuditEvent
    # PRIV-022: the audit log is append-only, so it references the lead row
    # (which can be erased) instead of carrying the email or company itself.
    audit_log(AuditEvent.EVENT_LEAD_CAPTURED, resource_id=f"event_lead:{lead['id']}",
              metadata={"pillars": body.pillars, "modules": body.modules})
    return {"success": True, "lead_id": lead["id"]}


@app.get("/api/event/26d-impact/leads/export")
async def event_leads_export(current_user: dict = Depends(require_super_admin())):
    """CSV of every captured event lead, for manual import into whatever CRM
    InfoBeans uses — no real CRM is wired up yet, see plugins/crm/__init__.py."""
    import csv, io
    from core.database import get_event_leads
    from core.security_utils import csv_safe
    rows = await get_event_leads()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "full_name", "company", "work_email", "industries", "pillars", "modules",
                "consent", "campaign_source", "created_at"])
    for r in rows:
        # Every text column was typed by an anonymous visitor: a name such as
        # =HYPERLINK(...) would execute when an admin opens this file in Excel.
        w.writerow([csv_safe(v) for v in (r["id"], r["full_name"], r["company"], r["work_email"], r["industries"],
                                          r["pillars"], r["modules"], r["consent"], r["campaign_source"],
                                          r["created_at"])])
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.EXPORT, user_id=current_user["id"], resource_id="event_leads",
              metadata={"rows": len(rows)})
    return Response(content=buf.getvalue(), media_type="text/csv",
                     headers={"Content-Disposition": "attachment; filename=event-26d-impact-leads.csv"})


class MarketingLeadRequest(BaseModel):
    work_email: str = Field(..., min_length=3, max_length=255, pattern=r".+@.+\..+")
    source_page: str = Field(default="homepage-hero", max_length=100)
    # Honeypot: a real visitor never sees or fills this field (hidden by CSS on
    # the form); a non-empty value means a bot filled every field it found.
    hp: str = Field(default="", max_length=200)


_marketing_lead_times: dict = {}  # shared sliding-window store for LeadRateLimiter, same pattern as _event_lead_times
_MARKETING_LEAD_DEDUP_WINDOW_S = 120


@app.post("/api/marketing/leads")
async def marketing_lead_capture(body: MarketingLeadRequest, request: Request):
    """Store one lead from the public marketing site's homepage hero form, and
    best-effort email a notification (core.mailer) — no login, same posture as
    the event-booth lead route above, reusing its rate limiter."""
    if body.hp:
        # Bot filled the honeypot. Answer success so it doesn't learn anything,
        # but store and notify nothing.
        return {"success": True}

    from core.event_catalogue import LeadRateLimiter, client_ip
    ip = client_ip(request.client.host if request.client else None, request.headers.get("x-forwarded-for"))
    now = time.time()
    limiter = LeadRateLimiter(_marketing_lead_times)
    refusal = limiter.check_request(ip, "", now)
    if refusal:
        raise HTTPException(429, refusal)

    from core.pseudonym import ip_pseudonym
    ip_hash = ip_pseudonym(ip)
    work_email = body.work_email.strip().lower()

    from core.database import (create_marketing_lead, find_recent_duplicate_marketing_lead,
                                mark_marketing_lead_notified)
    dup = await find_recent_duplicate_marketing_lead(work_email, now - _MARKETING_LEAD_DEDUP_WINDOW_S)
    if dup:
        return {"success": True, "lead_id": dup["id"], "deduped": True}
    refusal = limiter.check_email(work_email, now)
    if refusal:
        raise HTTPException(429, refusal)

    try:
        lead = await create_marketing_lead(work_email=work_email, source_page=body.source_page, ip_hash=ip_hash)
    except Exception:
        raise HTTPException(500, "Could not save your details — please try again")

    from core.mailer import send_gmail_notification
    sent = await asyncio.to_thread(
        send_gmail_notification,
        "QAVA site: new lead",
        f"Work email: {work_email}\nPage: {body.source_page}\nLead id: {lead['id']}",
    )
    if sent:
        await mark_marketing_lead_notified(lead["id"])

    return {"success": True, "lead_id": lead["id"]}


@app.get("/api/marketing/leads/export")
async def marketing_leads_export(current_user: dict = Depends(require_super_admin())):
    """CSV of every captured homepage lead — same shape as the event booth export."""
    import csv, io
    from core.database import get_marketing_leads
    from core.security_utils import csv_safe
    rows = await get_marketing_leads()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "work_email", "source_page", "notified", "created_at"])
    for r in rows:
        w.writerow([csv_safe(v) for v in (r["id"], r["work_email"], r["source_page"], r["notified"], r["created_at"])])
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.EXPORT, user_id=current_user["id"], resource_id="marketing_leads",
              metadata={"rows": len(rows)})
    return Response(content=buf.getvalue(), media_type="text/csv",
                     headers={"Content-Disposition": "attachment; filename=marketing-leads.csv"})


@app.get("/api/copilot/projects/{project_id}/jobs")
async def copilot_project_jobs(
    project_id: int,
    job_type: str = "",
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
):
    """Durable, browsable job history for one project — every test-generation /
    release-impact-analysis / config-review job ever linked to it, newest first.
    Reads job_history.project_id (written on every job, previously never read
    by project). Download of any listed job's output reuses the existing
    /download/{job_id}?format=... route unchanged. Same row shape as GET
    /history so the frontend renders it identically."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    rows = await _db.get_jobs_for_project(project_id, job_type=job_type or None, limit=limit)
    return {"project_id": project_id, "jobs": rows, "total": len(rows)}


@app.get("/api/copilot/projects/{project_id}/executions")
async def copilot_list_executions(
    project_id: int,
    job_id: str = "",
    tc_id: str = "",
    source: str = "",
    suite_run_id: str = "",
    limit: int = 500,
    offset: int = 0,
    current_user: dict = Depends(get_current_user),
):
    """Test-execution history for a project (manual + automated), plus the
    per-process pass/fail/blocked rollup used to drive the Project Dashboard.
    Optional filters (Phase 5): job_id+tc_id narrow to one test case's
    Execution History; source='automated' narrows to the Automation
    Dashboard's Run History; suite_run_id narrows to one suite run's child
    results. All additive — the no-filter call every existing caller makes
    is unaffected (default limit=500 matches the prior hardcoded behavior).
    Phase 7: `limit`/`offset` + the new `total` field support the dedicated,
    paginated Run History page."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    records = await _db.get_execution_records(
        project_id, job_id=job_id, tc_id=tc_id, source=source, suite_run_id=suite_run_id,
        limit=limit, offset=offset,
    )
    total = await _db.count_execution_records(
        project_id, job_id=job_id, tc_id=tc_id, source=source, suite_run_id=suite_run_id,
    )
    summary = await _db.get_execution_summary_for_project(project_id)
    return {"records": records, "total": total, "summary_by_bp_key": summary}


class ExecutionRecordCreate(BaseModel):
    job_id: str
    tc_id: str
    tc_name: str = ""
    result: str
    notes: str = ""
    failure_type: str = ""
    root_cause: str = ""


@app.post("/api/copilot/projects/{project_id}/executions", status_code=201)
async def copilot_create_execution(
    project_id: int,
    body: ExecutionRecordCreate,
    current_user: dict = Depends(get_current_user),
):
    """Record a manual test-execution result and, best-effort, roll it into
    the knowledge graph's process entity so process-level pass/fail history
    is visible wherever that process shows up (Process Map, KG page).

    bp_key is resolved server-side from the deterministic test-case entity id
    the test-generation producer already assigns
    (core/knowledge_graph/producers/test_generation.py) — the frontend never
    needs to know a KG entity id."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    if body.result not in ("pass", "fail", "blocked"):
        raise HTTPException(422, "result must be one of: pass, fail, blocked")

    from core.knowledge_graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation

    bp_key = ""
    kg = KnowledgeGraph()
    try:
        tc_entity_id = f"tc:{project_id}:{body.job_id}:{body.tc_id}"
        if kg.get_entity(tc_entity_id):
            # TESTS is one hop (test_case -> requirement, or test_case -> process
            # directly for video-discovery-sourced test cases); PART_OF is a
            # second, DIFFERENT relation (requirement -> process) — traverse()
            # only follows one relation type per call, so this is two calls,
            # not one depth=2 traversal.
            tested = kg.traverse(tc_entity_id, Relation.TESTS, direction="outgoing", depth=1)
            direct_process = next((e for e in tested if e["type"] == EntityType.PROCESS.value), None)
            if direct_process:
                bp_key = direct_process["id"]
            else:
                requirement = next((e for e in tested if e["type"] == EntityType.REQUIREMENT.value), None)
                if requirement:
                    parents = kg.traverse(
                        requirement["id"], Relation.PART_OF, direction="outgoing",
                        depth=1, entity_type_filter=EntityType.PROCESS,
                    )
                    if parents:
                        bp_key = parents[0]["id"]
    except Exception as e:
        logger.warning(f"[Executions] bp_key resolution failed for project {project_id}: {e}")

    record = await _db.create_execution_record(
        project_id=project_id, job_id=body.job_id, tc_id=body.tc_id, tc_name=body.tc_name,
        bp_key=bp_key, result=body.result, notes=body.notes,
        failure_type=body.failure_type, root_cause=body.root_cause,
        executed_by=current_user["id"],
    )

    if bp_key:
        try:
            entity = kg.get_entity(bp_key)
            if entity:
                summary = await _db.get_execution_summary_for_project(project_id)
                from core.knowledge_graph.ingestion import submit_observations
                from core.knowledge_graph.producers.execution_feedback import build_observation_batch
                _batch = build_observation_batch(
                    str(project_id), bp_key, entity["name"], summary.get(bp_key, {}), body.job_id,
                )
                await asyncio.to_thread(submit_observations, kg, _batch)
        except Exception as e:
            logger.warning(f"[Executions] KG execution_summary update skipped: {e}")

    return record


# ── Automated execution: approval + trigger (Phase 4) ─────────────────────────

class ApproveAutomationRequest(BaseModel):
    job_id: str
    tc_id: str
    steps: list  # list of {step_no, action, target, value, expected} dicts
    environment_binding: str = ""


@app.post("/api/copilot/projects/{project_id}/test-cases/{tc_entity_id}/approve-automation", status_code=201)
async def copilot_approve_automation(
    project_id: int,
    tc_entity_id: str,
    body: ApproveAutomationRequest,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    """Human-reviewed mapping of a generated test case's free-text steps into
    the fixed executable-step vocabulary (automation/executable_step.py).
    Never auto-approved, never LLM-approved — a human must submit this body
    explicitly. Rejects the whole request (writes nothing) if any step uses
    an action outside the approved vocabulary."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    from automation.executable_step import InvalidActionError, validate_steps
    try:
        validate_steps(body.steps)
    except InvalidActionError as e:
        raise HTTPException(422, str(e))

    definition = await _db.create_executable_test_definition(
        project_id=project_id, tc_entity_id=tc_entity_id, job_id=body.job_id, tc_id=body.tc_id,
        steps=body.steps, environment_binding=body.environment_binding, approved_by=current_user["id"],
    )
    return definition


@app.post("/api/copilot/projects/{project_id}/test-cases/{tc_entity_id}/execute", status_code=202)
async def copilot_execute_automation(
    project_id: int,
    tc_entity_id: str,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_permission(Permission.EXECUTE_AUTOMATION)),
):
    """Triggers one real automated run — requires an ACTIVE
    executable_test_definitions row for this test case (the approval gate).
    Follows the exact existing job pipeline pattern (Job/JOB_STORE/
    background_tasks) used by every other job type in this file."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    definition = await _db.get_active_executable_test_definition(project_id, tc_entity_id)
    if not definition:
        raise HTTPException(422, "No approved automation-ready definition exists for this test case. "
                                  "Approve one via /approve-automation first.")

    run_id = str(uuid.uuid4())
    environment = definition.get("environment_binding") or "FUSION_TEST"
    adapter_name = "playwright_fusion_v1" if settings.enable_fusion_execution else "mock_v1"
    await _db.create_execution_run(
        run_id=run_id, project_id=project_id, tc_entity_id=tc_entity_id,
        job_id=definition["job_id"], tc_id=definition["tc_id"], environment=environment,
        oracle_release="", adapter=adapter_name, triggered_by=current_user["id"],
        release_phase=_resolve_release_phase(project),
    )

    job_id = str(uuid.uuid4())
    job = Job(job_id=job_id, job_type=JobType.AUTOMATED_EXECUTION,
              params=_safe_params({"run_id": run_id, "tc_entity_id": tc_entity_id}), project_id=project_id)
    await _track_job(job, current_user["id"])
    background_tasks.add_task(run_execution_job, job_id, run_id, project_id, tc_entity_id,
                               definition, environment, current_user["id"])

    logger.info(f"[Execution {job_id[:8]}] Started run {run_id[:8]} for tc_entity {tc_entity_id}")
    return {"job_id": job_id, "run_id": run_id, "status": "queued"}


@app.get("/api/copilot/projects/{project_id}/attention-queue")
async def copilot_attention_queue(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Deterministic project attention queue (core/evidence_engine.py) —
    fixed severity ordering, no scoring, every item traces to real rows.
    Packet UX-1 Part 2 Packet C (2026-09) merged in the release-assurance
    half (environment blockers, automation-suite execution failures) —
    get_project_attention_queue() itself is unchanged (sync, KG-backed,
    test-case/requirement level only); get_release_assurance_attention_items()
    covers what it structurally cannot, and this route is the one place the
    two lists are combined and re-sorted by the shared _SEVERITY_RANK table."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    if not settings.enable_evidence_engine:
        return {"items": []}
    from core.evidence_engine import get_project_attention_queue, get_release_assurance_attention_items, _SEVERITY_RANK
    kg_items, release_items = await asyncio.gather(
        asyncio.to_thread(get_project_attention_queue, str(project_id), project_id),
        get_release_assurance_attention_items(project_id),
    )
    items = release_items + kg_items
    items.sort(key=lambda i: (
        _SEVERITY_RANK.get(i["status"], 99),
        0 if i["release_exposure"] else 1,
        i["recency"],
    ))
    return {"items": items}


# ── Quarterly Release Cycle (pilot, 2026-09-27) ─────────────────────────────
# Pilot-gated behind settings.enable_release_cycle +
# settings.release_cycle_pilot_project_ids — every route below 404s for any
# project not on that allow-list, so every other project/user sees exactly
# today's behavior, unchanged. See core/release_cycle.py's own docstring for
# what auto-analyze does and does not do.

def _release_cycle_enabled(project_id: int) -> bool:
    return settings.enable_release_cycle and project_id in settings.release_cycle_pilot_project_ids


def _release_cycle_not_available() -> HTTPException:
    # Same 404 a genuinely-missing route would give — a project not on the
    # pilot allow-list has no way to distinguish "not built" from "not for
    # you," which is the point: no behavior change, no visible surface.
    return HTTPException(status_code=404, detail="Not found")


from core.release_cycle import InvalidReleaseError  # noqa: E402
from fastapi.exception_handlers import http_exception_handler as _default_http_exception_handler  # noqa: E402
from starlette.exceptions import HTTPException as _StarletteHTTPException  # noqa: E402


@app.exception_handler(InvalidReleaseError)
async def _invalid_release_handler(request: Request, exc: InvalidReleaseError):
    # A malformed {release} path segment is a client error, not a server fault.
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(_StarletteHTTPException)
async def _http_exception_with_denial_event(request: Request, exc: _StarletteHTTPException):
    """OPS-011: every 403 is a security event, not only the ones raised by the
    core/rbac.py dependencies. Inline ``raise HTTPException(403, ...)`` checks in
    app.py and the routers land here; a denial the dependency already recorded
    (request.state.denial_logged) is not recorded twice. The response itself is
    FastAPI's default one."""
    if exc.status_code == 403 and not getattr(request.state, "denial_logged", False):
        from core.rbac import log_denial
        log_denial(request, getattr(request.state, "auth_user", None) or {}, "inline_check")
    return await _default_http_exception_handler(request, exc)


async def _release_cycle_trigger_auto_analysis(
    background_tasks: BackgroundTasks, project: dict, cycle: dict, release: str, user_id: int,
) -> dict:
    """Synchronously flips the cycle to ANALYZING first (closes the double-
    fire race on two near-simultaneous page loads), then schedules the
    EXISTING, unchanged run_impact_job as a background task with real
    release text and the project's real configured scope. provider/model are
    forced to the confirmed-working combination from this session rather
    than whatever the unqualified default would pick — the default
    (Anthropic) is under its own usage cap until 2026-10-01. Never builds,
    approves, or runs a regression suite, and never signs off anything —
    those stay explicit human actions on the existing pages."""
    from core.release_cycle import render_release_text

    cycle = await _db.update_release_cycle(cycle["id"], status="ANALYZING")

    job_id = str(uuid.uuid4())
    release_text = render_release_text(release)
    scope_provenance = _compute_scope_provenance("", set(), project_modules_scope=project.get("modules_scope"))
    api_key = await _resolve_api_key("", "groq", user_id)
    if not api_key:
        api_key = os.environ.get("GROQ_API_KEY", "").strip()
    params = {
        "oracle_release": release,
        "module": "All",
        "provider": "groq",
        "api_key": api_key,
        "model": "openai/gpt-oss-120b",
        "notify_webhook": None,
        "active_modules": "",
        "scope_provenance": scope_provenance,
        "user_id": user_id,
        "project_id": project["id"],
    }
    persisted_params = _build_persisted_job_params(params, scope_provenance)
    job = Job(job_id=job_id, job_type=JobType.IMPACT_ANALYSIS,
              params=_safe_params(persisted_params), project_id=project["id"])
    await _track_job(job, user_id)
    background_tasks.add_task(run_impact_job, job_id, release_text, params, user_id)

    logger.info(f"[Release Cycle] Auto-analysis triggered: project={project['id']}, release={release}, job={job_id[:8]}")
    return await _db.update_release_cycle(cycle["id"], impact_job_id=job_id)


@app.get("/api/copilot/projects/{project_id}/release-cycles/current")
async def release_cycle_current(
    project_id: int,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
):
    """Get-or-create the cycle for the project's current *verified* Oracle
    release (core.release_calendar.current_verified_release() — the most
    recent one Oracle has actually shipped, never the next upcoming one just
    because its readiness content happens to already be ingested), auto-
    triggering a real impact-analysis job the first time this project is
    ready and the release actually has published content — never on a stale
    ingestion-state flag alone (core.release_cycle.should_auto_analyze).
    Idempotent: a repeated GET while a job is already running or already
    linked never fires a second one. The next, not-yet-live release is
    surfaced separately and read-only via GET .../release-cycles/upcoming —
    never through this route, so it never gets analyzed as if verified."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_or_create_cycle, compute_setup_checklist, should_auto_analyze

    cycle = await get_or_create_cycle(project_id)
    release = cycle["release"]
    checklist = await compute_setup_checklist(project_id, release)

    if checklist["analysis_ready"] and should_auto_analyze(cycle, release):
        cycle = await _release_cycle_trigger_auto_analysis(
            background_tasks, project, cycle, release, current_user["id"],
        )

    job_status = None
    suite_preview_count = None
    if cycle.get("impact_job_id"):
        job_row = await _db.get_job_by_id(cycle["impact_job_id"])
        job_status = job_row.get("status") if job_row else None
        # The trigger flips status to ANALYZING and nothing else clears it, so
        # without this the card says "Analyzing…" forever once the job ends.
        if cycle.get("status") == "ANALYZING" and job_status in ("complete", "failed"):
            cycle = await _db.update_release_cycle(
                cycle["id"], status="ANALYZED" if job_status == "complete" else "ANALYSIS_FAILED",
            )
        if job_status == "complete":
            try:
                loaded = await _load_authorized_completed_impact_job(
                    cycle["impact_job_id"], current_user, required_project_id=project_id, visibility_only=True,
                )
                from core.regression_suite_lineage import build_preview
                preview = await build_preview(loaded["analysis"], cycle["impact_job_id"], project_id)
                suite_preview_count = len(preview.get("automation_ready", []))
            except HTTPException:
                suite_preview_count = None

    return {
        "cycle": cycle,
        "release": release,
        "setup_checklist": checklist,
        "job_status": job_status,
        "suite_preview_count": suite_preview_count,
    }


@app.get("/api/copilot/projects/{project_id}/release-cycles/upcoming")
async def release_cycle_upcoming(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Read-only preview of the next Oracle release that hasn't gone live
    yet (core.release_cycle.get_upcoming_release_preview) — explicitly
    distinct from .../release-cycles/current's verified-release state.
    Never reads or writes a project_release_cycles row and never triggers
    an impact-analysis job; project ownership is still checked since this
    is a pilot-gated project route like every other one in this family."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_upcoming_release_preview
    return get_upcoming_release_preview()


class ReleaseCycleDatesUpdate(BaseModel):
    test_pod_date: str
    production_date: str

    model_config = {"extra": "forbid"}


@app.put("/api/copilot/projects/{project_id}/release-cycles/{release}/dates")
async def release_cycle_update_dates(
    project_id: int,
    release: str,
    body: ReleaseCycleDatesUpdate,
    current_user: dict = Depends(get_current_user),
):
    """A project's own confirmed pod dates, overriding core/release_calendar.py's
    standard Cohort A guess. Owner-only (a write), unlike the org-visibility
    read above."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_or_create_cycle
    cycle = await get_or_create_cycle(project_id, release.strip().upper())
    return await _db.update_release_cycle(
        cycle["id"], test_pod_date=body.test_pod_date, production_date=body.production_date,
        date_source="project_confirmed", confirmed_by=current_user["id"], confirmed_at=time.time(),
    )


@app.post("/api/copilot/projects/{project_id}/release-cycles/{release}/reanalyze", dependencies=[_REQUIRE_CREATE_JOB])
async def release_cycle_reanalyze(
    project_id: int,
    release: str,
    current_user: dict = Depends(get_current_user),
):
    """Re-arm the automatic impact analysis for a cycle whose analysis FAILED or
    came back incomplete (some LLM passes failed / nothing returned). Failed
    analyses are now reported as failed instead of as a completed 0-finding
    result — which also means should_auto_analyze() (it never re-fires once an
    impact_job_id is set) would leave the card stuck on "failed" forever. This
    clears only the link and status; the old job stays in history. A cycle whose
    analysis completed is refused (409). Owner-only, since it is a write."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_or_create_cycle
    cycle = await get_or_create_cycle(project_id, release.strip().upper())
    job_row = await _db.get_job_by_id(cycle["impact_job_id"]) if cycle.get("impact_job_id") else None
    try:
        job_stats = json.loads((job_row or {}).get("stats_json") or "{}")
    except (TypeError, ValueError):
        job_stats = {}
    needs_retry = bool(job_row) and (job_row.get("status") == "failed" or job_stats.get("analysis_complete") is False)
    if not needs_retry:
        raise HTTPException(409, "This cycle's analysis completed (or none was started) — nothing to retry.")
    cycle = await _db.update_release_cycle(cycle["id"], impact_job_id=None, status="SETUP")
    return {"cycle": cycle}


@app.get("/api/copilot/projects/{project_id}/release-cycles/{release}/opt-in-decisions")
async def release_cycle_get_opt_in_decisions(
    project_id: int,
    release: str,
    current_user: dict = Depends(get_current_user),
):
    """The catalogue's real opt-in features for this release, alongside the
    effective (latest) decision recorded for each — a feature with no
    decision yet is simply absent from `decisions`, never defaulted to any
    particular choice."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_or_create_cycle
    from core.release_whats_new import get_release_catalog
    cycle = await get_or_create_cycle(project_id, release.strip().upper())
    decisions = await _db.get_opt_in_decisions(cycle["id"])
    catalog = get_release_catalog(release, opt_in_only=True)
    return {"cycle_id": cycle["id"], "decisions": decisions, "opt_in_features": catalog}


class OptInDecisionRequest(BaseModel):
    feature_id: str
    decision: str
    rationale: str = ""

    model_config = {"extra": "forbid"}


@app.put("/api/copilot/projects/{project_id}/release-cycles/{release}/opt-in-decisions")
async def release_cycle_put_opt_in_decision(
    project_id: int,
    release: str,
    body: OptInDecisionRequest,
    current_user: dict = Depends(get_current_user),
):
    """Append-only — a changed mind is a new row, never an edit (see
    release_opt_in_decisions' own DB-level triggers). Owner-only, since this
    is a write."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_or_create_cycle
    cycle = await get_or_create_cycle(project_id, release.strip().upper())
    try:
        decision = await _db.create_opt_in_decision(
            cycle["id"], project_id, body.feature_id, body.decision, body.rationale, current_user["id"],
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.RELEASE_CYCLE_OPT_IN_DECISION, user_id=current_user["id"],
              resource_id=str(cycle["id"]),
              metadata={"feature_id": body.feature_id, "decision": body.decision})
    return decision


@app.get("/api/copilot/projects/{project_id}/release-cycles/{release}/sign-off")
async def release_cycle_signoff_status(
    project_id: int,
    release: str,
    current_user: dict = Depends(get_current_user),
):
    """Real blockers (core.release_cycle.signoff_gate) plus the current
    assurance state, if any assessment has been started for this cycle."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_cycle import get_or_create_cycle, signoff_gate
    cycle = await get_or_create_cycle(project_id, release.strip().upper())
    gate = await signoff_gate(project_id, cycle, release.strip().upper())

    current_assessment = None
    if cycle.get("assessment_id"):
        from core import assurance_engine as ae
        current_assessment = await ae.get_current(cycle["assessment_id"], str(project_id))

    return {"cycle": cycle, "gate": gate, "assessment": current_assessment}


class ReleaseCycleSignOffRequest(BaseModel):
    override_reason: str = ""

    model_config = {"extra": "forbid"}


@app.post("/api/copilot/projects/{project_id}/release-cycles/{release}/sign-off/{action}")
async def release_cycle_sign_off(
    project_id: int,
    release: str,
    action: str,
    body: ReleaseCycleSignOffRequest,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    """action is one of DRAFT/EVIDENCE_PENDING/VALIDATED/APPROVED/NEEDS_REVIEW/
    REJECTED/SUPERSEDED (core.assurance_engine's state names) — validated by
    that module's own ALLOWED_TRANSITIONS, never by this route. Before
    VALIDATED, signoff_gate() must report `ready`, or every blocker must be
    `overridable` AND body.override_reason must be non-blank; the reason is
    recorded on the assessment row, never silently accepted as a bypass."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()
    if not settings.enable_assurance_state_machine:
        raise HTTPException(status_code=503, detail="Sign-off is not enabled in this environment.")

    from core.release_cycle import get_or_create_cycle, signoff_gate
    from core import assurance_engine as ae

    release = release.strip().upper()
    cycle = await get_or_create_cycle(project_id, release)

    action_upper = action.strip().upper()
    if action_upper == ae.VALIDATED:
        gate = await signoff_gate(project_id, cycle, release)
        if not gate["ready"]:
            non_overridable = [b for b in gate["blockers"] if not b["overridable"]]
            if non_overridable:
                raise HTTPException(status_code=409, detail={"blockers": gate["blockers"]})
            if not body.override_reason.strip():
                raise HTTPException(
                    status_code=409,
                    detail={"blockers": gate["blockers"], "message": "An override reason is required to proceed."},
                )

    if not cycle.get("assessment_id"):
        # The real citation_tier_summary from the analysis this cycle is
        # actually based on — never the {} default, which requires_override()
        # always treats as inferred-only regardless of how well-grounded the
        # real analysis was (transition() carries this value forward on every
        # later transition, so it must be right at creation time).
        citation_tier_summary = None
        if cycle.get("impact_job_id"):
            job_row = await _db.get_job_by_id(cycle["impact_job_id"])
            if job_row and job_row.get("output_json_path") and os.path.exists(job_row["output_json_path"]):
                with open(job_row["output_json_path"], "r", encoding="utf-8") as f:
                    full = json.load(f)
                citation_tier_summary = (full.get("analysis") or {}).get("citation_tier_summary") if isinstance(full, dict) else None
        created = await ae.create_assessment(
            project_id=str(project_id), created_by=current_user["id"], release=release,
            source_job_id=cycle.get("impact_job_id") or "", citation_tier_summary=citation_tier_summary,
        )
        if not created:
            raise HTTPException(status_code=503, detail="Sign-off service is unavailable.")
        # assurance_engine's own string assessment_id (e.g. "asr-xxxx"), never
        # created["id"] (the assurance_assessments row's numeric primary key) —
        # every ae.get_current/transition call below is keyed by the string.
        # project_release_cycles.assessment_id is declared INTEGER but SQLite's
        # type affinity stores this string as-is (confirmed live) — no migration
        # needed for a column no prior session ever wrote to.
        await _db.update_release_cycle(cycle["id"], assessment_id=created["assessment_id"])
        cycle["assessment_id"] = created["assessment_id"]
        if action_upper == ae.DRAFT:
            # create_assessment() already creates version 1 in DRAFT — a
            # caller asking for DRAFT on first creation is already there;
            # DRAFT -> DRAFT isn't itself a permitted transition (only ever
            # a starting state), so there's nothing further to transition to.
            from core.audit import audit_log, AuditEvent
            audit_log(AuditEvent.RELEASE_CYCLE_SIGN_OFF, user_id=current_user["id"],
                      resource_id=str(cycle["id"]), metadata={"from": None, "to": ae.DRAFT})
            return {"ok": True, "assessment": created}

    current = await ae.get_current(cycle["assessment_id"], str(project_id))
    from_status = current["status"] if current else ae.DRAFT
    result = await ae.transition(
        assessment_id=cycle["assessment_id"], project_id=str(project_id), to_status=action_upper,
        actor_id=current_user["id"], actor_can_approve=True,
        reason=body.override_reason, override=bool(body.override_reason.strip()),
    )
    if not result.get("ok", True) and "reason" in result:
        raise HTTPException(status_code=422, detail=result["reason"])

    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.RELEASE_CYCLE_SIGN_OFF, user_id=current_user["id"],
              resource_id=str(cycle["id"]), metadata={"from": from_status, "to": action_upper})
    return result


@app.get("/api/copilot/projects/{project_id}/release-cycles/{release}/evidence-pack")
async def release_cycle_evidence_pack(
    project_id: int,
    release: str,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    if not _release_cycle_enabled(project_id):
        raise _release_cycle_not_available()

    from core.release_evidence_pack import build_release_evidence_pack

    # VAPT-041: a GET never creates release-cycle state, and the release code is
    # validated before it is used.
    release = release.strip().upper()
    if not re.fullmatch(r"\d{2}[A-D]", release):
        raise HTTPException(422, "Release must look like 26C.")
    cycle = await _db.get_release_cycle(project_id, release)
    if not cycle:
        raise HTTPException(404, "No release cycle exists for this release yet.")
    path = await build_release_evidence_pack(project, cycle, release, str(OUTPUT_DIR))
    return FileResponse(
        path, filename=Path(path).name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ── Configuration Review ─────────────────────────────────────────────────────
# Deterministic business-unit comparison (core/configuration_review.py). The
# dataset is a project-scoped file, so a project with no file has no feature:
# every route 404s for it, the same shape as any missing route.

class ConfigurationReviewRequest(BaseModel):
    reference: str = Field(..., min_length=1, max_length=40)
    compare: List[str] = Field(default_factory=list, max_length=50)


async def _configuration_review_project(project_id: int, current_user: dict) -> dict:
    from core import configuration_review as cr
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Not found")
    resolved_id = cr.resolve_dataset_id(project_id, project.get("name", ""))
    if resolved_id is None:
        raise HTTPException(404, "Not found")
    project["_cr_dataset_id"] = resolved_id
    return project


def _configuration_review_run(project_id: int, body: ConfigurationReviewRequest) -> dict:
    from core import configuration_review as cr
    try:
        dataset = cr.load_project_dataset(project_id)
    except cr.ReviewError as exc:      # a broken dataset file is a server problem, not a bad request
        raise HTTPException(500, str(exc))
    try:
        return cr.analyze(dataset, body.reference.strip(), [c.strip() for c in body.compare])
    except cr.ReviewError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/configuration-review/projects")
async def configuration_review_projects(current_user: dict = Depends(get_current_user)):
    """The caller's visible projects that have a Configuration Review."""
    from core import configuration_review as cr
    projects = await _db.get_visible_projects(current_user)
    return [{"id": p["id"], "name": p["name"]} for p in projects
             if cr.resolve_dataset_id(p["id"], p.get("name", "")) is not None]


@app.get("/api/copilot/projects/{project_id}/configuration-review")
async def configuration_review_overview(project_id: int, current_user: dict = Depends(get_current_user)):
    from core import configuration_review as cr
    project = await _configuration_review_project(project_id, current_user)
    try:
        dataset = await asyncio.to_thread(cr.load_project_dataset, project["_cr_dataset_id"])
        overview = cr.dataset_overview(dataset)
    except cr.ReviewError as exc:
        raise HTTPException(500, str(exc))
    return {"project": {"id": project["id"], "name": project["name"]}, **overview}


@app.post("/api/copilot/projects/{project_id}/configuration-review/run")
async def configuration_review_run(
    project_id: int, body: ConfigurationReviewRequest, current_user: dict = Depends(get_current_user),
):
    project = await _configuration_review_project(project_id, current_user)
    return await asyncio.to_thread(_configuration_review_run, project["_cr_dataset_id"], body)


@app.post("/api/copilot/projects/{project_id}/configuration-review/export")
async def configuration_review_export(
    project_id: int, body: ConfigurationReviewRequest, current_user: dict = Depends(get_current_user),
):
    from core import configuration_review as cr
    project = await _configuration_review_project(project_id, current_user)
    review = await asyncio.to_thread(_configuration_review_run, project["_cr_dataset_id"], body)
    filename = f"ConfigurationReview_{review['reference']['code']}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=await asyncio.to_thread(cr.build_report_xlsx, review, project.get("name", "")),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


# ── Feature Adoption ─────────────────────────────────────────────────────────
# What a release's new features mean for one project. Deterministic, no model
# call; see core/feature_adoption.py. Any project the caller can see works: its
# modules_scope drives relevance and an optional implementation profile refines it.

@app.get("/api/feature-adoption/releases")
async def feature_adoption_releases(current_user: dict = Depends(get_current_user)):
    from core import feature_adoption as fa
    try:
        return await asyncio.to_thread(lambda: {"releases": fa.list_releases(), "default": fa.default_release()})
    except fa.FeatureAdoptionError as exc:
        raise HTTPException(500, str(exc))


@app.get("/api/copilot/projects/{project_id}/feature-adoption")
async def feature_adoption_assessment(
    project_id: int, release: Optional[str] = None, current_user: dict = Depends(get_current_user),
):
    from core import feature_adoption as fa
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Not found")
    def _assess():
        code = (release or fa.default_release() or "").strip().upper()
        profile = fa.load_project_profile(project_id, project.get("name"))
        return fa.analyze(code, project.get("modules_scope") or [], profile), fa.list_releases()

    try:
        result, releases = await asyncio.to_thread(_assess)   # JSON reads + assessing every feature
    except fa.InvalidRelease as exc:
        raise HTTPException(422, str(exc))
    except fa.ReleaseNotFound as exc:
        raise HTTPException(404, str(exc))
    except fa.FeatureAdoptionError as exc:
        raise HTTPException(500, str(exc))
    return {
        "project": {"id": project["id"], "name": project["name"], "modules_scope": project.get("modules_scope") or []},
        "releases": releases,
        **result,
    }


@app.get("/api/copilot/projects/{project_id}/executions/{run_id}")
async def copilot_execution_run_detail(
    project_id: int,
    run_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Full evidence detail for one automated run — steps, screenshots,
    trace/log references — for the execution evidence viewer modal."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    run = await _db.get_execution_run(run_id)
    if not run or run["project_id"] != project_id:
        raise HTTPException(404, "Execution run not found")
    steps = await _db.get_execution_steps(run_id)
    return {"run": run, "steps": steps}


# ── Test Case Repository (Phase 5) ─────────────────────────────────────────────

@app.get("/api/copilot/projects/{project_id}/test-cases")
async def copilot_list_test_cases(
    project_id: int,
    limit: int = 50,
    offset: int = 0,
    current_user: dict = Depends(get_current_user),
):
    """Project-scoped Test Case Repository row set — one flat row per KG
    TEST_CASE entity, cross-referenced with its latest execution result and
    automation-approval status. Reuses the same KG query the dashboard
    already uses (find_entities) and the same execution-records helper
    every other execution-aware view reads — no new data source, this is
    the join the frontend would otherwise have to do client-side across
    three separate calls.

    Phase 7: the project's real test-case count grew from 19 to 1,000+
    (linked in from the Knowledge Graph's orphaned pool — see
    scripts/link_kb_testcases_to_project.py), so this now paginates
    (`limit`/`offset`) instead of always returning everything. `total` and
    `aggregate` are computed over the FULL set before slicing, so a caller
    that only needs summary numbers (e.g. the Command Center's stat tiles)
    can pass `limit=1` and read those two fields without paying to
    transfer 1,000+ rows."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    from core.knowledge_graph.evidence_queries import find_test_cases_for_project
    entities = find_test_cases_for_project(str(project_id))
    records = await _db.get_execution_records(project_id, limit=5000)
    active_tc_entity_ids = await _db.get_active_definition_tc_entity_ids(project_id)

    latest_by_key: dict = {}
    for r in records:
        key = (r["job_id"], r["tc_id"])
        existing = latest_by_key.get(key)
        if existing is None or r["executed_at"] > existing["executed_at"]:
            latest_by_key[key] = r

    rows = []
    for e in entities:
        props = e.get("props") or {}
        job_id = (props.get("_meta") or {}).get("source_ref", "")
        tc_id = props.get("tc_id", "")
        latest = latest_by_key.get((job_id, tc_id))
        rows.append({
            "tc_entity_id": e["id"],
            "tc_id": tc_id,
            "name": e.get("name", ""),
            "module": props.get("module", ""),
            "test_type": props.get("test_type", ""),
            "requirement_id": props.get("requirement_id", ""),
            "oracle_release": props.get("oracle_release", ""),
            "job_id": job_id,
            "automation_status": "Automated" if e["id"] in active_tc_entity_ids else "Manual",
            "latest_result": latest["result"] if latest else "not_run",
            "last_executed": latest["executed_at"] if latest else None,
        })

    rows.sort(key=lambda r: (r["module"], _tc_sort_key(r["tc_id"])))
    total = len(rows)
    aggregate = {
        "automated": sum(1 for r in rows if r["automation_status"] == "Automated"),
        "manual": sum(1 for r in rows if r["automation_status"] == "Manual"),
        "passed": sum(1 for r in rows if r["latest_result"] == "pass"),
        "failed": sum(1 for r in rows if r["latest_result"] == "fail"),
        "blocked": sum(1 for r in rows if r["latest_result"] == "blocked"),
        "not_run": sum(1 for r in rows if r["latest_result"] == "not_run"),
    }
    return {"test_cases": rows[offset:offset + limit], "total": total, "aggregate": aggregate}


@app.get("/api/copilot/projects/{project_id}/test-cases/{tc_entity_id}/detail")
async def copilot_test_case_detail(
    project_id: int,
    tc_entity_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Everything the Test Case detail view needs, in one call.

    Replaces the old frontend path, which read step detail from
    `/download/{job_id}?format=json` — the generated job's output FILE. That
    404s for every test case seeded into the Knowledge Graph directly (all 878
    of this project's cases: their `source_ref` job id has no `job_history`
    row at all), so the detail modal was unusable rather than degraded.

    Three real sources, joined here instead of client-side:
      * the KG entity          → identity, module, type, priority
      * its originating KB entry → preconditions + numbered steps
        (`core/knowledge_base.py::find_test_case_detail`, matched on the
        exact test-case NAME — see that function for why not tc_id)
      * `test_execution_records` → the real run history for this case

    `steps` is [] with `steps_source: "unavailable"` when the KB entry can't
    be resolved. Nothing here is synthesized to fill a gap.
    """
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    from core.knowledge_graph.evidence_queries import find_test_cases_for_project
    from core.knowledge_base import find_test_case_detail

    entity = next(
        (e for e in find_test_cases_for_project(str(project_id)) if e["id"] == tc_entity_id),
        None,
    )
    if not entity:
        raise HTTPException(404, "Test case not found in this project")

    props = entity.get("props") or {}
    name = entity.get("name", "")
    tc_id = props.get("tc_id", "")
    job_id = (props.get("_meta") or {}).get("source_ref", "")

    kb_case = find_test_case_detail(props.get("kb_entry_id", ""), props.get("kb_tc_name") or name) or {}
    variant = props.get("variant")
    from core.project_test_data import case_overlay
    _ov = case_overlay(project_id, props.get("kb_tc_name") or name)
    if _ov:
        kb_case = {**kb_case, **_ov}
    from core.project_test_data import tailor_preconditions, tailor_steps
    steps = []
    for _i, st in enumerate(tailor_steps(kb_case.get("steps") or [], project_id, variant), 1):
        if isinstance(st, dict) and not st.get("step_no"):
            st = {**st, "step_no": _i}
        if isinstance(st, dict) and len(str(st.get("ui_element") or "")) > 60 and "," in str(st.get("ui_element")):
            parts = [x.strip() for x in str(st["ui_element"]).split(",") if x.strip()]
            st = {**st, "ui_element": f"{parts[0]} (+{len(parts) - 1} more)"}
        if isinstance(st, dict) and (str(st.get("ui_element") or "").strip().lower() in ("", "field name", "n/a", "none")
                                        or re.fullmatch(r"(?i)[\w ]+/[\w ]+ name", str(st.get("ui_element") or "").strip())):
            st = {**st, "ui_element": ""}
            q = re.search(r"'([^']{2,60})'|\"([^\"]{2,60})\"", str(st.get("action") or ""))
            if q:
                st = {**st, "ui_element": q.group(1) or q.group(2)}
            else:
                t = re.sub(r"^(navigate to|go to|click on|click|press|select|choose|enter|fill in|type|provide|specify|set|update|save|submit|search for|verify that|verify|confirm that|confirm|check that|check|validate|review|ensure|open|run)\s+", "", " ".join(str(st.get("action") or "").split()).rstrip("."), flags=re.I)
                t = re.sub(r"^(the|a|an)\s+", "", t, flags=re.I)
                t = re.split(r"\s+(?:and|then|to verify|so that)\s+|[;,]", t, maxsplit=1)[0].strip()
                if t:
                    st = {**st, "ui_element": (t[:60].rsplit(" ", 1)[0] if len(t) > 60 else t)[:1].upper() + (t[:60].rsplit(" ", 1)[0] if len(t) > 60 else t)[1:]}
        steps.append(st)

    # Real run history for this case, newest first.
    records = await _db.get_execution_records(project_id, job_id=job_id, tc_id=tc_id, limit=50)
    records.sort(key=lambda r: r.get("executed_at") or 0, reverse=True)
    executed = len(records)
    passed = sum(1 for r in records if r.get("result") == "pass")
    failed = sum(1 for r in records if r.get("result") == "fail")

    active_ids = await _db.get_active_definition_tc_entity_ids(project_id)

    suite_names = {x["id"]: x["name"] for x in await _db.get_automation_suites(project_id)}
    user_names: dict = {}
    for uid in {r.get("executed_by") for r in records if r.get("executed_by")}:
        u = await _db.get_user_by_id(uid)
        user_names[uid] = (u or {}).get("username") or (u or {}).get("email") or ""

    def _run_cycle(r: dict) -> str:
        try:
            named = (json.loads(r.get("run_data_context") or "{}") or {}).get("cycle")
        except ValueError:
            named = None
        if named:
            return named
        if r.get("source") == "manual":
            return "Manual verification"
        m = re.search(r"\b(\d{2}[A-D])\b", r.get("run_release") or "")
        parts = [suite_names.get(r.get("run_suite_id"), ""), m.group(1) if m else ""]
        return " \u00b7 ".join(p for p in parts if p)

    def _run_duration(r: dict):
        a, b = r.get("run_started_at"), r.get("run_completed_at")
        return round(b - a, 1) if a and b and b >= a else None

    return {
        "tc_entity_id": tc_entity_id,
        "tc_id": tc_id,
        "job_id": job_id,
        "tc_name": name,
        "module": props.get("module", ""),
        "test_type": kb_case.get("test_type") or props.get("tc_type", ""),
        "priority": props.get("priority_override") or {"Critical": "P1", "High": "P2", "Medium": "P3", "Low": "P4"}.get(
            str(kb_case.get("priority") or props.get("priority", "")), kb_case.get("priority") or props.get("priority", "")),
        "oracle_release": props.get("oracle_release", ""),
        "preconditions": tailor_preconditions(kb_case.get("preconditions") or [], project_id, variant),
        "expected_result": kb_case.get("expected_result") or (
            str((steps[-1] or {}).get("expected_result") or "") if steps else ""),
        "steps": steps,
        "steps_source": "knowledge_base" if steps else "unavailable",
        "automation_status": "Automated" if tc_entity_id in active_ids else "Manual",
        "execution_summary": {
            "executed": executed,
            "passed": passed,
            "failed": failed,
            "last_result": records[0]["result"] if records else None,
            "last_executed": records[0].get("executed_at") if records else None,
            # Oldest-to-newest so the frontend can render it left-to-right as
            # a run-history strip without re-sorting.
            "recent": [
                {"result": r.get("result"), "executed_at": r.get("executed_at"),
                 "source": r.get("source"), "run_id": r.get("run_id"),
                 "environment": r.get("run_environment"),
                 "executed_by_name": "Automation runner" if r.get("source") == "automated" else (user_names.get(r.get("executed_by")) or r.get("executed_by_name")),
                 "test_cycle": _run_cycle(r), "duration_s": _run_duration(r),
                 "notes": r.get("notes")}
                for r in reversed(records[:10])
            ],
        },
    }


# ── Release Assurance (Phase 5) ─────────────────────────────────────────────────

def _summarize_impact_for_assurance(impact_data: dict, job_id: str) -> dict:
    """Release Assurance dashboard's view of one impact job — every field is
    read from the job's own saved analysis JSON, nothing derived beyond counts."""
    module_rows = [m for m in impact_data.get("impacted_modules", []) if m.get("module_name")]
    impacted_modules = [m["module_name"] for m in module_rows]
    severity_rank = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    severity_counts: dict = {}
    for m in module_rows:
        sev = m.get("severity") or "Unrated"
        severity_counts[sev] = severity_counts.get(sev, 0) + 1
    top_modules = sorted(
        module_rows,
        key=lambda m: (severity_rank.get(m.get("severity"), 9), -(m.get("risk_score") or 0)),
    )[:6]
    stats = impact_data.get("stats") or {}
    return {
        "available": True,
        "job_id": job_id,
        "release": impact_data.get("release_version", ""),
        "analysis_date": impact_data.get("analysis_date", ""),
        "overall_risk": impact_data.get("overall_risk", ""),
        "impacted_modules": impacted_modules,
        "impacted_module_count": len(impacted_modules),
        "severity_counts": severity_counts,
        "top_modules": [
            {"module_name": m["module_name"], "pillar": m.get("pillar", ""),
             "severity": m.get("severity", "")}
            for m in top_modules
        ],
        "regression_areas_count": len(impact_data.get("regression_test_areas") or []),
        "opt_in_count": stats.get("opt_in_required_count", len(impact_data.get("opt_in_tracker") or [])),
        "ai_capabilities_count": stats.get("ai_capabilities_count", len(impact_data.get("ai_capabilities") or [])),
        "breaking_changes": stats.get("breaking_changes"),
    }


@app.get("/api/copilot/projects/{project_id}/release-assurance")
async def copilot_release_assurance(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Phase 9 — the Release Assurance continuous cycle, as 4 independent stages:
    Impact Analysis, Config Book Cross-Check, Pre-Release Testing, Post-Release
    Testing. Each stage reports its own "available" flag — one stage missing
    data never hides the others, and every number here traces to a real linked
    job, a real config-review summary, or a real execution_runs row (never
    fabricated). Cross-references core/project_config.py's
    latest_release_assessment_job_id / latest_config_review against this
    project's real KG test cases and execution history — joins, not a new
    pipeline."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    from core.project_config import load_presentation_config
    pres = load_presentation_config(project_id)

    # ── Stage 1: Release Impact Analysis ──
    impact_analysis: dict = {"available": False}
    job_id = pres.get("latest_release_assessment_job_id")
    impact_data = None
    if job_id:
        row = await _db.get_job_by_id(job_id)
        if row and row.get("output_json_path") and os.path.exists(row["output_json_path"]):
            with open(row["output_json_path"]) as f:
                # build_impact_json() (core/impact_output_builder.py) wraps the
                # real analysis under "analysis" alongside a "meta" block —
                # unwrap it here rather than reading top-level keys that don't exist.
                impact_data = json.load(f).get("analysis", {})
            impact_analysis = _summarize_impact_for_assurance(impact_data, job_id)

    # ── Stage 2: Config Book Cross-Check ──
    config_review = pres.get("latest_config_review")
    config_review = {"available": True, **config_review} if config_review else {"available": False}

    # ── Stages 3/4: Pre-Release / Post-Release Testing ──
    # Module isn't captured on TEST_CASE entities today (only tc_id/test_type/
    # requirement_id — see core/knowledge_graph/producers/test_generation.py),
    # so a module-scoped subset can't be resolved yet; the whole project's
    # real automated-execution set is the honest, disclosed scope rather than
    # an invented module-filtered count.
    go_live_date = project.get("go_live_date")

    def _cycle_of(rec: dict) -> str:
        try:
            return str((json.loads(rec.get("run_data_context") or "{}") or {}).get("cycle") or "")
        except ValueError:
            return ""

    async def _phase_rollup(phase: str) -> dict:
        if not go_live_date and phase:
            return {"available": False}
        recs = await _db.get_execution_records(project_id, source="automated", release_phase=phase, limit=5000)
        if not recs:
            return {"available": False}
        # Reflect the most recent run within this phase, not a blended
        # average across every historical run in it — a post-release phase
        # that went "issues found" -> "after fixes" should read as the
        # current (fixed) state, not an average that mutes the fix.
        latest_rec = max(recs, key=lambda r: r["executed_at"])
        latest_suite_run_id = latest_rec.get("run_suite_run_id")
        if latest_suite_run_id:
            recs = [r for r in recs if r.get("run_suite_run_id") == latest_suite_run_id]
        return _summarize_suite_run(recs, latest_rec)

    def _summarize_suite_run(recs: list, latest_rec: dict) -> dict:
        executed = len(recs)
        passed = sum(1 for r in recs if r["result"] == "pass")
        failed = sum(1 for r in recs if r["result"] == "fail")
        blocked = sum(1 for r in recs if r["result"] == "blocked")
        # round() takes 790/792 (99.75%) to a flat "100% pass rate" while two
        # tests are sitting there failed — the panel then contradicts itself.
        # A pass rate may only read 100 when nothing failed or was blocked.
        pass_rate = round(passed / executed * 100) if executed else 0
        if pass_rate >= 100 and passed < executed:
            pass_rate = 99
        return {
            "available": True, "executed": executed, "passed": passed,
            "failed": failed, "blocked": blocked,
            "pass_rate_pct": pass_rate,
            "executed_at": latest_rec.get("executed_at"),
            "cycle": _cycle_of(latest_rec),
            "suite_run_id": latest_rec.get("run_suite_run_id"),
        }

    pre_release = await _phase_rollup("pre_release")
    post_release = await _phase_rollup("post_release")
    # The project's most recent automated suite run, whatever its release
    # phase — lets the dashboard show a real last run even before a go-live
    # date exists to bucket runs into pre/post-release.
    latest_run = await _phase_rollup("")
    # The suite run before the latest one, so the release card can show movement.
    if latest_run.get("available") and latest_run.get("suite_run_id"):
        _all = await _db.get_execution_records(project_id, source="automated", limit=20000)
        _groups: dict = {}
        for _r in _all:
            if _r.get("run_suite_run_id"):
                _groups.setdefault(_r["run_suite_run_id"], []).append(_r)
        _prior = [g for sid, g in _groups.items() if sid != latest_run["suite_run_id"]]
        if _prior:
            _prev = max(_prior, key=lambda g: max(x["executed_at"] for x in g))
            _pm = _summarize_suite_run(_prev, max(_prev, key=lambda x: x["executed_at"]))
            latest_run["previous_run"] = {k: _pm[k] for k in ("cycle", "pass_rate_pct", "executed", "passed", "failed", "executed_at")}

    def _stage_status(stage: dict, extra_ok: bool = True) -> str:
        if not stage.get("available"):
            return "not_started"
        if not extra_ok:
            return "in_progress"
        return "complete"

    stage_status = {
        "impact_analysis": _stage_status(impact_analysis),
        # A config review that ran but still has high-risk items pending is
        # not "done" - it's the same "must resolve before UAT" bar the
        # High-Risk Pending Decisions box elsewhere on this page already
        # uses. Without this, a 63%-complete workbook with real open
        # decisions read as "Complete" just because a review had been run.
        "config_review": _stage_status(config_review, extra_ok=config_review.get("high_risk_tbd_count", 0) == 0),
        "pre_release": _stage_status(pre_release, extra_ok=pre_release.get("executed", 0) > 0),
        "post_release": _stage_status(post_release, extra_ok=post_release.get("executed", 0) > 0),
    }

    return {
        "available": impact_analysis["available"] or config_review["available"]
                     or pre_release["available"] or post_release["available"],
        "go_live_date": go_live_date,
        "impact_analysis": impact_analysis,
        "config_review": config_review,
        "pre_release": pre_release,
        "post_release": post_release,
        "latest_run": latest_run,
        "stage_status": stage_status,
    }


# ── Environment Profiles (Wave 2 Packet 2.2, ADR-043/060) ───────────────────────

class EnvironmentProfileCreate(BaseModel):
    name: str
    environment_type: str = "test"
    oracle_base_url: str = ""
    oracle_release: str = ""
    credential_ref: str = ""          # a reference/id into a secret store — never a raw secret value
    capability_level: str = "L0"
    allowed_adapter: str = ""
    allowed_action_classes: list[str] = []


@app.get("/api/copilot/projects/{project_id}/environments")
async def copilot_list_environment_profiles(
    project_id: int,
    active_only: bool = True,
    current_user: dict = Depends(get_current_user),
):
    """Default unchanged (active_only=true, matching core.database.list_environment_profiles'
    own default) — existing callers keep seeing only usable profiles. Pass
    ?active_only=false to also see inactive/never-approved ones, as the Automation
    Operations readiness panel does — it needs those to render them as blockers."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    profiles = await _db.list_environment_profiles(project_id, active_only=active_only)
    # credential_ref is a reference/id, never a secret value (enforced at
    # write time by this route's own validation below) — safe to include
    # in the response as-is, matching the exit proof's "references appear,
    # secrets never do" requirement.
    return profiles


@app.post("/api/copilot/projects/{project_id}/environments", status_code=201)
async def copilot_create_environment_profile(
    project_id: int,
    body: EnvironmentProfileCreate,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    """RBAC-gated the same as automation-suite creation (project_admin+) —
    ADR-060 reuses APPROVE_AUTOMATION rather than adding a new permission,
    since both are 'approve something that lets automation touch a real
    Oracle environment' decisions at the same trust tier."""
    from automation.adapter_base import CAPABILITY_LEVELS
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    if body.capability_level not in CAPABILITY_LEVELS:
        raise HTTPException(422, f"capability_level must be one of {CAPABILITY_LEVELS}")
    if body.capability_level == "L4":
        raise HTTPException(422, "L4 is prohibited — no L4 execution path exists")
    if len(body.credential_ref) > 200 or "\n" in body.credential_ref:
        # Not a secrets scanner — a shape sanity check only, so an obvious
        # paste-a-raw-token-here mistake doesn't slip through silently. A raw
        # credential value is the caller's responsibility not to send here;
        # this table is documented and designed to hold a reference only.
        raise HTTPException(422, "credential_ref looks too long/complex to be a reference id")
    profile = await _db.create_environment_profile(
        project_id=project_id, organization_id=project.get("org_id"), name=body.name,
        environment_type=body.environment_type, oracle_base_url=body.oracle_base_url,
        oracle_release=body.oracle_release, credential_ref=body.credential_ref,
        capability_level=body.capability_level, allowed_adapter=body.allowed_adapter,
        allowed_action_classes=body.allowed_action_classes, created_by=current_user["id"],
    )
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.ENVIRONMENT_PROFILE_CREATE, user_id=current_user["id"], project_id=str(project_id),
              resource_id=str(profile["id"]), metadata={"name": body.name, "capability_level": body.capability_level})
    return profile


def _capability_rank(level) -> int:
    """'L3' / 3 / '3' -> 3; anything unreadable -> 4 (fail safe to the strictest)."""
    try:
        return int(str(level).strip().upper().lstrip("L"))
    except (TypeError, ValueError):
        return 4


async def _refuse_fscr_profile(project_id: int, profile_id: int) -> None:
    """VAPT-011: an environment that backs a Fusion (FSCR) connection is approved
    and taken offline only by a platform administrator on the Setup page
    (/api/config-platform/.../connections/{env}/approve|disconnect), never through
    the project owner's environment routes."""
    from core.config_platform import store as _cfg_store
    try:
        has_conn = await asyncio.to_thread(_cfg_store.get_connection, project_id, profile_id)
    except Exception:
        logger.exception("fusion connection lookup failed")
        raise HTTPException(503, "Could not verify this environment. Try again.")
    if has_conn:
        raise HTTPException(409, "This environment backs a Fusion connection. A platform administrator "
                                 "manages its approval on the Setup page.")


@app.post("/api/copilot/projects/{project_id}/environments/{profile_id}/approve")
async def copilot_approve_environment_profile(
    project_id: int,
    profile_id: int,
    body: dict,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    expires_at = (body or {}).get("approval_expires_at")
    await _refuse_fscr_profile(project_id, profile_id)
    existing = await _db.get_environment_profile(project_id, profile_id)
    if not existing:
        raise HTTPException(404, "Environment profile not found")
    # VAPT-011: an approval is bounded. A missing expiry is only accepted below
    # L3 (no live Fusion access); a given expiry must be a future time within 365 days.
    if expires_at is None:
        if _capability_rank(existing.get("capability_level")) >= 3:
            raise HTTPException(422, "approval_expires_at is required for this capability level")
    else:
        if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
            raise HTTPException(422, "approval_expires_at must be a Unix timestamp")
        if not time.time() < expires_at <= time.time() + 366 * 86400:
            raise HTTPException(422, "approval_expires_at must be in the future and within 365 days")
    profile = await _db.approve_environment_profile(
        project_id=project_id, profile_id=profile_id,
        approval_owner_id=current_user["id"], approval_expires_at=expires_at,
    )
    if not profile:
        raise HTTPException(404, "Environment profile not found")
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.ENVIRONMENT_PROFILE_APPROVE, user_id=current_user["id"], project_id=str(project_id),
              resource_id=str(profile_id), metadata={"approval_expires_at": expires_at})
    return profile


@app.post("/api/copilot/projects/{project_id}/environments/{profile_id}/deactivate")
async def copilot_deactivate_environment_profile(
    project_id: int,
    profile_id: int,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    await _refuse_fscr_profile(project_id, profile_id)
    profile = await _db.set_environment_profile_active(
        project_id=project_id, profile_id=profile_id, is_active=False, updated_by=current_user["id"],
    )
    if not profile:
        raise HTTPException(404, "Environment profile not found")
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.ENVIRONMENT_PROFILE_DEACTIVATE, user_id=current_user["id"], project_id=str(project_id),
              resource_id=str(profile_id))
    return profile


# ── Automation Flow Builder (Wave 3 Packet 3.5, ADR-069) ────────────────────────
# First real application of ADR-046's page-module pattern
# (static/pages/flow-builder.js). Routes are a thin HTTP layer over
# core/automation_flow_engine.py and core/automation_object_repository.py —
# no business logic lives here, only project-scoping (get_project_for_user
# for reads, get_project for writes, per backend-api-change.md's checklist)
# and RBAC tier selection, translating each module's exceptions into the
# right HTTP status.
#
# RBAC tiers: authoring a DRAFT (create/edit/submit) doesn't touch a real
# Oracle environment, so it's gated at CREATE_JOB (analyst tier) — the same
# tier test-generation job creation uses. Approving, rejecting, or
# activating a version is the same class of decision as environment-profile
# approval (Packet 2.2) — it's what makes a flow eligible to eventually run
# against Oracle — so those three routes reuse APPROVE_AUTOMATION
# (project_admin+), matching that precedent's own reasoning.
#
# Execution (steps 5-7 of Packet 3.5's exit proof — run through the mock
# adapter, run in a sandbox, review evidence) is NOT wired here — Packet
# 3.4 built the authorization gate (core/flow_execution_gate.py) but no
# execution runtime exists yet to dispatch to. No route here claims to run
# anything.

class AutomationFlowCreate(BaseModel):
    name: str
    module: str = ""
    steps: list = []
    object_refs: list[int] = []
    test_data_refs: list = []
    environment_binding: dict = {}
    preconditions: list = []
    assertions: list = []
    recovery_policy: dict = {}
    source: str = "manual"


class AutomationFlowVersionContentUpdate(BaseModel):
    steps: Optional[list] = None
    object_refs: Optional[list[int]] = None
    test_data_refs: Optional[list] = None
    environment_binding: Optional[dict] = None
    preconditions: Optional[list] = None
    assertions: Optional[list] = None
    recovery_policy: Optional[dict] = None


class AutomationFlowVersionRejectBody(BaseModel):
    reason: str = ""


class FlowGenerateDraftStepsRequest(BaseModel):
    query: str
    module: str = ""


class FlowGenerateFromScenarioRequest(BaseModel):
    scenario_text: str
    module_hint: str = ""
    release: str = ""
    provider: str = ""
    api_key: str = ""
    model: str = ""


class OtmScenarioGenerateFlowRequest(BaseModel):
    canonical_id: str


class AutomationObjectCreate(BaseModel):
    semantic_name: str
    oracle_module: str = ""
    oracle_page: str = ""
    locator_candidates: list = []
    redwood_applicable: bool = True
    classic_applicable: bool = False
    source: str = "manual"


class AutomationObjectLocatorsUpdate(BaseModel):
    locator_candidates: list
    fingerprint_metadata: dict = {}


@app.get("/api/copilot/projects/{project_id}/flows")
async def copilot_list_automation_flows(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    return await flow_engine.list_flows(project_id)


@app.post("/api/copilot/projects/{project_id}/flows", status_code=201)
async def copilot_create_automation_flow(
    project_id: int,
    body: AutomationFlowCreate,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    flow = await flow_engine.create_flow(project_id, body.name, body.module, current_user["id"])
    version = await flow_engine.create_initial_draft(
        project_id, flow["id"], current_user["id"],
        steps=body.steps, object_refs=body.object_refs, test_data_refs=body.test_data_refs,
        environment_binding=body.environment_binding, preconditions=body.preconditions,
        assertions=body.assertions, recovery_policy=body.recovery_policy, source=body.source,
    )
    return {"flow": flow, "version": version}


@app.get("/api/copilot/projects/{project_id}/flows/{flow_id}")
async def copilot_get_automation_flow(
    project_id: int,
    flow_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    flow = await flow_engine.get_flow(project_id, flow_id)
    if not flow:
        raise HTTPException(404, "Flow not found")
    versions = await flow_engine.get_version_history(project_id, flow_id)
    return {"flow": flow, "versions": versions}


@app.get("/api/copilot/projects/{project_id}/flow-versions/compare")
async def copilot_compare_automation_flow_versions(
    project_id: int,
    version_a: int,
    version_b: int,
    current_user: dict = Depends(get_current_user),
):
    """Registered BEFORE the /flow-versions/{version_id} route below —
    FastAPI matches routes in registration order, and a literal path
    segment ('compare') must be checked before a parameterized one or it
    gets swallowed by {version_id}'s int-typed path param (producing a 422
    from failed int coercion instead of ever reaching this handler)."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    try:
        return await flow_engine.compare_versions(project_id, version_a, version_b)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/copilot/projects/{project_id}/flow-versions/{version_id}")
async def copilot_get_automation_flow_version(
    project_id: int,
    version_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    version = await flow_engine.get_version(project_id, version_id)
    if not version:
        raise HTTPException(404, "Flow version not found")
    import core.flow_scenario_lineage as scenario_lineage
    lineage = await scenario_lineage.get_lineage(project_id, version_id)
    if lineage:
        version["lineage"] = lineage
        version["readiness"] = await scenario_lineage.evaluate_readiness(project_id, version_id)
    return version


@app.patch("/api/copilot/projects/{project_id}/flow-versions/{version_id}")
async def copilot_update_automation_flow_version_content(
    project_id: int,
    version_id: int,
    body: AutomationFlowVersionContentUpdate,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """Only legal while the version is still DRAFT — enforced by
    core/automation_flow_engine.py::update_draft_content (two independent
    layers: an application pre-check plus a DB-level WHERE status='DRAFT'
    clause), surfaced here as 409 Conflict."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        return await flow_engine.update_draft_content(project_id, version_id, current_user["id"], **fields)
    except flow_engine.VersionNotEditableError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/generate-draft-steps")
async def copilot_generate_flow_draft_steps_from_kb(
    project_id: int,
    version_id: int,
    body: FlowGenerateDraftStepsRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """Wave 3 Packet 3.10 (ADR-071) — drafts a DRAFT version's steps from an
    existing KB test case matching `body.query` (e.g. "Order to Cash"),
    via core/flow_kb_draft.py. Never invents content — reshapes an existing
    KB test case's own recorded steps. Same DRAFT-only enforcement as the
    PATCH route above (update_draft_content), surfaced the same way."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    import core.automation_flow_engine as flow_engine
    from core.flow_kb_draft import generate_flow_steps_from_kb
    # VAPT-006: scoped to this (owner-verified) project's KB rows + shared rows.
    draft = await asyncio.to_thread(generate_flow_steps_from_kb, body.query, body.module, project_id)
    if not draft:
        raise HTTPException(404, "No matching KB test case found for that description.")

    try:
        version = await flow_engine.update_draft_content(
            project_id, version_id, current_user["id"], steps=draft["steps"],
        )
    except flow_engine.VersionNotEditableError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))

    return {
        "matched": draft["matched"],
        "matched_tc_name": draft["matched_tc_name"],
        "matched_process_name": draft["matched_process_name"],
        "matched_module": draft["matched_module"],
        "version": version,
    }


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/generate-from-scenario")
async def copilot_generate_flow_from_scenario(
    project_id: int,
    version_id: int,
    body: FlowGenerateFromScenarioRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """Wave 3 Packet 3.11 (ADR-073) — the full Scenario-to-Flow pipeline:
    interpret body.scenario_text into structured actions, retrieve the
    best-matching KB test case per action (semantic+keyword, contradiction-
    guarded), fill genuine gaps through the existing grounded generation
    pipeline (only if body.provider/api_key are supplied — otherwise every
    gap cleanly reports UNRESOLVED_ORACLE_INPUT_REQUIRED, never a crash),
    and persist the composed steps via the SAME DRAFT-only
    update_draft_content() the simpler generate-draft-steps route above
    already uses. Same owner-only project check and CREATE_JOB permission
    as that route. Never auto-approves — the draft always still needs the
    existing, unmodified review/approval lifecycle."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    client = None
    if body.provider and body.api_key:
        try:
            from core.test_generator import create_ai_client
            client = create_ai_client(body.provider, body.api_key)
        except Exception as e:
            logger.warning(f"[Scenario-to-Flow] AI client construction failed, degrading to KB-only: {e}")
            client = None

    import core.automation_flow_engine as flow_engine
    from core.scenario_to_flow import generate_flow_from_scenario
    result = await asyncio.to_thread(
        generate_flow_from_scenario, body.scenario_text, project_id,
        body.module_hint or None, body.release or None, None,
        client, body.provider, body.model,
    )

    if result["outcome"] == "NO_SAFE_DRAFT":
        raise HTTPException(
            422,
            f"No safe draft could be assembled: {'; '.join(result['warnings']) or 'every action was unresolved'}",
        )

    try:
        version = await flow_engine.update_draft_content(
            project_id, version_id, current_user["id"], steps=result["steps"],
        )
    except flow_engine.VersionNotEditableError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))

    return {
        "interpreted": result["interpreted"],
        "outcome": result["outcome"],
        "coverage": result["coverage"],
        "warnings": result["warnings"],
        "version": version,
    }


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/generate-from-otm-scenario")
async def copilot_generate_flow_from_otm_scenario(
    project_id: int,
    version_id: int,
    body: OtmScenarioGenerateFlowRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """Wave 3 Packet 1D (ADR-082) — bridges the governed OTM Scenario
    Library to the existing Scenario-to-Flow pipeline. Resolves the
    REGISTERED collection + the exact scenario named by body.canonical_id,
    authorizes via classify_scenario_readiness() (the sole readiness/
    authorization decision — nothing derived from frontend values), builds
    grounded query text from ONLY the scenario's own governed fields, then
    calls the SAME generate_flow_from_scenario() the free-text route above
    uses, unchanged. KB-only in this version — no provider/api_key request
    field exists here; add one only if a genuine need for AI-assisted gap-
    filling surfaces later. REPLACES this DRAFT version's current steps —
    same behavior as generate-from-scenario above; the caller (frontend)
    is responsible for confirming this with the user first when the draft
    already has steps."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    import core.automation_flow_engine as flow_engine
    import core.flow_scenario_lineage as scenario_lineage
    import core.otm_scenario_library as otm_lib
    from core.scenario_to_flow import generate_flow_from_scenario

    version = await flow_engine.get_version(project_id, version_id)
    if not version:
        raise HTTPException(404, "Flow version not found")
    if version["status"] != flow_engine.STATUS_DRAFT:
        raise HTTPException(409, f"version {version_id} is {version['status']}, not DRAFT")

    # ADR-082 Option A (independent-review finding #2): reject regeneration
    # against an already-lineaged version outright, before any generation
    # work runs — never silently replace steps out from under existing
    # lineage. This is a fast pre-check for the common case; the atomic
    # persist below (persist_generated_version) is what actually enforces
    # this under concurrency, via the schema's UNIQUE(version_id) inside
    # one transaction with the steps write.
    if await scenario_lineage.get_lineage(project_id, version_id):
        raise HTTPException(
            409,
            f"version {version_id} already has scenario-library lineage; "
            f"regeneration is not supported — create a new draft instead",
        )

    collection = await otm_lib.get_scenario_library()
    if not collection:
        raise HTTPException(404, "OTM Scenario Library is not currently registered")
    scenario = await otm_lib.get_scenario(collection["id"], body.canonical_id)
    if not scenario:
        raise HTTPException(404, f"scenario {body.canonical_id!r} not found in the OTM Scenario Library")

    readiness_gate = otm_lib.classify_scenario_readiness(scenario)
    if not readiness_gate["allowed"]:
        raise HTTPException(409, readiness_gate["reason"])

    query_text = otm_lib.build_scenario_query_text(scenario)
    result = await asyncio.to_thread(
        generate_flow_from_scenario, query_text, project_id,
        "Transportation Management", None, None,
        None, "", "",
    )

    if result["outcome"] == "NO_SAFE_DRAFT":
        raise HTTPException(
            422,
            f"No safe draft could be assembled: {'; '.join(result['warnings']) or 'every action was unresolved'}",
        )

    # ADR-082 finding #1 — steps and lineage are written together, one
    # transaction, committed only when both succeed (see
    # core/flow_scenario_lineage.py::persist_generated_version).
    try:
        persisted = await scenario_lineage.persist_generated_version(
            project_id, version_id, version["flow_id"], result["steps"],
            scenario, collection, result, current_user["id"],
        )
    except flow_engine.VersionNotEditableError as e:
        raise HTTPException(409, str(e))
    except scenario_lineage.LineageAlreadyExistsError as e:
        # Lost a race against a concurrent generate call that committed
        # first — the pre-check above missed it, the transaction didn't.
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))

    version = persisted["version"]
    lineage = persisted["lineage"]
    readiness = await scenario_lineage.evaluate_readiness(project_id, version_id)

    warnings = list(result["warnings"])
    if readiness_gate["warning"]:
        warnings.append(readiness_gate["warning"])

    return {
        "interpreted": result["interpreted"],
        "outcome": result["outcome"],
        "coverage": result["coverage"],
        "warnings": warnings,
        "version": version,
        "otm_scenario": {
            "canonical_id": scenario["canonical_id"],
            "title": scenario.get("title"),
            "oracle_source_refs": scenario.get("oracle_source_refs"),
            "automation_design_classification": scenario.get("automation_design_classification"),
            "ai_functional_review_status": scenario.get("ai_functional_review_status"),
        },
        "lineage": lineage,
        "readiness": readiness,
    }


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/new-draft", status_code=201)
async def copilot_create_new_draft_flow_version(
    project_id: int,
    version_id: int,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """The single mechanism for both 'propose a content change to an
    ACTIVE version' and 'roll back to an older version' — see
    core/automation_flow_engine.py::create_new_draft_from's own docstring.
    `version_id` in the URL is the base version to clone from (may be the
    current ACTIVE version, or any older one for a rollback). Wave 3
    Packet 1D: if the base version carries OTM Scenario Library lineage,
    create_new_draft_from itself now copies that lineage onto the new
    draft atomically, in the same transaction as the version insert
    (independent-review finding #4 — lineage preservation lives in the
    service function, not only in this route). The get_lineage() call
    below is purely a read for the response shape, after the write has
    already committed."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    import core.flow_scenario_lineage as scenario_lineage
    try:
        new_version = await flow_engine.create_new_draft_from(project_id, version_id, current_user["id"])
    except ValueError as e:
        raise HTTPException(404, str(e))
    lineage = await scenario_lineage.get_lineage(project_id, new_version["id"])
    return {**new_version, "lineage": lineage} if lineage else new_version


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/submit")
async def copilot_submit_automation_flow_version(
    project_id: int,
    version_id: int,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    import core.automation_object_repository as object_repo
    try:
        return await flow_engine.submit_for_review(project_id, version_id, current_user["id"])
    except object_repo.ObjectReferenceError as e:
        raise HTTPException(422, f"cannot submit for review: {e}")
    except flow_engine.LibraryReadinessNotMetError as e:
        raise HTTPException(422, str(e))
    except flow_engine.InvalidTransitionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/approve")
async def copilot_approve_automation_flow_version(
    project_id: int,
    version_id: int,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    # VAPT-023: the author of a flow version cannot approve it.
    version = await _db.get_flow_version(project_id, version_id)
    if (version and version.get("created_by") == current_user["id"]
            and os.environ.get("STUDIO_ALLOW_SELF_APPROVAL", "false").lower() != "true"):
        raise HTTPException(409, "You created this version. Someone else must approve it.")
    try:
        return await flow_engine.approve_version(project_id, version_id, current_user["id"])
    except flow_engine.InvalidTransitionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/reject")
async def copilot_reject_automation_flow_version(
    project_id: int,
    version_id: int,
    body: AutomationFlowVersionRejectBody,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    try:
        return await flow_engine.reject_version(project_id, version_id, current_user["id"], reason=body.reason)
    except flow_engine.InvalidTransitionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/activate")
async def copilot_activate_automation_flow_version(
    project_id: int,
    version_id: int,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_flow_engine as flow_engine
    try:
        return await flow_engine.activate_version(project_id, version_id, current_user["id"])
    except flow_engine.LibraryReadinessNotMetError as e:
        raise HTTPException(409, str(e))
    except flow_engine.InvalidTransitionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/copilot/projects/{project_id}/flow-versions/{version_id}/execute", status_code=202)
async def copilot_execute_automation_flow_version(
    project_id: int,
    version_id: int,
    background_tasks: BackgroundTasks,
    environment: str = "DEMO",
    current_user: dict = Depends(require_permission(Permission.EXECUTE_AUTOMATION)),
):
    """Wave 3 Packet 3.6 (ADR-070) — triggers one run of an ACTIVE
    automation_flow_version through core/flow_execution_engine.py. Follows
    the exact existing job pipeline pattern (Job/JOB_STORE/background_tasks)
    every other job type in this file uses, including the tc-level
    /test-cases/{id}/execute route right above this one. With no live
    Oracle sandbox configured (ENABLE_FUSION_EXECUTION off, the default in
    this environment), this runs through MockAdapter — a real run through
    the real pipeline, honestly labeled as mock in execution_runs.adapter,
    never surfaced to the client as anything else."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    import core.automation_flow_engine as flow_engine
    version = await flow_engine.get_version(project_id, version_id)
    if not version:
        raise HTTPException(404, "Flow version not found")
    if version["status"] != flow_engine.STATUS_ACTIVE:
        raise HTTPException(409, f"Flow version is {version['status']}, not ACTIVE — only an active version may execute.")

    run_id = str(uuid.uuid4())
    adapter_name = "playwright_fusion_v1" if settings.enable_fusion_execution else "mock_v1"
    from core.flow_execution_engine import flow_version_tc_entity_id
    await _db.create_execution_run(
        run_id=run_id, project_id=project_id, tc_entity_id=flow_version_tc_entity_id(version["flow_id"], version_id),
        job_id="", tc_id=f"flow:{version['flow_id']}", environment=environment,
        oracle_release="", adapter=adapter_name, triggered_by=current_user["id"],
        release_phase=_resolve_release_phase(project),
    )

    job_id = str(uuid.uuid4())
    job = Job(job_id=job_id, job_type=JobType.AUTOMATED_EXECUTION,
              params=_safe_params({"run_id": run_id, "version_id": version_id}), project_id=project_id)
    await _track_job(job, current_user["id"])
    background_tasks.add_task(run_flow_execution_job, job_id, run_id, project_id, version_id,
                               environment, current_user["id"])

    logger.info(f"[Flow Execution {job_id[:8]}] Started run {run_id[:8]} for version {version_id}")
    return {"job_id": job_id, "run_id": run_id, "status": "queued"}


@app.get("/api/copilot/projects/{project_id}/objects")
async def copilot_list_automation_objects(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_object_repository as object_repo
    return await object_repo.list_objects(project_id)


@app.post("/api/copilot/projects/{project_id}/objects", status_code=201)
async def copilot_create_automation_object(
    project_id: int,
    body: AutomationObjectCreate,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_object_repository as object_repo
    return await object_repo.create_object(
        project_id, body.semantic_name, body.oracle_module, body.oracle_page,
        body.locator_candidates, current_user["id"],
        redwood_applicable=body.redwood_applicable, classic_applicable=body.classic_applicable,
        source=body.source,
    )


@app.get("/api/copilot/projects/{project_id}/objects/{object_id}")
async def copilot_get_automation_object(
    project_id: int,
    object_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_object_repository as object_repo
    obj = await object_repo.get_object(project_id, object_id)
    if not obj:
        raise HTTPException(404, "Object not found")
    return obj


@app.post("/api/copilot/projects/{project_id}/objects/{object_id}/locators", status_code=201)
async def copilot_update_automation_object_locators(
    project_id: int,
    object_id: int,
    body: AutomationObjectLocatorsUpdate,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """Always appends a new locator version — never overwrites a past one
    (core/automation_object_repository.py's append-only guarantee)."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.automation_object_repository as object_repo
    try:
        return await object_repo.update_locators(
            project_id, object_id, body.locator_candidates, current_user["id"],
            fingerprint_metadata=body.fingerprint_metadata,
        )
    except object_repo.ObjectReferenceError as e:
        raise HTTPException(404, str(e))


# ── Automation Suites (Phase 5) ─────────────────────────────────────────────────

class AutomationSuiteCreate(BaseModel):
    name: str
    description: str = ""
    scope_label: str = ""
    test_definition_ids: list[int]


@app.get("/api/copilot/projects/{project_id}/automation-suites")
async def copilot_list_automation_suites(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Named groups of already-approved executable_test_definitions rows —
    reuses the real approve/execute pipeline entirely, adds no new
    execution semantics. Each suite carries a live member count and, once
    run at least once, a real pass/fail/blocked rollup for its most recent
    run (core.database.get_automation_suites)."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    return await _db.get_automation_suites(project_id)


@app.post("/api/copilot/projects/{project_id}/automation-suites", status_code=201)
async def copilot_create_automation_suite(
    project_id: int,
    body: AutomationSuiteCreate,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    return await _db.create_automation_suite(
        project_id=project_id, name=body.name, description=body.description,
        scope_label=body.scope_label, test_definition_ids=body.test_definition_ids,
    )


@app.post("/api/copilot/projects/{project_id}/automation-suites/{suite_id}/run", status_code=202)
async def copilot_run_automation_suite(
    project_id: int,
    suite_id: int,
    background_tasks: BackgroundTasks,
    release_cycle_id: Optional[int] = None,
    current_user: dict = Depends(require_permission(Permission.EXECUTE_AUTOMATION)),
):
    """Fires one real execution per suite member, sequentially, through the
    exact same pipeline a single-test /execute uses — the only difference is
    every resulting execution_runs row is tagged with a shared suite_run_id
    so the frontend can re-group them into one parent run for progress/
    results rendering (Phase 5 plan §11/§12).

    release_cycle_id (Quarterly Release Cycle pilot, 2026-09-27, optional):
    when the run is launched from a project_release_cycles row, tags every
    resulting execution_runs row with it and uses the cycle's own release
    code instead of the empty string every other caller still passes — the
    same additive pattern suite_id already uses, never required."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    suite = await _db.get_automation_suite(project_id, suite_id)
    if not suite:
        raise HTTPException(404, "Automation suite not found")
    members = await _db.get_suite_member_definitions(suite_id)
    if not members:
        raise HTTPException(422, "This suite has no approved test definitions to run.")

    release_cycle = None
    if release_cycle_id is not None:
        release_cycle = await _db.get_release_cycle_by_id(release_cycle_id)
        if not release_cycle or release_cycle["project_id"] != project_id:
            raise HTTPException(404, "Release cycle not found for this project.")

    suite_run_id = str(uuid.uuid4())
    await _db.set_suite_last_run(suite_id, suite_run_id)
    release_phase = _resolve_release_phase(project)

    queued = []
    for definition in members:
        run_id = str(uuid.uuid4())
        environment = definition.get("environment_binding") or "FUSION_TEST"
        adapter_name = "playwright_fusion_v1" if settings.enable_fusion_execution else "mock_v1"
        await _db.create_execution_run(
            run_id=run_id, project_id=project_id, tc_entity_id=definition["tc_entity_id"],
            job_id=definition["job_id"], tc_id=definition["tc_id"], environment=environment,
            oracle_release=(release_cycle["release"] if release_cycle else ""), adapter=adapter_name,
            triggered_by=current_user["id"], release_phase=release_phase,
        )
        # Tag this run with the parent suite_run_id right away — run_execution_job's
        # complete_execution_run() only rewrites the terminal-status columns, so a
        # value set here survives to completion untouched.
        await _db.set_run_suite_run_id(run_id, suite_run_id)
        # Also tag it with the suite itself (persists past this run being superseded
        # as automation_suites.last_run_id) so get_suite_pass_rate_trend() can find
        # this run later even after a newer suite run overwrites last_run_id.
        await _db.set_run_suite_id(run_id, suite_id)
        if release_cycle:
            await _db.set_run_release_cycle_id(run_id, release_cycle_id)

        job_id = str(uuid.uuid4())
        job = Job(job_id=job_id, job_type=JobType.AUTOMATED_EXECUTION,
                  params=_safe_params({"run_id": run_id, "tc_entity_id": definition["tc_entity_id"],
                                        "suite_run_id": suite_run_id}),
                  project_id=project_id)
        await _track_job(job, current_user["id"])
        background_tasks.add_task(run_execution_job, job_id, run_id, project_id, definition["tc_entity_id"],
                                   definition, environment, current_user["id"])
        queued.append({"job_id": job_id, "run_id": run_id, "tc_id": definition["tc_id"]})

    if release_cycle:
        await _db.update_release_cycle(release_cycle_id, suite_id=suite_id, last_suite_run_id=suite_run_id)

    logger.info(f"[Suite {suite_id}] Run {suite_run_id[:8]} queued {len(queued)} test(s)")
    return {"suite_run_id": suite_run_id, "test_count": len(queued), "queued": queued}


def _tc_sort_key(tc_id: str):
    """Natural order for ids like GL-0012-UK01: prefix, number, then suffix."""
    m = re.match(r"^([A-Za-z]+)-(\d+)(.*)$", tc_id or "")
    return (m.group(1), int(m.group(2)), m.group(3)) if m else (tc_id or "", 0, "")


@app.get("/api/copilot/projects/{project_id}/automation-suites/{suite_id}/operations")
async def copilot_automation_suite_operations(
    project_id: int,
    suite_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Automation Operations inspector data for one suite: failure-triage groups
    (real automation/runner.py failure_classification, bucketed into 3 causes),
    a per-test evidence-state distribution across the suite's last run, and a
    pass-rate trend across every run tagged with this suite (execution_runs.suite_id).
    Kept out of GET .../automation-suites (the list route) deliberately — these are
    3 extra queries per suite, only needed once a suite's inspector panel is opened,
    not on every suite-list render."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    suite = await _db.get_automation_suite(project_id, suite_id)
    if not suite:
        raise HTTPException(404, "Automation suite not found")
    from core.knowledge_graph.evidence_queries import find_test_cases_for_project
    _kg_names = {e["id"]: {"name": e.get("name", ""), "module": (e.get("props") or {}).get("module", "")}
                 for e in find_test_cases_for_project(str(project_id))}
    failure_triage, evidence_distribution, pass_rate_trend, members = await asyncio.gather(
        _db.get_suite_failure_triage(project_id, suite_id),
        _db.get_suite_evidence_distribution(project_id, suite_id),
        _db.get_suite_pass_rate_trend(project_id, suite_id),
        _db.get_suite_member_definitions(suite_id),
    )
    return {
        "suite_id": suite_id,
        "failure_triage": failure_triage,
        "evidence_distribution": evidence_distribution,
        "pass_rate_trend": pass_rate_trend,
        # Trimmed — the inspector's Tests tab needs identity/status only, not
        # each member's full steps_json (get_suite_member_definitions parses
        # that for the /run route's own use, not for display here). "id" is
        # kept (unlike steps_json) so a Tests-tab row can be clicked through
        # to GET .../test-definitions/{id} for its own full step detail.
        "members": sorted([
            {"id": m["id"], "tc_id": m["tc_id"], "tc_entity_id": m["tc_entity_id"],
             "environment_binding": m["environment_binding"], "version": m["version"],
             "status": m["status"],
             "name": _kg_names.get(m["tc_entity_id"], {}).get("name", ""),
             "module": _kg_names.get(m["tc_entity_id"], {}).get("module", "")}
            for m in members
        ], key=lambda m: (m["module"], _tc_sort_key(m["tc_id"]))),
    }


@app.get("/api/copilot/projects/{project_id}/test-definitions/{definition_id}")
async def copilot_test_definition_detail(
    project_id: int,
    definition_id: int,
    current_user: dict = Depends(get_current_user),
):
    """One executable test definition's full detail (real recorded steps +
    test data) - backs the Automation Operations suite inspector's Tests tab,
    where clicking a member test opens this instead of only its identity row.
    Separate from the suite operations route (which deliberately drops
    steps_json for every member at once) since this is only ever fetched
    for one test at a time, on demand."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    definition = await _db.get_executable_test_definition_by_id(project_id, definition_id)
    if not definition:
        raise HTTPException(404, "Test definition not found")
    return definition


# ── Chat session endpoints ────────────────────────────────────────────────────

@app.get("/api/copilot/sessions")
async def copilot_list_sessions(
    type: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """List recent chat sessions for the authenticated user. Optional
    ?type=qa|test_gen filters by session_type (default: all types, preserving
    existing behavior for callers that don't pass it)."""
    return await _db.get_chat_sessions(current_user["id"], session_type=type)


@app.post("/api/copilot/sessions", status_code=201)
async def copilot_create_session(
    body: CopilotSessionCreate,
    current_user: dict = Depends(get_current_user),
):
    """Create a new chat session (optionally linked to a project)."""
    if body.project_id:   # client claim: verify before a session is created carrying it
        try:
            await resolve_scope(current_user, body.project_id)
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")
    session = await _db.create_chat_session(
        user_id=current_user["id"],
        project_id=body.project_id,
        title=body.title,
    )
    return session


@app.get("/api/copilot/sessions/{session_id}/messages")
async def copilot_get_messages(
    session_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Fetch all messages in a session (user must own it)."""
    await _get_session_or_404(session_id, current_user["id"])
    return await _db.get_chat_messages(session_id)


@app.delete("/api/copilot/sessions/{session_id}")
async def copilot_delete_session(
    session_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Delete a chat session and its messages."""
    await _get_session_or_404(session_id, current_user["id"])
    async with __import__("aiosqlite").connect(str(_db.DB_PATH)) as conn:
        await conn.execute("DELETE FROM copilot_chat_messages WHERE session_id=?", (session_id,))
        await conn.execute("DELETE FROM copilot_chat_sessions WHERE id=?", (session_id,))
        await conn.commit()
    return {"deleted": True}


# ── Chat (RAG query) endpoint ─────────────────────────────────────────────────

@app.post("/api/copilot/chat", dependencies=[_REQUIRE_CREATE_JOB])
async def copilot_chat(
    body: CopilotChatRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Main copilot chat endpoint. Runs the full RAG pipeline:
      embed → search ChromaDB → role prompt → LLM → return answer + sources.
    Creates a new session automatically if session_id is not provided.
    """
    from core.copilot.rag.query_engine import (
        answer_query, DEFAULT_LLM_PROVIDER, DEFAULT_LLM_MODEL,
    )

    # Tenant scope: body.project_id selects the per-project client-document
    # collection (customer FDDs / config workbooks) that answer_query() reads.
    # It is a client-supplied claim — verify it against this user's visible
    # projects first, otherwise any user could read another tenant's uploaded
    # documents by guessing a project id.
    if body.project_id:
        try:
            await resolve_scope(current_user, body.project_id)
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")

    # Resolve / create session
    session_id = body.session_id
    if not session_id:
        session = await _db.create_chat_session(
            user_id=current_user["id"],
            project_id=body.project_id,
            title=body.message[:60],
        )
        session_id = session["id"]
    else:
        await _get_session_or_404(session_id, current_user["id"])

    # Validate role
    from core.copilot.rag.role_prompts import ROLES, DEFAULT_ROLE
    role = body.role if body.role in ROLES else DEFAULT_ROLE

    # Fetch recent session context (last 4 exchanges) for multi-turn awareness
    prior_messages = await _db.get_chat_messages(session_id, limit=8)
    session_context = [
        {"role": m["role"], "content": m["content"]}
        for m in prior_messages[-8:]
    ]

    # Save the user's message
    await _db.save_chat_message(
        session_id=session_id,
        role="user",
        content=body.message,
        user_role=role,
    )

    # Run RAG pipeline in a thread (sync LLM calls)
    try:
        result = await asyncio.to_thread(
            answer_query,
            question=body.message,
            role=role,
            project_id=body.project_id,
            provider=body.provider or DEFAULT_LLM_PROVIDER,
            model=body.model or DEFAULT_LLM_MODEL,
            session_context=session_context,
        )
    except RuntimeError as exc:
        from core.cost_tracker import CostLimitError as _CostLimit
        if isinstance(exc, _CostLimit):
            raise HTTPException(429, "The platform's daily AI cost limit has been reached. "
                                     "Try again after it resets at 00:00 UTC.")
        # Raw provider text can carry key fragments / quota details — log it,
        # return a fixed message (CLAUDE.md "Errors" rule).
        logger.error("[Copilot] RAG pipeline error: %s", exc)
        raise HTTPException(502, "The Copilot could not reach its language-model provider. "
                                 "Please try again shortly or contact an administrator.")

    # Save assistant's response
    saved_msg = await _db.save_chat_message(
        session_id=session_id,
        role="assistant",
        content=result["answer"],
        sources=result.get("sources", []),
        nav_steps=result.get("nav_prefix") or None,
        user_role=role,
    )

    import re as _re
    def _sanitize(text: str) -> str:
        """Remove control characters that break JSON serialization."""
        return _re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text) if text else text

    return {
        "session_id":          session_id,
        "message_id":          saved_msg["id"],
        "answer":              _sanitize(result["answer"]),
        "intent":              result["intent"],
        "module":              result["module"],
        "ui_type":             result["ui_type"],
        "sources":             result.get("sources", []),
        "chunks_used":         result.get("chunks_used", 0),
        "latency_ms":          result.get("latency_ms", 0),
        "rag_active":          result.get("rag_active", False),
        # grounded=False means NO approved source backed this answer (the answer
        # itself carries a visible banner); grounding_status says why.
        "grounded":            result.get("grounded", False),
        "grounding_status":    result.get("grounding_status", "no_sources_found"),
        "role":                role,
        "suggested_questions": result.get("suggested_questions", []),
    }


# ─── Conversational Test-Case Generation Chat ─────────────────────────────────
# Entirely separate from /api/copilot/chat (RAG Q&A) — no intent conflation.
# Primary call path is the local Claude Code CLI (billed against the
# machine's Claude Code subscription login, not a metered API key) — user's
# explicit choice, 2026-07-10, to move this feature off metered API calls.
# Falls back to the metered Claude+OpenAI pool only if Claude Code itself
# fails (CLI missing, process error, timeout) — never the full 6-provider
# cascade the other 4 features use, and costs nothing extra when no metered
# key is configured (same "skip cleanly" behavior every provider already has).

_TEST_CHAT_PRIMARY_PROVIDER = "claude_code"
_TEST_CHAT_PRIMARY_MODEL = "sonnet"
_TEST_CHAT_PROVIDERS = ["anthropic", "openai"]  # metered fallback pool only
_TEST_CHAT_ALLOWED_EXT = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".csv"}


class TestChatMessageRequest(BaseModel):
    session_id: Optional[int] = None
    project_id: Optional[int] = None
    message:    str = Field(..., min_length=1, max_length=10_000)


def _test_chat_resolve_provider():
    """Return (client, provider, model) — always Claude Code as the primary
    call path. No upfront availability check the way the old metered-only
    version had (get_enterprise_providers() can't see a CLI login) — if
    Claude Code isn't actually usable, that surfaces as a call-time failure
    which _call_with_provider_fallback then falls through to the metered
    pool for, same as any other provider failure."""
    return None, _TEST_CHAT_PRIMARY_PROVIDER, _TEST_CHAT_PRIMARY_MODEL


async def _test_chat_extract_with_fallback(parsed) -> dict:
    """extract_requirements() has no provider-fallback of its own (that only
    exists in the later generation step) — confirmed live (2026-07-10): a
    broken Anthropic key made every extraction section fail with no retry on
    OpenAI, silently returning 0 BPs/0 FRs instead of trying the fallback
    this feature promises.

    Extraction specifically tries the metered API pool FIRST, Claude Code
    LAST — the reverse of every other call in this feature. Measured live
    (2026-07-11): a lightweight Claude Code call on this same document
    returned in 5.1s, but the real, full REQUIREMENTS_SCHEMA extraction
    prompt (what _extract_section actually sends) did not complete within
    280s over the CLI — vs. ~76-90s/section via the direct Anthropic API
    this morning. Claude Code stays as the no-metered-key-needed fallback
    (slow but always available), not the default, for this one heavy call
    specifically. Routing (classify_intent, max_tokens=300) stays
    Claude-Code-first — that one genuinely is small and fast. Scoped
    generation turned out to be the SAME heavy call class as extraction, not
    the fast one — see _test_chat_generate_with_fallback below, added after
    a real chat generation request ("test cases for Sales Order Creation to
    Shipping") exceeded the 60s client timeout twice via Claude Code CLI
    (2026-07-11)."""
    candidates = get_enterprise_providers(providers=_TEST_CHAT_PROVIDERS) + \
        [(_TEST_CHAT_PRIMARY_PROVIDER, "", _TEST_CHAT_PRIMARY_MODEL)]
    last_exc = None
    for provider, api_key, model in candidates:
        try:
            client = None if provider == _TEST_CHAT_PRIMARY_PROVIDER else create_ai_client(provider, api_key)
            requirements = await asyncio.to_thread(extract_requirements, client, provider, model, parsed, {})
            if requirements.get("business_processes") or requirements.get("functional_requirements"):
                return requirements
            logger.warning("[TestChat] %s extraction returned empty inventory, trying next provider", provider)
        except Exception as exc:
            logger.warning("[TestChat] %s extraction failed: %s", provider, exc)
            last_exc = exc
    if last_exc:
        raise HTTPException(500, f"Could not extract requirements on any configured provider: {last_exc}")


async def _test_chat_generate_with_fallback(gen_fn):
    """Same metered-pool-first, Claude-Code-last ordering as
    _test_chat_extract_with_fallback and for the same reason: scoped/
    no-inventory test-case generation sends the same large, JSON-schema-
    dense, multi-step-mandate prompt extraction does — not a small routing
    call — so it hits the same Claude Code CLI slowness on heavy prompts.
    `gen_fn` is called as gen_fn(client, provider, model) and must return
    the generation result dict — falls through to the next candidate not
    just on a raised exception but also when the result reports failure
    (ok=False or an empty tcs list), mirroring
    _test_chat_extract_with_fallback's "empty inventory, trying next
    provider" behavior rather than only reacting to exceptions."""
    candidates = get_enterprise_providers(providers=_TEST_CHAT_PROVIDERS) + \
        [(_TEST_CHAT_PRIMARY_PROVIDER, "", _TEST_CHAT_PRIMARY_MODEL)]
    logger.info("[TestChat] Generation provider order: %s", [c[0] for c in candidates])
    last_result = None
    last_exc = None
    for provider, api_key, model in candidates:
        _t0 = time.monotonic()
        try:
            client = None if provider == _TEST_CHAT_PRIMARY_PROVIDER else create_ai_client(provider, api_key)
            logger.info("[TestChat] Trying %s/%s for generation...", provider, model)
            result = await asyncio.to_thread(gen_fn, client, provider, model)
            elapsed = time.monotonic() - _t0
            if result.get("ok") and result.get("tcs"):
                logger.info("[TestChat] %s generated %d test case(s) in %.1fs (source=%s)",
                            provider, len(result["tcs"]), elapsed, result.get("source"))
                return result
            logger.warning("[TestChat] %s generation returned no test cases (%.1fs), trying next provider",
                            provider, elapsed)
            last_result = result
        except Exception as exc:
            logger.warning("[TestChat] %s generation failed after %.1fs: %s",
                            provider, time.monotonic() - _t0, exc)
            last_exc = exc
    if last_result is not None:
        return last_result
    raise HTTPException(500, f"Could not generate test cases on any configured provider: {last_exc}")
    raise HTTPException(500, "Extraction returned no business processes or requirements on any configured provider.")


async def _test_chat_get_inventory(session_id: int) -> Optional[dict]:
    """Walk a session's messages for the single 'inventory' payload (the
    extracted requirements from the first upload/paste in this session)."""
    messages = await _db.get_chat_messages(session_id)
    for m in messages:
        payload = m.get("payload")
        if payload and payload.get("kind") == "inventory":
            return payload
    return None


async def _test_chat_get_working_set(session_id: int) -> list:
    """Assemble the running set of generated test cases across a session:
    union every 'test_cases'-kind payload, deduped by (requirement_id,
    test_type) so a 'regenerate' action supersedes an earlier case for the
    same slot instead of duplicating it at export time."""
    messages = await _db.get_chat_messages(session_id)
    by_key: dict = {}
    for m in messages:
        payload = m.get("payload")
        if not payload or payload.get("kind") != "test_cases":
            continue
        for tc in payload.get("test_cases", []):
            key = (tc.get("requirement_id", ""), tc.get("test_type", ""), tc.get("tc_name", ""))
            by_key[key] = tc  # later message wins — supersedes an earlier case for the same slot
    return list(by_key.values())


@app.post("/api/test-chat/upload", dependencies=[_REQUIRE_CREATE_JOB])
async def test_chat_upload(
    file: UploadFile = File(...),
    session_id: Optional[int] = Form(default=None),
    project_id: Optional[int] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Upload a document (PDF/Word/Excel/CSV) to seed or continue a test-gen
    chat session. Extracts requirements once, stores the inventory as the
    session's first (or next) assistant message, and returns a natural-
    language summary for the frontend to render as the opening chat turn."""
    ext = Path(file.filename).suffix.lower()
    if ext not in _TEST_CHAT_ALLOWED_EXT:
        raise HTTPException(
            422,
            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(_TEST_CHAT_ALLOWED_EXT))}",
        )
    # VAPT-025: stop at the size cap while reading instead of buffering the whole body first.
    contents = await _read_upload_limited(file, MAX_FILE_SIZE_MB)
    if len(contents) == 0:
        raise HTTPException(422, "File is empty.")

    if session_id:
        _existing = await _get_session_or_404(session_id, current_user["id"])
        # VAPT-005 / SEC-044: a stored session's project_id is re-checked on
        # every reuse — membership may have been revoked since it was created.
        if _existing.get("project_id"):
            try:
                await resolve_scope(current_user, _existing["project_id"])
            except ScopeDeniedError:
                raise HTTPException(status_code=404, detail="Project not found.")
    elif project_id:
        # VAPT-005: the form's project_id is a client-supplied claim; verify it
        # exactly as /api/test-chat/message does before a session carries it.
        try:
            await resolve_scope(current_user, project_id)
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")

    file_path = await _write_temp_file(file.filename, contents)

    if not session_id:
        session = await _db.create_chat_session(
            user_id=current_user["id"], project_id=project_id,
            title=file.filename, session_type="test_gen",
        )
        session_id = session["id"]

    await _db.save_chat_message(
        session_id=session_id, role="user", content=f"Uploaded: {file.filename}", user_role="user",
    )

    try:
        parsed = await asyncio.to_thread(parse_document, file_path)
        requirements = await _test_chat_extract_with_fallback(parsed)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[TestChat] Extraction failed: %s", exc)
        raise _server_error(500, 'Could not extract requirements from the document.')

    bps = requirements.get("business_processes", [])
    frs = requirements.get("functional_requirements", [])
    summary = (
        f"Found **{len(bps)} business process{'es' if len(bps) != 1 else ''}** and "
        f"**{len(frs)} functional requirement{'s' if len(frs) != 1 else ''}** in {file.filename}.\n\n"
        + "\n".join(f"- {bp.get('name')}" for bp in bps[:15])
        + (f"\n- …and {len(bps) - 15} more" if len(bps) > 15 else "")
        + "\n\nWant me to generate cases for all of them, or a specific process/requirement?"
    )
    inventory_payload = {"kind": "inventory", **requirements}
    saved_msg = await _db.save_chat_message(
        session_id=session_id, role="assistant", content=summary,
        user_role="functional_consultant", payload=inventory_payload,
    )

    return {
        "session_id": session_id,
        "message_id": saved_msg["id"],
        "answer": summary,
        "inventory": inventory_payload,
    }


@app.post("/api/test-chat/message", dependencies=[_REQUIRE_CREATE_JOB])
async def test_chat_message(
    body: TestChatMessageRequest,
    current_user: dict = Depends(get_current_user),
):
    """Main conversational turn: classify intent against the session's
    inventory + history, dispatch to scoped generation / export / a plain
    reply, save and return the assistant's response."""
    if body.session_id:
        session = await _get_session_or_404(body.session_id, current_user["id"])
        session_id = body.session_id
        # VAPT-005 / SEC-044: re-verify the stored project claim on every
        # reuse (sessions created before the upload-route check, or after a
        # membership revocation, must not keep scoping KB reads to it).
        if session.get("project_id"):
            try:
                await resolve_scope(current_user, session["project_id"])
            except ScopeDeniedError:
                raise HTTPException(status_code=404, detail="Project not found.")
    else:
        # G1-1 Step 2 — body.project_id is a client-supplied claim; verify it
        # against this user's actual DB-recorded project visibility before a
        # session is ever created carrying it (previously trusted as-is, so
        # a user could create a session claiming a project_id they cannot
        # see, and every downstream KB-scoped read in this session would
        # then be scoped to that unverified project).
        if body.project_id:
            try:
                await resolve_scope(current_user, body.project_id)
            except ScopeDeniedError:
                raise HTTPException(status_code=404, detail="Project not found.")
        session = await _db.create_chat_session(
            user_id=current_user["id"], project_id=body.project_id,
            title=body.message[:60], session_type="test_gen",
        )
        session_id = session["id"]
    # G1-1 Step 1 — scopes KB few-shot grounding below to this session's own
    # project instead of the whole KB (core/knowledge_base.py's tenant gate).
    _chat_project_id = session.get("project_id")

    await _db.save_chat_message(session_id=session_id, role="user", content=body.message, user_role="user")

    _t_start = time.monotonic()
    client, provider, model = _test_chat_resolve_provider()
    inventory = await _test_chat_get_inventory(session_id)
    history = await _db.get_chat_messages(session_id, limit=20)
    logger.info("[TestChat] Session %s: received message %r (has_inventory=%s)",
                session_id, body.message[:200], bool(inventory))

    from core.chat_router import classify_intent, looks_like_pasted_document

    intent = await asyncio.to_thread(
        classify_intent, client, provider, model, body.message, inventory, history, _TEST_CHAT_PROVIDERS,
    )
    action = intent["action"]
    logger.info("[TestChat] Session %s: classified action=%s process_id=%s fr_ids=%s test_type=%s (%.1fs)",
                session_id, action, intent.get("process_id"), intent.get("fr_ids"),
                intent.get("test_type"), time.monotonic() - _t_start)

    reply_text = ""
    payload = None

    try:
        if action == "extract_from_text" or looks_like_pasted_document(body.message):
            from core.document_parser import ParsedDocument
            parsed = ParsedDocument(raw_text=body.message, filename="pasted-text", doc_type_hint="AUTO")
            requirements = await _test_chat_extract_with_fallback(parsed)
            bps = requirements.get("business_processes", [])
            frs = requirements.get("functional_requirements", [])
            reply_text = (
                f"Found **{len(bps)} business process{'es' if len(bps) != 1 else ''}** and "
                f"**{len(frs)} functional requirement{'s' if len(frs) != 1 else ''}** in that text. "
                "Want me to generate cases for all of them, or a specific one?"
            )
            payload = {"kind": "inventory", **requirements}

        elif action in ("generate_all", "generate_scoped", "generate_more", "regenerate"):
            if not inventory:
                # No document uploaded yet, but the user named a process/
                # requirement directly ("test cases for Order-to-Cash") —
                # check the existing validated library first, fall back to
                # general Oracle Fusion knowledge, only ask to upload if
                # neither produces anything. Never claim "upload required"
                # when the library or the model can actually just answer.
                from core.chat_test_generator import generate_without_inventory
                result = await _test_chat_generate_with_fallback(
                    lambda c, p, m: generate_without_inventory(
                        c, p, m, body.message,
                        test_type=intent.get("test_type"),
                        allowed_providers=_TEST_CHAT_PROVIDERS,
                        caller_project_id=_chat_project_id,
                    )
                )
                tcs = result.get("tcs", [])
                if result.get("ok") and tcs:
                    source = result.get("source")
                    if source == "kb_reuse":
                        reply_text = (
                            f"Found {len(tcs)} existing, SME-validated test case(s) in the library for this — "
                            "no new generation needed:"
                        )
                    else:
                        reply_text = (
                            f"Nothing in the existing library for this yet, so here are {len(tcs)} test case(s) "
                            "based on standard Oracle Fusion knowledge — **not verified against your own "
                            "documentation**. Upload an FDD/TDD for cases grounded in your actual configuration."
                        )
                    payload = {"kind": "test_cases", "action": action, "source": source, "test_cases": tcs}
                else:
                    reply_text = (
                        "I don't have anything in the existing library for that, and couldn't generate a "
                        "confident answer from general knowledge either — upload a document or paste "
                        "requirements so I have something concrete to work from."
                    )
            else:
                from core.chat_test_generator import generate_for_scope
                result = await _test_chat_generate_with_fallback(
                    lambda c, p, m: generate_for_scope(
                        c, p, m, inventory, {"project_id": _chat_project_id},
                        process_id=intent.get("process_id"),
                        fr_ids=intent.get("fr_ids") or None,
                        test_type=intent.get("test_type"),
                        count=intent.get("count"),
                        feedback=intent.get("feedback") if action == "regenerate" else None,
                        allowed_providers=_TEST_CHAT_PROVIDERS,
                    )
                )
                tcs = result.get("tcs", [])
                if result.get("ok") and tcs:
                    reply_text = intent.get("reply_hint") or f"Generated {len(tcs)} test case(s)."
                    payload = {"kind": "test_cases", "action": action, "scope": {
                        "process_id": intent.get("process_id"), "fr_ids": intent.get("fr_ids"),
                    }, "test_cases": tcs}
                else:
                    reply_text = "I couldn't generate cases for that scope — the requested process/requirement may not exist in this session's inventory."

        elif action == "export":
            reply_text = (intent.get("reply_hint") or "Exporting now.") + \
                f" Download: /api/test-chat/sessions/{session_id}/export?format={intent.get('export_format', 'xlsx')}"

        elif action == "list_inventory":
            if not inventory:
                reply_text = "Nothing extracted yet — upload a document or paste requirements first."
            else:
                bps = inventory.get("business_processes", [])
                frs = inventory.get("functional_requirements", [])
                reply_text = f"Current inventory: {len(bps)} business processes, {len(frs)} functional requirements.\n\n" + \
                    "\n".join(f"- {bp.get('id')}: {bp.get('name')}" for bp in bps)

        else:  # "chat"
            reply_text = intent.get("reply_hint") or "Could you rephrase that?"

    except Exception as exc:
        logger.error("[TestChat] Action '%s' failed: %s", action, exc)
        reply_text = f"Something went wrong handling that: {exc}"

    saved_msg = await _db.save_chat_message(
        session_id=session_id, role="assistant", content=reply_text,
        user_role="functional_consultant", payload=payload,
    )
    logger.info("[TestChat] Session %s: action=%s complete in %.1fs total (payload_kind=%s)",
                session_id, action, time.monotonic() - _t_start,
                payload.get("kind") if payload else None)

    return {
        "session_id": session_id,
        "message_id": saved_msg["id"],
        "answer": reply_text,
        "action": action,
        "payload": payload,
    }


@app.get("/api/test-chat/sessions/{session_id}/export")
async def test_chat_export(
    session_id: int,
    format: str = "xlsx",
    current_user: dict = Depends(get_current_user),
):
    """Export a test-gen chat session's assembled working set. Excel is the
    default/primary format, built via build_excel_chat — a simplified 2-sheet
    workbook (Summary + Test Cases) purpose-built for this feature, not the
    batch flow's build_excel (which assumes a document-driven job with real
    scenario counts and a known release, neither of which chat-generated
    cases have). Word/JSON available via ?format=. Also queues the working
    set for SME review — generated-but-unreviewed chat cases must go through
    the same gate as the batch flow (queue_for_review), never save_direct."""
    _tc_session = await _get_session_or_404(session_id, current_user["id"])
    working_set = await _test_chat_get_working_set(session_id)
    if not working_set:
        raise HTTPException(400, "No test cases generated in this session yet.")

    inventory = await _test_chat_get_inventory(session_id)
    if inventory:
        requirements = {k: v for k, v in inventory.items() if k != "kind"}
    else:
        # No document was ever uploaded in this session — cases came from
        # generate_without_inventory() (KB-reuse or general-knowledge
        # fallback), which never produces an "inventory" payload since
        # there's no document to extract from. Export must not hard-require
        # one just because the batch/upload flow always has it — synthesize
        # a minimal requirements dict from the working set itself so export
        # (and the mandatory SME review queue call right below) still work.
        modules = {tc.get("module") for tc in working_set if tc.get("module")}
        module = next(iter(modules), "AUTO") if len(modules) == 1 else "AUTO"
        req_ids = sorted({tc.get("requirement_id", "") for tc in working_set if tc.get("requirement_id")})
        requirements = {
            "module": module, "release": "AUTO",
            "business_processes": [],
            "functional_requirements": [{"id": rid, "process_id": "", "description": rid} for rid in req_ids],
        }
    test_data = {"test_cases": working_set}
    params = {
        "module": requirements.get("module", "AUTO"),
        "oracle_release": requirements.get("release", "26B"),
        "doc_type": "TDD",
        "client_name": "",
    }
    job_id = f"testchat-{session_id}"
    elapsed = 0

    kb = KnowledgeBase()
    stats = {"source": "test_chat", "chunks_attempted": len(working_set), "chunks_failed": 0}
    try:
        rq = await asyncio.to_thread(kb.queue_for_review, requirements, test_data, params, stats,
                                      project_id=_tc_session.get("project_id"))
        logger.info("[TestChat] Session %s: %d cases queued for SME review (%d duplicates skipped)",
                    session_id, rq.get("queued", 0), rq.get("duplicates_skipped", 0))
    except Exception as exc:
        logger.warning("[TestChat] queue_for_review failed (export still proceeds): %s", exc)

    if format == "json":
        path = await asyncio.to_thread(build_json, requirements, test_data, params, str(OUTPUT_DIR), elapsed)
        media_type = "application/json"
    elif format == "docx" or format == "word":
        path = await asyncio.to_thread(build_word, requirements, test_data, params, job_id, str(OUTPUT_DIR))
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        path = await asyncio.to_thread(build_excel_chat, requirements, test_data, params, job_id, str(OUTPUT_DIR))
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    filename = Path(path).name
    return FileResponse(
        path=path, media_type=media_type, filename=filename,
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@app.post("/api/copilot/messages/{message_id}/feedback")
async def copilot_message_feedback(
    message_id: int,
    body: MessageFeedback,
    current_user: dict = Depends(get_current_user),
):
    """Submit thumbs-up / thumbs-down feedback on a copilot message."""
    if not await _db.update_message_feedback(message_id, body.feedback, user_id=current_user["id"]):
        # Not found, or the message belongs to someone else's chat session: same answer for both.
        raise HTTPException(status_code=404, detail="Message not found")
    return {"ok": True}


# ── Roles list ────────────────────────────────────────────────────────────────

@app.get("/api/copilot/roles")
async def copilot_list_roles():
    """Return available copilot roles with their display labels."""
    from core.copilot.rag.role_prompts import ROLE_LABELS
    return [{"id": k, "label": v} for k, v in ROLE_LABELS.items()]


# ── Client document upload ────────────────────────────────────────────────────

@app.post("/api/copilot/projects/{project_id}/upload", dependencies=[_REQUIRE_CREATE_JOB])
async def copilot_upload_client_doc(
    project_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """
    Upload a client-specific document (FDD, config workbook, etc.).
    The file is parsed, chunked, embedded and upserted into the
    project-specific ChromaDB collection.
    """
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    # Validate extension
    allowed = {".pdf", ".docx", ".xlsx", ".txt"}
    suffix  = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"File type {suffix} not supported. Use: {allowed}")

    # Save to upload dir
    safe_name = f"cp_{project_id}_{uuid.uuid4().hex[:8]}{suffix}"
    save_path = UPLOAD_DIR / safe_name
    # VAPT-025: stop reading at the 20 MB cap; VAPT-007: refuse a .docx/.xlsx
    # decompression bomb before the background ingester parses it.
    content   = await _read_upload_limited(file, 20)
    await _reject_zip_bomb(content)
    async with aiofiles.open(save_path, "wb") as fh:
        await fh.write(content)

    # Kick off background ingestion
    background_tasks.add_task(
        _ingest_client_doc_bg,
        str(save_path),
        project_id,
        file.filename or safe_name,
        current_user["id"],
    )
    return {"status": "queued", "filename": file.filename, "project_id": project_id}


def _ingest_client_doc_bg(file_path: str, project_id: int, original_name: str, user_id: int):
    """Background task: parse → chunk → embed → upsert to client collection."""
    import asyncio
    from core.copilot.ingestion.client_docs import extract_client_doc_text
    from core.copilot.embeddings import chunk_text, embed_texts
    from core.copilot.vector_store import upsert_chunks, COLLECTION_CLIENT, url_hash as make_hash
    import time

    col_name = COLLECTION_CLIENT.format(project_id=project_id)
    try:
        # (parse_document returns a dataclass with no .get() — the old inline
        # parsing raised AttributeError on every upload; see client_docs.py)
        raw_text = extract_client_doc_text(file_path)
        if not raw_text.strip():
            logger.warning("[Copilot] Client doc parse returned empty: %s", original_name)
            return

        chunks     = chunk_text(raw_text)
        embeddings = embed_texts(chunks)
        file_hash  = make_hash(file_path + original_name)

        docs = []
        for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
            docs.append({
                "id":        f"{file_hash}_{i}",
                "embedding": emb,
                "text":      chunk,
                "metadata":  {
                    "url":          "",   # was the server-side upload path, which then surfaced in citations
                    "url_hash":     file_hash,
                    "title":        original_name[:200],
                    "source_type":  "client_doc",
                    "project_id":   str(project_id),
                    "chunk_index":  str(i),
                    "ingested_at":  str(int(time.time())),
                }
            })
        upsert_chunks(col_name, docs)
        logger.info(
            "[Copilot] Ingested client doc '%s' → %d chunks into project %d",
            original_name, len(docs), project_id,
        )
    except Exception as e:
        logger.error("[Copilot] Client doc ingestion error (%s): %s", original_name, e)
    finally:
        _cleanup_file(file_path)


# ── Admin: ingestion control + knowledge base stats ───────────────────────────

@app.get("/api/copilot/admin/stats")
async def copilot_admin_stats(current_user: dict = Depends(get_current_user)):
    """Return copilot knowledge base + ingestion statistics."""
    db_stats = await _db.get_copilot_stats()
    # Add vector store chunk counts
    try:
        from core.copilot.vector_store import get_collection_stats
        db_stats["vector_store"] = get_collection_stats()
    except Exception:
        db_stats["vector_store"] = {}
    # Scheduler status
    try:
        from core.copilot.ingestion.scheduler import is_running
        db_stats["ingestion_running"] = is_running()
    except Exception:
        db_stats["ingestion_running"] = False
    return db_stats


@app.post("/api/copilot/admin/ingest/trigger")
async def copilot_admin_trigger_ingestion(
    run_type: str = "full",
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """
    Manually trigger YouTube + Oracle docs ingestion.
    run_type: 'full' or 'incremental'.
    """
    if run_type not in ("full", "incremental", "product_docs", "release"):
        raise HTTPException(400, "run_type must be 'full', 'incremental', 'product_docs', or 'release'")
    try:
        from core.copilot.ingestion.scheduler import trigger_manual, is_running
        if run_type not in ("product_docs", "release") and is_running():
            return {"status": "already_running", "message": "Ingestion is already in progress"}
        started = trigger_manual(run_type)
        if started:
            return {"status": "started", "run_type": run_type}
        return {"status": "already_running", "message": "Ingestion is already in progress"}
    except Exception as e:
        logger.error("[Copilot] Ingestion trigger error: %s", e)
        raise _server_error(500, 'Failed to trigger ingestion.')


@app.post("/api/copilot/admin/ingest/product-docs")
async def copilot_ingest_product_docs(
    pillar: str = "",
    guide: str = "",
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """
    Trigger Oracle product documentation ingestion in the background.
    Crawls Using/Implementing guides for all ~75 priority guides across 7 pillars.
    Optional filters: pillar (e.g. 'HCM', 'Financials', 'SCM') or guide code (e.g. 'faugl').
    """
    try:
        import threading
        from core.copilot.ingestion.oracle_product_docs_ingester import (
            run_product_docs_ingestion, GUIDE_CATALOG
        )

        def _run():
            run_product_docs_ingestion(pillar_filter=pillar, guide_filter=guide)

        t = threading.Thread(target=_run, daemon=True, name="product_docs_api")
        t.start()
        guides_in_scope = len([g for g in GUIDE_CATALOG
                                if (not pillar or g[2].lower() == pillar.lower())
                                and (not guide or g[0] == guide)])
        return {
            "status": "started",
            "guides_in_scope": guides_in_scope,
            "pillar_filter": pillar or "all",
            "guide_filter": guide or "all",
            "message": f"Ingesting {guides_in_scope} Oracle product docs guides in background",
        }
    except Exception as e:
        logger.error("[Copilot] Product docs trigger error: %s", e)
        raise _server_error(500, 'Failed to trigger product docs ingestion.')


@app.get("/api/copilot/admin/ingest/product-docs/catalog")
async def copilot_product_docs_catalog(current_user: dict = Depends(get_current_user)):
    """List all guide codes in the product docs catalog."""
    try:
        from core.copilot.ingestion.oracle_product_docs_ingester import GUIDE_CATALOG
        by_pillar: dict = {}
        for code, title, pillar, product, url in GUIDE_CATALOG:
            if pillar not in by_pillar:
                by_pillar[pillar] = []
            by_pillar[pillar].append({"code": code, "title": title, "product": product})
        return {"total": len(GUIDE_CATALOG), "by_pillar": by_pillar}
    except Exception as e:
        return _server_error_body('Could not load the catalog.')


@app.get("/api/copilot/admin/ingest/status")
async def copilot_admin_ingest_status(current_user: dict = Depends(get_current_user)):
    """Return whether an ingestion run is currently active."""
    try:
        from core.copilot.ingestion.scheduler import is_running
        return {"ingestion_running": is_running()}
    except Exception:
        return {"ingestion_running": False}


@app.get("/api/copilot/admin/ingest/logs")
async def copilot_admin_ingest_logs(
    limit: int = 20,
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """Return recent ingestion run logs."""
    return await _db.get_ingestion_logs(limit=min(limit, 100))


@app.post("/api/release-ingestion/trigger")
async def release_ingestion_trigger(
    oracle_release: str = Form(default="26B"),
    force: bool = Form(default=False),
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """
    Trigger background ingestion of Oracle Cloud Readiness pages for a release.
    Returns immediately — ingestion runs in a background thread.
    """
    try:
        from core.copilot.ingestion.scheduler import trigger_manual
        started = trigger_manual(run_type="release", oracle_release=oracle_release.strip().upper())
        if not started:
            return JSONResponse({"started": False, "message": "Ingestion already running — try again later"})
        return JSONResponse({
            "started": True,
            "oracle_release": oracle_release.strip().upper(),
            "message": f"Oracle {oracle_release.upper()} release ingestion started in background. Check /api/release-ingestion/status for progress.",
        })
    except Exception as e:
        raise _server_error(500, 'Failed to start ingestion.')


@app.get("/api/release-ingestion/status")
async def release_ingestion_status(current_user: dict = Depends(get_current_user)):
    """Return ingestion state for all configured releases."""
    try:
        from core.copilot.ingestion.release_ingester import get_ingestion_state
        from core.copilot.ingestion.scheduler import _release_ingestion_running, AUTO_INGEST_RELEASES
        state = get_ingestion_state()
        releases = {}
        for release in AUTO_INGEST_RELEASES:
            release = release.strip().upper()
            info = state.get("ingested_releases", {}).get(release)
            releases[release] = {
                "ingested": info is not None,
                "last_ingested_at": info.get("last_ingested_at") if info else None,
                "pages_fetched": info.get("pages_fetched", 0) if info else 0,
                "chunks_created": info.get("chunks_created", 0) if info else 0,
                "kb_entries_saved": info.get("kb_entries_saved", 0) if info else 0,
                "ai_agents_found": info.get("ai_agents_found", 0) if info else 0,
            }
        return {
            "ingestion_running": _release_ingestion_running,
            "releases": releases,
            "auto_ingest_releases": AUTO_INGEST_RELEASES,
        }
    except Exception as e:
        return _server_error_body('Could not load the catalog.')


@app.post("/api/readiness/ingest")
async def readiness_ingest_trigger(
    background_tasks: BackgroundTasks,
    releases: Optional[str] = None,
    pillars:  Optional[str] = None,
    force:    bool = False,
    fetch_details: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """
    Trigger a crawl of Oracle Cloud readiness What's New documentation.
    Persists structured KB entries from all product guides.
    - releases: comma-separated e.g. "26A,26B,26C" (default: all recent)
    - pillars:  comma-separated e.g. "HCM,Finance" (default: all)
    - force:    re-ingest even if already done
    - fetch_details: also fetch individual feature description pages (slower)
    """
    try:
        from core.copilot.ingestion.oracle_readiness_ingester import ingest_all_readiness, get_status
        status = get_status()
        if status.get("running"):
            return {"status": "already_running", "current": status}

        rel_list   = [r.strip().upper() for r in releases.split(",")] if releases else None
        pillar_list = [p.strip() for p in pillars.split(",")]  if pillars  else None

        def _run():
            ingest_all_readiness(
                releases=rel_list,
                pillars=pillar_list,
                force=force,
                fetch_details=fetch_details,
                max_workers=3,
            )

        background_tasks.add_task(_run)
        return {
            "status": "started",
            "releases": rel_list or "all",
            "pillars":  pillar_list or "all",
            "force":    force,
            "message":  "Readiness docs ingestion started. Poll /api/readiness/status for progress.",
        }
    except Exception as e:
        logger.exception("Error starting readiness ingestion")
        raise _server_error(500, 'Failed to start readiness ingestion.')


@app.get("/api/readiness/status")
async def readiness_ingest_status(current_user: dict = Depends(get_current_user)):
    """Return current state of Oracle readiness docs ingestion."""
    try:
        from core.copilot.ingestion.oracle_readiness_ingester import get_status
        return get_status()
    except Exception as e:
        return _server_error_body('Could not read ingestion status.')


@app.get("/api/readiness/catalog")
async def readiness_catalog(current_user: dict = Depends(get_current_user)):
    """List all guides in the ingestion catalog."""
    try:
        from core.copilot.ingestion.oracle_readiness_ingester import _GUIDE_CATALOG
        by_release: dict = {}
        for area, release, dirp, pillar, prod in _GUIDE_CATALOG:
            by_release.setdefault(release, []).append({"pillar": pillar, "product": prod, "area": area})
        return {"total": len(_GUIDE_CATALOG), "by_release": by_release}
    except Exception as e:
        return _server_error_body('Could not load the catalog.')


@app.get("/api/copilot/admin/sources")
async def copilot_admin_sources(
    limit: int = 100,
    module: Optional[str] = None,
    status: Optional[str] = None,
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """List ingested knowledge sources with optional filters."""
    return await _db.get_knowledge_sources(limit=min(limit, 500), module=module, status=status)


# ─── Static Frontend ──────────────────────────────────────────────────────────

# ─── Platform Services API ────────────────────────────────────────────────────

@app.get("/api/platform/roles")
async def get_rbac_roles(current_user: dict = Depends(get_current_user)):
    """Return available RBAC roles and their permissions."""
    from core.rbac import _ROLE_PERMISSIONS, Permission
    return {
        "roles": {
            role: [p.value for p in perms]
            for role, perms in _ROLE_PERMISSIONS.items()
            if role != "user"  # hide legacy alias
        },
        "your_role": current_user.get("role", "user"),
    }


@app.get("/api/audit")
async def get_audit_trail(
    event_type: str = "",
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
):
    """Query the immutable audit log (org_admin or super_admin only).

    G1-1 Step 2: previously any org_admin could read the ENTIRE platform's
    audit log across every tenant/org (no project/org filter was ever
    applied here, despite audit_log rows carrying project_id). Fixed by
    scoping non-privileged callers to their DB-recorded visible projects
    (core.scope_context.visible_project_ids — the same org-visibility rule
    get_project_for_user/get_visible_projects already enforce elsewhere),
    never a caller-supplied project filter. Privileged users (the super_admin
    role) keep the unrestricted platform-wide view.

    Known, accepted narrowing: a non-privileged org_admin now sees ONLY
    project-scoped rows (project_id in their visible set) — platform-level
    events with no project_id (e.g. login/logout) are no longer returned to
    them, since audit_log has no org_id column to filter those by instead.
    Fail-closed is preferred over leaking another org's platform events."""
    from core.rbac import require_permission, Permission, has_permission
    from core.audit import get_audit_log

    if not has_permission(current_user, Permission.VIEW_AUDIT):
        raise HTTPException(status_code=403, detail="Insufficient permissions — VIEW_AUDIT required")

    project_ids = await visible_project_ids(current_user)  # None = unrestricted (privileged)
    entries = await get_audit_log(
        project_ids=project_ids,
        event_type=event_type or None,
        limit=min(limit, 500),
    )
    # PRIV-022: rows carry the actor's id only; the email is resolved here, at
    # read time, for accounts this viewer may see.
    from core.audit import attach_actor_emails
    entries = await attach_actor_emails(entries, current_user)
    return {"entries": entries, "count": len(entries)}


@app.get("/api/admin/kb/quarantine")
async def get_kb_quarantine(
    module: str = "",
    page: int = 1,
    page_size: int = 25,
    current_user: dict = Depends(require_permission(Permission.MANAGE_INGESTION)),
):
    """Wave 3 Packet 1A (ADR-076) — dedicated, read-only, paginated,
    bounded quarantine inspection. Never reachable from generation,
    Scenario-to-Flow, or Flow Builder paths — those only ever see
    eligibility_status='ELIGIBLE' content via core/database.py's gated
    retrieval functions."""
    from core.kb_quarantine_inspection import list_quarantined_test_cases
    from core.audit import audit_log, AuditEvent

    result = await asyncio.to_thread(list_quarantined_test_cases, module or None, page, page_size,
                                     await visible_project_ids(current_user))
    try:
        audit_log(AuditEvent.KB_ELIGIBILITY_QUARANTINE_VIEWED,
                   user_id=current_user.get("id", 0), project_id="",
                   resource_id=module or "*",
                   metadata={"page": page, "page_size": page_size, "total": result["total"]})
    except Exception:
        pass
    return result


@app.get("/api/admin/kb/design-references")
async def get_kb_design_references_admin(
    module: str = "",
    page: int = 1,
    page_size: int = 25,
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """Dedicated, read-only admin view for the OTM 500-Case Source-Grounded
    Design Library (and any future design-reference source) — deliberately
    separate from /api/admin/kb/quarantine. Quarantine means rejected or
    unsafe content; design references are intentionally retained,
    source-grounded reference material that was never queued for SME
    review, so it gets its own surface rather than being folded into the
    quarantine UI (core/kb_quarantine_inspection.py explicitly excludes
    content_class='DESIGN_REFERENCE' rows now)."""
    from core.kb_design_references import list_design_references_admin
    from core.audit import audit_log, AuditEvent

    result = await asyncio.to_thread(list_design_references_admin, module or None, page, page_size)
    try:
        audit_log(AuditEvent.KB_ELIGIBILITY_QUARANTINE_VIEWED,
                   user_id=current_user.get("id", 0), project_id="",
                   resource_id=f"design_references:{module or '*'}",
                   metadata={"page": page, "page_size": page_size, "total": result["total"]})
    except Exception:
        pass
    return result


@app.get("/api/copilot/projects/{project_id}/kb/design-references")
async def get_kb_design_references_search(
    project_id: int,
    query: str = "",
    module: str = "",
    page: int = 1,
    page_size: int = 25,
    include_overlapping: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """The ONLY interactive search surface for design-reference content
    (core/kb_design_references.py::search_design_references) — reachable
    only when a caller explicitly hits this route (the "Include design
    references" toggle), never from normal KB search, test generation
    reuse, Scenario-to-Flow, Flow Builder, or exports. Project-ownership
    checked the same way every other project-scoped route in this app is
    (get_project_for_user) — the underlying KB content itself is global
    (no project_id column, same as every other KB retrieval path in this
    codebase), so this check's role is authorization (only a legitimate
    project member can reach this content), not per-tenant content
    partitioning, since there is nothing tenant-specific to partition."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    from core.kb_design_references import search_design_references
    return await asyncio.to_thread(
        search_design_references, query, module or None, page, page_size, include_overlapping
    )


# ── Wave 3 Packet 1C — Governed OTM Scenario Library ───────────────────────

@app.post("/api/admin/otm-scenario-library/register")
async def register_otm_scenario_library(
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """Idempotent, concurrency-safe registration of the frozen 28-scenario
    OTM Scenario Library content baseline (core/otm_scenario_library.py). Admin-
    gated, not project-scoped — this registers the shared, governed
    collection once; per-project environment overlays and journey drafts
    are separate, project-scoped concepts below."""
    import core.otm_scenario_library as otm_lib

    try:
        result = await otm_lib.register_scenario_library(actor_id=current_user["id"])
    except otm_lib.InvalidScenarioLibraryContentError as e:
        raise HTTPException(422, str(e))
    except otm_lib.ScenarioLibraryConflictError as e:
        raise HTTPException(409, str(e))
    return result


@app.get("/api/admin/otm-scenario-library/inspect-dependents")
async def inspect_otm_scenario_library_dependents(
    collection_key: str,
    content_hash: str,
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """Read-only: what a rollback of this exact generation would remove.
    Call before /rollback so the admin reviews the blast radius first."""
    import core.otm_scenario_library as otm_lib
    result = await otm_lib.inspect_scenario_library_dependents(collection_key, content_hash)
    if result is None:
        raise HTTPException(404, "No collection found for that (collection_key, content_hash)")
    return result


class OtmScenarioLibraryRollbackRequest(BaseModel):
    collection_key: str
    content_hash: str
    confirm: bool = False


@app.post("/api/admin/otm-scenario-library/rollback")
async def rollback_otm_scenario_library(
    body: OtmScenarioLibraryRollbackRequest,
    current_user: dict = Depends(require_super_admin()),  # VAPT-012: platform-global, not a tenant (org_admin) action
):
    """Controlled, admin-only, confirmed rollback of one EXACT
    (collection_key, content_hash) generation — never a casual frontend
    delete control (no UI wires to this route). Deletes dependent scenario/
    journey-step/overlay/journey-draft rows, soft-marks the collection
    ROLLED_BACK, writes an audit event, idempotent, never touches another
    collection."""
    import core.otm_scenario_library as otm_lib
    try:
        result = await otm_lib.rollback_scenario_library(
            body.collection_key, body.content_hash, current_user["id"], confirm=body.confirm,
        )
    except otm_lib.InvalidScenarioLibraryContentError as e:
        raise HTTPException(422, str(e))
    return result


@app.get("/api/copilot/projects/{project_id}/otm-scenario-library")
async def get_otm_scenario_library_for_project(
    project_id: int,
    journey: str = "",
    maturity: str = "",
    classification: str = "",
    current_user: dict = Depends(get_current_user),
):
    """Org-visibility-checked read of the governed scenario library (28
    scenarios, with title + Oracle source snapshot, + the 10-step
    conceptual journey). No Run/Automate action exists for this
    collection anywhere in the API — nothing in it is executable,
    regardless of automation_design_classification."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    import core.otm_scenario_library as otm_lib

    collection = await otm_lib.get_scenario_library()
    if not collection:
        raise HTTPException(404, "OTM Scenario Library is not registered yet")

    if journey or maturity or classification:
        collection["scenarios"] = await otm_lib.list_scenarios(
            collection["id"], journey_name=journey or None,
            source_maturity=maturity or None,
            automation_design_classification=classification or None,
        )

    overlay = await otm_lib.get_project_overlay(project_id, collection["id"])
    collection["project_overlay"] = overlay
    draft = await otm_lib.get_project_journey_draft(project_id, collection["id"])
    collection["project_journey_draft"] = draft
    return collection


@app.get("/api/copilot/projects/{project_id}/integration-status")
async def get_integration_status(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Integration Status Dashboard — the platform's known Oracle Fusion
    integration touchpoints and their last-scan status, for one project.
    Same org-visibility check as every other project-scoped read. See
    core/integration_status.py for what's real (data/integration_catalog.json)
    vs. synthesized (deterministic cross-module pairs) and why."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    from core.integration_dashboard import dashboard
    return await asyncio.to_thread(dashboard, project_id, await _integration_demo_allowed(project, current_user),
                                   project.get("modules_scope"))


async def _integration_demo_allowed(project: dict, current_user: dict) -> bool:
    """The demo integration catalogue is shown only to a demo account, or for a
    project a demo account owns. Everyone else sees their project's real
    integration records (or an honest empty list). See core/integration_dashboard.py."""
    from core.seed_accounts import CORE_ACCOUNTS
    demo = {a["email"].lower() for a in CORE_ACCOUNTS if a.get("role") != "super_admin"}
    if (current_user.get("email") or "").lower() in demo:
        return True
    owner_id = project.get("user_id")
    if owner_id:
        try:
            owner = await _db.get_user_by_id(int(owner_id))
        except Exception:
            owner = None
        if owner and (owner.get("email") or "").lower() in demo:
            return True
    return False


@app.post("/api/copilot/projects/{project_id}/integration-status/{integration_id}/defect")
async def create_integration_defect(
    project_id: int,
    integration_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Files a defect record for one failing row of the Integration Status
    Dashboard. Local, persisted (core/integration_defects.py) — not a live
    Jira push; that path is core/jira_exporter.py and needs the user's own
    Jira credentials via the Jira export modal. Idempotent: re-posting for
    an integration that already has a defect returns the existing record."""
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    from core.integration_dashboard import dashboard as _ig_dashboard
    dashboard = await asyncio.to_thread(_ig_dashboard, project_id,
                                        await _integration_demo_allowed(project, current_user))
    row = next((i for i in dashboard["integrations"] if i["id"] == integration_id), None)
    if not row:
        raise HTTPException(404, "Integration not found")
    if row["status"] != "fail":
        raise HTTPException(422, "This integration is not currently failing.")

    from core.integration_defects import create_defect
    record = await asyncio.to_thread(
        create_defect, integration_id, row["name"], row.get("failure_reason", ""),
        current_user.get("email", ""), str(project_id),
    )
    return record


# ── Overlay validation ────────────────────────────────────────────────────
# PUT is FULL REPLACEMENT, never merge: whatever survives validation here
# becomes the entire stored overlay. A field omitted or blank in the
# request is REMOVED from storage — see core.otm_scenario_library.
# save_project_overlay's docstring. If a future need for partial updates
# arises, add a separate PATCH route rather than changing PUT's semantics.
#
# Validation itself is NOT duplicated here — core.otm_scenario_library.
# validate_overlay_strict() is the single canonical implementation, called
# both by this Pydantic model (the HTTP boundary) and by
# save_project_overlay() (the service-layer boundary), so a direct
# in-process caller can never bypass the rules an HTTP caller is held to.


class OtmScenarioLibraryOverlayUpdate(BaseModel):
    overlay: dict = Field(default_factory=dict)

    @field_validator("overlay", mode="before")
    @classmethod
    def _validate_overlay(cls, v):
        import core.otm_scenario_library as otm_lib
        try:
            return otm_lib.validate_overlay_strict(v)
        except otm_lib.OverlayValidationError as e:
            raise ValueError(str(e))


@app.get("/api/copilot/projects/{project_id}/otm-scenario-library/overlay")
async def get_otm_scenario_library_overlay(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")

    import core.otm_scenario_library as otm_lib
    collection = await otm_lib.get_scenario_library()
    if not collection:
        raise HTTPException(404, "OTM Scenario Library is not registered yet")
    return await otm_lib.get_project_overlay(project_id, collection["id"])


@app.put("/api/copilot/projects/{project_id}/otm-scenario-library/overlay")
async def put_otm_scenario_library_overlay(
    project_id: int,
    body: OtmScenarioLibraryOverlayUpdate,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    """Owner-only write (org_admin may VIEW via GET above but not write —
    see core.otm_scenario_library.ORG_ADMIN_CAN_EDIT_PROJECT_OVERLAY) — same
    owner-only pattern as automation-flow creation routes. FULL
    REPLACEMENT semantics: submit every field you want to keep, including
    ones you aren't changing — anything omitted or blank is cleared. Never
    modifies otm_scenario_library_scenarios/otm_scenario_library_collections; writes only into
    this project's own overlay row."""
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")

    import core.otm_scenario_library as otm_lib
    collection = await otm_lib.get_scenario_library()
    if not collection:
        raise HTTPException(404, "OTM Scenario Library is not registered yet")

    try:
        result = await otm_lib.save_project_overlay(
            project_id, collection["id"], body.overlay, current_user["id"],
            org_id=project.get("org_id"),
        )
    except otm_lib.OverlayValidationError as e:
        raise HTTPException(422, str(e))
    return result


# ── Project-scoped journey drafts ─────────────────────────────────────────
# Global otm_scenario_library_journey_steps is immutable; every route below reads/
# writes only otm_scenario_library_project_journey_drafts, scoped to this project.
# GET follows org-visibility (get_project_for_user); every mutation is
# owner-only (get_project), matching the overlay routes above exactly.

async def _otm_scenario_library_or_404():
    import core.otm_scenario_library as otm_lib
    collection = await otm_lib.get_scenario_library()
    if not collection:
        raise HTTPException(404, "OTM Scenario Library is not registered yet")
    return collection


@app.get("/api/copilot/projects/{project_id}/otm-scenario-library/journey-draft")
async def get_otm_scenario_library_journey_draft(
    project_id: int,
    current_user: dict = Depends(get_current_user),
):
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Project not found")
    import core.otm_scenario_library as otm_lib
    collection = await _otm_scenario_library_or_404()
    return await otm_lib.get_project_journey_draft(project_id, collection["id"])


class OtmScenarioLibraryDraftAddRequest(BaseModel):
    canonical_id: str
    expected_revision: int
    position: Optional[int] = None


class OtmScenarioLibraryDraftReplaceRequest(BaseModel):
    step_key: str
    new_canonical_id: str
    expected_revision: int


class OtmScenarioLibraryDraftReorderRequest(BaseModel):
    step_keys: List[str]
    expected_revision: int


class OtmScenarioLibraryDraftResetRequest(BaseModel):
    expected_revision: int


def _handle_otm_scenario_library_draft_error(e: Exception):
    """Every journey-draft mutation route funnels its exception through
    this: InvalidScenarioLibraryContentError (bad scenario id, malformed reorder,
    etc) -> 422; DraftRevisionConflictError (someone else's edit landed
    first — see core.otm_scenario_library._write_draft_with_revision) -> 409,
    the signal the frontend uses to reload the latest draft rather than
    silently discarding the user's edit or retrying blind."""
    import core.otm_scenario_library as otm_lib
    if isinstance(e, otm_lib.DraftRevisionConflictError):
        raise HTTPException(409, str(e))
    if isinstance(e, otm_lib.InvalidScenarioLibraryContentError):
        raise HTTPException(422, str(e))
    raise e


@app.post("/api/copilot/projects/{project_id}/otm-scenario-library/journey-draft/scenarios", status_code=201)
async def add_otm_scenario_library_journey_draft_scenario(
    project_id: int,
    body: OtmScenarioLibraryDraftAddRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.otm_scenario_library as otm_lib
    collection = await _otm_scenario_library_or_404()
    try:
        return await otm_lib.add_scenario_to_draft(
            project_id, collection["id"], body.canonical_id, body.expected_revision, current_user["id"],
            position=body.position, org_id=project.get("org_id"),
        )
    except (otm_lib.InvalidScenarioLibraryContentError, otm_lib.DraftRevisionConflictError) as e:
        _handle_otm_scenario_library_draft_error(e)


@app.delete("/api/copilot/projects/{project_id}/otm-scenario-library/journey-draft/scenarios/{step_key}")
async def remove_otm_scenario_library_journey_draft_scenario(
    project_id: int,
    step_key: str,
    expected_revision: int,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.otm_scenario_library as otm_lib
    collection = await _otm_scenario_library_or_404()
    try:
        return await otm_lib.remove_step_from_draft(
            project_id, collection["id"], step_key, expected_revision, current_user["id"],
            org_id=project.get("org_id"),
        )
    except (otm_lib.InvalidScenarioLibraryContentError, otm_lib.DraftRevisionConflictError) as e:
        _handle_otm_scenario_library_draft_error(e)


@app.patch("/api/copilot/projects/{project_id}/otm-scenario-library/journey-draft/scenarios")
async def replace_otm_scenario_library_journey_draft_scenario(
    project_id: int,
    body: OtmScenarioLibraryDraftReplaceRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.otm_scenario_library as otm_lib
    collection = await _otm_scenario_library_or_404()
    try:
        return await otm_lib.replace_step_in_draft(
            project_id, collection["id"], body.step_key, body.new_canonical_id,
            body.expected_revision, current_user["id"], org_id=project.get("org_id"),
        )
    except (otm_lib.InvalidScenarioLibraryContentError, otm_lib.DraftRevisionConflictError) as e:
        _handle_otm_scenario_library_draft_error(e)


@app.put("/api/copilot/projects/{project_id}/otm-scenario-library/journey-draft/order")
async def reorder_otm_scenario_library_journey_draft(
    project_id: int,
    body: OtmScenarioLibraryDraftReorderRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.otm_scenario_library as otm_lib
    collection = await _otm_scenario_library_or_404()
    try:
        return await otm_lib.reorder_project_journey_draft(
            project_id, collection["id"], body.step_keys, body.expected_revision,
            current_user["id"], org_id=project.get("org_id"),
        )
    except (otm_lib.InvalidScenarioLibraryContentError, otm_lib.DraftRevisionConflictError) as e:
        _handle_otm_scenario_library_draft_error(e)


@app.post("/api/copilot/projects/{project_id}/otm-scenario-library/journey-draft/reset")
async def reset_otm_scenario_library_journey_draft(
    project_id: int,
    body: OtmScenarioLibraryDraftResetRequest,
    current_user: dict = Depends(require_permission(Permission.CREATE_JOB)),
):
    project = await _db.get_project(project_id, current_user["id"])
    if not project:
        raise HTTPException(404, "Project not found")
    import core.otm_scenario_library as otm_lib
    collection = await _otm_scenario_library_or_404()
    try:
        return await otm_lib.reset_project_journey_draft(
            project_id, collection["id"], body.expected_revision, current_user["id"],
            org_id=project.get("org_id"),
        )
    except (otm_lib.InvalidScenarioLibraryContentError, otm_lib.DraftRevisionConflictError) as e:
        _handle_otm_scenario_library_draft_error(e)


@app.get("/api/admin/kb/eligibility-audit")
async def get_kb_eligibility_audit(
    kb_entry_id: str = "",
    run_id: str = "",
    limit: int = 100,
    current_user: dict = Depends(require_permission(Permission.MANAGE_INGESTION)),
):
    """Wave 3 Packet 1A (ADR-076) — reads the eligibility-lifecycle slice
    of the existing immutable audit log (core/audit.py), not a new table."""
    from core.audit import get_audit_log

    resource_id = kb_entry_id or run_id or None
    # Tenant scope: org_admin is a tenant-level role — only audit rows of the
    # caller's visible projects (None = platform admin, unrestricted), the same
    # rule GET /api/audit applies.
    entries = await get_audit_log(resource_id=resource_id, limit=min(limit, 500),
                                  project_ids=await visible_project_ids(current_user))
    entries = [e for e in entries if str(e.get("event", "")).startswith("kb_eligibility")]
    return {"entries": entries, "count": len(entries)}


@app.get("/api/admin/kb/eligibility-health")
async def get_kb_eligibility_health(
    current_user: dict = Depends(require_permission(Permission.MANAGE_INGESTION)),
):
    """Pre-push hardening: the KB-eligibility governance detail (requested/
    active enforcement state, readiness, pending counts, affected/unready
    modules) that GET /health used to expose to any unauthenticated caller.
    Moved here behind the same RBAC gate (Permission.MANAGE_INGESTION) as
    every other KB admin route — GET /api/admin/kb/quarantine,
    /design-references, /eligibility-audit. Live recheck each call (cheap
    COUNT queries), not a startup snapshot, so drift after boot is still
    visible here."""
    kb_eligibility = {
        "globally_requested": bool(settings.enforce_kb_eligibility),
        # Startup (see lifespan()) already refuses to boot with either the
        # global flag or a listed module unready, so "active" is trustworthy
        # as the raw setting for the lifetime of this process — it never
        # silently falls back to unfiltered.
        "globally_active": bool(settings.enforce_kb_eligibility),
    }
    try:
        from core.kb_eligibility import (
            check_eligibility_readiness, get_enforced_modules, check_module_eligibility_readiness,
        )
        readiness = await asyncio.to_thread(check_eligibility_readiness)
        kb_eligibility["ready"] = readiness["ready"]  # repo-wide (global-mode) readiness
        kb_eligibility["pending_review_count"] = readiness["pending_review_count"]
        kb_eligibility["affected_modules"] = list(readiness["pending_by_module"].keys())

        enforced_modules = sorted(get_enforced_modules())
        kb_eligibility["enforced_modules"] = enforced_modules
        ready_modules, unready_modules, pending_by_enforced_module = [], [], {}
        for _m in enforced_modules:
            _mr = await asyncio.to_thread(check_module_eligibility_readiness, _m)
            (ready_modules if _mr["ready"] else unready_modules).append(_m)
            pending_by_enforced_module[_m] = _mr["pending_review_count"]
        kb_eligibility["ready_modules"] = ready_modules
        kb_eligibility["unready_modules"] = unready_modules
        kb_eligibility["pending_by_enforced_module"] = pending_by_enforced_module
    except Exception as _kb_elig_err:
        kb_eligibility["error"] = str(_kb_elig_err)

    return kb_eligibility


@app.get("/api/telemetry/dashboard")
async def get_telemetry_dashboard(
    days: int = 7,
    project_id: str = "",
    current_user: dict = Depends(get_current_user),
):
    """Return structured telemetry: cost, latency, quality, error rate."""
    from core.telemetry import Telemetry
    project_id = project_id.strip()
    if project_id:
        # A caller-supplied project filter is a claim, not a fact: another tenant's
        # per-project cost and latency must not be readable by guessing its id.
        try:
            await resolve_scope(current_user, project_id)
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")
    elif not is_privileged_user(current_user):
        # With no project_id this is the platform-wide aggregate across every
        # tenant's cost/latency/error data - that's a platform-admin view, not
        # something any signed-in user should see by omitting the filter.
        raise HTTPException(status_code=403, detail="Platform-wide telemetry requires a project_id or admin access.")
    return await Telemetry().get_dashboard(days=max(1, min(days, 90)), project_id=project_id)


@app.get("/api/prompts")
async def list_prompts(current_user: dict = Depends(get_current_user)):
    """List all named prompts with active version metadata."""
    from core.prompt_store import PromptStore
    return {"prompts": PromptStore().list_prompts()}


@app.get("/api/prompts/{name}/versions")
async def list_prompt_versions(name: str, current_user: dict = Depends(get_current_user)):
    """List all versions for a named prompt."""
    from core.prompt_store import PromptStore
    versions = PromptStore().list_versions(name)
    if not versions:
        raise HTTPException(status_code=404, detail=f"No versions found for prompt '{name}'")
    return {"name": name, "versions": versions}


@app.post("/api/prompts/{name}/versions", status_code=201)
async def create_prompt_version(
    name: str,
    body: dict,
    current_user: dict = Depends(get_current_user),
):
    """Create a new version of a named prompt (does not activate it)."""
    from core.rbac import has_permission, Permission
    from core.audit import audit_log, AuditEvent
    from core.prompt_store import PromptStore

    # Prompts are PLATFORM assets shared by every tenant (e.g. the scenario builder's
    # system prompt), so changing them is a platform-administrator action - a
    # tenant's project_admin could otherwise rewrite what every other tenant's
    # generations are told to do.
    # VAPT-004: super_admin role only.
    if not is_super_admin(current_user):
        raise HTTPException(status_code=403, detail="This action is restricted to super administrators.")

    template = body.get("template", "")
    template = template.strip() if isinstance(template, str) else ""
    if not template:
        raise HTTPException(status_code=400, detail="template is required")

    ps = PromptStore()
    vid = ps.create_version(name, template, notes=body.get("notes", ""), created_by=current_user["id"])
    audit_log(AuditEvent.PROMPT_ACTIVATE, user_id=current_user["id"],
              resource_id=name, metadata={"version_id": vid, "action": "create"})
    return {"name": name, "version_id": vid, "status": "created"}


@app.post("/api/prompts/{name}/activate/{version_id}")
async def activate_prompt_version(
    name: str,
    version_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Activate a specific prompt version."""
    from core.rbac import has_permission, Permission
    from core.audit import audit_log, AuditEvent
    from core.prompt_store import PromptStore

    if not is_super_admin(current_user):  # platform-wide asset, see create_prompt_version
        raise HTTPException(status_code=403, detail="This action is restricted to super administrators.")

    ok = PromptStore().activate(name, version_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Version not found")
    audit_log(AuditEvent.PROMPT_ACTIVATE, user_id=current_user["id"],
              resource_id=name, metadata={"version_id": version_id, "action": "activate"})
    return {"name": name, "version_id": version_id, "status": "activated"}


@app.post("/api/prompts/{name}/rollback")
async def rollback_prompt(name: str, current_user: dict = Depends(get_current_user)):
    """Rollback a named prompt to its previous active version."""
    from core.rbac import has_permission, Permission
    from core.audit import audit_log, AuditEvent
    from core.prompt_store import PromptStore

    if not is_super_admin(current_user):  # platform-wide asset, see create_prompt_version
        raise HTTPException(status_code=403, detail="This action is restricted to super administrators.")

    ok = PromptStore().rollback(name)
    if not ok:
        raise HTTPException(status_code=400, detail="No previous version to roll back to")
    audit_log(AuditEvent.PROMPT_ACTIVATE, user_id=current_user["id"], resource_id=name,
              metadata={"action": "rollback"})
    return {"name": name, "status": "rolled_back"}


@app.get("/api/model-router/recommend")
async def get_model_recommendations(
    task_type: str = "test_generation",
    current_user: dict = Depends(get_current_user),
):
    """Return top-3 model recommendations for a task type based on the admin-configured platform keys."""
    from core.model_router import ModelRouter, TaskType
    from core.database import get_platform_api_keys

    try:
        tt = TaskType(task_type)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unknown task_type '{task_type}'")

    platform_keys = await get_platform_api_keys()
    router = ModelRouter()
    recs = router.get_recommendations(tt, platform_keys, top_n=5)
    return {"task_type": task_type, "recommendations": recs}


@app.get("/api/model-router/policies")
async def get_routing_policies(current_user: dict = Depends(get_current_user)):
    """Return the current routing policies for all task types."""
    from core.model_router.policy import DEFAULT_POLICIES
    return {
        "policies": {
            k.value: {
                "preferred_providers": v.preferred_providers,
                "quality_weight": v.quality_weight,
                "cost_weight": v.cost_weight,
                "latency_weight": v.latency_weight,
                "max_cost_per_call": v.max_cost_per_call,
            }
            for k, v in DEFAULT_POLICIES.items()
        }
    }


@app.get("/api/plugins")
async def list_plugins(current_user: dict = Depends(get_current_user)):
    """List all registered plugins and their capabilities."""
    from plugins.registry import plugin_registry
    return {"plugins": plugin_registry.list_all()}


@app.post("/api/plugins/{plugin_name}/execute")
async def execute_plugin(
    plugin_name: str,
    body: dict,
    current_user: dict = Depends(require_permission(Permission.MANAGE_PLUGINS)),
):
    """
    Execute a plugin capability with project-scoped configuration.
    Body: {capability, config: {...}, payload: {...}}
    """
    from plugins.registry import plugin_registry
    from plugins.base import Capability
    from core.audit import audit_log, AuditEvent

    plugin = plugin_registry.get(plugin_name)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_name}' not registered")

    try:
        cap = Capability(body.get("capability", ""))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unknown capability '{body.get('capability')}'")

    config  = body.get("config", {})
    payload = body.get("payload", {})
    if not isinstance(config, dict) or not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="config and payload must be objects")

    # Every URL the plugin will call (Jira `url`, Slack `webhook_url`, …) must
    # be a public host — this route takes them straight from the request.
    from core.url_safety import validate_outbound_url, UnsafeURLError
    for key, value in config.items():
        if key.lower().endswith("url") and value:
            try:
                await asyncio.to_thread(validate_outbound_url, str(value), label=f"Plugin '{key}'")
            except UnsafeURLError as e:
                raise HTTPException(status_code=400, detail=str(e))

    scoped = plugin_registry.configure_for_project(plugin_name, config)
    result = await scoped.execute(cap, payload)

    audit_log(AuditEvent.EXPORT, user_id=current_user["id"],
              resource_id=plugin_name, metadata={"capability": cap.value, "success": result.get("success")})
    return result


# ── Phase 1: Knowledge Graph routes ──────────────────────────────────────────

async def _kg_visible_project_ids(current_user: dict) -> Optional[list]:
    """None = full graph (the super_admin role only, see
    core/rbac.py::is_privileged_user — the demo accounts get a scoped graph). Otherwise the ids of the projects this
    user can see — the KG routes then return only that tenant's knowledge plus
    shared Oracle reference entities, never another tenant's test cases."""
    if is_privileged_user(current_user):
        return None
    return [str(p["id"]) for p in await _db.get_visible_projects(current_user)]


async def _kg_for_user(current_user: dict, project_id: str = ""):
    from core.knowledge_graph import KnowledgeGraph
    visible = await _kg_visible_project_ids(current_user)
    if visible is not None and project_id and str(project_id) not in visible:
        raise HTTPException(status_code=404, detail="Project not found.")
    pillars = None
    if visible is not None:
        pillars = await _kg_scope_pillars(current_user, project_id)
    return KnowledgeGraph(visible_project_ids=visible, scope_pillars=pillars)


async def _kg_scope_pillars(current_user: dict, project_id: str = "") -> Optional[list]:
    """Pillars (HCM, Financials, ...) the caller's visible projects are in scope for, so a client's
    Process Map lists only modules of those pillars. None when any visible project has no recognised
    scope, which leaves the list unrestricted rather than hiding things."""
    known = {"hcm": "HCM", "financials": "Financials", "finance": "Financials", "scm": "SCM", "procurement": "SCM",
             "cx": "CX", "epm": "EPM"}
    projects = await _db.get_visible_projects(current_user)
    if project_id:
        projects = [p for p in projects if str(p["id"]) == str(project_id)]
    out = []
    for p in projects:
        scope = p.get("modules_scope") or []
        if isinstance(scope, str):
            try:
                scope = json.loads(scope)
            except Exception:
                scope = []
        mapped = [known[str(s).strip().lower()] for s in scope if str(s).strip().lower() in known]
        if not mapped:
            return None
        out.extend(mapped)
    return sorted(set(out)) or None


@app.get("/api/knowledge-graph/stats")
async def kg_stats(current_user: dict = Depends(get_current_user)):
    """Graph entity and edge counts by type, plus AI-intelligence indicators."""
    stats = await asyncio.to_thread((await _kg_for_user(current_user)).get_stats)   # ~10 queries: off the event loop
    # Attach live semantic-index status
    try:
        from core.tc_semantic_index import get_index_stats
        stats["semantic_index"] = get_index_stats()
    except Exception:
        stats["semantic_index"] = {"indexed_test_cases": 0}
    return stats


@app.post("/api/knowledge-graph/reindex")
async def kg_reindex(current_user: dict = Depends(require_privileged())):
    """Rebuild the semantic test-case vector index from the current KG."""
    from core.tc_semantic_index import reindex_kg_test_cases
    from core.database import DB_PATH
    n = await asyncio.to_thread(reindex_kg_test_cases, str(DB_PATH))
    return {"reindexed": n, "status": "ok"}


@app.get("/api/knowledge-graph/entities")
async def kg_entities(
    entity_type: str,
    name: str = "",
    limit: int = 200,
    pillar: str = "",
    ai_only: bool = False,
    project_id: str = "",
    current_user: dict = Depends(get_current_user),
):
    """Search entities by type and optional name substring, pillar, project, or AI-only filter."""
    from core.knowledge_graph import KnowledgeGraph, EntityType
    try:
        et = EntityType(entity_type)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unknown entity_type '{entity_type}'")
    # When ai_only, over-fetch then filter to AI-based test cases
    fetch_limit = limit if not ai_only else max(limit, 3000)
    kg = await _kg_for_user(current_user, project_id)
    entities = await asyncio.to_thread(kg.find_entities, et, name_contains=name, limit=fetch_limit,
                                       pillar=pillar, project_id=project_id)
    if ai_only:
        from core.tc_semantic_index import is_ai_based
        entities = [e for e in entities if is_ai_based(e.get("name", ""))][:limit]
    return entities


@app.get("/api/knowledge-graph/coverage")
async def kg_coverage(current_user: dict = Depends(get_current_user)):
    """Module-level test case coverage — powers the coverage heatmap."""
    return await asyncio.to_thread((await _kg_for_user(current_user)).get_module_coverage)


@app.get("/api/knowledge-graph/modules/{module_name}/test-cases/download")
async def kg_module_tc_download(
    module_name: str,
    fmt: str = "csv",
    current_user: dict = Depends(get_current_user),
):
    """Download all test cases for a module as CSV or JSON, enriched with steps from KB files."""
    import csv, io, sqlite3 as _sq, json as _json
    from pathlib import Path as _Path
    from core.database import DB_PATH
    from fastapi.responses import StreamingResponse, JSONResponse as _JR

    # ── Step 1: build steps lookup ────────────────────────────────────────────
    # Priority: (1) test_generation KB files (human-uploaded, highest quality)
    #           (2) test_steps/ generated files (Oracle Fusion 26B templates)
    steps_lookup: dict = {}

    # Source 1: test_generation KB files (hand-crafted with full detail).
    # Tenant scope: steps are joined to the KG rows below by test-case NAME, and
    # this used to read EVERY tenant's KB entries — so one tenant's download was
    # enriched with another tenant's steps and test data for any same-named
    # case. Non-admin callers now only draw on entries they may read (platform
    # admins keep the full set).
    _steps_scope = await _kg_visible_project_ids(current_user)
    # (not the module-level `kb`: this function rebinds that name further down)
    for kb_entry in await asyncio.to_thread(
            lambda: list(KnowledgeBase().iter_entries("test_generation", _steps_scope))):
        try:
            for tc in kb_entry.get("test_cases", []):
                if not isinstance(tc, dict) or not tc:
                    continue
                name = tc.get("tc_name") or tc.get("name") or tc.get("summary") or ""
                if not name or name in steps_lookup:
                    continue
                steps_lookup[name] = {
                    "steps": tc.get("steps", []),
                    "preconditions": tc.get("preconditions", []),
                    "expected_outcome": tc.get("expected_final_outcome", ""),
                    "test_data": tc.get("test_data", ""),
                    "tc_id": tc.get("tc_id", ""),
                    "sub_module": tc.get("sub_module", ""),
                    "_source": "test_generation_kb",
                }
        except Exception:
            continue

    # Source 2: generated test_steps/ files (Oracle Fusion 26B — covers all 2,603 remaining TCs)
    gen_dir = _Path(__file__).parent / "knowledge_base" / "test_steps"
    safe_mod = module_name.replace("/", "-").replace(" ", "_")
    gen_file = gen_dir / f"{safe_mod}.json"
    if gen_file.exists():
        try:
            gen_data = _json.loads(gen_file.read_text())
            for name, tc in gen_data.items():
                if name in steps_lookup:
                    continue  # KB file takes priority
                steps_lookup[name] = {
                    "steps": tc.get("steps", []),
                    "preconditions": tc.get("preconditions", []),
                    "expected_outcome": tc.get("expected_final_outcome", ""),
                    "test_data": tc.get("test_data", ""),
                    "tc_id": tc.get("tc_id", ""),
                    "sub_module": tc.get("sub_module", ""),
                    "_source": "generated_26b",
                }
        except Exception:
            pass

    # ── Step 2: get TCs from KG ───────────────────────────────────────────────
    # Non-admin users only get test cases owned by projects they can see.
    visible = await _kg_visible_project_ids(current_user)
    scope_sql, scope_params = "", []
    if visible is not None:
        scope_sql = f" AND tc.project_id IN ({','.join('?' * len(visible)) or 'NULL'})"
        scope_params = list(visible)
    conn = _sq.connect(str(DB_PATH))
    conn.row_factory = _sq.Row
    rows = conn.execute(f"""
        SELECT tc.name, tc.props_json
        FROM kg_entities tc
        JOIN kg_edges e ON e.from_id = tc.id
            AND e.relation IN ('TESTS', 'belongs_to', 'BELONGS_TO')
        JOIN kg_entities m ON m.id = e.to_id
            AND m.type = 'module' AND m.name = ?
        WHERE tc.type = 'test_case'{scope_sql}
        ORDER BY tc.name
    """, (module_name, *scope_params)).fetchall()
    conn.close()

    # ── Step 3: merge KG rows with KB steps ──────────────────────────────────
    COLS = ["TC ID", "Test Case", "Sub Module", "Module", "Pillar", "Release",
            "Type", "Priority", "Preconditions", "Test Steps", "Expected Outcome",
            "Test Data", "Source"]
    records = []
    for r in rows:
        p = _json.loads(r["props_json"] or "{}")
        name = r["name"]
        kb  = steps_lookup.get(name, {})

        steps_raw = kb.get("steps", [])
        if steps_raw and isinstance(steps_raw[0], dict):
            steps_text = "\n".join(
                f"Step {s.get('step_no','')}: {s.get('action','')} → {s.get('expected_result','')}"
                for s in steps_raw
            )
        elif steps_raw:
            steps_text = "\n".join(str(s) for s in steps_raw)
        else:
            steps_text = ""

        pre = kb.get("preconditions", [])
        if isinstance(pre, list):
            preconditions_text = "\n".join(f"• {p_}" for p_ in pre) if pre else ""
        else:
            preconditions_text = str(pre)

        # Format test data: dict → Key: Value per line
        td_raw = kb.get("test_data", "") or p.get("test_data", "")
        if isinstance(td_raw, dict):
            test_data_text = "\n".join(f"{k}: {v}" for k, v in td_raw.items() if v)
        elif isinstance(td_raw, str) and td_raw.startswith("{"):
            try:
                d = _json.loads(td_raw.replace("'", '"'))
                test_data_text = "\n".join(f"{k}: {v}" for k, v in d.items() if v)
            except Exception:
                test_data_text = td_raw
        else:
            test_data_text = str(td_raw) if td_raw else ""

        # Auto-generate TC ID if missing
        tc_id = kb.get("tc_id", "") or p.get("tc_id", "")
        if not tc_id:
            safe_mod_id = module_name[:3].upper().replace(" ", "")
            tc_id = f"{safe_mod_id}-{len(records)+1:04d}"

        # Derive scenario type from TC name
        tc_lower = name.lower()
        if "negative" in tc_lower:
            tc_type = "Negative"
            priority = "High"
        elif "boundary" in tc_lower:
            tc_type = "Boundary"
            priority = "Medium"
        else:
            tc_type = "Positive"
            priority = p.get("priority", "Medium")

        records.append({
            "TC ID":            tc_id,
            "Test Case":        name,
            "Sub Module":       kb.get("sub_module", ""),
            "Module":           p.get("module", module_name),
            "Pillar":           p.get("pillar", ""),
            "Release":          p.get("release", "26B"),
            "Type":             tc_type,
            "Priority":         priority,
            "Preconditions":    preconditions_text,
            "Test Steps":       steps_text,
            "Expected Outcome": kb.get("expected_outcome", "") or kb.get("expected_final_outcome", ""),
            "Test Data":        test_data_text,
            "Source": {
                "test_generation_kb": "Human-Validated KB",
                "generated_26b":      "Oracle 26B Templates",
                "readiness_docs":     "Oracle Readiness Docs",
            }.get(kb.get("_source", p.get("source", "")), kb.get("_source", p.get("source", "Oracle Readiness Docs"))),
        })

    safe_name = module_name.replace(" ", "_").replace("/", "-")

    if fmt == "json":
        return _JR(content={"module": module_name, "test_cases": records, "total": len(records)})

    from core.excel_safety import neutralize_row
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=COLS)
        writer.writeheader()
        writer.writerows(neutralize_row(r) for r in records)  # VAPT-015: no live formulas in the CSV
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}_test_cases.csv"'},
        )

    # ── Excel output (default) ────────────────────────────────────────────────
    try:
        from openpyxl import Workbook as _WB
        from openpyxl.styles import (Font as _Fnt, PatternFill as _Fill,
                                      Alignment as _Align, Border as _Border, Side as _Side)
        from openpyxl.utils import get_column_letter as _gcl
    except ImportError:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=COLS)
        writer.writeheader()
        writer.writerows(neutralize_row(r) for r in records)  # VAPT-015: no live formulas in the CSV
        buf.seek(0)
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{safe_name}_test_cases.csv"'})

    wb = _WB()
    ws = wb.active
    ws.title = f"{module_name[:28]} TCs"

    # ── colour palette ────────────────────────────────────────────────────────
    C_HEADER_BG   = "EA1B3D"   # InfoBeans red
    C_HEADER_FG   = "FFFFFF"
    C_ALT_ROW     = "FFF0F3"   # light pink
    C_BORDER      = "D0D0D0"
    C_STEPS_BG    = "F8F8FF"

    thin = _Side(style="thin", color=C_BORDER)
    border = _Border(left=thin, right=thin, top=thin, bottom=thin)

    # ── column widths ─────────────────────────────────────────────────────────
    COL_WIDTHS = {
        "TC ID": 14, "Test Case": 52, "Sub Module": 22, "Module": 22,
        "Pillar": 18, "Release": 10, "Type": 14, "Priority": 10,
        "Preconditions": 38, "Test Steps": 80, "Expected Outcome": 42,
        "Test Data": 38, "Source": 18,
    }

    # ── header row ────────────────────────────────────────────────────────────
    header_fill = _Fill(fill_type="solid", fgColor=C_HEADER_BG)
    for col_idx, col_name in enumerate(COLS, 1):
        cell = ws.cell(row=1, column=col_idx, value=col_name)
        cell.font      = _Fnt(bold=True, color=C_HEADER_FG, size=10)
        cell.fill      = header_fill
        cell.alignment = _Align(horizontal="center", vertical="center", wrap_text=True)
        cell.border    = border
        ws.column_dimensions[_gcl(col_idx)].width = COL_WIDTHS.get(col_name, 18)
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"

    # ── data rows ─────────────────────────────────────────────────────────────
    alt_fill   = _Fill(fill_type="solid", fgColor=C_ALT_ROW)
    steps_fill = _Fill(fill_type="solid", fgColor=C_STEPS_BG)
    TYPE_COLORS = {
        "Positive": ("065F46", "D1FAE5"),
        "Negative": ("7F1D1D", "FEE2E2"),
        "Boundary": ("78350F", "FEF3C7"),
    }
    PRIORITY_COLORS = {"High": "DC2626", "Medium": "D97706", "Low": "16A34A"}
    for row_idx, rec in enumerate(records, 2):
        is_alt   = (row_idx % 2 == 0)
        row_fill = alt_fill if is_alt else None
        for col_idx, col_name in enumerate(COLS, 1):
            val  = rec.get(col_name, "") or ""
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.border    = border
            cell.alignment = _Align(vertical="top", wrap_text=True,
                                    horizontal="left" if col_name not in ("TC ID","Release","Type","Priority","Source") else "center")
            if col_name == "Test Steps":
                cell.fill = steps_fill
                cell.font = _Fnt(size=9)
            elif col_name == "Type" and val in TYPE_COLORS:
                fg, bg = TYPE_COLORS[val]
                cell.fill = _Fill(fill_type="solid", fgColor=bg)
                cell.font = _Fnt(size=9, bold=True, color=fg)
            elif col_name == "Priority" and val in PRIORITY_COLORS:
                cell.fill = _Fill(fill_type="solid", fgColor="F8F8F8")
                cell.font = _Fnt(size=9, bold=True, color=PRIORITY_COLORS[val])
            else:
                if row_fill:
                    cell.fill = row_fill
                cell.font = _Fnt(size=9)
        # row height — based on newline count in steps column
        step_lines = rec.get("Test Steps", "").count("\n") + 1
        ws.row_dimensions[row_idx].height = max(36, min(step_lines * 15, 240))

    # ── summary sheet ─────────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Summary")
    ws2.column_dimensions["A"].width = 32
    ws2.column_dimensions["B"].width = 42

    import datetime as _dt
    n_positive  = sum(1 for r in records if r["Type"] == "Positive")
    n_negative  = sum(1 for r in records if r["Type"] == "Negative")
    n_boundary  = sum(1 for r in records if r["Type"] == "Boundary")
    n_with_steps= sum(1 for r in records if r.get("Test Steps","").strip())
    coverage_pct= int(n_with_steps / max(1, len(records)) * 100)

    # Title banner
    title_cell = ws2.cell(row=1, column=1,
        value=f"Oracle Fusion 26B — Test Case Report: {module_name}")
    title_cell.font  = _Fnt(bold=True, color="FFFFFF", size=13)
    title_cell.fill  = _Fill(fill_type="solid", fgColor=C_HEADER_BG)
    title_cell.alignment = _Align(horizontal="left", vertical="center")
    ws2.merge_cells("A1:B1")
    ws2.row_dimensions[1].height = 36

    # Subtitle
    sub_cell = ws2.cell(row=2, column=1, value="InfoBeans QAVA")
    sub_cell.font = _Fnt(italic=True, size=9, color="666666")
    ws2.merge_cells("A2:B2")
    ws2.row_dimensions[2].height = 18

    def _sum_row(row, label, value, label_color="2F2F39", value_bold=False, bg="F8F8F8"):
        lc = ws2.cell(row=row, column=1, value=label)
        lc.font = _Fnt(bold=True, size=10, color=label_color)
        lc.fill = _Fill(fill_type="solid", fgColor=bg)
        lc.border = border
        lc.alignment = _Align(vertical="center")
        vc = ws2.cell(row=row, column=2, value=value)
        vc.font = _Fnt(size=10, bold=value_bold, color=label_color if value_bold else "111111")
        vc.fill = _Fill(fill_type="solid", fgColor=bg)
        vc.border = border
        vc.alignment = _Align(vertical="center")
        ws2.row_dimensions[row].height = 22

    _sum_row(4,  "Module",               module_name,            value_bold=True)
    _sum_row(5,  "Oracle Release",        "26B",                  value_bold=True)
    _sum_row(6,  "Generated On",          _dt.datetime.now().strftime("%d %b %Y %H:%M"))
    _sum_row(7,  "Total Test Cases",      len(records),           value_bold=True)
    _sum_row(8,  "Cases with Steps",      f"{n_with_steps} ({coverage_pct}%)",  value_bold=True,
             label_color="065F46", bg="D1FAE5")
    _sum_row(9,  "Positive Test Cases",   n_positive)
    _sum_row(10, "Negative Test Cases",   n_negative)
    _sum_row(11, "Boundary Test Cases",   n_boundary)

    # Section header
    sh = ws2.cell(row=13, column=1, value="SCENARIO TYPE BREAKDOWN")
    sh.font = _Fnt(bold=True, size=9, color="FFFFFF")
    sh.fill = _Fill(fill_type="solid", fgColor="2F2F39")
    ws2.merge_cells("A13:B13")
    ws2.row_dimensions[13].height = 20

    type_colors = {"Positive": ("065F46", "D1FAE5"), "Negative": ("7F1D1D", "FEE2E2"),
                   "Boundary": ("78350F", "FEF3C7")}
    for ri, (t_name, count) in enumerate(
        [("Positive", n_positive), ("Negative", n_negative), ("Boundary", n_boundary)], 14):
        tc, bg = type_colors[t_name]
        _sum_row(ri, t_name, f"{count} test cases", label_color=tc, bg=bg)

    # Sources breakdown
    sources = {}
    for r in records:
        s = r.get("Source", "unknown")
        sources[s] = sources.get(s, 0) + 1
    if sources:
        sh2 = ws2.cell(row=18, column=1, value="SOURCE BREAKDOWN")
        sh2.font = _Fnt(bold=True, size=9, color="FFFFFF")
        sh2.fill = _Fill(fill_type="solid", fgColor="2F2F39")
        ws2.merge_cells("A18:B18")
        ws2.row_dimensions[18].height = 20
        _SRC_LABEL = {
            "test_generation_kb": "Human-Validated KB",
            "generated_26b":      "Oracle 26B Templates",
            "readiness_docs":     "Oracle Readiness Docs",
        }
        for ri, (src, cnt) in enumerate(sorted(sources.items()), 19):
            src_label = _SRC_LABEL.get(src, src)
            _sum_row(ri, src_label, f"{cnt} ({int(cnt/len(records)*100)}%)")

    # ── move Summary sheet to first position ─────────────────────────────────
    summary_idx = wb.sheetnames.index("Summary")
    wb._sheets.insert(0, wb._sheets.pop(summary_idx))

    # ── write bytes ──────────────────────────────────────────────────────────
    buf_b = io.BytesIO()
    harden_workbook(wb)
    wb.save(buf_b)
    buf_b.seek(0)
    return StreamingResponse(
        iter([buf_b.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_test_cases_26B.xlsx"'},
    )


@app.get("/api/knowledge-graph/impact")
async def kg_impact(
    release: str,
    module: str,
    current_user: dict = Depends(get_current_user),
):
    """Return test cases at risk from changes in a given release and module."""
    return await asyncio.to_thread((await _kg_for_user(current_user)).impact_propagation,
                                   release=release, module_name=module)


# ── Phase 1: Evaluation Engine routes ─────────────────────────────────────────

@app.post("/api/evaluation/score", dependencies=[_REQUIRE_CREATE_JOB])
async def evaluate_output(
    body: dict,
    current_user: dict = Depends(get_current_user),
):
    """
    On-demand evaluation of any job output.
    Body: {job_type: "test_generation"|"impact_analysis"|..., output: {...}}
    """
    from core.evaluation import EvaluationEngine
    result = EvaluationEngine().evaluate(
        job_type=body.get("job_type", ""),
        output=body.get("output", {}),
    )
    return {
        "overall": result.overall,
        "dimensions": result.dimensions,
        "notes": result.notes,
        "method": result.method,
        "elapsed_ms": result.elapsed_ms,
    }


@app.get("/api/evaluation/entity-types")
async def kg_entity_types(current_user: dict = Depends(get_current_user)):
    """List available KG entity types and relation types."""
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation
    return {
        "entity_types": [e.value for e in EntityType],
        "relations": [r.value for r in Relation],
    }


# ── Phase 2: Oracle Release Intelligence routes ───────────────────────────────

@app.get("/api/intelligence/releases")
async def intelligence_releases(current_user: dict = Depends(get_current_user)):
    """Ordered list of Oracle releases found in the Knowledge Graph."""
    from core.oracle_intelligence import OracleReleaseIntelligence
    return OracleReleaseIntelligence(visible_project_ids=await visible_project_ids(current_user)).get_release_timeline()


@app.get("/api/intelligence/compare")
async def intelligence_compare(
    from_release: str,
    to_release: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Diff two Oracle releases.
    Returns per-module changes, new AI agents, deprecations, breaking changes.
    """
    from core.oracle_intelligence import OracleReleaseIntelligence
    # VAPT-006: only the caller's visible projects' impact-analysis KB entries
    # and tagged test cases (None = privileged, unrestricted — _kg_for_user rule).
    _visible = await visible_project_ids(current_user)
    try:
        delta = await asyncio.to_thread(
            OracleReleaseIntelligence(visible_project_ids=_visible).compare_releases, from_release, to_release)
    except ValueError as exc:  # malformed release code (VAPT-034)
        raise HTTPException(status_code=422, detail=str(exc))
    return delta.to_dict()


@app.get("/api/intelligence/download")
async def intelligence_download(
    from_release: str,
    to_release: str,
    fmt: str = "xlsx",
    current_user: dict = Depends(get_current_user),
):
    """Download Release Intelligence comparison as Excel or JSON."""
    import io, json as _json
    from fastapi.responses import StreamingResponse, JSONResponse as _JR
    from core.oracle_intelligence import OracleReleaseIntelligence

    _visible = await visible_project_ids(current_user)   # VAPT-006, as /api/intelligence/compare
    try:
        delta = await asyncio.to_thread(
            OracleReleaseIntelligence(visible_project_ids=_visible).compare_releases, from_release, to_release)
    except ValueError as exc:  # malformed release code (VAPT-034)
        raise HTTPException(status_code=422, detail=str(exc))
    data  = delta.to_dict()

    if fmt == "json":
        return _JR(content=data)

    # ── Excel export ──────────────────────────────────────────────────────────
    from openpyxl import Workbook as _WB
    from openpyxl.styles import (Font as _Fnt, PatternFill as _Fill,
                                  Alignment as _Align, Border as _Border, Side as _Side)
    from openpyxl.utils import get_column_letter as _gcl

    RED  = "EA1B3D"
    DARK = "2F2F39"
    SEV_CLR = {"critical": "DC2626", "high": "EA580C", "medium": "D97706", "low": "16A34A"}
    SEV_BG  = {"critical": "FEF2F2", "high": "FFF7ED", "medium": "FFFBEB", "low": "F0FDF4"}
    thin = _Side(style="thin", color="D0D0D0")
    bdr  = _Border(left=thin, right=thin, top=thin, bottom=thin)

    wb = _WB()

    # ── Sheet 1: Executive Summary ────────────────────────────────────────────
    ws = wb.active
    ws.title = "Executive Summary"
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 80

    modules_arr = data.get("modules", [])
    breaking    = data.get("breaking_changes", [])
    ai_agents   = data.get("new_ai_agents", [])
    complexity  = data.get("upgrade_complexity", "")
    summary_txt = data.get("summary", "")

    def _hrow(row, text):
        c = ws.cell(row=row, column=1, value=text)
        c.font = _Fnt(bold=True, color="FFFFFF", size=11)
        c.fill = _Fill(fill_type="solid", fgColor=RED)
        c.alignment = _Align(horizontal="left", vertical="center")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.row_dimensions[row].height = 26

    def _drow(row, label, value, bold=False):
        a = ws.cell(row=row, column=1, value=label)
        a.font = _Fnt(bold=True, size=10)
        a.fill = _Fill(fill_type="solid", fgColor="F8F8F8")
        a.border = bdr
        a.alignment = _Align(vertical="top", wrap_text=True)
        b = ws.cell(row=row, column=2, value=str(value or ""))
        b.font = _Fnt(size=10, bold=bold)
        b.border = bdr
        b.alignment = _Align(vertical="top", wrap_text=True)
        ws.row_dimensions[row].height = max(18, len(str(value))//80 * 13 + 18)

    _hrow(1, f"Oracle Release Intelligence — {from_release} → {to_release}")
    _drow(2, "From Release", from_release)
    _drow(3, "To Release", to_release)
    _drow(4, "Upgrade Complexity", complexity)
    _drow(5, "Modules Changed", len(modules_arr))
    _drow(6, "High / Critical", sum(1 for m in modules_arr if (m.get("severity","")).lower() in ("critical","high")))
    _drow(7, "Breaking Changes", len(breaking))
    _drow(8, "New AI Agents", len(ai_agents))
    _drow(9, "Generated", __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"))
    if summary_txt:
        _drow(10, "Summary", summary_txt)

    if breaking:
        _hrow(12, "Breaking Changes")
        for i, b_ in enumerate(breaking, 13):
            _drow(i, f"Breaking {i-12}", b_)

    if ai_agents:
        ai_start = 14 + len(breaking)
        _hrow(ai_start, "New AI Agents / Capabilities")
        for j, a_ in enumerate(ai_agents, ai_start + 1):
            name = a_.get("name", a_) if isinstance(a_, dict) else str(a_)
            desc = a_.get("description", "") if isinstance(a_, dict) else ""
            _drow(j, name, desc)

    # ── Sheet 2: Module Changes (detail) ──────────────────────────────────────
    ws2 = wb.create_sheet("Module Changes")
    ws2.column_dimensions["A"].width = 26
    ws2.column_dimensions["B"].width = 12
    ws2.column_dimensions["C"].width = 56
    ws2.column_dimensions["D"].width = 48
    ws2.column_dimensions["E"].width = 36
    ws2.column_dimensions["F"].width = 10
    ws2.column_dimensions["G"].width = 40
    ws2.freeze_panes = "A2"

    COLS2 = ["Module", "Severity", "Changes / New Features", "Impact Description", "Testing Recommendation", "Opt-In", "Existing Tests / Gap"]
    for ci, col in enumerate(COLS2, 1):
        c = ws2.cell(row=1, column=ci, value=col)
        c.font = _Fnt(bold=True, color="FFFFFF", size=10)
        c.fill = _Fill(fill_type="solid", fgColor=RED)
        c.alignment = _Align(horizontal="center", vertical="center")
        c.border = bdr
    ws2.row_dimensions[1].height = 28

    sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    sorted_mods = sorted(modules_arr, key=lambda m: sev_ord.get((m.get("severity","")).lower(), 4))

    for ri, m in enumerate(sorted_mods, 2):
        sev = (m.get("severity", "low")).lower()
        bg  = SEV_BG.get(sev, "FFFFFF")
        fill = _Fill(fill_type="solid", fgColor=bg)

        all_changes = m.get("changes", []) + [f"[NEW] {f}" for f in m.get("new_features", [])]
        changes_text = "\n".join(f"• {c}" for c in all_changes) if all_changes else "—"
        deprs = m.get("deprecations", [])
        if deprs:
            changes_text += "\n" + "\n".join(f"[DEPRECATED] {d}" for d in deprs)

        existing_tests = m.get("existing_tests_affected", [])
        if existing_tests:
            tests_text = "\n".join(f"• {t.get('tc_name', '')}" for t in existing_tests[:8])
        elif m.get("feature_ids"):
            tests_text = "GAP — no existing test tagged to this feature"
        else:
            tests_text = "—"

        vals = [
            m.get("module", ""),
            m.get("severity", "Low"),
            changes_text,
            m.get("impact_description", m.get("impact", m.get("description", ""))),
            m.get("testing_recommendation", m.get("testing_notes", "")),
            "Yes" if m.get("opt_in_required") else "No",
            tests_text,
        ]
        max_lines = max(1, len(all_changes) + len(deprs))
        for ci, val in enumerate(vals, 1):
            c = ws2.cell(row=ri, column=ci, value=val)
            c.font = _Fnt(size=9)
            c.fill = fill
            c.border = bdr
            c.alignment = _Align(vertical="top", wrap_text=True,
                                  horizontal="center" if ci in (2, 6) else "left")
        ws2.row_dimensions[ri].height = max(24, min(max_lines * 16, 160))

    # Colour the severity column
    for ri in range(2, len(sorted_mods) + 2):
        cell = ws2.cell(ri, 2)
        sev = (cell.value or "").lower()
        sc = SEV_CLR.get(sev, "6B7280")
        cell.font = _Fnt(bold=True, size=9, color=sc)

    # ── Sheet 3: Breaking Changes detail ──────────────────────────────────────
    if breaking:
        ws3 = wb.create_sheet("Breaking Changes")
        ws3.column_dimensions["A"].width = 8
        ws3.column_dimensions["B"].width = 90
        c = ws3.cell(row=1, column=1, value="#")
        c.font = _Fnt(bold=True, color="FFFFFF"); c.fill = _Fill(fill_type="solid", fgColor=RED); c.border = bdr
        c2 = ws3.cell(row=1, column=2, value="Breaking Change Description")
        c2.font = _Fnt(bold=True, color="FFFFFF"); c2.fill = _Fill(fill_type="solid", fgColor=RED); c2.border = bdr
        ws3.row_dimensions[1].height = 26
        for i, b_ in enumerate(breaking, 2):
            ws3.cell(row=i, column=1, value=i-1).border = bdr
            cc = ws3.cell(row=i, column=2, value=b_)
            cc.font = _Fnt(size=10, color="DC2626")
            cc.fill = _Fill(fill_type="solid", fgColor="FEF2F2")
            cc.border = bdr
            cc.alignment = _Align(wrap_text=True, vertical="top")
            ws3.row_dimensions[i].height = max(20, len(b_)//88 * 14 + 18)

    # ── Write bytes ────────────────────────────────────────────────────────────
    buf = io.BytesIO()
    harden_workbook(wb)
    wb.save(buf)
    buf.seek(0)
    fname = f"Oracle_Release_Intelligence_{from_release}_to_{to_release}.xlsx"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": _content_disposition(fname)},
    )


@app.get("/api/intelligence/complexity")
async def intelligence_complexity(
    from_release: str,
    to_release: str,
    modules: str = "",
    current_user: dict = Depends(get_current_user),
):
    """
    Score upgrade complexity for a set of active modules.
    modules: comma-separated list (e.g. "General Ledger,Payables,Receivables")
    """
    from core.oracle_intelligence import OracleReleaseIntelligence
    active = [m.strip() for m in modules.split(",") if m.strip()] if modules else []
    _visible = await visible_project_ids(current_user)   # VAPT-006, as /api/intelligence/compare
    try:
        return await asyncio.to_thread(
            OracleReleaseIntelligence(visible_project_ids=_visible).score_upgrade_complexity,
            from_release, to_release, active)
    except ValueError as exc:  # malformed release code (VAPT-034)
        raise HTTPException(status_code=422, detail=str(exc))


# ── Phase 2: Release Readiness Score routes ───────────────────────────────────

@app.get("/api/readiness/{job_id}")
async def readiness_for_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Compute release readiness score for a completed impact analysis job."""
    import json as _json
    from core.readiness_engine import compute_readiness_score

    # Load job result
    job = await get_status(job_id, current_user)
    result_raw = job.get("result") or job.get("output") or {}
    if isinstance(result_raw, str):
        try:
            result_raw = _json.loads(result_raw)
        except Exception:
            result_raw = {}

    release = job.get("oracle_release", "")
    # Coverage is read from a graph limited to what this user may see (it used to be the whole graph).
    kg = await _kg_for_user(current_user, str(job.get("project_id") or ""))
    report = await asyncio.to_thread(compute_readiness_score, result_raw, project_id=str(job.get("project_id") or ""),
                                     release=release, kg=kg)
    return report.to_dict()


@app.post("/api/readiness/evaluate")
async def readiness_evaluate(
    body: dict,
    current_user: dict = Depends(get_current_user),
):
    """
    Compute readiness score from an impact analysis result dict directly.
    Body: {impact_result: {...}, release: "26B", project_id: ""}
    """
    from core.readiness_engine import compute_readiness_score
    project_id = str(body.get("project_id") or "")
    # A client-supplied project id must be one the caller can see, and coverage is read from a graph
    # scoped to the caller (404 for a project that is not theirs).
    kg = await _kg_for_user(current_user, project_id)
    report = await asyncio.to_thread(
        compute_readiness_score,
        body.get("impact_result", {}),
        project_id=project_id,
        release=body.get("release", ""),
        kg=kg,
    )
    return report.to_dict()


# ── Phase 2 / Wave 3 Packet 1G: Regression Predictor routes ─────────────────
#
# Packet 1G correction (ADR-085): both routes below were confirmed exploitable
# tenant-isolation gaps before this pass — regression_for_job() never derived
# or forwarded ANY project_id (defaulting to RegressionPredictor's old
# unscoped "" default), and regression_predict() trusted a client-supplied
# project_id with no ownership check at all. regression_for_job() was ALSO
# functionally dead for its stated purpose: run_impact_job() never sets
# Job.result for impact-analysis jobs (grep-confirmed — only FDD generation
# and automated-execution jobs do), so job.get("result") was always empty
# and get_status() only reads JOB_STORE (wiped on restart) in the first
# place. Both are fixed here: authorization now goes through the SAME
# durable job_history path (_load_authorized_completed_impact_job below,
# also used by the new regression-suite preview/approve/lineage routes) and
# actually loads the persisted analysis JSON.

async def _load_authorized_completed_impact_job(
    job_id: str, current_user: dict, required_project_id: Optional[int] = None,
    visibility_only: bool = False,
) -> dict:
    """Durable authorization path (Packet 1G requirement #3) — never reads
    JOB_STORE/get_status. Requires: the job exists in job_history, its
    job_type is impact_analysis, its status is complete, it has a real
    project_id (a legacy job with none is rejected outright — regression-
    suite promotion requires a project-scoped job, full stop), the current
    user can access that project, and — when required_project_id is given
    (every project-scoped caller below) — that it EXACTLY equals the job's
    own project_id, so project A can never reach project B's impact job by
    guessing a job_id under A's own URL. Returns {job_row, project,
    analysis}; raises HTTPException on any failure.

    `visibility_only` (second follow-up review requirement #4): by default
    False, using core.database.get_project — the strict, owner-scoped check
    used throughout Packet 1E/1F, and still required for anything that
    MUTATES or reveals specific executable-test membership (approval). The
    frontend's Impact Detail CTA previously offered the regression-suite
    entry point to every project_admin/org_admin/super_admin role
    uniformly, while every route here enforced owner-only access — an
    org_admin with real org-wide visibility (per
    core.database._project_visibility_where, the SAME rule
    get_project_for_user/get_visible_projects already use everywhere else
    in this codebase) would see an enabled action and get a bare 404.
    Passing `visibility_only=True` (used only by the read-only preview and
    lineage-lookup routes) switches to get_project_for_user's org-visibility
    rule instead, so a caller who can genuinely see this project elsewhere
    in the portal gets the same access here — approval stays strictly
    owner-scoped regardless, protected separately from preview."""
    row = await _db.get_job_by_id(job_id)
    if not row or row.get("job_type") != "impact_analysis":
        raise HTTPException(status_code=404, detail="Job not found.")
    if row.get("status") != "complete":
        raise HTTPException(status_code=409, detail="This impact analysis job has not completed yet.")
    job_project_id = row.get("project_id")
    if not job_project_id:
        raise HTTPException(
            status_code=422,
            detail="This impact analysis job has no associated project — regression-suite "
                   "promotion requires a project-scoped job.",
        )
    if required_project_id is not None and job_project_id != required_project_id:
        raise HTTPException(status_code=404, detail="Job not found.")

    if visibility_only:
        project = await _db.get_project_for_user(job_project_id, current_user)
    else:
        project = await _db.get_project(job_project_id, current_user["id"])
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")

    analysis = None
    output_path = row.get("output_json_path")
    if output_path and os.path.exists(output_path):
        with open(output_path, "r", encoding="utf-8") as f:
            full = json.load(f)
        analysis = full.get("analysis") if isinstance(full, dict) else None
    if not isinstance(analysis, dict):
        raise HTTPException(
            status_code=410,
            detail="The full stored analysis for this job is no longer available. Re-run the analysis.",
        )

    return {"job_row": row, "project": project, "analysis": analysis}


@app.get("/api/regression/{job_id}")
async def regression_for_job(
    job_id: str,
    top_n: int = 30,
    current_user: dict = Depends(get_current_user),
):
    """Predict at-risk test cases from a completed, project-scoped impact
    analysis job. Uses KG traversal + semantic matching. Zero LLM calls."""
    from core.regression_predictor import RegressionPredictor

    loaded = await _load_authorized_completed_impact_job(job_id, current_user)
    # KG traversal is a burst of synchronous SQLite queries per impacted module —
    # keep it off the event loop.
    return await asyncio.to_thread(lambda: RegressionPredictor().predict(
        loaded["analysis"], project_id=str(loaded["job_row"]["project_id"]), top_n=top_n,
    ))


class RegressionPredictRequest(BaseModel):
    """Strict request model (Packet 1G follow-up review item #7) — replaces
    a raw `dict` body that accepted any shape/size and returned a bare 500
    on malformed input instead of a controlled 422. `extra="forbid"` (never
    Pydantic v2's default "ignore") so an unexpected field is rejected, not
    silently dropped. `impact_result` size is capped via a validator (not a
    field constraint — Pydantic has no built-in "serialized size" bound) so
    a caller can't submit an unbounded payload."""
    model_config = ConfigDict(extra="forbid")

    project_id: int = Field(gt=0)
    impact_result: dict = Field(default_factory=dict)
    top_n: int = Field(default=30, ge=1, le=200)

    @field_validator("impact_result")
    @classmethod
    def _bounded_payload(cls, v: dict) -> dict:
        if len(json.dumps(v, default=str)) > 2_000_000:
            raise ValueError("impact_result payload is too large (2MB limit).")
        return v


@app.post("/api/regression/predict")
async def regression_predict(
    body: RegressionPredictRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Predict at-risk TCs from a caller-supplied impact_result dict, scoped to
    a project the caller owns. project_id is REQUIRED and authorization-
    checked (Packet 1G — this used to trust a client-supplied project_id
    with no ownership check at all).
    """
    from core.regression_predictor import RegressionPredictor

    project = await _db.get_project(body.project_id, current_user["id"])
    if not project:
        raise HTTPException(status_code=404, detail="Project not found.")

    return await asyncio.to_thread(lambda: RegressionPredictor().predict(
        body.impact_result, project_id=str(body.project_id), top_n=body.top_n,
    ))


# ── Wave 3 Packet 1G: Human-reviewed impact-job -> regression-suite path ────

class RegressionSuiteApprove(BaseModel):
    """Strict request model (Packet 1G requirement #5) — bounded lengths, a
    bounded selection count, and no unknown fields. Pydantic v2's OWN
    default for extra fields is "ignore", not "forbid" — model_config below
    opts this model into "forbid" explicitly; relying on the library
    default here would have silently accepted (and dropped) any unexpected
    field instead of rejecting the request."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    selected_tc_entity_ids: list[str] = Field(min_length=1, max_length=500)
    preview_hash: str = Field(min_length=32, max_length=128)

    @field_validator("selected_tc_entity_ids")
    @classmethod
    def _no_duplicates_no_blanks(cls, v: list[str]) -> list[str]:
        cleaned = [s.strip() for s in v]
        if any(not s or len(s) > 300 for s in cleaned):
            raise ValueError("Each selected test case id must be a non-empty string under 300 characters.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Duplicate test case ids in selection.")
        return cleaned


@app.get("/api/copilot/projects/{project_id}/impact-jobs/{job_id}/regression-suite")
async def get_regression_suite_for_job(
    project_id: int,
    job_id: str,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    """Read-only — has this job already been promoted to a suite? Lets the
    frontend show 'already promoted to suite X' instead of re-offering
    preview/approve for a job already actioned. APPROVE_AUTOMATION (not the
    looser view-only permission) because the response reveals suite
    membership/approval identity — still role-gated the same as approval,
    only the per-project OWNERSHIP check is relaxed to org-visibility
    (second follow-up review requirement #4, see
    _load_authorized_completed_impact_job's docstring): this is a read-only
    lookup, protected separately from the mutating approve route below."""
    await _load_authorized_completed_impact_job(
        job_id, current_user, required_project_id=project_id, visibility_only=True,
    )
    lineage = await _db.get_regression_suite_lineage(job_id, project_id)
    return {"lineage": lineage}


def _regression_suite_can_approve(project: dict, current_user: dict) -> tuple:
    """Server-derived approval capability for the preview response (third
    follow-up review item #1). MUST mirror the exact policy the approval
    route enforces: approve_regression_suite_route loads its project via
    _load_authorized_completed_impact_job with visibility_only=False, i.e.
    core.database.get_project(project_id, user_id) — a strict
    `WHERE id=? AND user_id=?` match. That is reproduced here as a plain
    field comparison against the SAME project row (fetched under
    visibility_only=True for preview), not a second, independently-written
    check that could drift from the approval route over time.

    This is presentation guidance only — the approve route re-derives and
    enforces this itself regardless of what the frontend does with these
    two fields, so a forged/stale frontend request is still denied."""
    can_approve = project.get("user_id") == current_user["id"]
    reason = None if can_approve else (
        "You can view this preview because your role has org-wide visibility into this project, "
        "but creating the regression suite is restricted to the project owner."
    )
    return can_approve, reason


@app.post("/api/copilot/projects/{project_id}/impact-jobs/{job_id}/regression-suite/preview")
async def preview_regression_suite(
    project_id: int,
    job_id: str,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    """Persists nothing — a pure preview of what approving this job would
    create. Permission.APPROVE_AUTOMATION (not CREATE_JOB) because this
    exposes and is about to promote specific executable-test membership,
    the same sensitivity class as POST .../automation-suites itself — but
    unlike approval, the per-project check is org-visibility, not strict
    ownership (second follow-up review requirement #4: "allow authorized
    read-only preview and protect approval separately" — chosen over
    building new frontend capability-probing plumbing, since
    get_project_for_user's org-visibility rule already exists and is
    already what the Impact Detail CTA's role check implicitly assumed).

    Third follow-up review item #1 — the response also carries
    `can_approve`/`approval_restriction_reason`, computed by
    _regression_suite_can_approve() from the SAME project row against the
    SAME ownership policy the approval route enforces. Role alone
    (project_admin/org_admin/super_admin all pass the APPROVE_AUTOMATION
    permission check above) says nothing about ownership of THIS specific
    project — a non-owning org_admin previously saw an unconditionally
    role-enabled Create Regression Suite button and got a bare 404 on
    click. The frontend must gate that button on this field, not on role;
    approval remains owner-only in the approval route regardless.

    Second follow-up review requirement #2 — checked FIRST, before any
    authorization/DB work: the partial UNIQUE INDEX enforcing "at most one
    ACTIVE executable_test_definitions row per (project_id, tc_entity_id)"
    is what makes "the ACTIVE definition for this test case" well-defined
    in the first place. If it could not be established at startup (pre-
    existing duplicate data, or the index creation itself failed), this
    route must never silently proceed as if the guarantee held."""
    if not _db.regression_suite_invariant_ready():
        raise HTTPException(
            status_code=503,
            detail="Regression-suite preview is temporarily unavailable: the platform could not confirm "
                   "the one-ACTIVE-definition-per-test-case invariant at startup. Contact an administrator.",
        )
    from core.regression_suite_lineage import build_preview

    loaded = await _load_authorized_completed_impact_job(
        job_id, current_user, required_project_id=project_id, visibility_only=True,
    )
    preview = await build_preview(loaded["analysis"], job_id, project_id)
    can_approve, restriction_reason = _regression_suite_can_approve(loaded["project"], current_user)
    preview["can_approve"] = can_approve
    preview["approval_restriction_reason"] = restriction_reason
    return preview


@app.post("/api/copilot/projects/{project_id}/impact-jobs/{job_id}/regression-suite/approve")
async def approve_regression_suite_route(
    project_id: int,
    job_id: str,
    body: RegressionSuiteApprove,
    response: Response,
    current_user: dict = Depends(require_permission(Permission.APPROVE_AUTOMATION)),
):
    """Creates the suite — does NOT run it. Running remains the separate,
    unchanged POST .../automation-suites/{suite_id}/run action, so a human
    can review the created suite's membership before ever executing it
    (Packet 1G requirement #4 — no auto-create-and-run). Status code is set
    dynamically (never a fixed 201 on the decorator): 201 only for a
    genuinely new suite, 200 when this call returned an existing suite via
    idempotent replay — a caller must be able to tell the two apart, not
    just accept either as "success" (Packet 1G follow-up review item #6).
    Same invariant-readiness gate as preview — checked first, see that
    route's docstring."""
    if not _db.regression_suite_invariant_ready():
        raise HTTPException(
            status_code=503,
            detail="Regression-suite approval is temporarily unavailable: the platform could not confirm "
                   "the one-ACTIVE-definition-per-test-case invariant at startup. Contact an administrator.",
        )
    from core.regression_suite_lineage import (
        approve_regression_suite, RegressionSuiteAlreadyExistsError, StalePreviewMismatchError,
    )

    loaded = await _load_authorized_completed_impact_job(job_id, current_user, required_project_id=project_id)
    try:
        result = await approve_regression_suite(
            analysis=loaded["analysis"], impact_job_id=job_id, project_id=project_id,
            name=body.name, description=body.description,
            selected_tc_entity_ids=body.selected_tc_entity_ids, preview_hash=body.preview_hash,
            approved_by=current_user["id"],
        )
        response.status_code = 200 if result.get("idempotent_replay") else 201
        return result
    except StalePreviewMismatchError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except RegressionSuiteAlreadyExistsError as e:
        raise HTTPException(status_code=409, detail={
            "message": str(e),
            "existing_suite_id": e.existing["automation_suite_id"],
        })
    except _db.StalePreviewError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ── Phase 2: E2E Scenario Builder routes ─────────────────────────────────────

@app.get("/api/scenarios/types")
async def scenario_types(current_user: dict = Depends(get_current_user)):
    """List available E2E scenario types and their module chains."""
    from core.scenario_builder import E2E_CHAINS
    return {
        k: {
            "name": v["name"],
            "modules": v["modules"],
            "description": v["description"],
        }
        for k, v in E2E_CHAINS.items()
    }


@app.post("/api/scenarios/build", dependencies=[_REQUIRE_CREATE_JOB])
async def build_scenario(
    body: dict,
    current_user: dict = Depends(get_current_user),
):
    """
    Build an E2E scenario. KB-sourced steps are always included.
    AI gap-filling requires provider credentials in the body.

    Body: {
        scenario_type: "P2P"|"H2R"|"O2C"|"R2R"|"S2P"|"CUSTOM",
        modules: [...],          # optional override for CUSTOM
        release: "26B",
        project_id: "",
        provider: "anthropic",   # optional — enables AI gap-filling
        api_key: "sk-...",
        model: "claude-haiku-4-5-20251001",
    }
    """
    from core.scenario_builder import ScenarioBuilder

    builder = ScenarioBuilder()
    call_ai = None
    client  = None

    provider = body.get("provider", "")
    api_key  = body.get("api_key", "")
    model    = body.get("model", "")

    if provider and api_key:
        # Build a minimal call_ai wrapper using existing enterprise_provider pattern
        try:
            from core.enterprise_provider import create_client, call_ai as _call_ai
            client  = create_client(provider, api_key)
            call_ai = _call_ai
        except Exception:
            pass

    # body.project_id is a client claim that selects whose test cases and KB
    # entries the scenario is built from — verify it against this user's
    # visible projects before anything is read or written under it.
    _scenario_project = body.get("project_id") or ""
    if _scenario_project:
        try:
            await resolve_scope(current_user, _scenario_project)
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")
        _scenario_project = str(_scenario_project)

    # builder.build() does synchronous KG/KB I/O and (optionally) LLM calls —
    # run it off the event loop instead of stalling every other request.
    try:
        scenario = await asyncio.to_thread(
            builder.build,
            scenario_type=body.get("scenario_type", "P2P"),
            modules=body.get("modules"),
            release=body.get("release", ""),
            project_id=_scenario_project,
            user_id=current_user.get("id", 0),
            call_ai=call_ai,
            client=client,
            provider=provider,
            api_key=api_key,
            model=model,
        )
    except ValueError as exc:    # unknown scenario type
        raise HTTPException(status_code=422, detail=str(exc))
    return scenario.to_dict()


# ── E2E Flow detail & download endpoints ─────────────────────────────────────

@app.get("/api/scenarios/{scenario_type}/flow")
async def get_e2e_flow(
    scenario_type: str,
    current_user: dict = Depends(get_current_user),
):
    """Return the complete E2E flow JSON for a scenario type (P2P/H2R/O2C/R2R/S2P)."""
    import json as _json
    from pathlib import Path as _Path
    flow_file = _Path(__file__).parent / "knowledge_base" / "e2e_flows" / f"{scenario_type.upper()}.json"
    if not flow_file.exists():
        raise HTTPException(status_code=404, detail=f"No flow data for scenario type '{scenario_type}'")
    return _json.loads(flow_file.read_text())


@app.get("/api/scenarios/{scenario_type}/download")
async def download_e2e_flow(
    scenario_type: str,
    fmt: str = "xlsx",
    current_user: dict = Depends(get_current_user),
):
    """Download the complete E2E scenario as Excel or JSON."""
    import json as _json, io
    from pathlib import Path as _Path
    from fastapi.responses import StreamingResponse, JSONResponse as _JR

    flow_file = _Path(__file__).parent / "knowledge_base" / "e2e_flows" / f"{scenario_type.upper()}.json"
    if not flow_file.exists():
        raise HTTPException(status_code=404, detail=f"No flow data for '{scenario_type}'")
    flow = _json.loads(flow_file.read_text())

    if fmt == "json":
        return _JR(content=flow)

    # ── Excel export ──────────────────────────────────────────────────────────
    from openpyxl import Workbook as _WB
    from openpyxl.styles import (Font as _Fnt, PatternFill as _Fill,
                                  Alignment as _Align, Border as _Border, Side as _Side)
    from openpyxl.utils import get_column_letter as _gcl

    RED  = "EA1B3D"
    DARK = "2F2F39"
    PINK = "FFF0F3"
    BLUE = "EEF2FF"
    GREY = "F8F8F8"
    thin = _Side(style="thin", color="D0D0D0")
    bdr  = _Border(left=thin, right=thin, top=thin, bottom=thin)

    wb = _WB()

    # ── Sheet 1: Overview ─────────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Overview"
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 80

    def hdr_row(row, text, color=RED):
        c = ws.cell(row=row, column=1, value=text)
        c.font = _Fnt(bold=True, color="FFFFFF", size=11)
        c.fill = _Fill(fill_type="solid", fgColor=color)
        c.alignment = _Align(horizontal="left", vertical="center")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.row_dimensions[row].height = 24

    def data_row(row, label, value, bold=False):
        a = ws.cell(row=row, column=1, value=label)
        a.font = _Fnt(bold=True, size=10, color=DARK)
        a.fill = _Fill(fill_type="solid", fgColor=GREY)
        a.border = bdr
        a.alignment = _Align(vertical="top", wrap_text=True)
        b = ws.cell(row=row, column=2, value=str(value) if value is not None else "")
        b.font = _Fnt(size=10, bold=bold)
        b.border = bdr
        b.alignment = _Align(vertical="top", wrap_text=True)
        ws.row_dimensions[row].height = max(18, len(str(value))//80 * 14 + 18)

    hdr_row(1, f"Oracle Fusion 26B — {flow['name']} (E2E Scenario)", RED)
    data_row(2, "Scenario Type", flow["scenario_type"])
    data_row(3, "Release", flow["release"])
    data_row(4, "Description", flow["description"])
    data_row(5, "Business Context", flow["business_context"])
    data_row(6, "Modules Covered", " → ".join(flow["modules"]))
    data_row(7, "Personas", ", ".join(flow["personas"]))
    data_row(8, "Total Steps", flow["total_steps"])
    data_row(9, "Total Phases", len(flow["phases"]))
    ws.row_dimensions[5].height = 60

    # Test data
    ws.cell(row=11, column=1, value="TEST DATA").font = _Fnt(bold=True, size=10, color=RED)
    ws.merge_cells(start_row=11, start_column=1, end_row=11, end_column=2)
    for i, (k, v) in enumerate(flow.get("test_data", {}).items(), 12):
        data_row(i, k, v)

    # Business checkpoints
    cp_start = 13 + len(flow.get("test_data", {}))
    ws.cell(row=cp_start, column=1, value="BUSINESS CHECKPOINTS").font = _Fnt(bold=True, size=10, color=RED)
    ws.merge_cells(start_row=cp_start, start_column=1, end_row=cp_start, end_column=2)
    for j, cp in enumerate(flow.get("business_checkpoints", []), cp_start + 1):
        data_row(j, cp["module"], f"✓ {cp['checkpoint']} → Status: {cp['status_to_verify']}")

    # ── Sheet 2: Full Flow (all phases + steps) ───────────────────────────────
    ws2 = wb.create_sheet("Full Flow")
    ws2.column_dimensions["A"].width = 8
    ws2.column_dimensions["B"].width = 26
    ws2.column_dimensions["C"].width = 58
    ws2.column_dimensions["D"].width = 40
    ws2.column_dimensions["E"].width = 46
    ws2.freeze_panes = "A2"

    # Header
    FLOW_COLS = ["#", "Module / Phase", "Action", "Navigation Path", "Expected Result"]
    for ci, col in enumerate(FLOW_COLS, 1):
        c = ws2.cell(row=1, column=ci, value=col)
        c.font = _Fnt(bold=True, color="FFFFFF", size=10)
        c.fill = _Fill(fill_type="solid", fgColor=RED)
        c.alignment = _Align(horizontal="center", vertical="center")
        c.border = bdr
    ws2.row_dimensions[1].height = 28

    row = 2
    for phase in flow["phases"]:
        # Phase header row
        phase_label = f"PHASE {phase['phase_no']}: {phase['phase_name']} ({phase['module']})"
        c = ws2.cell(row=row, column=1, value=f"P{phase['phase_no']}")
        c.font = _Fnt(bold=True, color="FFFFFF", size=10)
        c.fill = _Fill(fill_type="solid", fgColor=DARK)
        c.alignment = _Align(horizontal="center", vertical="center")
        c.border = bdr
        for ci in range(2, 6):
            val = phase_label if ci == 2 else (phase["business_purpose"] if ci == 3 else "")
            cell = ws2.cell(row=row, column=ci, value=val)
            cell.font = _Fnt(bold=True, size=10, color="FFFFFF" if ci == 2 else "FFFFFF")
            cell.fill = _Fill(fill_type="solid", fgColor=DARK)
            cell.alignment = _Align(vertical="center", wrap_text=True)
            cell.border = bdr
        ws2.row_dimensions[row].height = 30
        row += 1

        # Step rows
        for s in phase["steps"]:
            alt = (s["step_no"] % 2 == 0)
            fill = _Fill(fill_type="solid", fgColor=BLUE if not alt else PINK)
            vals = [s["step_no"], phase["module"], s["action"], s.get("navigation", ""), s["expected_result"]]
            for ci, val in enumerate(vals, 1):
                c = ws2.cell(row=row, column=ci, value=val)
                c.font = _Fnt(size=9)
                c.fill = fill
                c.border = bdr
                c.alignment = _Align(vertical="top", wrap_text=True,
                                     horizontal="center" if ci == 1 else "left")
            line_h = max(24, len(str(s["action"]))//55 * 14 + 18)
            ws2.row_dimensions[row].height = line_h
            row += 1

        # Handoff row
        if phase.get("handoff_to_next"):
            c = ws2.cell(row=row, column=1, value="→")
            c.font = _Fnt(bold=True, color=RED, size=11)
            c.alignment = _Align(horizontal="center", vertical="center")
            c.border = bdr
            hc = ws2.cell(row=row, column=2, value=f"Handoff: {phase['handoff_to_next']}")
            hc.font = _Fnt(italic=True, size=9, color="555555")
            hc.border = bdr
            ws2.merge_cells(start_row=row, start_column=2, end_row=row, end_column=5)
            ws2.row_dimensions[row].height = 20
            row += 1

        # Expected outcome
        c = ws2.cell(row=row, column=1, value="✓")
        c.font = _Fnt(bold=True, color="16a34a", size=11)
        c.alignment = _Align(horizontal="center", vertical="center")
        c.border = bdr
        oc = ws2.cell(row=row, column=2, value=f"Phase Outcome: {phase['expected_outcome']}")
        oc.font = _Fnt(bold=True, size=9, color="166534")
        oc.fill = _Fill(fill_type="solid", fgColor="DCFCE7")
        oc.border = bdr
        ws2.merge_cells(start_row=row, start_column=2, end_row=row, end_column=5)
        ws2.row_dimensions[row].height = 22
        row += 2  # blank row between phases

    # ── Write bytes ────────────────────────────────────────────────────────────
    buf = io.BytesIO()
    harden_workbook(wb)
    wb.save(buf)
    buf.seek(0)
    fname = f"Oracle_26B_{scenario_type.upper()}_{flow['name'].replace(' ','_')}_E2E_Flow.xlsx"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": _content_disposition(fname)},
    )


# ── Scenario Coverage Analysis ───────────────────────────────────────────────

@app.post("/api/scenarios/coverage-analysis")
async def scenario_coverage_analysis(
    body: dict,
    fmt: str = "json",
    current_user: dict = Depends(get_current_user),
):
    """
    Given a list of test scenario descriptions, return how many KG test cases
    match each scenario and whether coverage is sufficient.

    Body: {
      "scenarios": ["Scenario 1 text", "Scenario 2 text", ...],
      "module_filter": "General Ledger",   // optional
      "threshold": 3                       // min TCs for "covered" (default 3)
    }

    Returns per-scenario: matched TCs, coverage status, gaps.
    Also returns aggregate coverage %, uncovered scenarios list.
    """
    import sqlite3 as _sq, json as _jso
    from pathlib import Path as _Path

    scenarios = body.get("scenarios", [])
    if not scenarios:
        raise HTTPException(400, "At least one scenario is required")
    if len(scenarios) > 200:
        raise HTTPException(400, "Maximum 200 scenarios per request")

    module_filter = (body.get("module_filter") or "").strip().lower()
    threshold     = max(1, int(body.get("threshold", 3)))

    # ── Load all KG test cases ─────────────────────────────────────────────────
    from core.database import DB_PATH
    # Non-admin users are matched only against their own projects' test cases.
    visible = await _kg_visible_project_ids(current_user)
    scope_sql, scope_params = "", []
    if visible is not None:
        scope_sql = f" AND tc.project_id IN ({','.join('?' * len(visible)) or 'NULL'})"
        scope_params = list(visible)
    conn = _sq.connect(str(DB_PATH))
    conn.row_factory = _sq.Row
    sql = f"""
        SELECT tc.name, tc.props_json, m.name as module
        FROM kg_entities tc
        LEFT JOIN kg_edges e  ON e.from_id = tc.id AND e.relation IN ('TESTS','belongs_to','BELONGS_TO')
        LEFT JOIN kg_entities m ON m.id = e.to_id AND m.type = 'module'
        WHERE tc.type = 'test_case'{scope_sql}
    """
    rows = conn.execute(sql, scope_params).fetchall()
    conn.close()

    all_tcs = []
    for r in rows:
        props = {}
        try: props = _jso.loads(r["props_json"] or "{}")
        except: pass
        all_tcs.append({
            "name": r["name"] or "",
            "module": r["module"] or props.get("module",""),
            "type": props.get("type",""),
            "priority": props.get("priority",""),
        })

    # Apply module filter
    if module_filter:
        all_tcs = [t for t in all_tcs if module_filter in (t["module"] or "").lower()]

    # ── Also load test_steps KB for step coverage check ───────────────────────
    steps_dir = _Path(__file__).parent / "knowledge_base" / "test_steps"
    steps_index = {}  # tc_name_lower → True
    for f in steps_dir.glob("*.json"):
        try:
            d = _jso.loads(f.read_text())
            for k in d.keys():
                steps_index[k.lower()] = True
        except: pass

    # ── Match each scenario against TCs ───────────────────────────────────────
    # Primary: semantic vector search over the KG test-case index (RAG).
    # Fallback: keyword token-overlap when the vector index is unavailable.
    import re as _re

    def _tokenize(text):
        return set(w for w in _re.sub(r"[^\w\s]", " ", text.lower()).split() if len(w) > 3)

    # Detect whether the semantic index is built
    use_semantic = False
    try:
        from core.tc_semantic_index import semantic_tc_search, get_index_stats, is_ai_based
        use_semantic = get_index_stats().get("indexed_test_cases", 0) > 0
    except Exception:
        use_semantic = False

    def _keyword_match(scenario):
        s_tokens = _tokenize(scenario)
        scored = []
        for tc in all_tcs:
            tc_tokens = _tokenize(tc["name"])
            if not tc_tokens:
                continue
            overlap = len(s_tokens & tc_tokens) / max(1, len(s_tokens))
            if overlap >= 0.15:
                scored.append({"tc_name": tc["name"], "module": tc["module"],
                               "type": tc["type"], "score": round(overlap, 3),
                               "ai_based": is_ai_based(tc["name"]) if use_semantic else False})
        scored.sort(key=lambda x: -x["score"])
        return scored

    # Semantic match has a relevance floor; below it we treat as no match.
    # Tuned for all-MiniLM-L6-v2 paraphrase similarity on short TC names.
    SEM_FLOOR = 0.34

    results = []
    total_covered = 0
    total_partial = 0
    ai_matched_total = 0

    for scenario in scenarios:
        if len(scenario.strip()) < 5:
            results.append({"scenario": scenario, "status": "skipped", "tc_count": 0, "matched_tcs": [], "has_steps": False, "ai_count": 0})
            continue

        if use_semantic:
            raw = semantic_tc_search(
                scenario, limit=20,
                module=module_filter if module_filter else None,
                min_similarity=SEM_FLOOR,
                caller_project_id=visible,
            )
            scored = [{
                "tc_name":  r["tc_name"],
                "module":   r["module"],
                "type":     r["type"],
                "score":    r["score"],
                "ai_based": r["ai_based"],
                "has_steps": r["tc_name"].lower() in steps_index,
            } for r in raw]
        else:
            scored = _keyword_match(scenario)
            for s in scored:
                s["has_steps"] = s["tc_name"].lower() in steps_index

        top = scored[:20]
        tc_count = len(top)
        has_steps = any(t.get("has_steps") for t in top[:5])
        ai_count = sum(1 for t in top if t.get("ai_based"))
        ai_matched_total += ai_count

        if tc_count >= threshold:
            status = "covered"; total_covered += 1
        elif tc_count > 0:
            status = "partial"; total_partial += 1
        else:
            status = "not_covered"

        results.append({
            "scenario": scenario,
            "status": status,
            "tc_count": tc_count,
            "matched_tcs": top[:10],
            "has_steps": has_steps,
            "ai_count": ai_count,
        })

    total = len([r for r in results if r.get("status") != "skipped"])
    not_covered_list = [r["scenario"] for r in results if r["status"] == "not_covered"]
    partial_list     = [r["scenario"] for r in results if r["status"] == "partial"]
    coverage_pct     = round(total_covered / max(1, total) * 100, 1)

    summary = {
        "total_scenarios": len(scenarios),
        "total_tcs_in_kg": len(all_tcs),
        "covered":         total_covered,
        "partial":         total_partial,
        "not_covered":     len(not_covered_list),
        "coverage_pct":    coverage_pct,
        "threshold":       threshold,
        "module_filter":   module_filter or "All modules",
        "match_method":    "semantic_vector" if use_semantic else "keyword",
        "ai_based_matches": ai_matched_total,
    }

    if fmt != "xlsx":
        return {"summary": summary, "results": results,
                "uncovered_scenarios": not_covered_list,
                "partial_coverage_scenarios": partial_list}

    # ── Excel export ──────────────────────────────────────────────────────────
    import io as _io
    from openpyxl import Workbook as _WB
    from openpyxl.styles import Font as _Fnt, PatternFill as _Fill, Alignment as _Align, Border as _Border, Side as _Side
    from fastapi.responses import StreamingResponse as _SR

    RED  = "EA1B3D"; DARK = "2F2F39"; GRN = "D1FAE5"; AMB = "FEF3C7"; REDl = "FEE2E2"
    GREY = "F8F8F8"
    thin = _Side(style="thin", color="D0D0D0")
    bdr  = _Border(left=thin, right=thin, top=thin, bottom=thin)

    wb = _WB()

    # ── Sheet 1: Summary ─────────────────────────────────────────────────────
    ws = wb.active; ws.title = "Coverage Summary"
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 25

    def _hdr(row, text):
        c = ws.cell(row=row, column=1, value=text)
        c.font = _Fnt(bold=True, color="FFFFFF", size=12)
        c.fill = _Fill(fill_type="solid", fgColor=RED)
        c.alignment = _Align(horizontal="left", vertical="center")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.row_dimensions[row].height = 28

    def _row(row, k, v, fill=GREY):
        a = ws.cell(row=row, column=1, value=k); a.font = _Fnt(bold=True, size=10, color=DARK)
        a.fill = _Fill(fill_type="solid", fgColor=fill); a.border = bdr
        a.alignment = _Align(vertical="center", wrap_text=True)
        b = ws.cell(row=row, column=2, value=v); b.font = _Fnt(size=10)
        b.border = bdr; b.alignment = _Align(vertical="center")

    _hdr(1, "Oracle Fusion — Scenario Coverage Analysis")
    _row(2, "Total Scenarios Analyzed", summary["total_scenarios"])
    _row(3, "Total TCs in KG", summary["total_tcs_in_kg"])
    _row(4, "Module Filter", summary["module_filter"])
    _row(5, "Coverage Threshold (min TCs)", summary["threshold"])
    _row(6, "Covered Scenarios", f"{summary['covered']} ({summary['coverage_pct']}%)", GRN)
    _row(7, "Partial Coverage", summary["partial"], AMB)
    _row(8, "Not Covered", summary["not_covered"], REDl)

    # ── Sheet 2: Detailed Results ─────────────────────────────────────────────
    ws2 = wb.create_sheet("Scenario Details")
    hdrs = ["#", "Scenario", "Status", "TC Count", "Has Steps", "Top Matching TCs", "Module"]
    widths = [5, 55, 14, 10, 10, 60, 25]
    for i, (h, w) in enumerate(zip(hdrs, widths), 1):
        c = ws2.cell(row=1, column=i, value=h)
        c.font = _Fnt(bold=True, color="FFFFFF", size=10)
        c.fill = _Fill(fill_type="solid", fgColor=DARK)
        c.alignment = _Align(horizontal="center", vertical="center")
        ws2.column_dimensions[chr(64+i)].width = w
    ws2.row_dimensions[1].height = 22

    STATUS_COLOR = {"covered": GRN, "partial": AMB, "not_covered": REDl, "skipped": "EEEEEE"}
    for ri, r in enumerate(results, 2):
        top_names = "; ".join(t["tc_name"] for t in r.get("matched_tcs", [])[:5])
        top_mods  = ", ".join(set(t.get("module","") for t in r.get("matched_tcs",[])[:3] if t.get("module")))
        row_data  = [ri-1, r["scenario"], r["status"].replace("_"," ").title(),
                     r["tc_count"], "Yes" if r.get("has_steps") else "No", top_names, top_mods]
        fill = STATUS_COLOR.get(r["status"], GREY)
        for ci, val in enumerate(row_data, 1):
            c = ws2.cell(row=ri, column=ci, value=val)
            c.font = _Fnt(size=9)
            c.fill = _Fill(fill_type="solid", fgColor=fill if ci == 3 else GREY)
            c.border = bdr
            c.alignment = _Align(vertical="top", wrap_text=True)
        ws2.row_dimensions[ri].height = 32

    # ── Sheet 3: Uncovered scenarios ─────────────────────────────────────────
    ws3 = wb.create_sheet("Gaps")
    ws3.column_dimensions["A"].width = 8
    ws3.column_dimensions["B"].width = 80
    ws3.column_dimensions["C"].width = 15
    for ci, h in enumerate(["#", "Scenario", "Status"], 1):
        c = ws3.cell(row=1, column=ci, value=h)
        c.font = _Fnt(bold=True, color="FFFFFF"); c.fill = _Fill(fill_type="solid", fgColor=RED)
    for i, r in enumerate([x for x in results if x["status"] != "covered"], 2):
        ws3.cell(row=i, column=1, value=i-1).border = bdr
        c2 = ws3.cell(row=i, column=2, value=r["scenario"])
        c2.border = bdr; c2.alignment = _Align(wrap_text=True)
        c3 = ws3.cell(row=i, column=3, value=r["status"].replace("_"," ").title())
        c3.fill = _Fill(fill_type="solid", fgColor=AMB if r["status"]=="partial" else REDl)
        c3.border = bdr

    harden_workbook(wb); buf = _io.BytesIO(); wb.save(buf); buf.seek(0)
    return _SR(
        iter([buf.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Oracle_Scenario_Coverage_Analysis.xlsx"'},
    )


# ── Phase 3: SME Review Workflow routes ──────────────────────────────────────

@app.get("/api/kb/review-queue")
async def kb_review_queue(
    project_id: str = "",
    include_cases: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """
    List generated entries awaiting SME approval (newest first). These are NOT
    yet in the live KB — approval promotes them; rejection keeps them out.
    include_cases=true returns the full test case list for the review UI.
    Requires project_admin or above.
    """
    from core.rbac import Permission, has_permission
    from core.knowledge_base import KnowledgeBase
    if not has_permission(current_user, Permission.APPROVE_KB):
        raise HTTPException(status_code=403, detail="Insufficient permissions to view review queue")
    # Tenant scope: a non-admin reviewer sees only their own projects' entries
    # (None = platform admin, unrestricted). Previously omitting project_id
    # returned EVERY tenant's pending entries, full test cases included.
    return await asyncio.to_thread(
        KnowledgeBase().get_review_queue, project_id=project_id, role=current_user.get("role", ""),
        include_cases=include_cases, scope_project_ids=await visible_project_ids(current_user))


@app.post("/api/kb/{kb_id}/approve")
async def kb_approve(
    kb_id: str,
    body: dict = {},
    current_user: dict = Depends(get_current_user),
):
    """Approve a queued entry — promotes it into the live KB (KG seed, index,
    embeddings). body.approved_tc_names (list) approves a subset of cases.
    Requires project_admin+."""
    from core.knowledge_base import KnowledgeBase
    if not is_privileged_user(current_user):
        raise HTTPException(status_code=403, detail="This action is restricted to platform administrators.")
    ok = KnowledgeBase().approve_entry(
        kb_id, reviewer_id=current_user["id"],
        notes=body.get("notes", "") if body else "",
        approved_tc_names=body.get("approved_tc_names") if body else None,
    )
    if not ok:
        raise HTTPException(status_code=404, detail=f"KB entry '{kb_id}' not found")
    return {"success": True, "kb_id": kb_id, "action": "approved"}


@app.post("/api/kb/{kb_id}/reject")
async def kb_reject(
    kb_id: str,
    body: dict = {},
    current_user: dict = Depends(get_current_user),
):
    """Reject a KB entry. Requires project_admin+."""
    from core.knowledge_base import KnowledgeBase
    if not is_privileged_user(current_user):
        raise HTTPException(status_code=403, detail="This action is restricted to platform administrators.")
    ok = KnowledgeBase().reject_entry(
        kb_id, reviewer_id=current_user["id"],
        reason=body.get("reason", "") if body else "",
    )
    if not ok:
        raise HTTPException(status_code=404, detail=f"KB entry '{kb_id}' not found")
    return {"success": True, "kb_id": kb_id, "action": "rejected"}


# ── Phase 3: Test Execution Feedback Loop ─────────────────────────────────────
# Wave 0 / Packet 0.1 v2 (ADR-047, supersedes ADR-038's design — a second
# review found ADR-038's single-global-secret design let any caller with the
# shared secret claim any project_id via the request body). Each authorized
# sender is now a row in webhook_sources (provisioned via
# scripts/create_webhook_source.py, not an API/admin-UI route — none exists
# in Wave 0), scoped to exactly one project + provider. Authorization comes
# from that row's server-side config; nothing in the request itself is ever
# trusted for project_id/provider. This is a first-version custom-runner
# protocol — no compatibility claim is made for Jira Xray/Zephyr Scale/
# qTest's own webhook-signing conventions, which may differ; a real
# integration with any of them would need its own source-specific adapter.

_ALLOWED_WEBHOOK_PROVIDERS = ("jira", "zephyr", "qtest", "custom")


class ExecutionWebhookPayload(BaseModel):
    """Rejects non-object JSON (a JSON array fails Pydantic's dict-shaped
    validation, not a raw TypeError — mapped to a controlled 400 by the
    route, never a 500) and any unknown provider/status/oversized value."""
    delivery_id:  str             = Field(..., min_length=1, max_length=200)
    # None (the field omitted entirely), not a "custom" default — a default
    # here would make the route's project_id/provider mismatch check always
    # fire for any real non-custom source (e.g. one provisioned with
    # --provider jira) that correctly omits this genuinely-optional field,
    # rejecting every one of its deliveries with a misleading 403.
    provider:     Optional[str]   = None
    project_id:   Optional[int]   = None  # optional cross-check only — see the route's own note
    test_case_id: str             = Field(..., min_length=1, max_length=200)
    kb_entry_id:  str             = Field(default="", max_length=200)
    status:       str             = Field(...)
    run_id:       str             = Field(default="", max_length=200)
    metadata:     dict            = Field(default_factory=dict)

    @field_validator("provider", "status", mode="before")
    @classmethod
    def _lower(cls, v):
        return str(v).lower() if v is not None else v

    @field_validator("provider")
    @classmethod
    def _provider_allowed(cls, v):
        if v is not None and v not in _ALLOWED_WEBHOOK_PROVIDERS:
            raise ValueError(f"unknown provider: {v!r}")
        return v

    @field_validator("status")
    @classmethod
    def _status_allowed(cls, v):
        if v not in ("pass", "fail", "blocked"):
            raise ValueError("status must be pass|fail|blocked")
        return v


def _webhook_reject(reason: str) -> HTTPException:
    """401 for every auth failure — never distinguishes 'bad signature' from
    'expired timestamp' from 'unknown source' in the response, so an attacker
    probing the endpoint can't use the error to narrow down what's wrong. The
    real reason goes to structured logs only (logger, not the DB) — an
    unauthenticated caller must never be able to grow execution_webhook_events
    by spamming failed attempts; see claim_webhook_event's docstring in
    core/database.py for the same boundary from the write side."""
    return HTTPException(status_code=401, detail="Webhook authentication failed")


async def _authenticate_webhook_source(request: Request, raw_body: bytes) -> dict:
    """Returns the webhook_sources row (decrypted secret(s) included) on
    success — its project_id/provider are what the rest of the request is
    authorized to touch. Raises HTTPException(401) on any failure. Signature
    is HMAC-SHA256 over f"{timestamp}.{raw_body}" using the source's own
    secret (current, or previous if within its rotation grace window) —
    binding the timestamp into the signed material prevents replaying an old
    signature with a freshly-forged timestamp header."""
    import hashlib
    import hmac as _hmac

    source_id = request.headers.get("X-Webhook-Source-Id", "")
    signature = request.headers.get("X-Webhook-Signature", "")
    timestamp_header = request.headers.get("X-Webhook-Timestamp", "")
    if not source_id or not signature or not timestamp_header:
        raise _webhook_reject("missing_header")

    try:
        timestamp = float(timestamp_header)
    except ValueError:
        raise _webhook_reject("malformed_timestamp")
    # float() also accepts "nan"/"inf"/"-inf", and abs(now - nan) > tolerance is
    # always False (NaN comparisons never succeed) — that would silently disable
    # the replay window instead of rejecting the header, so reject explicitly.
    if not math.isfinite(timestamp):
        raise _webhook_reject("malformed_timestamp")

    tolerance = settings.execution_webhook_timestamp_tolerance_seconds
    if abs(time.time() - timestamp) > tolerance:
        logger.warning("[Webhook] rejected: timestamp_out_of_tolerance, source_id=%s", source_id)
        raise _webhook_reject("timestamp_out_of_tolerance")

    source = await _db.get_webhook_source(source_id)
    if not source:
        logger.warning("[Webhook] rejected: unknown_source, source_id=%s", source_id)
        raise _webhook_reject("unknown_source")

    signed_material = f"{timestamp_header}.".encode() + raw_body
    # Case-fold the caller-supplied signature — some HMAC-hexdigest client
    # libraries emit uppercase hex by default, and there's no security cost
    # to accepting either case (this is a protocol we define, not one we're
    # matching against a fixed external spec).
    signature_lower = signature.lower()
    expected_current = _hmac.new(source["secret"].encode(), signed_material, hashlib.sha256).hexdigest()
    # constant-time compare — a naive == leaks timing info about how many
    # leading bytes matched, letting an attacker brute-force the signature
    # byte-by-byte instead of needing the whole secret at once.
    ok = _hmac.compare_digest(expected_current, signature_lower)
    if not ok and source.get("previous_secret") and (source.get("previous_secret_expires_at") or 0) > time.time():
        expected_previous = _hmac.new(source["previous_secret"].encode(), signed_material, hashlib.sha256).hexdigest()
        ok = _hmac.compare_digest(expected_previous, signature_lower)
    if not ok:
        logger.warning("[Webhook] rejected: signature_mismatch, source_id=%s", source_id)
        raise _webhook_reject("signature_mismatch")

    await _db.touch_webhook_source(source_id)
    return source


# Per-source sliding-window rate limit, in-memory. Adequate for this
# single-instance deployment (docs/architecture/wave0-baseline.md) — a
# multi-instance deployment needs a shared store (Redis) instead; that's a
# Wave 1+ gap, not solved here.
_webhook_rate_limit_hits: dict = {}


# Per-(project, tc_id) in-process lock. Closes a real lost-update race: two
# genuinely concurrent deliveries for the SAME test case (different
# delivery_id, so claim_webhook_event's idempotency doesn't dedupe them)
# both read execution_count=N, both compute N+1 in Python, both write N+1 —
# one increment silently lost, since KnowledgeGraph.add_entity()'s upsert
# replaces the whole props_json key rather than doing an atomic +1 in SQL.
# Single-instance-only, same as the rate limiter above — a multi-process
# deployment needs this serialized at the DB layer instead (Wave 1+, tracked
# alongside the add_entity swallowed-failure issue this packet also found).
_webhook_tc_locks: dict = {}


def _get_webhook_tc_lock(project_id: int, tc_id: str) -> "asyncio.Lock":
    import asyncio
    key = (project_id, tc_id)
    lock = _webhook_tc_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _webhook_tc_locks[key] = lock
    return lock


def _check_webhook_rate_limit(source_id: str) -> bool:
    now = time.time()
    hits = _webhook_rate_limit_hits.setdefault(source_id, [])
    while hits and hits[0] < now - 60:
        hits.pop(0)
    if len(hits) >= settings.execution_webhook_rate_limit_per_minute:
        return False
    hits.append(now)
    return True


def _update_kb_confidence_for_webhook(kb_entry_id: str, project_id: int, pass_rate: float) -> None:
    """Applies the pass-rate confidence blend only if the KB entry itself
    either carries no project_id (a global/shared entry — most of today's KB;
    see core/knowledge_base.py's get_review_queue for the same optional-field
    convention) or one matching this webhook's authorized project. Never
    touches an entry belonging to a different project."""
    from core.knowledge_base import KnowledgeBase, SUBDIR_IA, SUBDIR_TG, SUBDIR_TR, SUBDIR_VA
    kb = KnowledgeBase()
    for sub in (SUBDIR_TG, SUBDIR_IA, SUBDIR_VA, SUBDIR_TR):
        for f in sub.glob("*.json"):
            try:
                entry = json.loads(f.read_text())
            except Exception:
                continue
            if entry.get("kb_id") != kb_entry_id:
                continue
            entry_project_id = entry.get("project_id")
            if entry_project_id not in (None, "") and str(entry_project_id) != str(project_id):
                return  # KB entry belongs to a different project — never touch it
            old_conf = entry.get("confidence", 0.8)
            new_conf = round(0.7 * old_conf + 0.3 * pass_rate, 3)
            kb.update_confidence(kb_entry_id, new_conf)
            return


@app.post("/api/webhooks/execution")
async def execution_webhook(request: Request):
    """
    Provider-agnostic webhook for test execution results. Updates KG entity
    pass/fail counts and KB confidence. See the module comment above this
    route for the authorization model (source-registry-based, not
    body-based) and its vendor-compatibility scope (custom-runner protocol,
    not verified against Jira Xray/Zephyr/qTest's own conventions).

    Headers: X-Webhook-Source-Id, X-Webhook-Signature (hex), X-Webhook-Timestamp
    (unix epoch seconds).

    Body: {
        delivery_id: str,        # required — the SENDER's own stable event/delivery
                                  # ID, not derived from the timestamp, so a retry
                                  # with a fresh timestamp is still recognized as
                                  # the same event (idempotency key is
                                  # (source_id, delivery_id))
        provider: "jira"|"zephyr"|"qtest"|"custom",   # optional cross-check only
        project_id: int,         # optional cross-check only
        test_case_id: str,
        kb_entry_id: str,        # optional — used to update KB confidence
        status: "pass"|"fail"|"blocked",
        run_id: str,
        metadata: {...}
    }

    project_id/provider in the body are NEVER authoritative — if present,
    they must match the authenticated source's own configured project_id/
    provider, or the request is rejected. This is what actually prevents a
    source authenticated for one project from touching another project's
    data, not the body's own claim.

    Retry-safety of the KG-then-KB sequence (ADR-047/048 follow-up): the KG
    counter mutation and the KB confidence update are still two separate
    writes, but each is now independently retry-safe — claim_webhook_event's
    kg_applied/kb_applied flags (set via mark_webhook_event_kg_applied and
    mark_webhook_event_kb_applied right after each step succeeds) tell a
    retried attempt to skip whichever step already landed on a prior
    attempt, instead of redoing it. This matters for both directions: redoing
    the KG step would double-count an execution; redoing the KB step would
    double-apply its confidence blend (`0.7*old + 0.3*new`, NOT idempotent —
    it reads the KB's current confidence fresh each call, so a naive re-run
    blends an already-blended value). See tests/test_webhook_security.py::
    test_retry_after_kb_step_failure_does_not_double_count_kg.

    Known limitation, not solved here: the two writes are still not a single
    atomic transaction (see docs/DECISIONS.md ADR-041/ADR-042) — a crash
    between the KG write and mark_webhook_event_kg_applied would still be
    retried as if the KG write never happened (safe: it just re-applies an
    idempotent increment once more before being marked applied). What's
    fixed is specifically the case this packet's review flagged: a *later*
    step failing after the KG write is already durably marked applied. The
    target fix for true cross-store atomicity is still ADR-041's
    KG-projection refactor, tracked as Wave 1 work, not this packet's scope.
    """
    from core.knowledge_graph import KnowledgeGraph, EntityType

    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > settings.execution_webhook_max_body_bytes:
        raise HTTPException(status_code=413, detail="Payload too large")
    raw_body = await request.body()
    if len(raw_body) > settings.execution_webhook_max_body_bytes:
        raise HTTPException(status_code=413, detail="Payload too large")

    source = await _authenticate_webhook_source(request, raw_body)
    source_id = source["source_id"]

    if not _check_webhook_rate_limit(source_id):
        raise HTTPException(status_code=429, detail="Rate limit exceeded for this webhook source")

    try:
        parsed = json.loads(raw_body or b"{}")
    except json.JSONDecodeError:
        await _db.record_webhook_rejection(source_id, source["provider"], source["project_id"], "invalid_json")
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    try:
        payload = ExecutionWebhookPayload.model_validate(parsed)
    except ValidationError:
        await _db.record_webhook_rejection(source_id, source["provider"], source["project_id"], "schema_validation_failed")
        raise HTTPException(status_code=400, detail="Payload failed schema validation") from None

    # Authorization is this source row's own project_id/provider — never the
    # body's. A body-supplied value that disagrees is rejected outright
    # rather than silently ignored, so a misconfigured/misdirected sender is
    # caught rather than masked.
    if payload.project_id is not None and payload.project_id != source["project_id"]:
        await _db.record_webhook_rejection(source_id, source["provider"], source["project_id"], "project_mismatch")
        raise HTTPException(status_code=403, detail="project_id does not match this source's authorized project")
    if payload.provider is not None and payload.provider != source["provider"]:
        await _db.record_webhook_rejection(source_id, payload.provider, source["project_id"], "provider_mismatch")
        raise HTTPException(status_code=403, detail="provider does not match this source's authorized provider")

    project_id = source["project_id"]
    provider = source["provider"]
    project_id_str = str(project_id)

    claim = await _db.claim_webhook_event(
        source_id, payload.delivery_id, provider, project_id,
        payload.test_case_id, payload.run_id, payload.status,
        stale_processing_seconds=settings.execution_webhook_stale_processing_seconds,
    )
    if not claim["claimed"]:
        if claim.get("in_flight"):
            raise HTTPException(status_code=409, detail="This delivery is already being processed")
        # PROCESSED -> idempotent success, no re-mutation. FAILED/stale-PROCESSING
        # rows are claimed=True with retry=True instead, and fall through below.
        return {"success": True, "duplicate": True, "test_case_id": payload.test_case_id, "run_id": payload.run_id}

    kg = KnowledgeGraph()
    matched = None
    try:
        # Serializes concurrent deliveries for the SAME test case within this
        # process — closes a real lost-update race (two different delivery_ids
        # for the same tc_id, so idempotency doesn't dedupe them, both read
        # execution_count=N and both write N+1, one increment lost) found
        # during review. Single-instance-only, same documented scope as the
        # rate limiter above.
        async with _get_webhook_tc_lock(project_id, payload.test_case_id):
            if not claim.get("kg_applied"):
                matched = kg.find_entity_by_prop(EntityType.TEST_CASE, project_id_str, "tc_id", payload.test_case_id)
                if matched is None:
                    await _db.mark_webhook_event_failed(source_id, payload.delivery_id, "test_case_not_in_project")
                    raise HTTPException(status_code=404, detail="test_case_id not found in this source's authorized project")

                current_props = matched.get("props", {})
                prop_updates = {
                    "execution_count": current_props.get("execution_count", 0) + 1,
                    "last_execution_status": payload.status,
                }
                if payload.status == "pass":
                    prop_updates["pass_count"] = current_props.get("pass_count", 0) + 1
                elif payload.status == "fail":
                    prop_updates["fail_count"] = current_props.get("fail_count", 0) + 1

                # Wave 1 Packet 1.7 (ADR-041/053): routed through the same
                # producer -> submit_observations() boundary every other KG
                # writer uses, instead of a direct kg.add_entity() mutation —
                # closes one of ADR-041's two documented direct-mutation
                # exceptions (core/scenario_builder.py's remains, tracked
                # separately). submit_observations() still raises nothing on
                # a per-observation failure (validation-never-crashes
                # convention) — checking ingestion_result.ok and raising here
                # is what preserves this route's own existing "genuine write
                # failure -> mark FAILED, safe to retry" behavior.
                from core.knowledge_graph.ingestion import submit_observations
                from core.knowledge_graph.producers.execution_webhook import build_observation_batch as build_webhook_batch

                _batch = build_webhook_batch(
                    project_id=matched.get("project_id", ""), entity_id=matched["id"],
                    entity_type=EntityType(matched["type"]), entity_name=matched["name"],
                    prop_updates=prop_updates, run_id=payload.run_id,
                )
                _ingestion_result = await asyncio.to_thread(submit_observations, kg, _batch)
                if not _ingestion_result.ok:
                    raise RuntimeError(f"KG observation submission failed: {_ingestion_result.errors}")
                # Record that THIS delivery's KG increment has landed BEFORE
                # attempting the KB step below — if the KB step then throws, a
                # retry sees kg_applied=True and skips straight back here
                # without redoing the increment (see claim_webhook_event's and
                # mark_webhook_event_kg_applied's docstrings in core/database.py).
                await _db.mark_webhook_event_kg_applied(source_id, payload.delivery_id)
            else:
                # A prior attempt for this exact delivery_id already applied the
                # KG increment (claim_webhook_event told us so) — only re-derive
                # `matched` for the response's tc_matched field, never re-mutate.
                matched = kg.find_entity_by_prop(EntityType.TEST_CASE, project_id_str, "tc_id", payload.test_case_id)

            # Guarded the same way as the KG step, and for the same reason: the
            # confidence blend in _update_kb_confidence_for_webhook is NOT
            # idempotent (it reads the KB's current confidence fresh each
            # call), so if THIS step already succeeded on a prior attempt for
            # this exact delivery_id (recorded via mark_webhook_event_kb_applied
            # — e.g. mark_webhook_event_processed itself then failed, causing a
            # retry) and it ran again here, it would blend an already-blended
            # value a second time and silently drift the stored confidence.
            if not claim.get("kb_applied") and payload.kb_entry_id:
                entry_tcs = kg.find_entities_by_prop(EntityType.TEST_CASE, project_id_str, "kb_entry_id", payload.kb_entry_id)
                if entry_tcs:
                    total_runs = sum(tc["props"].get("execution_count", 0) for tc in entry_tcs)
                    total_pass = sum(tc["props"].get("pass_count", 0) for tc in entry_tcs)
                    if total_runs > 0:
                        _update_kb_confidence_for_webhook(payload.kb_entry_id, project_id, total_pass / total_runs)
                await _db.mark_webhook_event_kb_applied(source_id, payload.delivery_id)

        await _db.mark_webhook_event_processed(source_id, payload.delivery_id)
    except HTTPException:
        raise
    except Exception as e:
        await _db.mark_webhook_event_failed(source_id, payload.delivery_id, str(e)[:500])
        logger.error("[Webhook] processing failed, source_id=%s delivery_id=%s: %s",
                     source_id, payload.delivery_id, e)
        raise HTTPException(status_code=500, detail="Processing failed — safe to retry with the same delivery_id")

    return {
        "success": True,
        "provider": provider,
        "test_case_id": payload.test_case_id,
        "status": payload.status,
        "run_id": payload.run_id,
        "tc_matched": matched is not None,
    }


# ── Phase 3: Module Coverage Heatmap ─────────────────────────────────────────

@app.get("/api/coverage/heatmap")
async def coverage_heatmap(
    project_id: str = "",
    current_user: dict = Depends(get_current_user),
):
    """
    51-module coverage heatmap data.
    Returns tc_count, coverage_level (strong/partial/gap) per module.
    Merges KG data with the canonical 51-module list.
    """
    kg = await _kg_for_user(current_user, project_id)
    kg_coverage = {m["name"]: m for m in await asyncio.to_thread(kg.get_module_coverage, project_id)}

    # Load canonical module list from oracle_modules.json
    # The file may be a list [{name, pillar, ...}] or a dict {pillar_name: {...}, ...}
    canonical_names: list = []
    try:
        import json as _json
        from pathlib import Path as _Path
        oracle_modules_path = _Path(__file__).parent / "data" / "oracle_modules.json"
        if oracle_modules_path.exists():
            raw = _json.loads(oracle_modules_path.read_text())
            # Metadata keys to skip when the file is a dict
            _SKIP = {"_meta", "oracle_release_notes"}
            if isinstance(raw, list):
                canonical_names = [
                    {"name": m.get("name",""), "pillar": m.get("pillar","")} if isinstance(m, dict)
                    else {"name": str(m), "pillar": ""}
                    for m in raw if (m.get("name","") if isinstance(m, dict) else m) not in _SKIP
                ]
            elif isinstance(raw, dict):
                # Nested format: {PillarName: {modules: [{name, ...}, ...]}}
                for pillar, val in raw.items():
                    if pillar in _SKIP:
                        continue
                    if isinstance(val, dict) and "modules" in val:
                        for m in val["modules"]:
                            name = m.get("name", "") if isinstance(m, dict) else str(m)
                            if name:
                                canonical_names.append({"name": name, "pillar": pillar})
                    else:
                        # Flat dict: key is the module name
                        canonical_names.append({"name": pillar, "pillar": pillar})
    except Exception:
        pass

    result = []
    if canonical_names:
        for mod in canonical_names:
            name = mod["name"]
            if not name:
                continue
            kg_data = kg_coverage.get(name, {})
            tc_count = kg_data.get("tc_count", 0)
            result.append({
                "module":         name,
                "pillar":         mod.get("pillar", ""),
                "tc_count":       tc_count,
                "coverage_level": "strong" if tc_count >= 10 else "partial" if tc_count >= 3 else "gap",
                "props":          kg_data.get("props", {}),
            })
    else:
        # Fallback: return only what KG has
        result = list(kg_coverage.values())

    result.sort(key=lambda m: (-m["tc_count"], m["module"]))
    return {
        "modules": result,
        "summary": {
            "strong":  sum(1 for m in result if m["coverage_level"] == "strong"),
            "partial": sum(1 for m in result if m["coverage_level"] == "partial"),
            "gap":     sum(1 for m in result if m["coverage_level"] == "gap"),
            "total":   len(result),
        }
    }


@app.get("/api/taxonomy/coverage")
async def taxonomy_coverage(current_user: dict = Depends(get_current_user)):
    """Full L0 > L1 > L2 > L3 taxonomy coverage tree — powers the Taxonomy
    Coverage page. Only SME-approved KB test cases count as coverage (see
    core/taxonomy_coverage.py docstring for why)."""
    from core.taxonomy_coverage import compute_coverage
    return await asyncio.to_thread(compute_coverage)


@app.get("/api/taxonomy/coverage/gaps")
async def taxonomy_coverage_gaps(l0: str, current_user: dict = Depends(get_current_user)):
    """Flat list of uncovered L3 leaves for one L0 pillar — the direct input
    a gap-closing generation run needs."""
    from core.taxonomy_coverage import uncovered_l3_for_pillar
    gaps = await asyncio.to_thread(uncovered_l3_for_pillar, l0)
    return {"l0": l0, "uncovered_count": len(gaps), "gaps": gaps}


async def run_taxonomy_gap_job(job_id: str, mode: str, l0: str, count: int, params: dict, user_id: int = 0):
    """Background task: generate gap-closing (mode='l3_gaps') or end-to-end
    flow (mode='e2e_flows') test cases for one L0 pillar via the enterprise
    provider cascade, then build the exact same downloadable Excel/Word/JSON
    output core.output_builder produces for a regular document-driven job —
    so results show up in Job History and download the same way as any
    SCM/HCM module job — and queue into the SME review queue, same
    governance path as everything else."""
    providers = get_enterprise_providers()

    async def _runner(provider: str, api_key: str, model: str):
        job = JOB_STORE.get(job_id)
        if not job:
            return
        start_time = time.time()
        try:
            _update_job(job, JobStatus.ANALYZING, 20, "Generating...")
            from core.l3_gap_closer import close_l3_gaps, generate_e2e_flows
            fn = close_l3_gaps if mode == "l3_gaps" else generate_e2e_flows
            requirements, test_data = await asyncio.to_thread(fn, l0, count, provider, api_key, model)

            tc_count = len(test_data.get("test_cases", []))
            if tc_count == 0:
                provider_outage = test_data.get("generation_stats", {}).get("_generation_all_failed")
                job.status = JobStatus.FAILED
                job.error = "provider_error" if provider_outage else "no_cases"
                job.progress = 0
                job.message = (
                    f"{provider} failed on every call for this pillar (outage, rate-limit, or "
                    f"billing/auth issue) — retrying with another provider." if provider_outage else
                    requirements.get("summary", "No test cases were generated.")
                )
                await _db.upsert_job(job, user_id)
                return

            _update_job(job, JobStatus.BUILDING, 80, f"Generated {tc_count} test case(s). Building output files...")
            elapsed = time.time() - start_time
            excel_path, json_path, word_path = await asyncio.gather(
                asyncio.to_thread(build_excel, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
                asyncio.to_thread(build_json, requirements, test_data, params, str(OUTPUT_DIR), elapsed),
                asyncio.to_thread(build_word, requirements, test_data, params, job_id, str(OUTPUT_DIR)),
            )

            job.status = JobStatus.COMPLETE
            job.progress = 100
            job.message = f"Complete! {tc_count} test case(s) generated for {l0}."
            job.completed_at = time.time()
            job.output_excel_path = excel_path
            job.output_json_path = json_path
            job.output_word_path = word_path
            job.stats = {
                **test_data.get("generation_stats", {}),
                "elapsed_seconds": round(elapsed, 1),
                "detected_module": l0, "detected_release": "AUTO", "mode": mode,
            }
            try:
                # G1-1 Step 1 known gap: this job (L3 taxonomy-gap closer) has
                # no project context anywhere in its call chain today —
                # project_id is always None here, so entries land scoped to
                # "project" with no project_id (fail-closed: invisible to
                # every project-scoped caller until a later step gives this
                # flow real project context, never silently global).
                rq = await asyncio.to_thread(kb.queue_for_review, requirements, test_data, params, job.stats,
                                              project_id=params.get("project_id"))
                if rq.get("queued"):
                    job.stats["review_queued"] = rq["queued"]
                    job.stats["duplicates_skipped"] = rq.get("duplicates_skipped", 0)
            except Exception as _kb_err:
                logger.warning(f"[Job {job_id[:8]}] Review queue save skipped: {_kb_err}")

            await _db.upsert_job(job, user_id)
            logger.info(f"[Job {job_id[:8]}] ✅ Taxonomy {mode} complete in {elapsed:.1f}s — "
                        f"{tc_count} test case(s) for {l0}")
        except Exception as e:
            job.status = JobStatus.FAILED
            job.error = _sanitize_error(str(e))
            job.progress = 0
            job.message = f"Failed: {_sanitize_error(str(e))}"
            await _db.upsert_job(job, user_id)

    await _run_enterprise_cascade(job_id, _runner, providers, user_id, label="TaxonomyGap")


@app.post("/api/taxonomy/coverage/close-gaps", dependencies=[_REQUIRE_CREATE_JOB])
async def taxonomy_coverage_close_gaps(
    background_tasks: BackgroundTasks,
    body: dict = {},
    current_user: dict = Depends(get_current_user),
):
    """Kick off a background job that generates real, Redwood-navigation-
    detailed test cases closing taxonomy coverage gaps for one L0 pillar
    (body.mode='l3_gaps': one case per uncovered L3 leaf) or drafts
    multi-step end-to-end flows (body.mode='e2e_flows'). Produces the same
    downloadable Excel/Word/JSON as any other Test Case Generator job."""
    l0 = (body.get("l0") or "").strip()
    mode = body.get("mode", "l3_gaps")
    count = body.get("count", 5)
    if not l0:
        raise HTTPException(422, "l0 (pillar name) is required")
    if mode not in ("l3_gaps", "e2e_flows"):
        raise HTTPException(422, "mode must be 'l3_gaps' or 'e2e_flows'")
    if not is_enterprise_available():
        raise HTTPException(503, "No enterprise AI providers are configured on this server.")
    try:
        count = max(1, min(int(count), 10))  # bounded — triggers real, sequential LLM calls
    except (TypeError, ValueError):
        count = 5

    job_id = str(uuid.uuid4())
    params = {
        "module": l0, "oracle_release": "AUTO",
        "doc_type": "l3_gap_closure" if mode == "l3_gaps" else "e2e_flow_closure",
        "filename": f"{l0} — {'Coverage Gap Closure' if mode == 'l3_gaps' else 'End-to-End Flows'}",
        "user_id": current_user["id"], "enterprise": True,
    }
    job = Job(job_id=job_id, job_type=JobType.TEST_GENERATION, params=_safe_params(params))
    await _track_job(job, current_user["id"])

    background_tasks.add_task(run_taxonomy_gap_job, job_id, mode, l0, count, params, current_user["id"])

    logger.info(f"[TaxonomyGap {job_id[:8]}] started — l0={l0}, mode={mode}, count={count}")
    return {"job_id": job_id, "status": "queued"}


# ── Phase 3: Batch Document Processing ───────────────────────────────────────

# VAPT-025 (2026-11-10): the old ``POST /api/batch/upload`` (BatchProcessor
# multipart intake) was removed. Nothing in static/ or tests/ called it, it read
# every part fully into memory with no type allow-list, per-file cap, zip-bomb
# check or project verification, and core/batch_processor.py never ran the
# batches it created. ``POST /batch/upload`` is the supported batch route.
#
# 2026-11-13: the path now answers a fixed 501 instead of 404/405, so a caller
# of the retired API gets a clear answer. It declares no body parameters (the
# upload is never parsed) and creates no batch record; BATCH_STORE is therefore
# never populated and the status route below answers 404 for every id.


@app.post("/api/batch/upload")
async def api_batch_upload_unavailable(current_user: dict = Depends(get_current_user)):
    raise HTTPException(status_code=501, detail="Batch processing is not available.")


@app.get("/api/batch/{batch_id}/status")
async def batch_status(
    batch_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Poll batch processing status and per-job results."""
    from core.batch_processor import BATCH_STORE, BatchProcessor
    batch = BATCH_STORE.get(batch_id)
    if batch is not None and not is_privileged_user(current_user) and batch.user_id != current_user["id"]:
        # Same answer as an unknown id: never confirm that someone else's batch exists.
        raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found")
    status = BatchProcessor.get_status(batch_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found")
    return status


# ── Phase 4: Agent Mesh routes ────────────────────────────────────────────────

@app.get("/api/agents/mesh")
async def mesh_status(current_user: dict = Depends(get_current_user)):
    """List all registered mesh agents and their capabilities."""
    from agent.mesh.mesh import get_default_mesh
    mesh = get_default_mesh()
    return {
        "agents":       mesh.list_agents(),
        "capabilities": mesh.list_capabilities(),
    }


@app.post("/api/agents/mesh/dispatch")
async def mesh_dispatch(
    body: dict,
    current_user: dict = Depends(require_privileged()),
):
    """
    Dispatch a message to the agent mesh.
    Body: {capability: str, payload: {...}, to_agent: ""}

    Useful for testing inter-agent communication from the portal UI.
    """
    from agent.mesh.mesh import get_default_mesh
    from agent.mesh.protocol import AgentCapability, AgentMessage

    try:
        cap = AgentCapability(body.get("capability", ""))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unknown capability '{body.get('capability')}'")

    # Packet 1G (ADR-085) — PREDICT_REGRESSION reaches RegressionPredictor,
    # which (as of this packet) trusts its caller to have already
    # authorized project_id; this generic dispatch route is directly
    # reachable by any authenticated user with an arbitrary payload, so it
    # is the SAME class of gap the two /api/regression/* routes had before
    # this pass. Enforce the identical owner-scoped project check here,
    # specifically for this one capability, rather than widening every
    # other mesh capability's trust model.
    if cap == AgentCapability.PREDICT_REGRESSION:
        # Same strict validation as POST /api/regression/predict (follow-up
        # review item #7) — this generic dispatch route is an equally
        # reachable path to the same unscoped-read class of gap, and a
        # payload shaped identically to that route's body should be
        # rejected/accepted identically, not validated more loosely just
        # because it arrived through a different route.
        try:
            validated = RegressionPredictRequest(**(body.get("payload", {}) or {}))
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if not await _db.get_project(validated.project_id, current_user["id"]):
            raise HTTPException(status_code=404, detail="Project not found.")
        # project_id normalized to str — matches every other RegressionPredictor
        # call site's convention (GET /api/regression/{job_id}, POST
        # /api/regression/predict) rather than passing the validated int
        # through and risking a str-vs-int mismatch against KG project_id
        # columns, which are stored/compared as strings.
        body["payload"] = {**validated.model_dump(), "project_id": str(validated.project_id)}
    elif (body.get("payload") or {}).get("project_id"):
        # G1-1 Step 2 — generalizes the PREDICT_REGRESSION fix above to every
        # other mesh capability: this route is reachable by any authenticated
        # (privileged) user with an arbitrary payload, and until now every
        # capability OTHER than PREDICT_REGRESSION trusted payload.project_id
        # unchecked — exactly the "same class of gap" the comment above
        # already called out. Verify it resolves to a project this caller can
        # actually see before the mesh ever dispatches on it.
        try:
            await resolve_scope(current_user, body["payload"]["project_id"])
        except ScopeDeniedError:
            raise HTTPException(status_code=404, detail="Project not found.")

    mesh = get_default_mesh()
    msg  = AgentMessage(
        capability=cap,
        payload=body.get("payload", {}),
        from_agent=f"user:{current_user.get('id', 0)}",
        to_agent=body.get("to_agent", ""),
    )
    reply = await asyncio.to_thread(mesh.dispatch, msg)
    return {
        "message_id":     reply.message_id,
        "correlation_id": reply.correlation_id,
        "status":         reply.status,
        "result":         reply.result,
        "error":          reply.error,
    }


static_dir = BASE_DIR / "static"

# Explicit routes BEFORE the static mount so they take priority

# Marketing pages get edited frequently and re-served under the same URL, unlike
# hashed/versioned app assets — without an explicit no-cache directive, FileResponse
# only sets Last-Modified/ETag, and browsers apply heuristic caching on top of that,
# so a plain reload (not a hard refresh) can silently serve a stale copy after an
# edit. Forcing revalidation on every navigation keeps this cheap (a 304 when
# unchanged) while guaranteeing edits show up immediately.
_NO_CACHE_HEADERS = {"Cache-Control": "no-cache"}


@app.get("/", include_in_schema=False)
async def serve_landing():
    """Public marketing/landing page — no auth required.

    Default changed 2026-09-18 to the newer multi-page `oracle-ai-site`
    (de-AI'd copy, real testimonial band, security/approach pages) in place
    of the older single-page `variant-l-agentic-stat-bottom-v2.html`.

    2026-09-24, direct request ("why does the URL have marketing/oracle-ai-
    site, it can be the default address"): this now serves the page's bytes
    directly instead of 307-redirecting to /marketing/oracle-ai-site/ — the
    visible URL is just `/`. This only works because oracle-ai-site's HTML
    already used paths RELATIVE to its own directory (`assets/site.css`,
    `implementation-testing/`, ...) via build_site.py's `rel(depth)`, never
    absolute `/marketing/oracle-ai-site/...` paths — relative resolution
    against `/` for the root page, and against the matching new routes below
    for every subpage/asset, works out to the exact same resolved URLs the
    old prefixed path produced. See serve_marketing_root_page/
    serve_marketing_root_assets below — the old /marketing/oracle-ai-site/*
    path (serve_oracle_ai_site) is left fully working, unchanged, so nothing
    bookmarked at the old URL breaks.
    """
    from fastapi.responses import FileResponse

    oracle_ai_site = static_dir / "marketing" / "oracle-ai-site" / "index.html"
    if oracle_ai_site.exists():
        return FileResponse(str(oracle_ai_site), media_type="text/html", headers=_NO_CACHE_HEADERS)
    # Fallback to the previous landing page, then the app, if the new site is missing.
    landing = static_dir / "marketing" / "variant-l-agentic-stat-bottom-v2.html"
    if landing.exists():
        return FileResponse(str(landing), media_type="text/html", headers=_NO_CACHE_HEADERS)
    return FileResponse(str(static_dir / "index.html"), media_type="text/html", headers=_NO_CACHE_HEADERS)


@app.get("/app", include_in_schema=False)
@app.get("/app/{full_path:path}", include_in_schema=False)
async def serve_app(full_path: str = ""):
    """Authenticated SPA — serves index.html for all /app/* routes."""
    from fastapi.responses import FileResponse
    return FileResponse(str(static_dir / "index.html"), media_type="text/html", headers=_NO_CACHE_HEADERS)


# VAPT-018 (2026-11-10): build scripts and other source/config files that live
# beside the served assets (static/marketing/oracle-ai-site/{pages,build_site,
# build_variant_c}.py, vendor README.md, ...) were downloadable without login.
# Neither the marketing routes nor the catch-all StaticFiles mount serve these
# suffixes or dotfiles any more — a 404, as if the file were not there.
_NON_SERVABLE_STATIC_SUFFIXES = frozenset({
    ".py", ".pyc", ".pyo", ".md", ".sh", ".bash", ".zsh", ".ps1", ".bat",
    ".sql", ".db", ".sqlite", ".sqlite3", ".env", ".key", ".pem", ".toml", ".cfg", ".ini",
    ".yml", ".yaml", ".lock", ".log", ".bak", ".orig", ".swp",
})


def _is_non_servable_static(path: str) -> bool:
    name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    if not name:
        return False
    if name.startswith("."):
        return True
    return any(name.endswith(sfx) for sfx in _NON_SERVABLE_STATIC_SUFFIXES)


class _SafeStaticFiles(StaticFiles):
    """StaticFiles that refuses _NON_SERVABLE_STATIC_SUFFIXES and dotfiles."""

    async def get_response(self, path: str, scope):
        if _is_non_servable_static(path):
            return Response(status_code=404)
        return await super().get_response(path, scope)


@app.get("/marketing/oracle-ai-site", include_in_schema=False)
@app.get("/marketing/oracle-ai-site/{full_path:path}", include_in_schema=False)
async def serve_oracle_ai_site(full_path: str = ""):
    """Multi-page marketing site (build_site.py output) — no auth required.

    Registered ahead of the catch-all StaticFiles mount below so it wins for
    this subtree. Without this, every page here (release-validation/,
    fdd-generation/, approach/, ...) fell through to the plain StaticFiles
    mount, which sends no Cache-Control header at all — the same stale-copy
    bug the `/` redirect's own comment already documents for this site, just
    unfixed for every page below the root. A rebuilt page (`build_site.py`)
    could sit on disk correctly while a browser kept serving last session's
    cached HTML. Only *.html responses get the no-cache treatment here —
    assets/site.css already cache-busts itself via its own ?v= query string,
    and images/fonts should keep normal browser caching, so any other file
    extension is served with default headers, unchanged from before.
    """
    from fastapi.responses import FileResponse

    root = (static_dir / "marketing" / "oracle-ai-site").resolve()
    rel_path = full_path.strip("/")
    # Resolve BEFORE the containment check: a plain relative_to() on the
    # unresolved path accepted "../../../.env" (pathlib keeps ".." segments
    # verbatim), letting an unauthenticated caller read any file the process
    # could, including .env, data/.fernet_key and data/portal.db.
    try:
        target = (root / rel_path).resolve() if rel_path else root
    except (OSError, RuntimeError, ValueError):
        return Response(status_code=404)

    if target.is_dir():
        target = target / "index.html"

    if target != root and root not in target.parents:
        return Response(status_code=404)

    if not target.exists() or not target.is_file() or _is_non_servable_static(str(target)):
        return Response(status_code=404)

    if target.suffix == ".html":
        return FileResponse(str(target), media_type="text/html", headers=_NO_CACHE_HEADERS)
    return FileResponse(str(target))


# Marketing site pages/assets at their own clean root path, added 2026-09-24
# alongside serve_landing's change above — /implementation/ instead of only
# /marketing/oracle-ai-site/implementation/. Whitelisted to the real page
# slugs rather than a generic `/{slug}/` catch-all, so this can never shadow
# /v2, /automation, /app, or any other single-segment route registered above
# it: a request for a non-whitelisted slug falls through to a plain 404,
# exactly what happened before this route existed (nothing here removes or
# changes any of those routes). `variant-c/` is deliberately left off this
# whitelist — it's a never-linked side page (see build_variant_c.py), still
# reachable only at its existing /marketing/oracle-ai-site/variant-c/ path.
_MARKETING_ROOT_SLUGS = frozenset({
    "approach", "case-studies", "comparison", "contact", "fdd-generation",
    "implementation", "implementation-testing", "release-advisory-26d",
    "release-validation", "roi-analysis", "security", "sitemap",
    "event-26d-impact",  # Oracle AI World 2026-10-25 booth page — QR code points here
})


@app.get("/{slug}/", include_in_schema=False)
async def serve_marketing_root_page(slug: str):
    if slug not in _MARKETING_ROOT_SLUGS:
        return Response(status_code=404)
    return await serve_oracle_ai_site(f"{slug}/")


@app.get("/assets/{full_path:path}", include_in_schema=False)
async def serve_marketing_root_assets(full_path: str):
    return await serve_oracle_ai_site(f"assets/{full_path}")


@app.get("/event-26d-impact/{full_path:path}", include_in_schema=False)
async def serve_event_26d_impact_assets(full_path: str):
    """The event booth page's own JS/CSS/privacy-notice files, referenced with
    plain relative paths from its index.html (app.js, event.css, privacy.html)
    — same pattern as serve_marketing_root_assets above, needed because
    serve_marketing_root_page only matches the bare /{slug}/ request itself."""
    return await serve_oracle_ai_site(f"event-26d-impact/{full_path}")


if static_dir.exists():
    app.mount("/", _SafeStaticFiles(directory=str(static_dir), html=True), name="static")


# ─── Entry Point ──────────────────────────────────────────────────────────────

def _bind_host() -> str:
    return (os.environ.get("HOST") or "127.0.0.1").strip() or "127.0.0.1"


if __name__ == "__main__":
    import uvicorn
    # PORT env var override (default 8000) — lets a demo run on port 80
    # (`sudo PORT=80 .venv/bin/python3 app.py`) without touching this file,
    # so the address bar can show a plain hostname with no port suffix.
    _port = int(os.environ.get("PORT", "8000"))
    print("\n" + "=" * 60)
    print("  QAVA — InfoBeans Technologies")
    print("=" * 60)
    print(f"  Portal:    http://localhost:{_port}")
    print(f"  API Docs:  http://localhost:{_port}/docs")
    print("=" * 60 + "\n")
    # VAPT-010: bind loopback by default. The portal is meant to be reached
    # through the reverse proxy (TLS, HSTS); set HOST=0.0.0.0 only on a machine
    # that must accept direct connections (a container, a LAN demo).
    # server_header=False: do not advertise "server: uvicorn" (PRE-003).
    uvicorn.run("app:app", host=_bind_host(), port=_port, reload=False, server_header=False)
