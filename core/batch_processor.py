"""
Batch Document Processor

Queues multiple documents for parallel AI analysis (test generation or impact analysis).
Returns a batch_id; each document becomes a separate job trackable via /api/jobs/{job_id}.

Uses:
  - ModelRouter — optimal provider selection per document type
  - Telemetry — batch-level and per-job instrumentation
  - audit_log — batch start and completion events
  - asyncio.gather — concurrent job execution within the batch
"""
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Dict, Any

logger = logging.getLogger(__name__)

# In-memory batch registry (same pattern as JOB_STORE)
BATCH_STORE: Dict[str, "Batch"] = {}


@dataclass
class BatchJobEntry:
    job_id:    str
    filename:  str
    status:    str = "queued"      # queued | running | complete | failed
    error:     str = ""


@dataclass
class Batch:
    batch_id:   str
    job_type:   str
    user_id:    int
    project_id: str
    created_at: float = field(default_factory=time.time)
    jobs:       List[BatchJobEntry] = field(default_factory=list)
    status:     str = "queued"     # queued | running | complete | partial_failure

    @property
    def total(self):     return len(self.jobs)
    @property
    def completed(self): return sum(1 for j in self.jobs if j.status == "complete")
    @property
    def failed(self):    return sum(1 for j in self.jobs if j.status == "failed")
    @property
    def progress(self):  return int((self.completed / self.total * 100) if self.total else 0)


class BatchProcessor:
    """
    Submits a collection of document bytes as individual jobs and tracks them
    as a logical batch. Jobs run concurrently (capped at MAX_CONCURRENT).
    """
    MAX_CONCURRENT = 3

    def create_batch(
        self,
        files: List[Dict],       # [{filename, content_bytes}]
        job_type: str,           # "test_generation" | "impact_analysis"
        params: dict,
        user_id: int = 0,
        project_id: str = "",
    ) -> str:
        """
        Register a batch. Returns batch_id immediately.
        Call run_batch() in a background task to actually process.
        """
        batch_id = str(uuid.uuid4())[:16]
        batch = Batch(
            batch_id=batch_id,
            job_type=job_type,
            user_id=user_id,
            project_id=project_id,
        )
        for f in files:
            job_id = str(uuid.uuid4())[:16]
            batch.jobs.append(BatchJobEntry(
                job_id=job_id,
                filename=f.get("filename", "unknown"),
            ))
        BATCH_STORE[batch_id] = batch

        try:
            from core.audit import audit_log, AuditEvent
            audit_log(AuditEvent.JOB_START, user_id=user_id,
                      resource_id=batch_id,
                      metadata={"job_type": job_type, "file_count": len(files), "project_id": project_id})
        except Exception:
            pass

        logger.info("Batch %s created: %d files, type=%s", batch_id, len(files), job_type)
        return batch_id

    async def run_batch(
        self,
        batch_id: str,
        files: List[Dict],
        params: dict,
        run_job_fn,            # async callable: run_job(job_id, content, filename, params)
    ) -> None:
        """
        Execute all jobs in the batch concurrently (capped at MAX_CONCURRENT).
        Update BatchJobEntry status as jobs complete/fail.
        """
        batch = BATCH_STORE.get(batch_id)
        if not batch:
            logger.error("Batch %s not found", batch_id)
            return

        batch.status = "running"
        semaphore = asyncio.Semaphore(self.MAX_CONCURRENT)
        start = time.time()

        async def _run_one(entry: BatchJobEntry, file_dict: dict):
            async with semaphore:
                entry.status = "running"
                try:
                    await run_job_fn(
                        job_id=entry.job_id,
                        content=file_dict.get("content_bytes", b""),
                        filename=file_dict.get("filename", ""),
                        params=params,
                    )
                    entry.status = "complete"
                except Exception as e:
                    entry.status = "failed"
                    entry.error = str(e)[:200]
                    logger.warning("Batch %s job %s failed: %s", batch_id, entry.job_id, e)

        tasks = [_run_one(entry, f) for entry, f in zip(batch.jobs, files)]
        await asyncio.gather(*tasks)

        elapsed = round(time.time() - start, 1)
        batch.status = "partial_failure" if batch.failed > 0 else "complete"

        try:
            from core.audit import audit_log, AuditEvent
            from core.telemetry import Telemetry
            audit_log(AuditEvent.JOB_COMPLETE, user_id=batch.user_id,
                      resource_id=batch_id,
                      metadata={"completed": batch.completed, "failed": batch.failed, "elapsed_s": elapsed})
            Telemetry().record_job_complete(
                job_type=f"batch_{batch.job_type}",
                module="", provider="", model="",
                duration_ms=int(elapsed * 1000),
                input_tokens=0, output_tokens=0,
                quality_score=batch.completed / batch.total if batch.total else 0,
                user_id=batch.user_id, project_id=batch.project_id,
            )
        except Exception:
            pass

        logger.info("Batch %s done: %d/%d complete in %.1fs",
                    batch_id, batch.completed, batch.total, elapsed)

    @staticmethod
    def get_status(batch_id: str) -> Optional[dict]:
        batch = BATCH_STORE.get(batch_id)
        if not batch:
            return None
        return {
            "batch_id":   batch.batch_id,
            "job_type":   batch.job_type,
            "status":     batch.status,
            "progress":   batch.progress,
            "total":      batch.total,
            "completed":  batch.completed,
            "failed":     batch.failed,
            "jobs": [
                {
                    "job_id":   j.job_id,
                    "filename": j.filename,
                    "status":   j.status,
                    "error":    j.error,
                }
                for j in batch.jobs
            ],
        }
