from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.core.events import Event
from app.core.hub import offer
from tests.conftest import confirm


def test_health_and_modules(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    modules = client.get("/api/v1/modules")
    assert modules.status_code == 200
    ids = {item["id"] for item in modules.json()["modules"]}
    assert ids == {"ai", "voice", "security", "network", "hardware", "game", "research", "media", "system"}
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    assert "/api/v1/modules" in openapi.json()["paths"]


def test_settings_round_trip_and_secret_redaction(client: TestClient, tmp_path) -> None:
    updated = client.put(
        "/api/v1/settings/hardware.poll_interval_seconds",
        json={"value": 5},
    )
    assert updated.status_code == 200
    assert updated.json()["value"] == 5
    secret = "super-secret-nvd-key"
    hidden = client.put("/api/v1/settings/security.nvd_api_key", json={"value": secret})
    assert hidden.status_code == 200
    assert hidden.json()["value"] == {"configured": True}
    view = client.get("/api/v1/settings").json()["settings"]
    assert view["hardware.poll_interval_seconds"] == 5
    assert view["security.nvd_api_key"] == {"configured": True}
    log_text = (tmp_path / "logs" / "nexus.log").read_text(encoding="utf-8")
    assert secret not in log_text
    assert "security.nvd_api_key" in log_text
    rejected = client.put("/api/v1/settings/network.allowed_cidrs", json={"value": ["0.0.0.0/0"]})
    assert rejected.status_code == 400


def test_database_survives_restart(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("NEXUS_AUTH_TOKEN", "")
    monkeypatch.setenv("NEXUS_HOST", "127.0.0.1")
    from app.main import create_app

    with TestClient(create_app()) as first:
        created = first.post("/api/v1/research/projects", json={"title": "Persisted", "description": "kept"})
        assert created.status_code == 200
        project_id = created.json()["id"]
    with TestClient(create_app()) as second:
        loaded = second.get(f"/api/v1/research/projects/{project_id}")
        assert loaded.status_code == 200
        assert loaded.json()["title"] == "Persisted"


def test_notifications_events_and_confirmation_rules(client: TestClient) -> None:
    missing = client.post("/api/v1/game/servers/missing/start", json={"confirmation_id": "nope"})
    assert missing.status_code == 404
    denied = client.post(
        "/api/v1/confirmations",
        json={"action": "game.server.start", "target": "x", "summary": "Start"},
        headers={"X-Nexus-Actor": "agent:local"},
    )
    assert denied.status_code == 403
    client.app.state.ctx.notifications.create(
        level="INFO",
        module_id="system",
        title="Hello",
        body="A notice",
        link="/system",
    )
    listed = client.get("/api/v1/notifications")
    assert listed.status_code == 200
    assert listed.json()["unread"] == 1
    note_id = listed.json()["notifications"][0]["id"]
    assert client.post(f"/api/v1/notifications/{note_id}/read").status_code == 200
    assert client.post("/api/v1/notifications/read-all").status_code == 200
    assert client.get("/api/v1/notifications").json()["unread"] == 0
    client.app.state.ctx.bus.publish(
        Event(name="system.service.failed", source="system", payload={"unit": "example.service"}, persist=True)
    )
    events = client.get("/api/v1/events")
    assert events.status_code == 200
    assert any(item["name"] == "system.service.failed" for item in events.json()["events"])


def test_agent_cannot_approve(client: TestClient) -> None:
    created = client.post(
        "/api/v1/confirmations",
        json={"action": "network.discover", "target": "127.0.0.1/32", "summary": "Scan loopback"},
    )
    assert created.status_code == 200
    approved = client.post(
        f"/api/v1/confirmations/{created.json()['id']}/approve",
        headers={"X-Nexus-Actor": "agent:local"},
    )
    assert approved.status_code == 403


def test_auth_token_required(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("NEXUS_AUTH_TOKEN", "local-token")
    monkeypatch.setenv("NEXUS_HOST", "127.0.0.1")
    from app.main import create_app

    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/modules").status_code == 401
        authed = client.get("/api/v1/modules", headers={"Authorization": "Bearer local-token"})
        assert authed.status_code == 200
        client.cookies.set("nexus_token", "local-token")
        assert client.get("/api/v1/settings").status_code == 200


def test_search_finds_local_records(client: TestClient) -> None:
    created = client.post("/api/v1/research/projects", json={"title": "Solar mesh study", "description": ""})
    assert created.status_code == 200
    found = client.get("/api/v1/search", params={"q": "Solar"})
    assert found.status_code == 200
    assert any(item["title"] == "Solar mesh study" for item in found.json()["results"])


def test_validation_error_shape(client: TestClient) -> None:
    response = client.post("/api/v1/research/projects", json={"title": ""})
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "validation_error"


def test_hub_drops_oldest_message() -> None:
    queue: asyncio.Queue = asyncio.Queue(maxsize=2)
    offer(queue, {"n": 1})
    offer(queue, {"n": 2})
    offer(queue, {"n": 3})
    assert queue.get_nowait()["n"] == 2
    assert queue.get_nowait()["n"] == 3


def test_websocket_notification_and_disconnect(client: TestClient) -> None:
    with client.websocket_connect("/ws/v1/notifications") as socket:
        client.app.state.ctx.bus.publish(
            Event(
                name="notification.created",
                source="system",
                payload={"id": "n1", "title": "Live"},
                persist=False,
            )
        )
        message = socket.receive_json()
        assert message["notification"]["title"] == "Live"
    client.app.state.ctx.bus.publish(
        Event(name="notification.created", source="system", payload={"id": "n2"}, persist=False)
    )
    with client.websocket_connect("/ws/v1/notifications") as socket:
        client.app.state.ctx.bus.publish(
            Event(name="notification.created", source="system", payload={"id": "n3", "title": "Again"}, persist=False)
        )
        assert socket.receive_json()["notification"]["title"] == "Again"


def test_confirmation_is_single_use(client: TestClient) -> None:
    saved = client.put("/api/v1/settings/network.allowed_cidrs", json={"value": ["127.0.0.0/8"]})
    assert saved.status_code == 200
    confirmation_id = confirm(client, "network.discover", "127.0.0.1/32", "Scan loopback")
    first = client.post(
        "/api/v1/network/discover",
        json={"cidr": "127.0.0.1/32", "ports": [9], "confirmation_id": confirmation_id},
    )
    assert first.status_code == 200, first.text
    repeated = client.post(
        "/api/v1/network/discover",
        json={"cidr": "127.0.0.1/32", "ports": [9], "confirmation_id": confirmation_id},
    )
    assert repeated.status_code == 428
