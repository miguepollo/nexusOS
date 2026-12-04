from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core.http import CancelToken, CancelledRequest
from app.modules.ai import ollama


class FakeOllama(BaseHTTPRequestHandler):
    plan = {"say": "Vale.", "clarification": None, "actions": []}
    requests: list[dict] = []

    def log_message(self, *_args) -> None:
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append(body)
        if body.get("stream"):
            pieces = [
                json.dumps({"message": {"content": "hola"}, "done": False}) + "\n",
                json.dumps({"message": {"content": ""}, "done": True}) + "\n",
            ]
            raw = "".join(pieces).encode("utf-8")
            content_type = "application/x-ndjson"
        else:
            raw = json.dumps(
                {"message": {"content": json.dumps(type(self).plan)}, "done": True}
            ).encode("utf-8")
            content_type = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def ollama_server():
    FakeOllama.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_voice_chat_sends_the_structured_request(ollama_server: str) -> None:
    schema = {"type": "object", "properties": {}}
    result = ollama.voice_chat(
        ollama_server,
        "qwen3:4b",
        [{"role": "user", "content": "abre Modrinth"}],
        schema,
        False,
        "30m",
        {"temperature": 0, "num_ctx": 4096, "num_predict": 400},
        2.0,
        CancelToken(),
    )
    assert result == {"say": "Vale.", "clarification": None, "actions": []}
    body = FakeOllama.requests[-1]
    assert body["model"] == "qwen3:4b"
    assert body["stream"] is False
    assert body["think"] is False
    assert body["format"] == schema
    assert body["keep_alive"] == "30m"
    assert body["options"]["num_ctx"] == 4096


def test_stream_chat_body_stays_unchanged(ollama_server: str) -> None:
    chunks: list[str] = []
    ollama.stream_chat(
        ollama_server,
        "chat:test",
        [{"role": "user", "content": "hello"}],
        2.0,
        CancelToken(),
        chunks.append,
    )
    assert chunks == ["hola"]
    body = FakeOllama.requests[-1]
    assert "format" not in body
    assert "think" not in body
    assert "keep_alive" not in body
    assert body["stream"] is True


def test_cancelled_token_raises_before_reading(ollama_server: str) -> None:
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledRequest):
        ollama.voice_chat(
            ollama_server,
            "qwen3:4b",
            [],
            {},
            False,
            "30m",
            {},
            2.0,
            token,
        )


def test_unload_uses_an_empty_generate_prompt(ollama_server: str) -> None:
    ollama.unload_model(ollama_server, "qwen3:4b", timeout=2.0)
    body = FakeOllama.requests[-1]
    assert body == {"model": "qwen3:4b", "prompt": "", "stream": False, "keep_alive": 0}


class PlannerSettings:
    def __init__(self, model: str = "qwen3:4b") -> None:
        self.values = {
            "voice.planner_model": model,
            "voice.planner_fallback_model": "qwen2.5:3b",
            "voice.num_ctx": 4096,
        }

    def get(self, key: str):
        return self.values[key]


def test_planner_retries_after_out_of_memory_and_unloads() -> None:
    from app.core.http import CancelToken
    from app.modules.voice.planner import PlannerEngine

    calls: list[dict] = []
    unloaded: list[str] = []

    def transport(_base, model, _messages, _schema, think, _keep, options, _timeout, _token):
        calls.append({"model": model, "think": think, "options": dict(options)})
        if len(calls) == 1:
            raise ollama.OllamaError("out of memory", status=500)
        return {"say": "Vale.", "clarification": None, "actions": []}

    engine = PlannerEngine(
        PlannerSettings(),
        lambda: "http://127.0.0.1:11434",
        transport=transport,
        unload=lambda _base, model, timeout=2.0: unloaded.append(model),
    )
    result = engine.request(
        mode="SPECULATIVE",
        text="hola",
        generation=1,
        utterance_id="u1",
        timeout=2.0,
        token=CancelToken(),
        cache={},
    )
    assert result.object is not None
    assert unloaded == ["qwen3:4b"]
    assert calls[0]["options"]["num_ctx"] == 4096
    assert calls[0]["think"] is False
    assert calls[1]["options"]["num_ctx"] == 2048


def test_qwen25_omits_the_thinking_switch() -> None:
    from app.core.http import CancelToken
    from app.modules.voice.planner import PlannerEngine

    seen: list[bool | None] = []

    def transport(_base, _model, _messages, _schema, think, _keep, _options, _timeout, _token):
        seen.append(think)
        return {"say": "Vale.", "clarification": None, "actions": []}

    engine = PlannerEngine(
        PlannerSettings("qwen2.5:7b"),
        lambda: "http://127.0.0.1:11434",
        transport=transport,
        unload=lambda *_args, **_kwargs: None,
    )
    engine.request(
        mode="FINAL",
        text="hola",
        generation=1,
        utterance_id="u1",
        timeout=2.0,
        token=CancelToken(),
        cache={},
    )
    assert seen == [None]
