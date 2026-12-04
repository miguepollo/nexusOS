from __future__ import annotations

import heapq
import json
import os
import platform
import re
import subprocess
from pathlib import Path

DIAGNOSTICS = {
    "uname": {"title": "Kernel and architecture", "argv": ["uname", "-a"], "display": "uname -a"},
    "os-release": {
        "title": "Distribution release",
        "argv": ["cat", "/etc/os-release"],
        "display": "cat /etc/os-release",
    },
    "uptime": {"title": "Uptime", "argv": ["uptime"], "display": "uptime"},
    "ip-brief": {"title": "Interface addresses", "argv": ["ip", "-br", "addr"], "display": "ip -br addr"},
}


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def read_os_release() -> dict[str, str]:
    text = _read(Path("/etc/os-release"))
    data: dict[str, str] = {}
    if text is None:
        return data
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key] = value.strip().strip('"')
    return data


def overview() -> dict:
    release = read_os_release()
    uname = os.uname()
    uptime_text = _read(Path("/proc/uptime"))
    uptime_seconds = None
    if uptime_text:
        try:
            uptime_seconds = int(float(uptime_text.split()[0]))
        except (IndexError, ValueError):
            uptime_seconds = None
    return {
        "distro": release.get("PRETTY_NAME") or release.get("NAME"),
        "distro_id": release.get("ID"),
        "kernel": uname.release,
        "architecture": uname.machine,
        "hostname": uname.nodename,
        "uptime_seconds": uptime_seconds,
        "cpu_cores": os.cpu_count(),
        "python": platform.python_version(),
    }


def _page_size() -> int:
    try:
        return int(os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, OSError, ValueError):
        return 4096


_PAGE_SIZE = _page_size()


def processes(limit: int = 15) -> dict:
    """Top processes by resident memory. Reads statm instead of the full status file."""
    heap: list[tuple[int, int, str]] = []
    count = 0
    try:
        entries = os.scandir("/proc")
    except OSError as exc:
        return {"available": False, "reason": str(exc), "count": 0, "top": []}
    with entries:
        for entry in entries:
            name = entry.name
            if not name.isdigit():
                continue
            try:
                with open(entry.path + "/statm", encoding="utf-8", errors="replace") as handle:
                    rss_pages = int(handle.readline().split()[1])
                with open(entry.path + "/comm", encoding="utf-8", errors="replace") as handle:
                    comm = handle.readline().strip()
            except (OSError, IndexError, ValueError):
                continue
            count += 1
            rss_kb = rss_pages * _PAGE_SIZE // 1024
            pid = int(name)
            if len(heap) < limit:
                heapq.heappush(heap, (rss_kb, pid, comm))
            elif rss_kb > heap[0][0]:
                heapq.heapreplace(heap, (rss_kb, pid, comm))
    top = [
        {"pid": pid, "name": comm, "rss_kb": rss_kb}
        for rss_kb, pid, comm in sorted(heap, reverse=True)
    ]
    return {"available": True, "reason": "", "count": count, "top": top}


def _unescape_unit(value: str) -> str:
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda match: chr(int(match.group(1), 16)), value)


def _parse_units(payload: object) -> list[dict]:
    data = payload
    if isinstance(data, dict):
        data = data.get("units") or data.get("") or []
    if not isinstance(data, list):
        return []
    units = []
    for item in data:
        if not isinstance(item, dict):
            continue
        units.append(
            {
                "unit": _unescape_unit(str(item.get("unit") or item.get("id") or "")),
                "load": item.get("load") or "",
                "active": item.get("active") or item.get("active_state") or "",
                "sub": item.get("sub") or item.get("sub_state") or "",
                "description": item.get("description") or "",
            }
        )
    return [unit for unit in units if unit["unit"]]


def _parse_unit_lines(text: str) -> list[dict]:
    units = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split(None, 4)
        if len(parts) < 4:
            continue
        units.append(
            {
                "unit": _unescape_unit(parts[0]),
                "load": parts[1],
                "active": parts[2],
                "sub": parts[3],
                "description": parts[4] if len(parts) > 4 else "",
            }
        )
    return units


def list_services(scope: str) -> dict:
    if scope not in {"user", "system"}:
        return {"available": False, "reason": "Scope must be user or system.", "scope": scope, "units": []}
    argv = ["systemctl", "list-units", "--type=service", "--all", "--no-pager", "--output=json"]
    if scope == "user":
        argv.insert(1, "--user")
    try:
        completed = subprocess.run(argv, capture_output=True, text=True, timeout=5, check=False)
    except FileNotFoundError:
        return {"available": False, "reason": "systemctl is not installed.", "scope": scope, "units": []}
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": "systemctl timed out.", "scope": scope, "units": []}
    if completed.returncode != 0:
        reason = (completed.stderr or completed.stdout or "systemctl failed").strip().splitlines()
        return {
            "available": False,
            "reason": reason[-1][:300] if reason else "systemctl failed.",
            "scope": scope,
            "units": [],
        }
    try:
        units = _parse_units(json.loads(completed.stdout or "[]"))
    except json.JSONDecodeError:
        units = _parse_unit_lines(completed.stdout)
    return {"available": True, "reason": "", "scope": scope, "units": units}


def read_logs(limit: int = 150) -> dict:
    try:
        completed = subprocess.run(
            ["journalctl", "--user", "-n", str(limit), "--no-pager", "-o", "short-iso"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except FileNotFoundError:
        return {"available": False, "reason": "journalctl is not installed.", "lines": []}
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": "journalctl timed out.", "lines": []}
    if completed.returncode != 0:
        reason = (completed.stderr or "journalctl failed").strip().splitlines()
        return {"available": False, "reason": reason[-1][:300] if reason else "journalctl failed.", "lines": []}
    lines = [line[:500] for line in completed.stdout.splitlines() if line.strip()]
    return {"available": True, "reason": "", "lines": lines[-limit:]}


def diagnostic_catalog() -> list[dict]:
    return [{"id": key, "title": value["title"], "command": value["display"]} for key, value in DIAGNOSTICS.items()]


def run_diagnostic(diagnostic_id: str) -> dict:
    item = DIAGNOSTICS.get(diagnostic_id)
    if item is None:
        return {"available": False, "reason": "Unknown diagnostic.", "id": diagnostic_id, "output": ""}
    try:
        completed = subprocess.run(
            item["argv"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except FileNotFoundError:
        return {"available": False, "reason": "Command not found.", "id": diagnostic_id, "output": ""}
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": "Command timed out.", "id": diagnostic_id, "output": ""}
    output = (completed.stdout or "") + (completed.stderr or "")
    return {
        "available": completed.returncode == 0,
        "reason": "" if completed.returncode == 0 else f"Exit {completed.returncode}",
        "id": diagnostic_id,
        "command": item["display"],
        "output": output[:8000],
    }
