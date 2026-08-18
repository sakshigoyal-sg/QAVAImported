"""
Immutable audit log for the Oracle AI Engineering Platform.

Every platform action that modifies state is recorded here. Rows are
NEVER updated or deleted — append-only by convention and by the absence
of any UPDATE/DELETE helpers in this module.

Usage:
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.KB_CREATE, user_id=3, project_id="proj-1",
              resource_id=kb_id, metadata={"module": "Finance"})
"""
import json
import logging
import time
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class AuditEvent(str, Enum):
    # Auth
    LOGIN            = "login"
    LOGOUT           = "logout"
    LOGIN_FAILED     = "login_failed"
    PERMISSION_DENIED = "permission_denied"
    # Jobs
    JOB_START        = "job_start"
    JOB_COMPLETE     = "job_complete"
    JOB_FAILED       = "job_failed"
    # Knowledge Base
    KB_CREATE        = "kb_create"
    KB_APPROVE       = "kb_approve"
    KB_REJECT        = "kb_reject"
    KB_DELETE        = "kb_delete"
    KB_SMART_INGEST  = "kb_smart_ingest"
    # LLM
    LLM_CALL         = "llm_call"
    # Exports
    EXPORT           = "export"
    CONFLUENCE_PUBLISH = "confluence_publish"
    # Admin
    USER_ROLE_CHANGE = "user_role_change"
    PLUGIN_CONFIGURE = "plugin_configure"
    PROMPT_ACTIVATE  = "prompt_activate"
    RELEASE_INGEST   = "release_ingest"
    # Environment profiles (Wave 2 Packet 2.2, ADR-043/060)
    ENVIRONMENT_PROFILE_CREATE     = "environment_profile_create"
    ENVIRONMENT_PROFILE_APPROVE    = "environment_profile_approve"
    ENVIRONMENT_PROFILE_DEACTIVATE = "environment_profile_deactivate"


def audit_log(
    event: AuditEvent,
    user_id: int = 0,
    project_id: str = "",
    resource_id: str = "",
    metadata: Optional[dict] = None,
) -> None:
    """
    Write a single audit record synchronously.
    Never raises — failures are logged but never propagate to callers.
    """
    try:
        import sqlite3
        from core.database import DB_PATH

        conn = sqlite3.connect(str(DB_PATH))
        conn.execute("""
            INSERT INTO audit_log
            (event, user_id, project_id, resource_id, metadata_json, created_at)
            VALUES (?,?,?,?,?,?)
        """, (
            event.value if isinstance(event, AuditEvent) else str(event),
            user_id,
            project_id or "",
            resource_id or "",
            json.dumps(metadata or {}, default=str),
            time.time(),
        ))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("audit_log write failed (%s): %s", event, e)


async def get_audit_log(
    user_id: Optional[int] = None,
    project_id: Optional[str] = None,
    event_type: Optional[str] = None,
    limit: int = 200,
) -> list:
    """Query the audit log. Supports filtering by user, project, and event type."""
    import aiosqlite
    from core.database import DB_PATH

    clauses, params = [], []
    if user_id is not None:
        clauses.append("user_id = ?"); params.append(user_id)
    if project_id:
        clauses.append("project_id = ?"); params.append(project_id)
    if event_type:
        clauses.append("event = ?"); params.append(event_type)

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)

    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            f"SELECT * FROM audit_log {where} ORDER BY created_at DESC LIMIT ?", params
        ) as cur:
            rows = await cur.fetchall()

    result = []
    for r in rows:
        d = dict(r)
        d["metadata"] = json.loads(d.get("metadata_json") or "{}")
        result.append(d)
    return result
