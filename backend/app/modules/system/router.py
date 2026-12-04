from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import Ctx
from app.core.errors import ApiError
from app.core.events import Event
from app.modules.system.probe import (
    diagnostic_catalog,
    list_services,
    overview,
    processes,
    read_logs,
    run_diagnostic,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("", summary="Operating system overview")
def system_overview(ctx: Ctx) -> dict:
    sample = ctx.hardware.sample()
    return {
        "host": overview(),
        "memory": sample["memory"],
        "disks": sample["disks"],
        "cpu": sample["cpu"],
    }


@router.get("/processes", summary="Process summary for the current user view")
def system_processes(limit: int = Query(default=15)) -> dict:
    if limit < 1 or limit > 50:
        raise ApiError(400, "invalid_limit", "Process limit must be 1-50.")
    return processes(limit)


@router.get("/services", summary="Read-only systemd service list")
def system_services(ctx: Ctx, scope: str = Query(default="user")) -> dict:
    result = list_services(scope)
    if scope == "user" and result["available"]:
        for unit in result["units"]:
            if unit["active"] == "failed":
                created = ctx.notifications.create(
                    level="WARNING",
                    module_id="system",
                    title=f"{unit['unit']} failed",
                    body=unit["description"] or "A user service is in the failed state.",
                    link="/system",
                    dedupe_key=f"system.service.failed:{unit['unit']}",
                    dedupe_window_seconds=86400,
                )
                if created is not None:
                    ctx.bus.publish(
                        Event(
                            name="system.service.failed",
                            source="system",
                            payload={"unit": unit["unit"]},
                            persist=True,
                        )
                    )
    return result


@router.get("/logs", summary="Recent logs readable by this user")
def system_logs(limit: int = Query(default=150)) -> dict:
    if limit < 1 or limit > 300:
        raise ApiError(400, "invalid_limit", "Log limit must be 1-300.")
    return read_logs(limit)


@router.get("/diagnostics", summary="Allowlisted diagnostic commands")
def system_diagnostics() -> dict:
    return {"commands": diagnostic_catalog()}


@router.post("/diagnostics/{diagnostic_id}", summary="Run one allowlisted diagnostic")
def system_run_diagnostic(diagnostic_id: str) -> dict:
    if diagnostic_id not in {item["id"] for item in diagnostic_catalog()}:
        raise ApiError(404, "not_found", "Unknown diagnostic.")
    return run_diagnostic(diagnostic_id)
