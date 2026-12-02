"""HTTP contract for estimation, taxonomy selection and estimation workbook exports."""
import asyncio
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from core.auth import get_current_user
from core.http_responses import content_disposition, server_error
from core.settings import settings

router = APIRouter()
logger = logging.getLogger(__name__)


class _EstimationRequest(BaseModel):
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


@router.get("/api/estimation/taxonomy")
async def estimation_taxonomy(current_user: dict = Depends(get_current_user)):
    """Return the Oracle Fusion process taxonomy for the estimation module selector."""
    from core.estimation_engine import get_taxonomy_summary
    return JSONResponse(content=await asyncio.to_thread(get_taxonomy_summary))


@router.post("/api/estimation/calculate")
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
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        logger.error("[Estimation] Calculation error: %s", exc)
        raise server_error(logger, 500, 'Estimation failed.') from exc


class _EstimationExportRequest(BaseModel):
    """The recorded inputs and legacy manual-count fallback used for export."""

    combined: Optional[dict] = None
    inputs: Optional[dict] = None


@router.post("/api/estimation/export")
async def estimation_export(
    payload: _EstimationExportRequest,
    current_user: dict = Depends(get_current_user),
):
    """Generate and return an Excel workbook from a previously calculated estimation result."""
    if "combined" not in payload.model_fields_set:
        raise HTTPException(422, "Invalid estimation result payload.")
    from core.estimation_output_builder import build_estimation_excel
    from core.estimation_engine import recalculate_from_result, EstimationInputError
    try:
        # Re-derive every figure from the recorded inputs rather than trusting
        # the numbers the client posted back.
        result = await asyncio.to_thread(recalculate_from_result, payload.model_dump())
    except EstimationInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        out_path = await asyncio.to_thread(build_estimation_excel, result, str(settings.output_dir))
        filename = Path(out_path).name
        return FileResponse(
            path=out_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=filename,
            headers={"Content-Disposition": content_disposition(filename)},
        )
    except Exception as exc:
        logger.error("[Estimation] Excel export error: %s", exc)
        raise server_error(logger, 500, 'Export failed.') from exc
