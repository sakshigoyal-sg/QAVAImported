"""
Immutable audit log for the Oracle AI Engineering Platform.

Every platform action that modifies state is recorded here. Rows are
NEVER updated or deleted — append-only both by convention (no UPDATE/DELETE
helpers in this module) AND, since Wave 2 Packet 2.4 (ADR-061), enforced at
the database level by a `BEFORE UPDATE`/`BEFORE DELETE` trigger on
`audit_log` (core/database.py's schema — same pattern as `evidence_metadata`,
ADR-052) — holds even against a caller that bypasses this module entirely.

Until Packet 2.4, this module opened its own raw `sqlite3.connect()`/
`aiosqlite.connect()` connections directly against `DB_PATH`, bypassing
`core/repository.py`'s `RepositoryRouter` — the same class of gap ADR-049
already found in 9 standalone scripts, just inside this module's own
package. Both functions now route through the router's new `GOVERNANCE`
domain instead. **Scope note, stated honestly**: `audit_log()` itself
remains a synchronous call (not converted to `async`) — `core/scenario_builder.py`'s
`_persist_to_kg`'s caller chain calls it from a synchronous `build()` method
with no `await` available, and forcing that call site async is a larger,
separate refactor outside this packet's scope. The router-bypass fix and
the DB-level append-only trigger are both real and complete; the
event-loop-blocking concern for `audit_log()`'s SQLite write is unchanged
from before this packet (same class of issue already recorded, unfixed, for
`core/scenario_builder.py`'s KG writes in `docs/architecture/knowledge-graph.md`).

Usage:
    from core.audit import audit_log, AuditEvent
    audit_log(AuditEvent.KB_CREATE, user_id=3, project_id="proj-1",
              resource_id=kb_id, metadata={"module": "Finance"})
"""
import json
import logging
import re
import time
from enum import Enum
from typing import Optional

import aiosqlite

from core.repository import DatabaseDomain, router as _repo

logger = logging.getLogger(__name__)


