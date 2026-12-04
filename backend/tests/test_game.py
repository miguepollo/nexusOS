from __future__ import annotations

import os
import stat
import tarfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import confirm


def _java(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "print('SERVER_READY', flush=True)\n"
        "for line in sys.stdin:\n"
        "    print('GOT:' + line.rstrip(), flush=True)\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _server(tmp_path: Path, name: str = "server") -> dict:
    root = tmp_path / name
    root.mkdir()
    (root / "server.jar").write_text("not-a-real-jar", encoding="utf-8")
    java = tmp_path / "runtime" / "java"
    _java(java)
    return {
        "name": "Test",
        "working_directory": str(root),
        "jar_filename": "server.jar",
        "java_executable": str(java),
        "jvm_args": [],
        "server_args": ["nogui"],
    }


def test_rejects_broad_paths_and_traversal(client: TestClient, tmp_path: Path) -> None:
    payload = _server(tmp_path)
    payload["working_directory"] = "/tmp"
    assert client.post("/api/v1/game/servers", json=payload).status_code == 400
    payload = _server(tmp_path, "jar-case")
    payload["jar_filename"] = "../server.jar"
    assert client.post("/api/v1/game/servers", json=payload).status_code == 400
    payload = _server(tmp_path, "arg-case")
    payload["jvm_args"] = ["-jar"]
    assert client.post("/api/v1/game/servers", json=payload).status_code == 400


def test_start_console_stop_and_backup(client: TestClient, tmp_path: Path) -> None:
    created = client.post("/api/v1/game/servers", json=_server(tmp_path))
    assert created.status_code == 200, created.text
    server_id = created.json()["id"]
    assert created.json()["running"] is False
    missing = client.post(f"/api/v1/game/servers/{server_id}/start", json={})
    assert missing.status_code == 422
    confirmation_id = confirm(client, "game.server.start", server_id, "Start the test server")
    started = client.post(
        f"/api/v1/game/servers/{server_id}/start",
        json={"confirmation_id": confirmation_id},
    )
    assert started.status_code == 200, started.text
    assert started.json()["running"] is True
    line = ""
    for _ in range(30):
        history = client.get(f"/api/v1/game/servers/{server_id}/console").json()["lines"]
        if any(item["line"] == "SERVER_READY" for item in history):
            line = "SERVER_READY"
            break
        time.sleep(0.05)
    assert line == "SERVER_READY"
    sent = client.post(f"/api/v1/game/servers/{server_id}/command", json={"command": "say hi"})
    assert sent.status_code == 200, sent.text
    echoed = ""
    for _ in range(30):
        history = client.get(f"/api/v1/game/servers/{server_id}/console").json()["lines"]
        if any(item["line"] == "GOT:say hi" for item in history):
            echoed = "GOT:say hi"
            break
        time.sleep(0.05)
    assert echoed == "GOT:say hi"
    stop_id = confirm(client, "game.server.stop", server_id, "Stop the test server")
    stopped = client.post(
        f"/api/v1/game/servers/{server_id}/stop",
        json={"confirmation_id": stop_id},
    )
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["running"] is False
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    os.symlink(outside, tmp_path / "server" / "linked.txt")
    backup_id = confirm(client, "game.server.backup", server_id, "Back up the test server")
    backup = client.post(
        f"/api/v1/game/servers/{server_id}/backup",
        json={"confirmation_id": backup_id},
    )
    assert backup.status_code == 200, backup.text
    archive = Path(backup.json()["path"])
    assert archive.is_file()
    assert (tmp_path / "server" / "server.jar").is_file()
    with tarfile.open(archive, "r:gz") as handle:
        names = handle.getnames()
    assert "server.jar" in names
    assert "linked.txt" not in names
