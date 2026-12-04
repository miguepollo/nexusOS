from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("NEXUS_AUTH_TOKEN", "")
    monkeypatch.setenv("NEXUS_HOST", "127.0.0.1")
    monkeypatch.delenv("NEXUS_ALLOW_REMOTE", raising=False)
    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def confirm(client: TestClient, action: str, target: str, summary: str = "Confirm action") -> str:
    created = client.post(
        "/api/v1/confirmations",
        json={"action": action, "target": target, "summary": summary},
    )
    assert created.status_code == 200, created.text
    confirmation_id = created.json()["id"]
    approved = client.post(f"/api/v1/confirmations/{confirmation_id}/approve")
    assert approved.status_code == 200, approved.text
    return confirmation_id
