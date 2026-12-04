from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import Ctx
from app.core.errors import ApiError

router = APIRouter(prefix="/api/v1/hardware", tags=["hardware"])


@router.get("/metrics", summary="Current host metrics")
def metrics(ctx: Ctx) -> dict:
    return ctx.hardware.sample()


@router.get("/history", summary="Recent CPU and memory samples")
def history(ctx: Ctx, limit: int = Query(default=60)) -> dict:
    if limit < 1 or limit > 240:
        raise ApiError(400, "invalid_limit", "History limit must be 1-240.")
    return {"samples": ctx.hardware.history(limit)}