class AuditEvent(str, Enum):
    # Auth
    LOGIN            = "login"
    LOGOUT           = "logout"
    PASSWORD_CHANGED = "password_changed"
    PASSWORD_RESET_BY_ADMIN = "password_reset_by_admin"   # PRE-008: a super_admin set another user's password
    LOGIN_FAILED     = "login_failed"
    PERMISSION_DENIED = "permission_denied"
    # VAPT-027 (2026-11-10): security events, written by core/security_events.py
    ACCOUNT_LOCKED       = "account_locked"        # this failed attempt triggered the 24h lock
    LOGIN_LOCKED_ATTEMPT = "login_locked_attempt"  # sign-in tried on an already-locked account
    LOGIN_THROTTLED      = "login_throttled"       # per-IP /auth/login ceiling hit
    TOKEN_REJECTED       = "token_rejected"        # invalid / expired / revoked / misused bearer token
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
    PROJECT_MEMBER_ADDED   = "project_member_added"
    PROJECT_MEMBER_REMOVED = "project_member_removed"
    PLUGIN_CONFIGURE = "plugin_configure"
    PROMPT_ACTIVATE  = "prompt_activate"
    RELEASE_INGEST   = "release_ingest"
    PLATFORM_API_KEY_SET     = "platform_api_key_set"
    PLATFORM_API_KEY_REMOVED = "platform_api_key_removed"
    # Environment profiles (Wave 2 Packet 2.2, ADR-043/060)
    ENVIRONMENT_PROFILE_CREATE     = "environment_profile_create"
    ENVIRONMENT_PROFILE_APPROVE    = "environment_profile_approve"
    ENVIRONMENT_PROFILE_DEACTIVATE = "environment_profile_deactivate"
    # Automation flow versions (Wave 3 Packet 3.2, ADR-066)
    AUTOMATION_FLOW_VERSION_CREATE   = "automation_flow_version_create"
    AUTOMATION_FLOW_VERSION_SUBMIT   = "automation_flow_version_submit"
    AUTOMATION_FLOW_VERSION_APPROVE  = "automation_flow_version_approve"
    AUTOMATION_FLOW_VERSION_REJECT   = "automation_flow_version_reject"
    AUTOMATION_FLOW_VERSION_ACTIVATE = "automation_flow_version_activate"
    AUTOMATION_FLOW_VERSION_RETIRE   = "automation_flow_version_retire"
    # Automation objects + locators (Wave 3 Packet 3.3, ADR-067)
    AUTOMATION_OBJECT_CREATE          = "automation_object_create"
    AUTOMATION_OBJECT_LOCATORS_UPDATE = "automation_object_locators_update"
    AUTOMATION_OBJECT_VERIFY          = "automation_object_verify"
    # KB eligibility lifecycle (Wave 3 Packet 1A, ADR-076) — reuses this
    # table rather than a new one; kb_review_sync_operations and
    # kb_eligibility_migration_snapshot stay as separate MUTABLE state
    # tables (rows get updated/read back), so every meaningful transition
    # on them is additionally mirrored here for the permanent record.
    KB_ELIGIBILITY_SYNC                = "kb_eligibility_sync"
    KB_ELIGIBILITY_SYNC_FAILED         = "kb_eligibility_sync_failed"
    KB_ELIGIBILITY_RECONCILE           = "kb_eligibility_reconcile"
    KB_ELIGIBILITY_BACKFILL            = "kb_eligibility_backfill"
    KB_ELIGIBILITY_ROLLBACK            = "kb_eligibility_rollback"
    KB_ELIGIBILITY_OVERRIDE_EXPIRED    = "kb_eligibility_override_expired"
    KB_ELIGIBILITY_QUARANTINE_VIEWED   = "kb_eligibility_quarantine_viewed"

    # OTM Scenario Library (Wave 3 Packet 1C) — registration is a rare,
    # governance-significant event; overlay edits are project-scoped and
    # user-initiated, so both get a permanent audit record.
    OTM_SCENARIO_LIBRARY_REGISTERED    = "otm_scenario_library_registered"
    OTM_SCENARIO_LIBRARY_OVERLAY_SAVED    = "otm_scenario_library_overlay_saved"
    OTM_SCENARIO_LIBRARY_ROLLED_BACK   = "otm_scenario_library_rolled_back"
    OTM_SCENARIO_LIBRARY_JOURNEY_DRAFT_SAVED = "otm_scenario_library_journey_draft_saved"

    # Quarterly Release Cycle pilot (2026-09-27, core/release_cycle.py) —
    # opt-in decisions are also append-only in their own table
    # (release_opt_in_decisions); this audit row is the cross-feature
    # record every other audited action already gets, not a substitute
    # for that table's own history.
    RELEASE_CYCLE_DATES_CONFIRMED = "release_cycle_dates_confirmed"
    RELEASE_CYCLE_OPT_IN_DECISION = "release_cycle_opt_in_decision"
    RELEASE_CYCLE_SIGN_OFF        = "release_cycle_sign_off"

    # Oracle AI World 2026-10-25 event booth page (public, no-login) — every
    # successful lead capture gets a record here in addition to its row in
    # event_leads, same cross-feature pattern as the release-cycle events above.
    EVENT_LEAD_CAPTURED = "event_lead_captured"

    # Configuration execution platform (2026-11-01, docs/architecture/config-execution.md).
    # The change request's own append-only config_change_events table is the
    # detailed record; these are the cross-feature audit entries.
    FUSION_CONNECTION_REGISTER   = "fusion_connection_register"
    FUSION_CONNECTION_CONNECT    = "fusion_connection_connect"
    FUSION_CONNECTION_DISCONNECT = "fusion_connection_disconnect"
    FUSION_PREFLIGHT             = "fusion_preflight"
    CONFIG_SNAPSHOT              = "config_snapshot"
    DESIGN_DOCUMENT_UPLOAD       = "design_document_upload"
    DESIGN_DECISION_RECORDED     = "design_decision_recorded"
    CONFIG_CHANGE_TRANSITION     = "config_change_transition"
    CONFIG_PLAN_APPROVED         = "config_plan_approved"
    CONFIG_EXECUTION_APPROVED    = "config_execution_approved"
    CONFIG_EXECUTION_STARTED     = "config_execution_started"

    # QAVA Automation Studio (2026-11-04, core/automation_studio/)
    STUDIO_ENVIRONMENT_SAVED   = "studio_environment_saved"
    STUDIO_ENVIRONMENT_REMOVED = "studio_environment_removed"
    STUDIO_SECRET_SAVED        = "studio_secret_saved"
    STUDIO_SECRET_DELETED      = "studio_secret_deleted"
    STUDIO_TEST_STATE          = "studio_test_state"
    STUDIO_RECORDING_SAVED     = "studio_recording_saved"
    STUDIO_RUN_REQUESTED       = "studio_run_requested"
    STUDIO_RUN_FINISHED        = "studio_run_finished"
    STUDIO_RUN_BLOCKED         = "studio_run_blocked"
    STUDIO_RUN_CANCELLED       = "studio_run_cancelled"
    STUDIO_HEALING_DECIDED     = "studio_healing_decided"
    STUDIO_LIVE_PICK           = "studio_live_pick"
    STUDIO_PROCESS_REVIEWED    = "studio_process_reviewed"
    STUDIO_WORKER_REGISTERED   = "studio_worker_registered"
    STUDIO_WORKER_REVOKED      = "studio_worker_revoked"
    STUDIO_EVIDENCE_PURGED     = "studio_evidence_purged"
    STUDIO_TEST_MIGRATED       = "studio_test_migrated"
    STUDIO_DISCOVERY_RUN       = "studio_discovery_run"
    STUDIO_REQUIREMENT_REVIEWED = "studio_requirement_reviewed"
    STUDIO_PROCESS_FLOW_SAVED  = "studio_process_flow_saved"
    STUDIO_TEST_CASES_GENERATED = "studio_test_cases_generated"
    STUDIO_TEST_CASE_REVIEWED  = "studio_test_case_reviewed"
    STUDIO_TEST_CASES_SAVED    = "studio_test_cases_saved"
    STUDIO_TRACE_LINKED        = "studio_trace_linked"
    STUDIO_TRACE_UNLINKED      = "studio_trace_unlinked"


