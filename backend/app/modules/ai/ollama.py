from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable

from app.core.http import USER_AGENT, CancelToken, CancelledRequest
from app.core.netpolicy import assert_local_http_url

MAX_RESPONSE = 200_000


class OllamaError(ConnectionError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def delete_model(base_url: str, name: str, timeout: float = 30) -> None:
    url = assert_local_http_url(base_url) + "/api/delete"
    # Current Ollama reads "model". Older releases read "name".
    payload = json.dumps({"name": name, "model": name}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(65_536)
    except urllib.error.HTTPError as exc:
        raw = exc.read(500).decode("utf-8", "replace")
        raise OllamaError(_ollama_message(raw, exc.code), status=exc.code) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        raise OllamaError(str(reason or exc)) from exc
    except TimeoutError as exc:
        raise OllamaError("timed out") from exc


def _ollama_message(raw: str, status: int) -> str:
    text = raw.strip()
    if text:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, str) and error.strip():
                return error.strip()[:300]
        if not text.startswith("{") and not text.startswith("<"):
            return text[:300]
    if status == 404:
        return "That model is not installed."
    return f"Ollama returned HTTP {status}."


def get_tags(base_url: str, timeout: float = 2) -> tuple[int, dict]:
    url = assert_local_http_url(base_url) + "/api/tags"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read(1_000_000).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def unload_model(base_url: str, model: str, timeout: float = 2.0) -> None:
    url = assert_local_http_url(base_url) + "/api/generate"
    payload = json.dumps(
        {"model": model, "prompt": "", "stream": False, "keep_alive": 0}
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(65_536)
    except urllib.error.HTTPError as exc:
        raw = exc.read(500).decode("utf-8", "replace")
        raise OllamaError(_ollama_message(raw, exc.code), status=exc.code) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        raise OllamaError(str(reason or exc)) from exc
    except TimeoutError as exc:
        raise OllamaError("timed out") from exc


def voice_chat(
    base_url: str,
    model: str,
    messages: list[dict],
    schema: dict,
    think: bool | None,
    keep_alive: str | int,
    options: dict,
    timeout: float,
    token: CancelToken,
) -> dict:
    """One non-streaming structured plan request. The body is complete before parsing."""
    url = assert_local_http_url(base_url) + "/api/chat"
    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": keep_alive,
        "format": schema,
        "options": options,
    }
    if think is not None:
        payload["think"] = think
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raw = exc.read(500).decode("utf-8", "replace")
        raise OllamaError(_ollama_message(raw, exc.code), status=exc.code) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        raise OllamaError(str(reason or exc)) from exc
    except TimeoutError as exc:
        raise OllamaError("timed out") from exc
    token.attach(response.close)
    if token.cancelled:
        response.close()
        raise CancelledRequest()
    try:
        raw = response.read(MAX_RESPONSE + 1)
    except Exception as exc:
        if token.cancelled:
            raise CancelledRequest() from exc
        raise ConnectionError(str(exc)) from exc
    finally:
        response.close()
    if len(raw) > MAX_RESPONSE:
        raise ConnectionError("The model response exceeded the storage limit.")
    try:
        body = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ConnectionError("Ollama returned invalid JSON.") from exc
    content = str((body.get("message") or {}).get("content") or "").strip()
    if not content:
        raise ConnectionError("Ollama returned an empty message.")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ConnectionError("The plan was not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ConnectionError("The plan was not a JSON object.")
    return parsed


def stream_voice_chat(
    base_url: str,
    model: str,
    messages: list[dict],
    schema: dict,
    think: bool | None,
    keep_alive: str | int,
    options: dict,
    timeout: float,
    token: CancelToken,
) -> dict:
    """Alias kept for the voice planner; the plan body is never streamed."""
    return voice_chat(
        base_url,
        model,
        messages,
        schema,
        think,
        keep_alive,
        options,
        timeout,
        token,
    )


def stream_chat(
    base_url: str,
    model: str,
    messages: list[dict],
    timeout: float,
    token: CancelToken,
    on_chunk: Callable[[str], None],
) -> None:
    url = assert_local_http_url(base_url) + "/api/chat"
    payload = json.dumps({"model": model, "messages": messages, "stream": True}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        raise ConnectionError(detail or f"Ollama returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise ConnectionError(str(exc.reason)) from exc
    token.attach(response.close)
    collected = 0
    try:
        if token.cancelled:
            raise CancelledRequest()
        for raw in response:
            if token.cancelled:
                raise CancelledRequest()
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            piece = str((data.get("message") or {}).get("content") or "")
            if piece:
                collected += len(piece)
                on_chunk(piece)
                if collected > MAX_RESPONSE:
                    raise ConnectionError("The model response exceeded the storage limit.")
            if data.get("done"):
                break
    finally:
        response.close()
