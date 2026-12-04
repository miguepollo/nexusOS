from __future__ import annotations

import json
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from app.core.errors import ApiError

DISCOVER_PORTS_LIMIT = 3
CONNECT_TIMEOUT = 0.4
_IFACE_TTL = 5.0
_IFACE_LOCK = threading.Lock()
_IFACE_CACHE: tuple[float, dict] | None = None


def _run_ip(args: list[str]) -> list | None:
    try:
        completed = subprocess.run(
            ["ip", "-json", *args],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    try:
        data = json.loads(completed.stdout or "[]")
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, list) else None


def _hex_ip(value: str) -> str | None:
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        return None
    if len(raw) != 4:
        return None
    return ".".join(str(byte) for byte in raw[::-1])


def gateway_from_proc(proc: Path) -> dict | None:
    text = None
    try:
        text = (proc / "net" / "route").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 3:
            continue
        iface, destination, gateway = parts[0], parts[1], parts[2]
        if destination == "00000000" and gateway != "00000000":
            address = _hex_ip(gateway)
            if address:
                return {"gateway": address, "device": iface}
    return None


def interfaces(proc: Path | None = None) -> dict:
    global _IFACE_CACHE
    if proc is None:
        now = time.monotonic()
        with _IFACE_LOCK:
            if _IFACE_CACHE is not None and now - _IFACE_CACHE[0] < _IFACE_TTL:
                return _IFACE_CACHE[1]
    data = _read_interfaces(proc)
    if proc is None:
        with _IFACE_LOCK:
            _IFACE_CACHE = (time.monotonic(), data)
    return data


def _read_interfaces(proc: Path | None = None) -> dict:
    proc_root = proc or Path("/proc")
    data = _run_ip(["addr"])
    routes = _run_ip(["route"])
    if data is None:
        return {
            "available": False,
            "reason": "iproute2 did not return interface data.",
            "interfaces": [],
            "gateway": gateway_from_proc(proc_root),
        }
    items = []
    for item in data:
        addresses = []
        for addr in item.get("addr_info") or []:
            addresses.append(
                {
                    "family": addr.get("family"),
                    "address": addr.get("local"),
                    "prefixlen": addr.get("prefixlen"),
                }
            )
        items.append(
            {
                "name": item.get("ifname"),
                "mac": item.get("address"),
                "operstate": item.get("operstate"),
                "addresses": addresses,
            }
        )
    gateway = None
    for route in routes or []:
        if route.get("dst") in {"default", "0.0.0.0/0"}:
            gateway = {"gateway": route.get("gateway"), "device": route.get("dev")}
            break
    if gateway is None:
        gateway = gateway_from_proc(proc_root)
    return {"available": True, "reason": "", "interfaces": items, "gateway": gateway}


def neighbors() -> dict[str, dict]:
    data = _run_ip(["neigh"])
    found: dict[str, dict] = {}
    if data is None:
        return found
    for item in data:
        address = item.get("dst")
        if address:
            found[address] = {"mac": item.get("lladdr"), "device": item.get("dev")}
    return found


def tcp_check(host: str, port: int, timeout: float) -> dict:
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = (time.perf_counter() - started) * 1000
            return {"reachable": True, "latency_ms": round(elapsed, 1), "error": ""}
    except OSError as exc:
        return {"reachable": False, "latency_ms": None, "error": exc.__class__.__name__}


def discover(network, ports: list[int]) -> dict:
    if network.num_addresses == 1:
        hosts = [str(network.network_address)]
    else:
        hosts = [str(host) for host in network.hosts()]

    def probe(host: str) -> tuple[str, list[int]]:
        open_ports = [port for port in ports if tcp_check(host, port, CONNECT_TIMEOUT)["reachable"]]
        return host, open_ports

    opened = []
    workers = min(32, max(len(hosts), 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(probe, host) for host in hosts]
        for future in as_completed(futures):
            host, open_ports = future.result()
            if open_ports:
                opened.append({"address": host, "ports": open_ports})
    opened.sort(key=lambda item: item["address"])
    return {"checked": len(hosts), "open": opened}


class NetworkLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._diagnose: list[float] = []
        self._connectivity: list[float] = []
        self._discovering = False
        self._last_discover = 0.0

    def allow_diagnose(self) -> None:
        self._allow(self._diagnose, 30, 60, "Too many diagnostics. Wait a moment and try again.")

    def allow_connectivity(self) -> None:
        self._allow(self._connectivity, 10, 60, "Too many connectivity checks. Wait a moment and try again.")

    def start_discover(self) -> None:
        with self._lock:
            now = time.monotonic()
            if self._discovering:
                raise ApiError(429, "busy", "A discovery is already running.")
            if now - self._last_discover < 10:
                raise ApiError(429, "rate_limited", "Wait a few seconds before scanning again.")
            self._discovering = True
            self._last_discover = now

    def finish_discover(self) -> None:
        with self._lock:
            self._discovering = False

    def _allow(self, bucket: list[float], limit: int, window: float, message: str) -> None:
        now = time.monotonic()
        with self._lock:
            bucket[:] = [stamp for stamp in bucket if now - stamp < window]
            if len(bucket) >= limit:
                raise ApiError(429, "rate_limited", message)
            bucket.append(now)


def validate_ports(ports: list[int]) -> list[int]:
    if not isinstance(ports, list) or not 1 <= len(ports) <= DISCOVER_PORTS_LIMIT:
        raise ApiError(400, "invalid_ports", "Choose 1 to 3 TCP ports.")
    cleaned = []
    for port in ports:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ApiError(400, "invalid_ports", "Ports must be integers from 1 to 65535.")
        cleaned.append(port)
    return list(dict.fromkeys(cleaned))
