from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import Actor, Ctx

router = APIRouter(prefix="/api/v1/game", tags=["game"])


class ServerBody(BaseModel):
    name: str
    working_directory: str
    jar_filename: str
    java_executable: str = "java"
    jvm_args: list[str] = Field(default_factory=list)
    server_args: list[str] = Field(default_factory=lambda: ["nogui"])


class ServerPatch(BaseModel):
    name: str | None = None
    working_directory: str | None = None
    jar_filename: str | None = None
    java_executable: str | None = None
    jvm_args: list[str] | None = None
    server_args: list[str] | None = None


class ConfirmBody(BaseModel):
    confirmation_id: str


class CommandBody(BaseModel):
    command: str


@router.get("/servers", summary="Minecraft server profiles")
def list_servers(ctx: Ctx) -> dict:
    return {"servers": ctx.game.list_servers()}


@router.post("/servers", summary="Create a Minecraft server profile")
def create_server(body: ServerBody, ctx: Ctx) -> dict:
    return ctx.game.create(body.model_dump())


@router.patch("/servers/{server_id}", summary="Update a server profile")
def update_server(server_id: str, body: ServerPatch, ctx: Ctx) -> dict:
    return ctx.game.update(server_id, body.model_dump(exclude_unset=True))


@router.delete("/servers/{server_id}", summary="Delete a server profile without deleting its files")
def delete_server(server_id: str, body: ConfirmBody, ctx: Ctx, actor: Actor) -> dict:
    ctx.game.delete(server_id, actor, body.confirmation_id)
    return {"deleted": server_id}


@router.post("/servers/{server_id}/start", summary="Start a server process owned by NEXUS")
def start_server(server_id: str, body: ConfirmBody, ctx: Ctx, actor: Actor) -> dict:
    return ctx.game.start(server_id, actor, body.confirmation_id)


@router.post("/servers/{server_id}/stop", summary="Stop a server process owned by NEXUS")
def stop_server(server_id: str, body: ConfirmBody, ctx: Ctx, actor: Actor) -> dict:
    return ctx.game.stop(server_id, actor, body.confirmation_id)


@router.post("/servers/{server_id}/command", summary="Send one console line to a running server")
def command_server(server_id: str, body: CommandBody, ctx: Ctx, actor: Actor) -> dict:
    return ctx.game.command(server_id, actor, body.command)


@router.post("/servers/{server_id}/backup", summary="Create a backup archive after confirmation")
def backup_server(server_id: str, body: ConfirmBody, ctx: Ctx, actor: Actor) -> dict:
    return ctx.game.backup(server_id, actor, body.confirmation_id)


@router.get("/servers/{server_id}/console", summary="Recent console lines for this session")
def console(server_id: str, ctx: Ctx) -> dict:
    return ctx.game.console(server_id)


@router.get("/backups", summary="Backup records")
def backups(ctx: Ctx) -> dict:
    return {"backups": ctx.game.list_backups()}
