from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.modules.hardware import collector
from app.modules.hardware.collector import cpu_percent, read_disks, read_temperatures, sensor_display_name
from app.modules.system.probe import _unescape_unit


def test_impossible_temperatures_are_omitted(tmp_path) -> None:
    monitor = tmp_path / "hwmon0"
    monitor.mkdir()
    (monitor / "name").write_text("acpitz", encoding="utf-8")
    (monitor / "temp1_input").write_text("-273200", encoding="utf-8")
    (monitor / "temp2_input").write_text("41000", encoding="utf-8")
    readings = read_temperatures(tmp_path)
    assert [item["celsius"] for item in readings] == [41.0]
    assert readings[0]["label"] == "ACPI thermal zone"


def test_known_sensor_names(tmp_path) -> None:
    gpu = tmp_path / "hwmon1"
    gpu.mkdir()
    (gpu / "name").write_text("amdgpu", encoding="utf-8")
    (gpu / "temp1_input").write_text("43000", encoding="utf-8")
    (gpu / "temp1_label").write_text("edge", encoding="utf-8")
    wifi = tmp_path / "hwmon2"
    wifi.mkdir()
    (wifi / "name").write_text("mt7921_phy0", encoding="utf-8")
    (wifi / "temp1_input").write_text("42000", encoding="utf-8")
    unknown = tmp_path / "hwmon3"
    unknown.mkdir()
    (unknown / "name").write_text("customchip", encoding="utf-8")
    (unknown / "temp1_input").write_text("30000", encoding="utf-8")
    (unknown / "temp1_label").write_text("edge", encoding="utf-8")
    labels = {item["label"] for item in read_temperatures(tmp_path)}
    assert "AMD GPU · edge" in labels
    assert "Wi-Fi adapter" in labels
    assert "customchip: edge" in labels
    assert sensor_display_name("k10temp", "Tctl") == "CPU (AMD) · Tctl"
    assert sensor_display_name("nvme", "Composite") == "NVMe SSD · Composite"
    assert sensor_display_name("spd5118", "spd5118") == "Memory module"


def test_systemd_unit_escapes() -> None:
    assert _unescape_unit(r"app-gnome\x2dkeyring.service") == "app-gnome-keyring.service"


def test_remote_filesystems_are_not_measured(tmp_path, monkeypatch) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "mounts").write_text(
        "server:/share /mnt/share nfs rw 0 0\n"
        "//nas/docs /mnt/docs cifs rw 0 0\n"
        "/dev/sda1 / ext4 rw 0 0\n"
        "/dev/sda1 /home ext4 rw 0 0\n",
        encoding="utf-8",
    )
    calls: list[str] = []

    def usage(path: str):
        calls.append(path)
        return SimpleNamespace(total=100, used=40, free=60)

    monkeypatch.setattr("app.modules.hardware.collector.shutil.disk_usage", usage)
    disks = read_disks(proc)
    assert calls == ["/"]
    assert len(disks) == 1
    assert disks[0]["mount"] == "/"
    assert "/home" in disks[0]["mounts"]
    assert disks[0]["usage_percent"] == 40.0


def test_hardware_sample_reuses_the_last_reading(client: TestClient, monkeypatch) -> None:
    calls = {"n": 0}
    original = collector.read_nvidia

    def wrapped():
        calls["n"] += 1
        return original()

    monkeypatch.setattr(collector, "read_nvidia", wrapped)
    assert client.get("/api/v1/hardware/metrics").status_code == 200
    assert client.get("/api/v1/hardware/metrics").status_code == 200
    assert calls["n"] == 1


def test_cpu_percent_math() -> None:
    previous = {"user": 10, "nice": 0, "system": 5, "idle": 80, "iowait": 5, "irq": 0, "softirq": 0, "steal": 0}
    current = {"user": 20, "nice": 0, "system": 10, "idle": 85, "iowait": 5, "irq": 0, "softirq": 0, "steal": 0}
    assert cpu_percent(previous, current) == 75.0
    assert cpu_percent(previous, previous) is None


def test_hardware_metrics_are_real_or_explicitly_unavailable(client: TestClient) -> None:
    response = client.get("/api/v1/hardware/metrics")
    assert response.status_code == 200
    body = response.json()
    assert body["cpu"]["cores"] >= 1
    assert body["memory"]["total_bytes"] > 0
    assert isinstance(body["disks"], list)
    assert isinstance(body["temperatures"], list)
    assert "available" in body["gpu"]
    if not body["gpu"]["available"]:
        assert body["gpu"]["reason"]
    history = client.get("/api/v1/hardware/history")
    assert history.status_code == 200
    assert history.json()["samples"]


def test_system_overview_and_allowlisted_diagnostic(client: TestClient) -> None:
    overview = client.get("/api/v1/system")
    assert overview.status_code == 200
    assert overview.json()["host"]["kernel"]
    processes = client.get("/api/v1/system/processes")
    assert processes.status_code == 200
    assert processes.json()["available"] is True
    assert processes.json()["count"] > 0
    services = client.get("/api/v1/system/services")
    assert services.status_code == 200
    assert "available" in services.json()
    catalog = client.get("/api/v1/system/diagnostics")
    assert catalog.status_code == 200
    assert "uname" in {item["id"] for item in catalog.json()["commands"]}
    ran = client.post("/api/v1/system/diagnostics/uname")
    assert ran.status_code == 200
    assert "Linux" in ran.json()["output"]
    rejected = client.post("/api/v1/system/diagnostics/rm-rf")
    assert rejected.status_code == 404


def test_hardware_socket_receives_a_sample(client: TestClient) -> None:
    with client.websocket_connect("/ws/v1/hardware") as socket:
        message = socket.receive_json()
        assert message["type"] == "metrics"
        assert "cpu" in message["sample"]
