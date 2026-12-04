from __future__ import annotations

import json

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app import __version__
from app.api.deps import Actor, Ctx
from app.core.clock import iso
from app.core.db import as_dict
from app.core.errors import ApiError
from app.core.logging import get_logger
from app.registry import module_catalog

logger = get_logger()
router = APIRouter()


class ConfirmationBody(BaseModel):
    action: str
    target: str
    summary: str = Field(min_length=1, max_length=300)


class SettingBody(BaseModel):
    value: object


@router.get("/health", summary="Process health", tags=["core"])
def health(ctx: Ctx) -> dict:
    return {
        "status": "ok",
        "version": __version__,
        "started_at": ctx.started_at,
        "time": iso(),
        "bind_host": ctx.config.host,
        "remote_enabled": ctx.config.allow_remote,
    }


@router.get("/api/v1/modules", summary="Registered modules", tags=["core"])
def modules(ctx: Ctx) -> dict:
    return {"modules": module_catalog(ctx)}


@router.get("/api/v1/settings", summary="Application settings", tags=["core"])
def get_settings(ctx: Ctx) -> dict:
    return {"settings": ctx.settings.public_view()}


@router.put("/api/v1/settings/{key}", summary="Update one setting", tags=["core"])
def put_setting(key: str, body: SettingBody, ctx: Ctx) -> dict:
    value = ctx.settings.set(key, body.value)
    logger.info("setting updated key=%s", key)
    return {"key": key, "value": value}


@router.get("/api/v1/notifications", summary="Recent notifications", tags=["core"])
def notifications(
    ctx: Ctx,
    limit: int = Query(default=50),
    unread: bool = False,
) -> dict:
    _page(limit, 0, 200)
    return {
        "unread": ctx.notifications.unread_count(),
        "notifications": ctx.notifications.list_recent(limit=limit, unread_only=unread),
    }


@router.post("/api/v1/notifications/{notification_id}/read", summary="Mark one notification read", tags=["core"])
def read_notification(notification_id: str, ctx: Ctx) -> dict:
    ctx.notifications.mark_read(notification_id)
    return {"id": notification_id, "read": True}


@router.post("/api/v1/notifications/read-all", summary="Mark every notification read", tags=["core"])
def read_all(ctx: Ctx) -> dict:
    ctx.notifications.mark_all_read()
    return {"read": True}


@router.get("/api/v1/events", summary="Persisted events", tags=["core"])
def events(ctx: Ctx, limit: int = Query(default=50), offset: int = Query(default=0)) -> dict:
    _page(limit, offset, 200)
    rows = ctx.db.query(
        "SELECT id, name, source, payload, created_at FROM events ORDER BY created_at DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    items = []
    for row in rows:
        item = as_dict(row) or {}
        item["payload"] = json.loads(item["payload"])
        items.append(item)
    return {"events": items}


@router.post("/api/v1/confirmations", summary="Request confirmation for a sensitive action", tags=["core"])
def create_confirmation(body: ConfirmationBody, ctx: Ctx, actor: Actor) -> dict:
    return ctx.confirmations.create(
        action=body.action,
        target=body.target,
        summary=body.summary,
        actor=actor,
    )


@router.post("/api/v1/confirmations/{confirmation_id}/approve", summary="Approve a pending confirmation", tags=["core"])
def approve_confirmation(confirmation_id: str, ctx: Ctx, actor: Actor) -> dict:
    return ctx.confirmations.approve(confirmation_id, actor)


@router.get("/api/v1/search", summary="Search local NEXUS records", tags=["core"])
def search(ctx: Ctx, q: str = Query(min_length=2, max_length=100)) -> dict:
    needle = q.strip().replace("%", "").replace("_", "")
    if len(needle) < 2:
        raise ApiError(400, "invalid_query", "Search must be between 2 and 100 characters.")
    like = f"%{needle}%"
    results = []
    for row in ctx.db.query(
        "SELECT id, title FROM research_projects WHERE title LIKE ? OR description LIKE ? LIMIT 8",
        (like, like),
    ):
        results.append({"type": "research", "id": row["id"], "title": row["title"], "path": f"/research?project={row['id']}"})
    for row in ctx.db.query(
        "SELECT id, title, kind FROM media_items WHERE title LIKE ? OR notes LIKE ? OR script LIKE ? LIMIT 8",
        (like, like, like),
    ):
        results.append({"type": row["kind"], "id": row["id"], "title": row["title"], "path": f"/media?item={row['id']}"})
    for row in ctx.db.query(
        "SELECT id, name FROM game_servers WHERE name LIKE ? LIMIT 8",
        (like,),
    ):
        results.append({"type": "server", "id": row["id"], "title": row["name"], "path": f"/game?server={row['id']}"})
    for row in ctx.db.query(
        "SELECT cve_id, note FROM cve_watchlist WHERE cve_id LIKE ? OR note LIKE ? LIMIT 8",
        (like, like),
    ):
        results.append({"type": "cve", "id": row["cve_id"], "title": row["cve_id"], "path": "/security"})
    for row in ctx.db.query(
        "SELECT id, address, label FROM network_devices WHERE address LIKE ? OR label LIKE ? LIMIT 8",
        (like, like),
    ):
        title = row["label"] or row["address"]
        results.append({"type": "device", "id": row["id"], "title": title, "path": "/network"})
    return {"query": needle, "results": results[:40]}


def _page(limit: int, offset: int, max_limit: int) -> None:
    if limit < 1 or limit > max_limit or offset < 0 or offset > 10000:
        raise ApiError(400, "invalid_page", "Page parameters are out of range.")
