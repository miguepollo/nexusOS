from __future__ import annotations

import json
from uuid import uuid4

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import Actor, Ctx
from app.core.clock import iso
from app.core.db import as_dict
from app.core.errors import ApiError
from app.core.events import Event
from app.core.netpolicy import assert_diagnose_ip, assert_discover_cidr
from app.modules.network.probe import discover, interfaces, neighbors, tcp_check, validate_ports

router = APIRouter(prefix="/api/v1/network", tags=["network"])


class DiagnoseBody(BaseModel):
    address: str
    port: int = Field(ge=1, le=65535)


class DiscoverBody(BaseModel):
    cidr: str
    ports: list[int] = Field(default_factory=lambda: [80, 443])
    confirmation_id: str


class LabelBody(BaseModel):
    label: str = Field(max_length=80)


@router.get("/interfaces", summary="Local interfaces, addresses, and gateway")
def network_interfaces() -> dict:
    return interfaces()


@router.get("/devices", summary="Devices recorded from authorized diagnostics")
def network_devices(ctx: Ctx) -> dict:
    rows = ctx.db.query("SELECT * FROM network_devices ORDER BY last_seen DESC LIMIT 200")
    return {"devices": [_device(row) for row in rows]}


@router.patch("/devices/{device_id}", summary="Edit a device label")
def update_device(device_id: str, body: LabelBody, ctx: Ctx) -> dict:
    cursor = ctx.db.execute(
        "UPDATE network_devices SET label = ? WHERE id = ?",
        (body.label.strip(), device_id),
    )
    if cursor.rowcount == 0:
        raise ApiError(404, "not_found", "Device not found.")
    row = ctx.db.query_one("SELECT * FROM network_devices WHERE id = ?", (device_id,))
    return _device(row)


@router.post("/diagnose", summary="Rate-limited TCP check for one allowlisted address")
def diagnose(body: DiagnoseBody, ctx: Ctx, actor: Actor) -> dict:
    ctx.network_limits.allow_diagnose()
    allowlist = list(ctx.settings.get("network.allowed_cidrs"))
    address = assert_diagnose_ip(body.address, allowlist)
    result = tcp_check(address, body.port, 1.0)
    ctx.audit.record(actor, "network.diagnose", f"{address}:{body.port}", "ok" if result["reachable"] else "closed")
    if result["reachable"]:
        _remember(ctx, address, [body.port])
    return {"address": address, "port": body.port, **result}


@router.post("/discover", summary="Small TCP discovery inside an allowlisted private range")
def discover_range(body: DiscoverBody, ctx: Ctx, actor: Actor) -> dict:
    ports = validate_ports(body.ports)
    allowlist = list(ctx.settings.get("network.allowed_cidrs"))
    network = assert_discover_cidr(body.cidr, allowlist)
    confirmation_id = ctx.confirmations.consume(body.confirmation_id, "network.discover", body.cidr, actor)
    ctx.network_limits.start_discover()
    try:
        result = discover(network, ports)
    except Exception:
        ctx.audit.record(
            actor,
            "network.discover",
            str(network),
            "error",
            confirmation_id=confirmation_id,
        )
        raise
    finally:
        ctx.network_limits.finish_discover()
    known = neighbors()
    for item in result["open"]:
        extra = known.get(item["address"], {})
        _remember(ctx, item["address"], item["ports"], mac=extra.get("mac"))
        ctx.bus.publish(
            Event(
                name="network.device.discovered",
                source="network",
                payload={"address": item["address"], "ports": item["ports"]},
                persist=True,
            )
        )
    ctx.audit.record(
        actor,
        "network.discover",
        str(network),
        "ok",
        confirmation_id=confirmation_id,
        details={"checked": result["checked"], "open": len(result["open"]), "ports": ports},
    )
    return {"cidr": str(network), "ports": ports, **result}


@router.post("/connectivity", summary="Check configured connectivity targets")
def connectivity(ctx: Ctx) -> dict:
    ctx.network_limits.allow_connectivity()
    targets = list(ctx.settings.get("network.targets"))
    results = []
    for target in targets:
        check = tcp_check(target["host"], int(target["port"]), 2.0)
        results.append({**target, **check})
    return {"targets": results}


def _remember(ctx: Ctx, address: str, ports: list[int], mac: str | None = None) -> None:
    now = iso()
    existing = ctx.db.query_one("SELECT id FROM network_devices WHERE address = ?", (address,))
    payload = json.dumps(ports)
    if existing is None:
        ctx.db.execute(
            "INSERT INTO network_devices (id, address, mac, hostname, label, ports, first_seen, last_seen) "
            "VALUES (?, ?, ?, NULL, '', ?, ?, ?)",
            (str(uuid4()), address, mac, payload, now, now),
        )
        return
    ctx.db.execute(
        "UPDATE network_devices SET ports = ?, last_seen = ?, mac = COALESCE(?, mac) WHERE address = ?",
        (payload, now, mac, address),
    )


def _device(row) -> dict:
    item = as_dict(row) or {}
    item["ports"] = json.loads(item.get("ports") or "[]")
    return item
