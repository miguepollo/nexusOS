from __future__ import annotations

import asyncio
import hmac
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.routes.meta import router as meta_router
from app.context import AppContext
from app.core.clock import iso
from app.core.config import Config
from app.core.db import Database, migrate
from app.core.errors import ApiError
from app.core.events import Event, EventBus
from app.core.hub import ChannelHub
from app.core.logging import configure_logging, get_logger
from app.core.records import AuditLog, ConfirmationService, NotificationService
from app.core.settings import SettingsStore
from app.modules.ai.router import router as ai_router
from app.modules.ai.service import AiService
from app.modules.game.manager import GameManager
from app.modules.game.router import router as game_router
from app.modules.hardware.collector import HardwareService
from app.modules.hardware.router import router as hardware_router
from app.modules.media.router import router as media_router
from app.modules.network.probe import NetworkLimiter
from app.modules.network.router import router as network_router
from app.modules.research.router import router as research_router
from app.modules.security.router import router as security_router
from app.modules.system.router import router as system_router
from app.modules.voice.router import router as voice_router
from app.modules.voice.service import VoiceService
from app.ws import router as ws_router

logger = get_logger()
MIGRATIONS = Path(__file__).resolve().parent / "database" / "migrations"


def create_app() -> FastAPI:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise RuntimeError("Refusing to start NEXUS as root.")
    config = Config.from_env()
    configure_logging(config.log_dir, config.log_level)
    db = Database(config.data_dir / "nexus.sqlite")
    migrate(db, MIGRATIONS)
    settings = SettingsStore(db)
    bus = EventBus(db=db)
    hub = ChannelHub()
    notifications = NotificationService(db, bus)
    audit = AuditLog(db)
    confirmations = ConfirmationService(db)
    hardware = HardwareService(db, settings, bus, notifications, hub)
    ai = AiService(db, settings, bus, hub, notifications, config)
    game = GameManager(db, config, settings, bus, hub, notifications, audit, confirmations)
    voice = VoiceService(
        db,
        settings,
        bus,
        hub,
        notifications,
        audit,
        confirmations,
        hardware,
        ai,
        game,
        config,
    )
    ctx = AppContext(
        config=config,
        db=db,
        bus=bus,
        hub=hub,
        settings=settings,
        confirmations=confirmations,
        notifications=notifications,
        audit=audit,
        hardware=hardware,
        game=game,
        ai=ai,
        voice=voice,
        network_limits=NetworkLimiter(),
        started_at=iso(),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.ctx.hub.bind_loop(asyncio.get_running_loop())
        app.state.ctx.ai.ensure_default_profile()
        app.state.ctx.voice.start()
        app.state.ctx.bus.subscribe("notification.created", _fanout_notification(app.state.ctx))
        try:
            yield
        finally:
            app.state.ctx.voice.shutdown()
            await app.state.ctx.hardware.stop()
            app.state.ctx.ai.shutdown()
            app.state.ctx.game.shutdown()
            app.state.ctx.db.close()

    app = FastAPI(title="NEXUS OS", version=__version__, lifespan=lifespan)
    app.state.ctx = ctx
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected)
    app.middleware("http")(guard)
    for route in (
        meta_router,
        hardware_router,
        system_router,
        network_router,
        security_router,
        ai_router,
        game_router,
        research_router,
        media_router,
        voice_router,
        ws_router,
    ):
        app.include_router(route)
    _mount_frontend(app, config.frontend_dist)
    return app


def _fanout_notification(ctx: AppContext):
    def _send(event: Event) -> None:
        ctx.hub.publish("notifications", {"type": "notification", "notification": event.payload})

    return _send


async def guard(request: Request, call_next):
    ctx: AppContext = request.app.state.ctx
    path = request.url.path
    expected = ctx.config.auth_token
    if expected and (path.startswith("/api") or path.startswith("/ws")):
        if not _token_ok(request, expected):
            return JSONResponse(
                status_code=401,
                content={
                    "error": {
                        "code": "unauthorized",
                        "message": "Authentication token required.",
                        "details": {},
                    }
                },
            )
    if path.startswith("/api") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        actor = request.headers.get("x-nexus-actor", "user")
        if actor.startswith("agent:"):
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "forbidden",
                        "message": "AI agents cannot perform write actions or confirm sensitive operations.",
                        "details": {},
                    }
                },
            )
    return await call_next(request)


def _token_ok(request: Request, expected: str) -> bool:
    header = request.headers.get("authorization", "")
    bearer = header[7:].strip() if header.lower().startswith("bearer ") else ""
    cookie = request.cookies.get("nexus_token", "")
    return _digest(bearer, expected) or _digest(cookie, expected)


def _digest(got: str, expected: str) -> bool:
    if not got:
        return False
    try:
        return hmac.compare_digest(got, expected)
    except (TypeError, ValueError):
        return False


def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
    )


def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [{"loc": [str(part) for part in err.get("loc", ())], "msg": err.get("msg", "")} for err in exc.errors()]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "Invalid request.",
                "details": {"errors": details},
            }
        },
    )


def _http_error(_request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": "http_error", "message": str(exc.detail), "details": {}}},
    )


def _unexpected(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error")
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Something went wrong.", "details": {}}},
    )


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.is_file():
        return
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/", include_in_schema=False, response_model=None)
    def frontend_index() -> FileResponse:
        return FileResponse(index)

    @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
    def frontend(full_path: str) -> FileResponse | JSONResponse:
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            return JSONResponse(
                status_code=404,
                content={"error": {"code": "not_found", "message": "Not found.", "details": {}}},
            )
        candidate = (dist / full_path).resolve() if full_path else index
        root = dist.resolve()
        if full_path and root in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        if full_path and "." in Path(full_path).name:
            return JSONResponse(
                status_code=404,
                content={"error": {"code": "not_found", "message": "Not found.", "details": {}}},
            )
        return FileResponse(index)
