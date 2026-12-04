from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.core.clock import iso
from app.core.db import Database
from app.core.events import Event, EventBus
from app.core.hub import ChannelHub
from app.core.records import NotificationService
from app.core.settings import SettingsStore

SKIP_FS = {
    "autofs",
    "bpf",
    "cgroup",
    "cgroup2",
    "configfs",
    "debugfs",
    "devpts",
    "devtmpfs",
    "efivarfs",
    "fusectl",
    "mqueue",
    "nsfs",
    "overlay",
    "proc",
    "pstore",
    "ramfs",
    "securityfs",
    "squashfs",
    "sysfs",
    "tmpfs",
    "tracefs",
}
# Network filesystems can block stat() for seconds. They are not local disks.
SLOW_FS = {
    "9p",
    "afs",
    "ceph",
    "cifs",
    "fuse.rclone",
    "fuse.s3fs",
    "fuse.sshfs",
    "glusterfs",
    "lustre",
    "nfs",
    "nfs4",
    "smb3",
    "smbfs",
}
CPU_FIELDS = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def parse_cpu_line(line: str) -> dict[str, int]:
    parts = line.split()
    values = []
    for part in parts[1 : 1 + len(CPU_FIELDS)]:
        values.append(int(part))
    while len(values) < len(CPU_FIELDS):
        values.append(0)
    return dict(zip(CPU_FIELDS, values, strict=True))


def cpu_percent(previous: dict[str, int], current: dict[str, int]) -> float | None:
    previous_total = sum(previous.values())
    current_total = sum(current.values())
    delta_total = current_total - previous_total
    delta_idle = (current["idle"] + current["iowait"]) - (previous["idle"] + previous["iowait"])
    if delta_total <= 0:
        return None
    return round((delta_total - delta_idle) / delta_total * 100, 1)


def _unescape_mount(value: str) -> str:
    output = []
    index = 0
    while index < len(value):
        token = value[index + 1 : index + 4]
        if value[index] == "\\" and len(token) == 3 and all(char in "01234567" for char in token):
            output.append(chr(int(token, 8)))
            index += 4
            continue
        output.append(value[index])
        index += 1
    return "".join(output)


def read_memory(proc: Path) -> dict:
    info: dict[str, int] = {}
    text = _read(proc / "meminfo") or ""
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        number = raw.strip().split()[0]
        if number.isdigit():
            info[key] = int(number) * 1024
    total = info.get("MemTotal")
    available = info.get("MemAvailable")
    if total is None or available is None:
        return {
            "total_bytes": None,
            "available_bytes": None,
            "used_bytes": None,
            "usage_percent": None,
        }
    used = max(total - available, 0)
    return {
        "total_bytes": total,
        "available_bytes": available,
        "used_bytes": used,
        "usage_percent": round(used / total * 100, 1) if total else None,
    }


def read_load(proc: Path) -> dict[str, float | None]:
    text = _read(proc / "loadavg")
    if not text:
        return {"load_1": None, "load_5": None, "load_15": None}
    parts = text.split()
    try:
        return {"load_1": float(parts[0]), "load_5": float(parts[1]), "load_15": float(parts[2])}
    except (IndexError, ValueError):
        return {"load_1": None, "load_5": None, "load_15": None}


def read_cpu_model(proc: Path) -> str | None:
    """Return the first processor's model name from cpuinfo, or None if it is missing."""
    text = _read(proc / "cpuinfo")
    if not text:
        return None
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if not separator or key.strip().lower() != "model name":
            continue
        name = " ".join(value.split())
        return name or None
    return None


def _skips_disk(fstype: str, mount: str) -> bool:
    kind = fstype.lower()
    if kind in SKIP_FS or kind in SLOW_FS or mount.startswith("/snap"):
        return True
    return kind.startswith(("fuse.rclone", "fuse.s3fs", "fuse.sshfs"))


