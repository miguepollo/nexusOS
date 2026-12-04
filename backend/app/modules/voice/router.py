from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import Actor, Ctx
from app.core.errors import ApiError

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


@router.get("/status", summary="Voice runtime status")
def status(ctx: Ctx) -> dict:
    return ctx.voice.status()


@router.get("/tools", summary="Allowlisted voice tools")
def tools(ctx: Ctx) -> dict:
    return {"tools": ctx.voice.tools()}


@router.post("/enable", summary="Enable the voice runtime")
def enable(ctx: Ctx) -> dict:
    return ctx.voice.enable()


@router.post("/disable", summary="Disable the voice runtime")
def disable(ctx: Ctx) -> dict:
    return ctx.voice.disable()


@router.post("/stop", summary="Emergency stop")
def stop(ctx: Ctx) -> dict:
    return ctx.voice.stop()


@router.post("/ptt/down", summary="Open capture for one push-to-talk utterance")
def ptt_down(ctx: Ctx) -> dict:
    return ctx.voice.ptt_down()


@router.post("/ptt/up", summary="Finalize the push-to-talk utterance")
def ptt_up(ctx: Ctx) -> dict:
    return ctx.voice.ptt_up()


@router.post("/plans/{plan_id}/execute", summary="Execute a confirmed plan")
def execute_plan(plan_id: str, ctx: Ctx, actor: Actor) -> dict:
    return ctx.voice.execute_plan(plan_id, actor)


@router.get("/turns", summary="Recent committed voice turns")
def turns(ctx: Ctx, limit: int = Query(default=20)) -> dict:
    if limit < 1 or limit > 50:
        raise ApiError(400, "invalid_limit", "Turn limit must be 1-50.")
    return {"turns": ctx.voice.turns(limit)}
