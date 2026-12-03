"""Authenticated JSON parsing for routes that accept partial legacy payloads."""
import json

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from core.auth import get_current_user


class LooseBody(BaseModel):
    model_config = ConfigDict(extra="allow")


def validated_body(model, required: bool = False):
    """Dependency: parse the JSON body, validate it against ``model`` and hand the route a plain dict
    of the keys the caller actually sent (so ``body.get(key, default)`` keeps working)."""
    async def _dep(request: Request, _auth: dict = Depends(get_current_user)) -> dict:
        # _auth makes authentication run first: an anonymous caller gets 401, never a body-validation 422.
        raw = await request.body()
        if not raw.strip():
            if required:
                raise HTTPException(status_code=422, detail="Request body is required")
            return {}
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Request body must be valid JSON") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="Request body must be a JSON object")
        try:
            return model.model_validate(data).model_dump(exclude_unset=True)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()],
            ) from exc
    return _dep