def read_disks(proc: Path) -> list[dict]:
    text = _read(proc / "mounts")
    if text is None:
        return []
    grouped: dict[str, dict] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        source, mount, fstype = parts[0], _unescape_mount(parts[1]), parts[2]
        if _skips_disk(fstype, mount):
            continue
        current = grouped.get(source)
        if current is None:
            if len(grouped) >= 20:
                continue
            grouped[source] = {
                "device": source,
                "mount": mount,
                "mounts": [mount],
                "fstype": fstype,
            }
            continue
        current["mounts"].append(mount)
        if len(mount) < len(current["mount"]):
            current["mount"] = mount
    rows = []
    for item in grouped.values():
        usage = None
        for mount in sorted(item["mounts"], key=len):
            try:
                usage = shutil.disk_usage(mount)
            except OSError:
                continue
            item["mount"] = mount
            break
        if usage is None or usage.total <= 0:
            continue
        item["total_bytes"] = usage.total
        item["used_bytes"] = usage.used
        item["free_bytes"] = usage.free
        item["usage_percent"] = round(usage.used / usage.total * 100, 1)
        rows.append(item)
    return rows


def read_net_counters(proc: Path) -> dict[str, dict[str, int]]:
    text = _read(proc / "net" / "dev")
    counters: dict[str, dict[str, int]] = {}
    if text is None:
        return counters
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        parts = rest.split()
        if len(parts) < 16:
            continue
        counters[name.strip()] = {"rx_bytes": int(parts[0]), "tx_bytes": int(parts[8])}
    return counters


def read_battery(sys_power: Path) -> dict:
    if not sys_power.is_dir():
        return {"present": False, "name": None, "percent": None, "status": None}
    try:
        entries = list(sys_power.iterdir())
    except OSError:
        return {"present": False, "name": None, "percent": None, "status": None}
    for entry in entries:
        kind = _read(entry / "type")
        if kind != "Battery":
            continue
        raw_percent = _read(entry / "capacity")
        percent = int(raw_percent) if raw_percent and raw_percent.isdigit() else None
        return {
            "present": True,
            "name": entry.name,
            "percent": percent,
            "status": _read(entry / "status"),
        }
    return {"present": False, "name": None, "percent": None, "status": None}


# Prefixes are matched against the hwmon chip name. Longer prefixes come first.
_KNOWN_CHIPS = (
    ("mt7921", "Wi-Fi adapter"),
    ("spd5118", "Memory module"),
    ("k10temp", "CPU (AMD)"),
    ("amdgpu", "AMD GPU"),
    ("acpitz", "ACPI thermal zone"),
    ("nvme", "NVMe SSD"),
)


def sensor_display_name(chip: str, channel: str) -> str:
    """Turn a known hwmon chip into a short name. Unknown chips stay as reported."""
    friendly = None
    key = chip.lower()
    for prefix, name in _KNOWN_CHIPS:
        if key == prefix or key.startswith(prefix):
            friendly = name
            break
    if friendly is None:
        if not channel or channel == chip:
            return chip
        return f"{chip}: {channel}"
    if not channel or channel == chip:
        return friendly
    return f"{friendly} · {channel}"


def read_temperatures(sys_hwmon: Path) -> list[dict]:
    if not sys_hwmon.is_dir():
        return []
    readings = []
    try:
        monitors = list(sys_hwmon.iterdir())
    except OSError:
        return []
    for monitor in monitors:
        chip = _read(monitor / "name") or monitor.name
        try:
            inputs = list(monitor.glob("temp*_input"))
        except OSError:
            continue
        for sensor in inputs:
            raw = _read(sensor)
            if raw is None:
                continue
            try:
                celsius = round(int(raw) / 1000, 1)
            except ValueError:
                continue
            if celsius < -40 or celsius > 125:
                continue
            channel = _read(Path(str(sensor).replace("_input", "_label"))) or chip
            readings.append(
                {
                    "label": sensor_display_name(chip, channel),
                    "celsius": celsius,
                    "source": monitor.name,
                }
            )
    return readings


