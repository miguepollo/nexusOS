from __future__ import annotations

import threading
import time

from app.context import AppContext
from app.core.logging import get_logger
from app.modules.game.validate import inspect_java
from app.modules.network.probe import interfaces
from app.modules.system.probe import overview

logger = get_logger()


def module_catalog(ctx: AppContext) -> list[dict]:
    catalog = []
    for spec in _SPECS:
        try:
            health = spec["health"](ctx)
        except Exception:
            logger.exception("health check failed for %s", spec["id"])
            health = {"status": "unavailable", "detail": "Health check failed."}
        catalog.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "version": "0.1.0",
                "description": spec["description"],
                "enabled": True,
                "required_config": spec["required_config"],
                "required_permissions": spec["required_permissions"],
                "status": health["status"],
                "detail": health["detail"],
            }
        )
    return catalog


def _hardware(_ctx: AppContext) -> dict:
    return {"status": "ok", "detail": "Reading local /proc and /sys interfaces."}


def _system(_ctx: AppContext) -> dict:
    info = overview()
    if not info.get("distro") and not info.get("kernel"):
        return {"status": "degraded", "detail": "System release details were not readable."}
    return {"status": "ok", "detail": info.get("distro") or info.get("kernel") or "Linux"}


def _network(_ctx: AppContext) -> dict:
    data = interfaces()
    if not data["available"]:
        return {"status": "unavailable", "detail": data["reason"]}
    return {"status": "ok", "detail": f"{len(data['interfaces'])} interfaces visible."}


def _security(_ctx: AppContext) -> dict:
    return {"status": "ok", "detail": "Local watchlist ready. NVD supplies the latest CVEs and search."}


def _ai(ctx: AppContext) -> dict:
    status = ctx.ai.provider_status(timeout=0.5)
    if status["available"]:
        return {"status": "ok", "detail": "Ollama is reachable."}
    return {"status": "unavailable", "detail": status["reason"] or "Ollama is not running."}


def _voice(ctx: AppContext) -> dict:
    return ctx.voice.health()


_JAVA_LOCK = threading.Lock()
_JAVA_CACHE: tuple[float, dict] | None = None
_JAVA_TTL = 30.0


def _cached_java() -> dict:
    global _JAVA_CACHE
    now = time.monotonic()
    with _JAVA_LOCK:
        if _JAVA_CACHE is not None and now - _JAVA_CACHE[0] < _JAVA_TTL:
            return _JAVA_CACHE[1]
    found = inspect_java("java")
    with _JAVA_LOCK:
        _JAVA_CACHE = (time.monotonic(), found)
        return found


def _game(_ctx: AppContext) -> dict:
    java = _cached_java()
    if java["ok"]:
        return {"status": "ok", "detail": "Java is available. Servers start only from saved profiles."}
    return {"status": "degraded", "detail": java["reason"]}


def _research(_ctx: AppContext) -> dict:
    return {"status": "ok", "detail": "Projects and sources are stored locally."}


def _media(_ctx: AppContext) -> dict:
    return {"status": "ok", "detail": "Ideas, scripts, and imported metrics are stored locally."}


_SPECS = (
    {
        "id": "ai",
        "name": "AI",
        "description": "Ollama status, local models, profiles, and task history.",
        "required_config": ["Optional Ollama URL"],
        "required_permissions": ["ai.read"],
        "health": _ai,
    },
    {
        "id": "voice",
        "name": "Voice",
        "description": "Optional push-to-talk Spanish voice control with allowlisted desktop tools.",
        "required_config": ["Optional voice model files", "Optional Ollama models"],
        "required_permissions": ["voice.read"],
        "health": _voice,
    },
    {
        "id": "security",
        "name": "Security",
        "description": "Latest CVEs, search, severity, source links, and a local watchlist.",
        "required_config": ["Optional NVD API key"],
        "required_permissions": ["security.read"],
        "health": _security,
    },
    {
        "id": "network",
        "name": "Network",
        "description": "Local interfaces and authorized private-network diagnostics.",
        "required_config": ["Private CIDR allowlist for active checks"],
        "required_permissions": ["network.read"],
        "health": _network,
    },
    {
        "id": "hardware",
        "name": "Hardware",
        "description": "CPU, memory, disks, battery, sensors, and GPU data when available.",
        "required_config": [],
        "required_permissions": ["hardware.read"],
        "health": _hardware,
    },
    {
        "id": "game",
        "name": "Game",
        "description": "Minecraft Java profiles, process control, console, and backups.",
        "required_config": ["Server directory", "Java", "Server jar"],
        "required_permissions": ["game.read"],
        "health": _game,
    },
    {
        "id": "research",
        "name": "Research",
        "description": "Projects, questions, sources, and Markdown export.",
        "required_config": [],
        "required_permissions": ["research.read"],
        "health": _research,
    },
    {
        "id": "media",
        "name": "Media",
        "description": "Ideas, scripts, calendar, and manually imported metrics.",
        "required_config": [],
        "required_permissions": ["media.read"],
        "health": _media,
    },
    {
        "id": "system",
        "name": "System",
        "description": "Linux overview, processes, user services, and allowlisted diagnostics.",
        "required_config": [],
        "required_permissions": ["system.read"],
        "health": _system,
    },
)
