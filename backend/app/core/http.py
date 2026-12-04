from __future__ import annotations

import threading
import urllib.error
import urllib.request
from collections.abc import Callable

USER_AGENT = "nexus-os/0.1"
MAX_BODY = 2_000_000


class CancelToken:
    def __init__(self) -> None:
        self.cancelled = False
        self._close: Callable[[], None] | None = None
        self._lock = threading.Lock()

    def attach(self, closer: Callable[[], None]) -> None:
        with self._lock:
            self._close = closer
            should_close = self.cancelled
        if should_close:
            closer()

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            closer = self._close
        if closer is not None:
            try:
                closer()
            except Exception:
                return


class CancelledRequest(Exception):
    pass


def request_bytes(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10,
    token: CancelToken | None = None,
) -> tuple[int, bytes]:
    merged = {"User-Agent": USER_AGENT, **(headers or {})}
    request = urllib.request.Request(url, data=body, headers=merged, method=method)
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        payload = exc.read(MAX_BODY + 1)
        return exc.code, payload[:MAX_BODY]
    except urllib.error.URLError as exc:
        raise ConnectionError(str(exc.reason)) from exc
    if token is not None:
        token.attach(response.close)
        if token.cancelled:
            response.close()
            raise CancelledRequest()
    try:
        payload = response.read(MAX_BODY + 1)
    finally:
        response.close()
    if len(payload) > MAX_BODY:
        raise ConnectionError("response exceeded the size limit")
    return response.status, payload