# PRIV-022 (2026-11-13): the audit log is append-only, so an email written
# into it can never be erased. Rows identify the actor by ``user_id``; an
# email is resolved from that id when the log is READ (attach_actor_emails),
# for viewers allowed to see it. As a safety net for any caller that still
# passes one, audit_log() itself strips these metadata keys and an
# email-shaped resource_id, keeping only a keyed pseudonym (core/pseudonym.py).
# Rows written before this change are untouched (the UPDATE trigger forbids it).
_EMAIL_METADATA_KEYS = ("email", "work_email", "user_email", "actor_email", "member_email")
_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _pseudonymise(user_id: int, resource_id: str, metadata: Optional[dict]):
    """Return (resource_id, metadata) with raw emails replaced by a keyed pseudonym."""
    from core.pseudonym import email_pseudonym
    meta = dict(metadata or {})
    for key in _EMAIL_METADATA_KEYS:
        value = meta.pop(key, None)
        if isinstance(value, str) and value.strip() and not user_id:
            # only where there is no account id to identify the actor by
            meta.setdefault("email_hmac", email_pseudonym(value))
    rid = resource_id or ""
    if isinstance(rid, str) and _EMAIL_SHAPE.match(rid.strip()):
        rid = "email_hmac:" + email_pseudonym(rid)
    return rid, meta


