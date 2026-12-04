from __future__ import annotations

import json
import re
from uuid import uuid4

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import Actor, Ctx
from app.core.clock import iso
from app.core.db import as_dict
from app.core.errors import ApiError
from app.modules.media.csv_import import compare_points, parse_metrics_csv

router = APIRouter(prefix="/api/v1/media", tags=["media"])
STATUSES = {"backlog", "scripting", "ready", "recording", "editing", "published"}
KINDS = {"idea", "video"}
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
TAG_RE = re.compile(r"^[A-Za-z0-9 _-]{1,32}$")


class ItemBody(BaseModel):
    kind: str
    title: str = Field(min_length=1, max_length=160)
    status: str = "backlog"
    tags: list[str] = Field(default_factory=list)
    planned_on: str | None = None
    script: str = Field(default="", max_length=100000)
    notes: str = Field(default="", max_length=8000)


class DeleteBody(BaseModel):
    confirmation_id: str


class CsvBody(BaseModel):
    filename: str = "import.csv"
    csv_text: str


@router.get("/items", summary="Ideas and videos")
def list_items(ctx: Ctx, kind: str | None = None) -> dict:
    if kind and kind not in KINDS:
        raise ApiError(400, "invalid_kind", "Kind must be idea or video.")
    if kind:
        rows = ctx.db.query("SELECT * FROM media_items WHERE kind = ? ORDER BY updated_at DESC", (kind,))
    else:
        rows = ctx.db.query("SELECT * FROM media_items ORDER BY updated_at DESC")
    return {"items": [_item(row) for row in rows]}


@router.post("/items", summary="Create an idea or video")
def create_item(body: ItemBody, ctx: Ctx) -> dict:
    record = _clean(body)
    now = iso()
    item_id = str(uuid4())
    ctx.db.execute(
        "INSERT INTO media_items (id, kind, title, tags, status, planned_on, script, notes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            item_id,
            record["kind"],
            record["title"],
            json.dumps(record["tags"]),
            record["status"],
            record["planned_on"],
            record["script"],
            record["notes"],
            now,
            now,
        ),
    )
    return _item(ctx.db.query_one("SELECT * FROM media_items WHERE id = ?", (item_id,)))


@router.patch("/items/{item_id}", summary="Update an idea or video")
def update_item(item_id: str, body: ItemBody, ctx: Ctx) -> dict:
    _require(ctx, item_id)
    record = _clean(body)
    ctx.db.execute(
        "UPDATE media_items SET kind = ?, title = ?, tags = ?, status = ?, planned_on = ?, script = ?, "
        "notes = ?, updated_at = ? WHERE id = ?",
        (
            record["kind"],
            record["title"],
            json.dumps(record["tags"]),
            record["status"],
            record["planned_on"],
            record["script"],
            record["notes"],
            iso(),
            item_id,
        ),
    )
    return _item(ctx.db.query_one("SELECT * FROM media_items WHERE id = ?", (item_id,)))


@router.delete("/items/{item_id}", summary="Delete an idea or video record")
def delete_item(item_id: str, body: DeleteBody, ctx: Ctx, actor: Actor) -> dict:
    _require(ctx, item_id)
    ctx.confirmations.consume(body.confirmation_id, "media.item.delete", item_id, actor)
    ctx.db.execute("DELETE FROM media_items WHERE id = ?", (item_id,))
    ctx.audit.record(actor, "media.item.delete", item_id, "ok", confirmation_id=body.confirmation_id)
    return {"deleted": item_id}


@router.get("/calendar", summary="Items with a planned date in a month")
def calendar(ctx: Ctx, month: str = Query(...)) -> dict:
    if not MONTH_RE.fullmatch(month):
        raise ApiError(400, "invalid_month", "Month must look like YYYY-MM.")
    rows = ctx.db.query(
        "SELECT * FROM media_items WHERE planned_on LIKE ? ORDER BY planned_on",
        (f"{month}-%",),
    )
    return {"month": month, "items": [_item(row) for row in rows]}


@router.post("/metrics/import", summary="Import metrics from the documented CSV format")
def import_metrics(body: CsvBody, ctx: Ctx) -> dict:
    if len(body.csv_text) > 1_000_000:
        raise ApiError(400, "csv_too_large", "CSV text is limited to 1 MB.")
    filename = body.filename.strip().replace("/", "").replace("\\", "") or "import.csv"
    rows = parse_metrics_csv(body.csv_text, filename)
    imported = 0
    now = iso()
    for row in rows:
        item = ctx.db.query_one("SELECT id FROM media_items WHERE id = ?", (row["video_id"],))
        item_id = item["id"] if item else None
        ctx.db.execute(
            "INSERT INTO media_metrics (id, item_id, external_video_id, metric_date, views, likes, comments, "
            "watch_minutes, source, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(external_video_id, metric_date, source) DO UPDATE SET "
            "item_id = excluded.item_id, views = excluded.views, likes = excluded.likes, "
            "comments = excluded.comments, watch_minutes = excluded.watch_minutes, imported_at = excluded.imported_at",
            (
                str(uuid4()),
                item_id,
                row["video_id"],
                row["metric_date"],
                row["views"],
                row["likes"],
                row["comments"],
                row["watch_minutes"],
                row["source"],
                now,
            ),
        )
        imported += 1
    return {"imported": imported, "source": f"csv:{filename}"}


@router.get("/metrics/compare", summary="Compare stored metrics without filling gaps")
def compare(ctx: Ctx, video_id: str = Query(min_length=1, max_length=200)) -> dict:
    rows = ctx.db.query(
        "SELECT * FROM media_metrics WHERE external_video_id = ? OR item_id = ? ORDER BY metric_date",
        (video_id, video_id),
    )
    points = [
        {
            "metric_date": row["metric_date"],
            "views": row["views"],
            "likes": row["likes"],
            "comments": row["comments"],
            "watch_minutes": row["watch_minutes"],
            "source": row["source"],
        }
        for row in rows
    ]
    return {"video_id": video_id, "count": len(points), "metrics": compare_points(points)}


def _clean(body: ItemBody) -> dict:
    if body.kind not in KINDS:
        raise ApiError(400, "invalid_kind", "Kind must be idea or video.")
    if body.status not in STATUSES:
        raise ApiError(400, "invalid_status", "Unknown production status.")
    if len(body.tags) > 12 or any(not TAG_RE.fullmatch(tag.strip()) for tag in body.tags):
        raise ApiError(400, "invalid_tags", "Use up to 12 tags of letters, numbers, spaces, _ or -.")
    planned = body.planned_on.strip() if body.planned_on else None
    if planned and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", planned):
        raise ApiError(400, "invalid_date", "Planned date must be YYYY-MM-DD.")
    return {
        "kind": body.kind,
        "title": body.title.strip(),
        "status": body.status,
        "tags": [tag.strip() for tag in body.tags],
        "planned_on": planned,
        "script": body.script,
        "notes": body.notes.strip(),
    }


def _require(ctx: Ctx, item_id: str) -> dict:
    row = as_dict(ctx.db.query_one("SELECT * FROM media_items WHERE id = ?", (item_id,)))
    if row is None:
        raise ApiError(404, "not_found", "Media item not found.")
    return row


def _item(row) -> dict:
    item = as_dict(row) or {}
    item["tags"] = json.loads(item.get("tags") or "[]")
    return item
