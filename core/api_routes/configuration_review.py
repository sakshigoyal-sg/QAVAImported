"""HTTP boundary for deterministic project configuration comparisons."""
import asyncio
from datetime import datetime
from typing import List

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, HTTPException, Response

from core import database as _db
from core.auth import get_current_user
from core.http_responses import content_disposition as _content_disposition

router = APIRouter()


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
        raise HTTPException(500, str(exc)) from exc
    try:
        return cr.analyze(dataset, body.reference.strip(), [c.strip() for c in body.compare])
    except cr.ReviewError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/configuration-review/projects")
async def configuration_review_projects(current_user: dict = Depends(get_current_user)):
    """The caller's visible projects that have a Configuration Review."""
    from core import configuration_review as cr
    projects = await _db.get_visible_projects(current_user)
    return [{"id": p["id"], "name": p["name"]} for p in projects
             if cr.resolve_dataset_id(p["id"], p.get("name", "")) is not None]


@router.get("/api/copilot/projects/{project_id}/configuration-review")
async def configuration_review_overview(project_id: int, current_user: dict = Depends(get_current_user)):
    from core import configuration_review as cr
    project = await _configuration_review_project(project_id, current_user)
    try:
        dataset = await asyncio.to_thread(cr.load_project_dataset, project["_cr_dataset_id"])
        overview = cr.dataset_overview(dataset)
    except cr.ReviewError as exc:
        raise HTTPException(500, str(exc)) from exc
    return {"project": {"id": project["id"], "name": project["name"]}, **overview}


@router.post("/api/copilot/projects/{project_id}/configuration-review/run")
async def configuration_review_run(
    project_id: int, body: ConfigurationReviewRequest, current_user: dict = Depends(get_current_user),
):
    project = await _configuration_review_project(project_id, current_user)
    return await asyncio.to_thread(_configuration_review_run, project["_cr_dataset_id"], body)


@router.post("/api/copilot/projects/{project_id}/configuration-review/export")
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