def _number(value: str) -> float | None:
    cleaned = value.strip()
    if not cleaned or cleaned.upper() in {"N/A", "[N/A]", "NOT SUPPORTED"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def read_nvidia() -> dict:
    empty = {
        "available": False,
        "reason": "",
        "name": None,
        "utilization_percent": None,
        "memory_used_mb": None,
        "memory_total_mb": None,
        "temperature_c": None,
    }
    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except FileNotFoundError:
        empty["reason"] = "nvidia-smi is not installed."
        return empty
    except subprocess.TimeoutExpired:
        empty["reason"] = "nvidia-smi timed out."
        return empty
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "nvidia-smi failed").strip().splitlines()
        empty["reason"] = detail[-1][:300] if detail else "nvidia-smi failed."
        return empty
    line = completed.stdout.strip().splitlines()
    if not line:
        empty["reason"] = "nvidia-smi returned no adapters."
        return empty
    parts = [part.strip() for part in line[0].split(",")]
    if len(parts) < 5:
        empty["reason"] = "nvidia-smi returned an unexpected format."
        return empty
    return {
        "available": True,
        "reason": "",
        "name": parts[0],
        "utilization_percent": _number(parts[1]),
        "memory_used_mb": _number(parts[2]),
        "memory_total_mb": _number(parts[3]),
        "temperature_c": _number(parts[4]),
    }


