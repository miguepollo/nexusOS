from __future__ import annotations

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


def processes(limit: int = 15) -> dict:
    rows = []
    proc = Path("/proc")
    try:
        entries = list(proc.iterdir())
    except OSError as exc:
        return {"available": False, "reason": str(exc), "count": 0, "top": []}
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            name = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            rss_kb = 0
            for line in (entry / "status").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("VmRSS:"):
                    rss_kb = int(line.split()[1])
                    break
        except (OSError, IndexError, ValueError):
            continue
        rows.append({"pid": int(entry.name), "name": name, "rss_kb": rss_kb})
    rows.sort(key=lambda item: item["rss_kb"], reverse=True)
    return {"available": True, "reason": "", "count": len(rows), "top": rows[:limit]}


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