async def attach_actor_emails(entries: list, viewer: Optional[dict]) -> list:
    """Resolve ``user_id`` -> ``actor_email`` at read time (PRIV-022).

    A privileged viewer (core.rbac.is_privileged_user) gets the email of every
    actor; any other viewer only for accounts in their own organisation. An
    id that no longer resolves (deleted account) gets ``actor_email: None`` —
    the row stays, pseudonymous. Identity rows are fetched through
    core.database (their own backend) and joined here in Python, never by SQL
    across the IDENTITY boundary."""
    viewer = viewer or {}
    ids = sorted({int(e.get("user_id") or 0) for e in entries if e.get("user_id")})
    emails = {}
    if ids:
        from core import database as _db
        from core.rbac import is_privileged_user
        privileged = is_privileged_user(viewer)
        viewer_org = viewer.get("org_id")
        for uid in ids:
            try:
                u = await _db.get_user_by_id(uid)
            except Exception:
                u = None
            if not u:
                continue
            if privileged or uid == viewer.get("id") or (viewer_org and u.get("org_id") == viewer_org):
                emails[uid] = u.get("email")
    for e in entries:
        e["actor_email"] = emails.get(int(e.get("user_id") or 0))
    return entries


def audit_log(
    event: AuditEvent,
    user_id: int = 0,
    project_id: str = "",
    resource_id: str = "",
    metadata: Optional[dict] = None,
) -> None:
    """
    Write a single audit record synchronously, through
    core/repository.py's RepositoryRouter (GOVERNANCE domain) rather than a
    direct sqlite3 connection — see module docstring for why this stays
    synchronous rather than async.
    Never raises — failures are logged but never propagate to callers, and
    the failure itself is surfaced via the logger.warning call below (not
    silently swallowed) per operating rule 3's "audit-storage failures
    visible operationally" requirement.
    """
    # connection_sync() returns a raw sqlite3.Connection, not a context
    # manager (same as core/database.py::_kb_sync_conn()'s established
    # pattern) — sqlite3.Connection's own `with` support only wraps a
    # transaction (commit/rollback), it does NOT close the connection, so
    # this is closed explicitly in `finally` rather than via `with`.
    conn = None
    try:
        resource_id, metadata = _pseudonymise(user_id, resource_id, metadata)
        conn = _repo.connection_sync(DatabaseDomain.GOVERNANCE)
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
    except Exception as e:
        logger.warning("audit_log write failed (%s): %s", event, e)
    finally:
        if conn is not None:
            conn.close()


async def get_audit_log(
    user_id: Optional[int] = None,
    project_id: Optional[str] = None,
    project_ids: Optional[list] = None,
    event_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    limit: int = 200,
) -> list:
    """Query the audit log. Supports filtering by user, project (single
    project_id, or project_ids for an org-visibility IN-list — G1-1 Step 2),
    event type, and resource_id (added for Wave 3 Packet 1A — lets a caller
    query by kb_entry_id or a backfill run_id directly instead of filtering
    client-side). Callers that need tenant-scoped results MUST pass
    project_id/project_ids explicitly — this function applies whatever
    filter it's given but does not itself decide what a caller is
    authorized to see (matches the convention every other project-scoped
    read in this codebase follows; the route layer is responsible for the
    actual authorization check)."""
    clauses, params = [], []
    if user_id is not None:
        clauses.append("user_id = ?"); params.append(user_id)
    if project_id:
        clauses.append("project_id = ?"); params.append(project_id)
    if project_ids is not None:
        if project_ids:
            placeholders = ",".join("?" * len(project_ids))
            clauses.append(f"project_id IN ({placeholders})")
            params.extend(project_ids)
        else:
            # Explicitly-empty visible-project list -> no project-scoped rows
            # match; still allow a project_id-less (platform-level) row? No —
            # per operating rule, a caller passing [] has zero visible
            # projects, so nothing project-scoped is returned at all.
            clauses.append("1 = 0")
    if event_type:
        clauses.append("event = ?"); params.append(event_type)
    if resource_id:
        clauses.append("resource_id = ?"); params.append(resource_id)

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)

    async with _repo.connection(DatabaseDomain.GOVERNANCE) as conn:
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