class HardwareService:
    def __init__(
        self,
        db: Database,
        settings: SettingsStore,
        bus: EventBus,
        notifications: NotificationService,
        hub: ChannelHub,
        proc_root: Path | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.bus = bus
        self.notifications = notifications
        self.hub = hub
        self.proc_root = proc_root or Path("/proc")
        self.sys_power = Path("/sys/class/power_supply")
        self.sys_hwmon = Path("/sys/class/hwmon")
        self._lock = threading.Lock()
        self._prev_cpu: dict[str, int] | None = None
        self._prev_net: dict[str, dict[str, int]] | None = None
        self._prev_at: float | None = None
        self._last: dict | None = None
        self._last_at = 0.0
        self._inflight: threading.Event | None = None
        self._model_ready = False
        self._model_value: str | None = None
        self._gpu_cache: dict | None = None
        self._gpu_at = 0.0
        row = self.db.query_one("SELECT COUNT(*) AS n FROM hardware_samples")
        self._sample_rows = int(row["n"]) if row else 0
        self._listeners = 0
        self._state_lock = threading.Lock()
        self._pump_task: asyncio.Task | None = None
        self._prime()

    def sample(self) -> dict:
        with self._lock:
            fresh = self._cached()
            if fresh is not None:
                return fresh
            inflight = self._inflight
            if inflight is None:
                inflight = threading.Event()
                self._inflight = inflight
                leader = True
            else:
                leader = False
        if not leader:
            inflight.wait(timeout=3)
            return self.sample()
        try:
            return self._collect()
        finally:
            with self._lock:
                done = self._inflight
                self._inflight = None
            if done is not None:
                done.set()

    def _cached(self) -> dict | None:
        if self._last is not None and time.monotonic() - self._last_at < 1:
            return self._last
        return None

    def _prime(self) -> None:
        self._prev_cpu = self._cpu()
        self._prev_net = read_net_counters(self.proc_root)
        self._prev_at = time.monotonic()

    def _collect(self) -> dict:
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="nexus-hw") as pool:
            disks_future = pool.submit(read_disks, self.proc_root)
            temps_future = pool.submit(read_temperatures, self.sys_hwmon)
            gpu_future = pool.submit(self._gpu)
            now = time.monotonic()
            if self._prev_cpu is None or self._prev_at is None:
                self._prime()
                now = time.monotonic()
            current_cpu = self._cpu()
            current_net = read_net_counters(self.proc_root)
            elapsed = max(now - (self._prev_at or now), 0.001)
            usage = cpu_percent(self._prev_cpu, current_cpu) if self._prev_cpu else None
            if usage is None and elapsed < 0.05:
                time.sleep(0.05)
                now = time.monotonic()
                current_cpu = self._cpu()
                current_net = read_net_counters(self.proc_root)
                elapsed = max(now - (self._prev_at or now), 0.001)
                usage = cpu_percent(self._prev_cpu, current_cpu) if self._prev_cpu else None
            network = self._network_rates(current_net, elapsed)
            self._prev_cpu = current_cpu
            self._prev_net = current_net
            self._prev_at = now
            temperatures = temps_future.result()
            sample = {
                "sampled_at": iso(),
                "cpu": {
                    "usage_percent": usage,
                    "cores": os.cpu_count(),
                    "model": self._cpu_model(),
                    **read_load(self.proc_root),
                },
                "memory": read_memory(self.proc_root),
                "disks": disks_future.result(),
                "network": network,
                "battery": read_battery(self.sys_power),
                "temperatures": temperatures,
                "gpu": gpu_future.result(),
            }
        self._store(sample)
        with self._lock:
            self._last = sample
            self._last_at = time.monotonic()
        self._warn_temperature(temperatures)
        return sample

    def _cpu_model(self) -> str | None:
        if not self._model_ready:
            self._model_value = read_cpu_model(self.proc_root)
            self._model_ready = True
        return self._model_value

    def _gpu(self) -> dict:
        now = time.monotonic()
        cached = self._gpu_cache
        if cached is not None and now - self._gpu_at < 2:
            return cached
        value = read_nvidia()
        self._gpu_cache = value
        self._gpu_at = time.monotonic()
        return value

    def history(self, limit: int) -> list[dict]:
        rows = self.db.query(
            "SELECT sampled_at, payload FROM hardware_samples ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        points = []
        for row in reversed(rows):
            payload = json.loads(row["payload"])
            points.append(
                {
                    "sampled_at": row["sampled_at"],
                    "cpu_percent": payload.get("cpu", {}).get("usage_percent"),
                    "memory_percent": payload.get("memory", {}).get("usage_percent"),
                }
            )
        return points

    async def add_listener(self) -> None:
        with self._state_lock:
            self._listeners += 1
            if self._pump_task is None or self._pump_task.done():
                self._pump_task = asyncio.create_task(self._pump())

    def remove_listener(self) -> None:
        with self._state_lock:
            self._listeners = max(0, self._listeners - 1)

    async def stop(self) -> None:
        task = self._pump_task
        self._listeners = 0
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                return

    async def _pump(self) -> None:
        try:
            while True:
                with self._state_lock:
                    if self._listeners <= 0:
                        return
                sample = await asyncio.to_thread(self.sample)
                self.hub.publish("hardware", {"type": "metrics", "sample": sample})
                interval = int(self.settings.get("hardware.poll_interval_seconds"))
                await asyncio.sleep(interval)
        finally:
            self._pump_task = None

    def _cpu(self) -> dict[str, int]:
        text = _read(self.proc_root / "stat") or ""
        for line in text.splitlines():
            if line.startswith("cpu "):
                return parse_cpu_line(line)
        return dict.fromkeys(CPU_FIELDS, 0)

    def _network_rates(self, current: dict[str, dict[str, int]], elapsed: float) -> list[dict]:
        previous = self._prev_net or {}
        rows = []
        for name, counters in current.items():
            before = previous.get(name)
            rx_bps = tx_bps = None
            if before is not None:
                rx_bps = round(max(counters["rx_bytes"] - before["rx_bytes"], 0) / elapsed, 1)
                tx_bps = round(max(counters["tx_bytes"] - before["tx_bytes"], 0) / elapsed, 1)
            rows.append(
                {
                    "name": name,
                    "rx_bytes": counters["rx_bytes"],
                    "tx_bytes": counters["tx_bytes"],
                    "rx_bps": rx_bps,
                    "tx_bps": tx_bps,
                }
            )
        return rows

    def _store(self, sample: dict) -> None:
        limit = int(self.settings.get("hardware.history_limit"))
        payload = json.dumps(sample, separators=(",", ":"))
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO hardware_samples (sampled_at, payload) VALUES (?, ?)",
                (sample["sampled_at"], payload),
            )
            stored = self._sample_rows + 1
            if stored > limit:
                self.db.execute(
                    "DELETE FROM hardware_samples WHERE id IN ("
                    "SELECT id FROM hardware_samples ORDER BY id ASC LIMIT ?)",
                    (stored - limit,),
                )
                stored = limit
            self._sample_rows = stored

    def _warn_temperature(self, temperatures: list[dict]) -> None:
        threshold = float(self.settings.get("hardware.temp_warning_c"))
        hot = [item for item in temperatures if item["celsius"] >= threshold]
        if not hot:
            return
        summary = ", ".join(f"{item['label']} {item['celsius']}C" for item in hot[:4])
        self.notifications.create(
            level="WARNING",
            module_id="hardware",
            title="Temperature warning",
            body=summary,
            link="/hardware",
            dedupe_key="hardware.temperature.warning",
            dedupe_window_seconds=1800,
        )
        self.bus.publish(
            Event(
                name="hardware.temperature.warning",
                source="hardware",
                payload={"sensors": hot[:8]},
                persist=True,
            )
        )
