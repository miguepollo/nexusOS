from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import Actor, Ctx
from app.core.errors import ApiError
from app.modules.ai.service import SAFE_TOOLS, TOOL_DESCRIPTIONS, normalize_model_name
from app.modules.system.probe import overview

router = APIRouter(prefix="/api/v1/ai", tags=["ai"])


class ProfileBody(BaseModel):
    name: str
    instructions: str = ""
    model: str = ""
    allowed_tools: list[str] = Field(default_factory=lambda: list(SAFE_TOOLS))


class ProfilePatch(BaseModel):
    name: str | None = None
    instructions: str | None = None
    model: str | None = None
    allowed_tools: list[str] | None = None


class TaskBody(BaseModel):
    prompt: str
    model: str = ""
    profile_id: str | None = None


class ToolBody(BaseModel):
    profile_id: str
    name: str


class DeleteBody(BaseModel):
    confirmation_id: str


@router.get("/providers", summary="Ollama provider status")
def providers(ctx: Ctx) -> dict:
    return {"providers": [ctx.ai.provider_status()]}


@router.get("/models", summary="Local Ollama models")
def models(ctx: Ctx) -> dict:
    return ctx.ai.models()


@router.delete("/models/{model_name:path}", summary="Delete a local Ollama model")
def delete_model(model_name: str, body: DeleteBody, ctx: Ctx, actor: Actor) -> dict:
    name = normalize_model_name(model_name)
    ctx.confirmations.consume(body.confirmation_id, "ai.model.delete", name, actor)
    ctx.ai.delete_model(name)
    ctx.audit.record(actor, "ai.model.delete", name, "ok", confirmation_id=body.confirmation_id)
    return {"deleted": name}


@router.get("/tools", summary="Read-only tools an agent profile may enable")
def tools() -> dict:
    return {
        "tools": [{"name": name, "description": TOOL_DESCRIPTIONS[name]} for name in SAFE_TOOLS],
        "shell_available": False,
    }


@router.get("/profiles", summary="Agent profiles")
def list_profiles(ctx: Ctx) -> dict:
    return {"profiles": ctx.ai.list_profiles()}


@router.post("/profiles", summary="Create an agent profile")
def create_profile(body: ProfileBody, ctx: Ctx) -> dict:
    return ctx.ai.create_profile(body.name, body.instructions, body.model, body.allowed_tools)


@router.patch("/profiles/{profile_id}", summary="Update an agent profile")
def update_profile(profile_id: str, body: ProfilePatch, ctx: Ctx) -> dict:
    return ctx.ai.update_profile(profile_id, body.model_dump(exclude_unset=True))


@router.delete("/profiles/{profile_id}", summary="Delete an agent profile")
def delete_profile(profile_id: str, body: DeleteBody, ctx: Ctx, actor: Actor) -> dict:
    ctx.confirmations.consume(body.confirmation_id, "ai.profile.delete", profile_id, actor)
    ctx.ai.delete_profile(profile_id)
    ctx.audit.record(actor, "ai.profile.delete", profile_id, "ok", confirmation_id=body.confirmation_id)
    return {"deleted": profile_id}


@router.post("/tools/run", summary="Run one allowlisted read-only tool")
def run_tool(body: ToolBody, ctx: Ctx, actor: Actor) -> dict:
    result = ctx.ai.run_tool(
        body.profile_id,
        body.name,
        ctx.hardware.sample,
        overview,
        lambda: {
            "count": ctx.notifications.unread_count(),
            "items": ctx.notifications.list_recent(limit=10, unread_only=True),
        },
    )
    ctx.audit.record(actor, "ai.tool.run", body.name, "ok", details={"profile_id": body.profile_id})
    return {"tool": body.name, "result": result}


@router.get("/tasks", summary="AI task history")
def list_tasks(ctx: Ctx, limit: int = Query(default=30), offset: int = Query(default=0)) -> dict:
    if limit < 1 or limit > 100 or offset < 0:
        raise ApiError(400, "invalid_page", "Limit must be 1-100 and offset must be positive.")
    return {"tasks": ctx.ai.list_tasks(limit, offset)}


@router.post("/tasks", summary="Run a chat task on a selected local model")
def create_task(body: TaskBody, ctx: Ctx) -> dict:
    return ctx.ai.create_task(profile_id=body.profile_id, model=body.model, prompt=body.prompt)


@router.get("/tasks/{task_id}", summary="One AI task")
def get_task(task_id: str, ctx: Ctx) -> dict:
    return ctx.ai.get_task(task_id)


@router.post("/tasks/{task_id}/cancel", summary="Cancel a running AI task")
def cancel_task(task_id: str, ctx: Ctx) -> dict:
    return ctx.ai.cancel(task_id)
