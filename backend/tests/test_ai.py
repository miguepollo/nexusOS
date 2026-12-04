from __future__ import annotations

import json
import threading
import time
import urllib.error

from fastapi.testclient import TestClient

from app.core.http import CancelledRequest
from tests.conftest import confirm


def _wait_status(client: TestClient, task_id: str, expected: set[str]) -> dict:
    for _ in range(50):
        body = client.get(f"/api/v1/ai/tasks/{task_id}").json()
        if body["status"] in expected:
            return body
        time.sleep(0.05)
    raise AssertionError(f"task stayed {body['status']}")


def test_ollama_absence_does_not_break_the_app(client: TestClient, monkeypatch) -> None:
    def down(*args, **kwargs):
        raise OSError("Connection refused")

    monkeypatch.setattr("app.modules.ai.ollama.get_tags", down)
    models = client.get("/api/v1/ai/models")
    assert models.status_code == 200
    assert models.json()["available"] is False
    assert "Ollama" in models.json()["reason"]
    assert client.get("/health").status_code == 200

    def fail_chat(*args, **kwargs):
        raise ConnectionError("Ollama is not running.")

    monkeypatch.setattr("app.modules.ai.ollama.stream_chat", fail_chat)
    created = client.post("/api/v1/ai/tasks", json={"model": "missing:test", "prompt": "hello"})
    assert created.status_code == 200
    task = _wait_status(client, created.json()["id"], {"failed", "cancelled"})
    assert task["status"] == "failed"
    assert task["error"]


def test_task_success_and_tool_restrictions(client: TestClient, monkeypatch) -> None:
    def succeed(base_url, model, messages, timeout, token, on_chunk):
        on_chunk("hello")

    monkeypatch.setattr("app.modules.ai.ollama.stream_chat", succeed)
    created = client.post("/api/v1/ai/tasks", json={"model": "demo:test", "prompt": "Say hello"})
    task = _wait_status(client, created.json()["id"], {"completed", "failed"})
    assert task["status"] == "completed"
    assert task["response"] == "hello"
    profiles = client.get("/api/v1/ai/profiles").json()["profiles"]
    profile_id = profiles[0]["id"]
    forbidden = client.post("/api/v1/ai/tools/run", json={"profile_id": profile_id, "name": "shell"})
    assert forbidden.status_code == 403
    clock = client.post("/api/v1/ai/tools/run", json={"profile_id": profile_id, "name": "clock.now"})
    assert clock.status_code == 200
    assert "utc" in clock.json()["result"]
    rejected = client.post(
        "/api/v1/ai/profiles",
        json={"name": "Unsafe", "instructions": "", "model": "", "allowed_tools": ["shell"]},
    )
    assert rejected.status_code == 400


def test_concurrency_limit_and_cancel(client: TestClient, monkeypatch) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocked(base_url, model, messages, timeout, token, on_chunk):
        started.set()
        while not token.cancelled and not release.is_set():
            time.sleep(0.01)
        if token.cancelled:
            raise CancelledRequest()
        on_chunk("done")

    monkeypatch.setattr("app.modules.ai.ollama.stream_chat", blocked)
    first = client.post("/api/v1/ai/tasks", json={"model": "demo:test", "prompt": "hold"})
    assert first.status_code == 200
    assert started.wait(2)
    second = client.post("/api/v1/ai/tasks", json={"model": "demo:test", "prompt": "again"})
    assert second.status_code == 429
    cancelled = client.post(f"/api/v1/ai/tasks/{first.json()['id']}/cancel")
    assert cancelled.status_code == 200
    task = _wait_status(client, first.json()["id"], {"cancelled", "completed", "failed"})
    assert task["status"] == "cancelled"
    release.set()


def test_delete_model_rejects_empty_name_and_reports_connection_failure(
    client: TestClient, monkeypatch
) -> None:
    calls = {"n": 0}

    def fail_open(request, timeout=30):
        calls["n"] += 1
        assert request.get_method() == "DELETE"
        assert request.full_url.endswith("/api/delete")
        host = request.full_url
        assert host.startswith("http://127.0.0.1") or host.startswith("http://localhost")
        parsed = json.loads(request.data.decode("utf-8"))
        assert parsed["name"] == "library/demo:down"
        raise urllib.error.URLError(OSError("Connection refused"))

    monkeypatch.setattr("app.modules.ai.ollama.urllib.request.urlopen", fail_open)

    empty = client.request(
        "DELETE",
        "/api/v1/ai/models/%20",
        json={"confirmation_id": "unused"},
    )
    assert empty.status_code == 400
    assert empty.json()["error"]["code"] == "invalid_model"
    assert calls["n"] == 0

    blocked = client.request(
        "DELETE",
        "/api/v1/ai/models/library/demo:down",
        json={"confirmation_id": "unused"},
        headers={"X-Nexus-Actor": "agent:local"},
    )
    assert blocked.status_code == 403
    assert calls["n"] == 0

    model_name = "library/demo:down"
    confirmation_id = confirm(client, "ai.model.delete", model_name, f"Delete model {model_name}")
    failed = client.request(
        "DELETE",
        f"/api/v1/ai/models/{model_name}",
        json={"confirmation_id": confirmation_id},
    )
    assert failed.status_code == 503
    assert "Ollama" in failed.json()["error"]["message"]
    assert calls["n"] == 1
    assert client.get("/health").status_code == 200
