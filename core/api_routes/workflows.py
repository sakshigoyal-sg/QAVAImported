"""HTTP boundary for the named workflow engine."""
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.http_responses import server_error
from core.rbac import Permission, require_permission
from core.scope_context import ScopeDeniedError, resolve_scope

router = APIRouter()
logger = logging.getLogger(__name__)


class WorkflowRunRequest(BaseModel):
    workflow: str
    context: dict = Field(default_factory=dict)

@router.post("/api/v1/workflows/run", dependencies=[Depends(require_permission(Permission.CREATE_JOB))])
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
        except ScopeDeniedError as _err:
            raise HTTPException(status_code=404, detail="Project not found.") from _err
    try:
        from orchestration.workflow_engine import WorkflowEngine
        from orchestration.workflow_loader import load_workflow
        wf = load_workflow(req.workflow)
        engine = WorkflowEngine()
        result = await engine.run(wf, context={**req.context, "_user": _user})
        return result
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as _err:
        raise server_error(logger, 500, 'Workflow failed.') from _err

@router.get("/api/v1/workflows")
async def list_workflows(_user=Depends(get_current_user)):
    """List available workflows."""
    from orchestration.workflow_loader import list_workflows
    return {"workflows": list_workflows()}
