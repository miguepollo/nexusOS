from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable


def offer(queue: asyncio.Queue, message: dict) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            return
    try:
        queue.put_nowait(message)
    except asyncio.QueueFull:
        return


class ChannelHub:
    """In-process fan-out for live views. Slow clients lose the oldest message."""

    def __init__(self, max_queue: int = 50) -> None:
        self.max_queue = max_queue
        self.loop: asyncio.AbstractEventLoop | None = None
        self._channels: dict[str, set[asyncio.Queue]] = {}
        self._lock = threading.Lock()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def register(self, channel: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=self.max_queue)
        with self._lock:
            self._channels.setdefault(channel, set()).add(queue)
        return queue

    def unregister(self, channel: str, queue: asyncio.Queue) -> None:
        with self._lock:
            clients = self._channels.get(channel)
            if clients is not None:
                clients.discard(queue)

    def client_count(self, channel: str) -> int:
        with self._lock:
            return len(self._channels.get(channel, ()))

    def publish(self, channel: str, message: dict) -> None:
        with self._lock:
            queues = list(self._channels.get(channel, ()))
        loop = self.loop
        if loop is None or not loop.is_running():
            return
        for queue in queues:
            _schedule(loop, offer, queue, message)


def _schedule(loop: asyncio.AbstractEventLoop, fn: Callable, *args: object) -> None:
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        fn(*args)
        return
    loop.call_soon_threadsafe(fn, *args)
