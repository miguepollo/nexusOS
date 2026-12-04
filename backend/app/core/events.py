from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import uuid4

from app.core.clock import iso
from app.core.db import Database
from app.core.logging import get_logger

logger = get_logger()
Listener = Callable[["Event"], None]


@dataclass
class Event:
    name: str
    source: str
    payload: dict
    persist: bool = False
    id: str = ""
    created_at: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "source": self.source,
            "payload": self.payload,
            "created_at": self.created_at,
        }


@dataclass
class EventBus:
    db: Database
    max_recent: int = 200
    recent: deque = field(default_factory=deque)
    _subs: list[tuple[str, Listener]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        self.recent = deque(maxlen=self.max_recent)
        row = self.db.query_one("SELECT COUNT(*) AS n FROM events")
        self._stored = int(row["n"]) if row else 0

    def subscribe(self, pattern: str, callback: Listener) -> None:
        with self._lock:
            self._subs.append((pattern, callback))

    def publish(self, event: Event) -> Event:
        event.id = event.id or str(uuid4())
        event.created_at = event.created_at or iso()
        if event.persist:
            with self.db.transaction():
                self.db.execute(
                    "INSERT INTO events (id, name, source, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                    (event.id, event.name, event.source, json.dumps(event.payload), event.created_at),
                )
                stored = self._stored + 1
                if stored > 1000:
                    self.db.execute(
                        "DELETE FROM events WHERE rowid IN ("
                        "SELECT rowid FROM events ORDER BY created_at ASC LIMIT ?)",
                        (stored - 1000,),
                    )
                    stored = 1000
                self._stored = stored
        record = event.to_dict()
        with self._lock:
            self.recent.append(record)
            subscribers = list(self._subs)
        for pattern, callback in subscribers:
            if _matches(pattern, event.name):
                try:
                    callback(event)
                except Exception:
                    logger.exception("event listener failed for %s", event.name)
        return event


def _matches(pattern: str, name: str) -> bool:
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return name.startswith(pattern[:-1])
    return pattern == name
