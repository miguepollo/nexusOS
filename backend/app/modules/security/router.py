from __future__ import annotations

import re

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import Ctx
from app.core.clock import iso
from app.core.errors import ApiError
from app.core.events import Event
from app.modules.security.nvd import SEVERITIES, recent_cves, search_cves

router = APIRouter(prefix="/api/v1/security", tags=["security"])
CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,7}$")


class WatchBody(BaseModel):
    cve_id: str
    note: str = Field(default="", max_length=500)


@router.get("/cves/recent", summary="Latest published CVEs from NVD")
def recent(ctx: Ctx) -> dict:
    return recent_cves(
        ctx.db,
        api_key=str(ctx.settings.get("security.nvd_api_key") or ""),
        min_interval=6,
        last_request_at=ctx.nvd_last_request,
    )


@router.get("/cves", summary="Search NVD and return cached results when possible")
def search(
    ctx: Ctx,
    cve_id: str | None = None,
    keyword: str | None = None,
    severity: str | None = None,
    offset: int = Query(default=0),
) -> dict:
    cleaned_id = cve_id.strip().upper() if cve_id else None
    cleaned_keyword = keyword.strip() if keyword else None
    if cleaned_id and not CVE_RE.fullmatch(cleaned_id):
        raise ApiError(400, "invalid_cve", "CVE IDs look like CVE-2024-12345.")
    if cleaned_keyword is not None and not 2 <= len(cleaned_keyword) <= 100:
        raise ApiError(400, "invalid_keyword", "Keyword must be 2-100 characters.")
    if not cleaned_id and not cleaned_keyword:
        raise ApiError(400, "query_required", "Search by a CVE ID or a keyword.")
    if severity and severity.upper() not in SEVERITIES:
        raise ApiError(400, "invalid_severity", "Severity must be LOW, MEDIUM, HIGH, or CRITICAL.")
    if offset < 0 or offset > 1000:
        raise ApiError(400, "invalid_offset", "Offset must be 0-1000.")
    result = search_cves(
        ctx.db,
        cve_id=cleaned_id,
        keyword=cleaned_keyword,
        severity=severity.upper() if severity else None,
        offset=offset,
        api_key=str(ctx.settings.get("security.nvd_api_key") or ""),
        min_interval=6,
        last_request_at=ctx.nvd_last_request,
    )
    if result.get("available"):
        watched = {row["cve_id"] for row in ctx.db.query("SELECT cve_id FROM cve_watchlist")}
        for item in result["results"]:
            if item["id"] in watched and str(item.get("severity") or "").upper() in {"HIGH", "CRITICAL"}:
                created = ctx.notifications.create(
                    level="WARNING",
                    module_id="security",
                    title=f"{item['id']} is on your watchlist",
                    body=f"Severity {item.get('severity')}, score {item.get('score')}.",
                    link="/security",
                    dedupe_key=f"security.cve.detected:{item['id']}",
                    dedupe_window_seconds=86400,
                )
                if created is not None:
                    ctx.bus.publish(
                        Event(
                            name="security.cve.detected",
                            source="security",
                            payload={"id": item["id"], "severity": item.get("severity")},
                            persist=True,
                        )
                    )
    return result


@router.get("/watchlist", summary="Local CVE watchlist")
def watchlist(ctx: Ctx) -> dict:
    rows = ctx.db.query("SELECT cve_id, note, created_at FROM cve_watchlist ORDER BY created_at DESC")
    return {"items": [dict(row) for row in rows]}


@router.post("/watchlist", summary="Save a CVE to the local watchlist")
def add_watch(body: WatchBody, ctx: Ctx) -> dict:
    cve_id = body.cve_id.strip().upper()
    if not CVE_RE.fullmatch(cve_id):
        raise ApiError(400, "invalid_cve", "CVE IDs look like CVE-2024-12345.")
    now = iso()
    ctx.db.execute(
        "INSERT INTO cve_watchlist (cve_id, note, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT(cve_id) DO UPDATE SET note = excluded.note",
        (cve_id, body.note.strip(), now),
    )
    row = ctx.db.query_one("SELECT cve_id, note, created_at FROM cve_watchlist WHERE cve_id = ?", (cve_id,))
    return dict(row)


@router.delete("/watchlist/{cve_id}", summary="Remove a CVE from the watchlist")
def remove_watch(cve_id: str, ctx: Ctx) -> dict:
    cleaned = cve_id.strip().upper()
    cursor = ctx.db.execute("DELETE FROM cve_watchlist WHERE cve_id = ?", (cleaned,))
    if cursor.rowcount == 0:
        raise ApiError(404, "not_found", "That CVE is not on the watchlist.")
    return {"deleted": cleaned}
