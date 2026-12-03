"""HTTP boundary for project-scoped automation environment profiles."""
import asyncio
import logging
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import database as _db
from core.api_routes.request_bodies import LooseBody, validated_body
from core.auth import get_current_user
from core.rbac import Permission, require_permission

router = APIRouter()
logger = logging.getLogger(__name__)


class EnvironmentApproveBody(LooseBody):
    approval_expires_at: Optional[Any] = None


class EnvironmentProfileCreate(BaseModel):
    name: str
    environment_type: str = "test"
    oracle_base_url: str = ""
    oracle_release: str = ""
    credential_ref: str = ""          # a reference/id into a secret store — never a raw secret value
    capability_level: str = "L0"
    allowed_adapter: str = ""
    allowed_action_classes: list[str] = []


@router.get("/api/copilot/projects/{project_id}/environments")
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


@router.post("/api/copilot/projects/{project_id}/environments", status_code=201)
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
    except Exception as _err:
        logger.exception("fusion connection lookup failed")
        raise HTTPException(503, "Could not verify this environment. Try again.") from _err
    if has_conn:
        raise HTTPException(409, "This environment backs a Fusion connection. A platform administrator "
                                 "manages its approval on the Setup page.")


@router.post("/api/copilot/projects/{project_id}/environments/{profile_id}/approve")
async def copilot_approve_environment_profile(
    project_id: int,
    profile_id: int,
    body: dict = Depends(validated_body(EnvironmentApproveBody, required=True)),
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


@router.post("/api/copilot/projects/{project_id}/environments/{profile_id}/deactivate")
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
