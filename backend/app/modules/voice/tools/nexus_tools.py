from __future__ import annotations

from app.modules.voice.contracts import ToolResult


def unavailable(message: str) -> ToolResult:
    return ToolResult(ok=False, code="unavailable", message=message)
