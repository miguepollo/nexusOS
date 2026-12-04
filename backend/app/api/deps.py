from __future__ import annotations

import re
from typing import Annotated

from fastapi import Depends, Request

from app.context import AppContext
from app.core.errors import ApiError

ACTOR_RE = re.compile(r"[A-Za-z0-9_.:@-]{1,80}")


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_actor(request: Request) -> str:
    raw = request.headers.get("x-nexus-actor", "user").strip() or "user"
    if not ACTOR_RE.fullmatch(raw):
        raise ApiError(400, "invalid_actor", "Actor header contains unsupported characters.")
    return raw


Ctx = Annotated[AppContext, Depends(get_ctx)]
Actor = Annotated[str, Depends(get_actor)]
