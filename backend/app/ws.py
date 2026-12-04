from __future__ import annotations

import asyncio
import hmac

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.errors import ApiError

router = APIRouter()


def _authorized(ws: WebSocket) -> bool:
    expected = ws.app.state.ctx.config.auth_token
    if not expected:
        return True
    got = ws.cookies.get("nexus_token", "")
    try:
        return hmac.compare_digest(got, expected)
    except (TypeError, ValueError):
        return False


@router.websocket("/ws/v1/hardware")
async def hardware_socket(ws: WebSocket) -> None:
    ctx = ws.app.state.ctx
    if not _authorized(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    queue = ctx.hub.register("hardware")
    await ctx.hardware.add_listener()
    try:
        sample = await asyncio.to_thread(ctx.hardware.sample)
        await ws.send_json({"type": "metrics", "sample": sample})
        while True:
            await ws.send_json(await queue.get())
    except WebSocketDisconnect:
        return
    finally:
        ctx.hub.unregister("hardware", queue)
        ctx.hardware.remove_listener()


@router.websocket("/ws/v1/notifications")
async def notification_socket(ws: WebSocket) -> None:
    await _stream(ws, "notifications")


@router.websocket("/ws/v1/agents")
async def agent_socket(ws: WebSocket) -> None:
    await _stream(ws, "agents")


@router.websocket("/ws/v1/voice")
async def voice_socket(ws: WebSocket) -> None:
    ctx = ws.app.state.ctx
    if not _authorized(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    queue = ctx.hub.register("voice")

    async def pump() -> None:
        while True:
            await ws.send_json(await queue.get())

    sender = asyncio.create_task(pump())
    try:
        await ws.send_json({"type": "state", "status": ctx.voice.status()})
        while True:
            message = await ws.receive_json()
            if not isinstance(message, dict):
                continue
            kind = str(message.get("type") or "")
            action = None
            if kind == "ptt_down":
                action = ctx.voice.ptt_down
            elif kind == "ptt_up":
                action = ctx.voice.ptt_up
            elif kind == "stop":
                action = ctx.voice.stop
            if action is None:
                continue
            try:
                result = await asyncio.to_thread(action)
            except ApiError as exc:
                await ws.send_json({"type": "error", "code": exc.code, "message": exc.message})
                continue
            await ws.send_json({"type": "state", "status": result})
    except WebSocketDisconnect:
        return
    finally:
        sender.cancel()
        ctx.hub.unregister("voice", queue)


@router.websocket("/ws/v1/game/servers/{server_id}/console")
async def console_socket(ws: WebSocket, server_id: str) -> None:
    ctx = ws.app.state.ctx
    if not _authorized(ws):
        await ws.close(code=1008)
        return
    try:
        history = ctx.game.console(server_id)
    except ApiError:
        await ws.close(code=1008)
        return
    await ws.accept()
    queue = ctx.hub.register(f"game:{server_id}")
    try:
        await ws.send_json({"type": "history", "lines": history["lines"]})
        while True:
            await ws.send_json(await queue.get())
    except WebSocketDisconnect:
        return
    finally:
        ctx.hub.unregister(f"game:{server_id}", queue)


async def _stream(ws: WebSocket, channel: str) -> None:
    ctx = ws.app.state.ctx
    if not _authorized(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    queue = ctx.hub.register(channel)
    try:
        while True:
            await ws.send_json(await queue.get())
    except WebSocketDisconnect:
        return
    finally:
        ctx.hub.unregister(channel, queue)
