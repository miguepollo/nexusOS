from __future__ import annotations

import json
import os
import signal
import subprocess
import tarfile
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.clock import iso
from app.core.config import Config
from app.core.db import Database, as_dict
from app.core.errors import ApiError
from app.core.events import Event, EventBus
from app.core.hub import ChannelHub
from app.core.records import AuditLog, ConfirmationService, NotificationService
from app.core.settings import SettingsStore
from app.modules.game.validate import inspect_java, jar_path, validate_args, validate_directory, validate_jar_name


class GameManager:
    def __init__(
        self,
        db: Database,
        config: Config,
        settings: SettingsStore,
        bus: EventBus,
        hub: ChannelHub,
        notifications: NotificationService,
        audit: AuditLog,
        confirmations: ConfirmationService,
    ) -> None:
        self.db = db
        self.config = config
        self.settings = settings
        self.bus = bus
        self.hub = hub
        self.notifications = notifications
        self.audit = audit
        self.confirmations = confirmations
        self._lock = threading.Lock()
        self._procs: dict[str, subprocess.Popen[str]] = {}
        self._buffers: dict[str, deque] = {}
        self._seq: dict[str, int] = {}

    def list_servers(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM game_servers ORDER BY created_at")
        return [self.describe(as_dict(row) or {}) for row in rows]

    def create(self, fields: dict) -> dict:
        record = self._clean(fields)
        now = iso()
        server_id = str(uuid4())
        self.db.execute(
            "INSERT INTO game_servers (id, name, working_directory, jar_filename, java_executable, "
            "jvm_args, server_args, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                server_id,
                record["name"],
                record["working_directory"],
                record["jar_filename"],
                record["java_executable"],
                json.dumps(record["jvm_args"]),
                json.dumps(record["server_args"]),
                now,
                now,
            ),
        )
        return self.describe(self._row(server_id))

    def update(self, server_id: str, fields: dict) -> dict:
        current = self._row(server_id)
        if self._live_pid(current) is not None:
            raise ApiError(409, "running", "Stop the server before changing its profile.")
        merged = {
            "name": fields.get("name", current["name"]),
            "working_directory": fields.get("working_directory", current["working_directory"]),
            "jar_filename": fields.get("jar_filename", current["jar_filename"]),
            "java_executable": fields.get("java_executable", current["java_executable"]),
            "jvm_args": fields.get("jvm_args", current["jvm_args"]),
            "server_args": fields.get("server_args", current["server_args"]),
        }
        record = self._clean(merged)
        self.db.execute(
            "UPDATE game_servers SET name = ?, working_directory = ?, jar_filename = ?, java_executable = ?, "
            "jvm_args = ?, server_args = ?, updated_at = ? WHERE id = ?",
            (
                record["name"],
                record["working_directory"],
                record["jar_filename"],
                record["java_executable"],
                json.dumps(record["jvm_args"]),
                json.dumps(record["server_args"]),
                iso(),
                server_id,
            ),
        )
        return self.describe(self._row(server_id))

    def delete(self, server_id: str, actor: str, confirmation_id: str) -> None:
        server = self._row(server_id)
        if self._live_pid(server) is not None:
            raise ApiError(409, "running", "Stop the server before deleting its profile.")
        self.confirmations.consume(confirmation_id, "game.server.delete", server_id, actor)
        self.db.execute("DELETE FROM game_servers WHERE id = ?", (server_id,))
        self.audit.record(actor, "game.server.delete", server_id, "ok", confirmation_id=confirmation_id)
        self._pid_path(server_id).unlink(missing_ok=True)

    def start(self, server_id: str, actor: str, confirmation_id: str) -> dict:
        self._refuse_root()
        server = self._row(server_id)
        directory, java, jar, jvm_args, server_args = self._ready(server)
        if self._live_pid(server) is not None:
            raise ApiError(409, "already_running", "This server is already running.")
        if self._running_count() >= int(self.settings.get("game.max_running")):
            raise ApiError(409, "limit", "The running server limit has been reached.")
        self.confirmations.consume(confirmation_id, "game.server.start", server_id, actor)
        argv = [java, *jvm_args, "-jar", str(jar), *server_args]
        try:
            proc = subprocess.Popen(
                argv,
                cwd=directory,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            self.audit.record(actor, "game.server.start", server_id, "error", confirmation_id=confirmation_id)
            raise ApiError(400, "start_failed", f"Could not start the server: {exc.__class__.__name__}.") from exc
        with self._lock:
            self._procs[server_id] = proc
            self._buffers[server_id] = deque(maxlen=1000)
            self._seq[server_id] = 0
        self._write_pid(server_id, proc.pid, jar)
        threading.Thread(target=self._read_output, args=(server_id, proc), daemon=True).start()
        self.audit.record(actor, "game.server.start", server_id, "ok", confirmation_id=confirmation_id)
        self.bus.publish(Event(name="game.server.started", source="game", payload={"id": server_id}, persist=True))
        self.notifications.create(
            level="INFO",
            module_id="game",
            title=f"{server['name']} started",
            body="The Minecraft server process is running.",
            link="/game",
        )
        return self.describe(self._row(server_id))

    def stop(self, server_id: str, actor: str, confirmation_id: str) -> dict:
        server = self._row(server_id)
        directory = validate_directory(server["working_directory"], self.config.data_dir)
        jar = jar_path(directory, server["jar_filename"])
        pid = self._live_pid(server)
        if pid is None:
            raise ApiError(409, "not_running", "NEXUS does not have a running process for this server.")
        self.confirmations.consume(confirmation_id, "game.server.stop", server_id, actor)
        self._signal(pid, jar, signal.SIGTERM)
        for _ in range(20):
            if not _alive(pid) or not _owned(pid, jar):
                break
            time.sleep(0.25)
        if _alive(pid) and _owned(pid, jar):
            self._signal(pid, jar, signal.SIGKILL)
        self._finish(server_id)
        self.audit.record(actor, "game.server.stop", server_id, "ok", confirmation_id=confirmation_id)
        self.bus.publish(Event(name="game.server.stopped", source="game", payload={"id": server_id}, persist=True))
        self.notifications.create(
            level="INFO",
            module_id="game",
            title=f"{server['name']} stopped",
            body="The server process was stopped.",
            link="/game",
        )
        return self.describe(self._row(server_id))

    def command(self, server_id: str, actor: str, command: str) -> dict:
        if "\n" in command or "\r" in command or "\x00" in command or not command.strip():
            raise ApiError(400, "invalid_command", "Send one non-empty console line.")
        if len(command) > 500:
            raise ApiError(400, "invalid_command", "Console lines are limited to 500 characters.")
        server = self._row(server_id)
        proc = self._procs.get(server_id)
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise ApiError(409, "console_unavailable", "Console input is available for a server started in this session.")
        directory = validate_directory(server["working_directory"], self.config.data_dir)
        jar = jar_path(directory, server["jar_filename"])
        if not _owned(proc.pid, jar):
            raise ApiError(403, "not_owned", "Refusing to write to a process that is not the configured server.")
        try:
            proc.stdin.write(command + "\n")
            proc.stdin.flush()
        except OSError as exc:
            raise ApiError(409, "console_unavailable", "The server is not accepting console input.") from exc
        self.audit.record(actor, "game.server.command", server_id, "ok", details={"command": command[:200]})
        return {"sent": True}

    def backup(self, server_id: str, actor: str, confirmation_id: str) -> dict:
        server = self._row(server_id)
        directory = validate_directory(server["working_directory"], self.config.data_dir)
        self.confirmations.consume(confirmation_id, "game.server.backup", server_id, actor)
        destination_dir = self.config.data_dir / "backups" / server_id
        destination_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = destination_dir / f"{stamp}.tar.gz"
        _archive(directory, destination)
        backup_id = str(uuid4())
        created = iso()
        size = destination.stat().st_size
        self.db.execute(
            "INSERT INTO game_backups (id, server_id, server_name, path, size_bytes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (backup_id, server_id, server["name"], str(destination), size, created),
        )
        self.audit.record(actor, "game.server.backup", server_id, "ok", confirmation_id=confirmation_id)
        return {
            "id": backup_id,
            "server_id": server_id,
            "path": str(destination),
            "size_bytes": size,
            "created_at": created,
        }

    def list_backups(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM game_backups ORDER BY created_at DESC LIMIT 100")
        return [as_dict(row) or {} for row in rows]

    def console(self, server_id: str) -> dict:
        self._row(server_id)
        with self._lock:
            lines = list(self._buffers.get(server_id, ()))
        return {"lines": lines, "attached": server_id in self._procs}

    def shutdown(self) -> None:
        for server_id, proc in list(self._procs.items()):
            if proc.poll() is not None:
                continue
            server = as_dict(self.db.query_one("SELECT * FROM game_servers WHERE id = ?", (server_id,)))
            if server is None:
                continue
            try:
                directory = validate_directory(server["working_directory"], self.config.data_dir)
                jar = jar_path(directory, server["jar_filename"])
                self._signal(proc.pid, jar, signal.SIGTERM)
            except (ApiError, ProcessLookupError, PermissionError):
                continue
        for proc in list(self._procs.values()):
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                continue

    def describe(self, server: dict) -> dict:
        item = dict(server)
        item["jvm_args"] = _json_list(item.get("jvm_args"))
        item["server_args"] = _json_list(item.get("server_args"))
        java = inspect_java(item["java_executable"])
        issues = []
        directory = None
        try:
            directory = validate_directory(item["working_directory"], self.config.data_dir)
        except ApiError as exc:
            issues.append(exc.message)
        jar_present = False
        if directory is not None:
            jar = directory / item["jar_filename"]
            jar_present = jar.is_file()
            if not jar_present:
                issues.append("JAR file was not found in the server directory.")
        if not java["ok"]:
            issues.append(java["reason"])
        pid = self._live_pid(item)
        metrics = _metrics(pid) if pid is not None else None
        item.update(
            {
                "java": java,
                "jar_present": jar_present,
                "issues": issues,
                "running": pid is not None,
                "pid": pid,
                "console_attached": item["id"] in self._procs and pid is not None,
                "uptime_seconds": None if metrics is None else metrics["uptime_seconds"],
                "rss_kb": None if metrics is None else metrics["rss_kb"],
            }
        )
        return item

    def _ready(self, server: dict) -> tuple[Path, str, Path, list[str], list[str]]:
        directory = validate_directory(server["working_directory"], self.config.data_dir)
        java = inspect_java(server["java_executable"])
        if not java["ok"]:
            raise ApiError(400, "java_unavailable", java["reason"])
        jar = jar_path(directory, server["jar_filename"])
        if not jar.is_file():
            raise ApiError(400, "jar_missing", "JAR file was not found in the server directory.")
        return directory, java["path"], jar, server["jvm_args"], server["server_args"]

    def _clean(self, fields: dict) -> dict:
        name = str(fields.get("name", "")).strip()
        if not 1 <= len(name) <= 80:
            raise ApiError(400, "invalid_name", "Server name must be 1-80 characters.")
        directory = validate_directory(str(fields.get("working_directory", "")), self.config.data_dir)
        jar_name = validate_jar_name(str(fields.get("jar_filename", "")))
        java_executable = str(fields.get("java_executable", "")).strip()
        if not java_executable or len(java_executable) > 300:
            raise ApiError(400, "invalid_java", "Set a Java executable path.")
        jvm_args, server_args = validate_args(fields.get("jvm_args", []), fields.get("server_args", ["nogui"]))
        return {
            "name": name,
            "working_directory": str(directory),
            "jar_filename": jar_name,
            "java_executable": java_executable,
            "jvm_args": jvm_args,
            "server_args": server_args or ["nogui"],
        }

    def _row(self, server_id: str) -> dict:
        row = as_dict(self.db.query_one("SELECT * FROM game_servers WHERE id = ?", (server_id,)))
        if row is None:
            raise ApiError(404, "not_found", "Server profile not found.")
        row["jvm_args"] = _json_list(row["jvm_args"])
        row["server_args"] = _json_list(row["server_args"])
        return row

    def _live_pid(self, server: dict) -> int | None:
        proc = self._procs.get(server["id"])
        directory = None
        try:
            directory = validate_directory(server["working_directory"], self.config.data_dir)
            jar = jar_path(directory, server["jar_filename"])
        except ApiError:
            return None
        if proc is not None and proc.poll() is None:
            return proc.pid
        payload = self._read_pid(server["id"])
        if payload is None:
            return None
        pid = int(payload["pid"])
        if _alive(pid) and _owned(pid, jar):
            return pid
        if not _alive(pid):
            self._pid_path(server["id"]).unlink(missing_ok=True)
        return None

    def _running_count(self) -> int:
        count = 0
        for row in self.db.query("SELECT * FROM game_servers"):
            if self._live_pid(as_dict(row) or {}) is not None:
                count += 1
        return count

    def _read_output(self, server_id: str, proc: subprocess.Popen[str]) -> None:
        stream = proc.stdout
        if stream is None:
            return
        for line in stream:
            item = self._append(server_id, line.rstrip("\n")[:2000])
            self.hub.publish(f"game:{server_id}", {"type": "console", **item})
        code = proc.wait()
        self.hub.publish(f"game:{server_id}", {"type": "exit", "code": code})
        self._finish(server_id)

    def _append(self, server_id: str, line: str) -> dict:
        with self._lock:
            buffer = self._buffers.setdefault(server_id, deque(maxlen=1000))
            self._seq[server_id] = self._seq.get(server_id, 0) + 1
            item = {"seq": self._seq[server_id], "line": line}
            buffer.append(item)
            return item

    def _finish(self, server_id: str) -> None:
        with self._lock:
            self._procs.pop(server_id, None)
        self._pid_path(server_id).unlink(missing_ok=True)

    def _signal(self, pid: int, jar: Path, sig: int) -> None:
        if not _owned(pid, jar):
            raise ApiError(403, "not_owned", "Refusing to signal a process that is not the configured server.")
        try:
            pgid = os.getpgid(pid)
        except ProcessLookupError as exc:
            raise ApiError(409, "not_running", "The server process is not running.") from exc
        if pgid == pid:
            os.killpg(pgid, sig)
            return
        os.kill(pid, sig)

    def _pid_path(self, server_id: str) -> Path:
        directory = self.config.data_dir / "run"
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{server_id}.json"

    def _write_pid(self, server_id: str, pid: int, jar: Path) -> None:
        self._pid_path(server_id).write_text(
            json.dumps({"pid": pid, "jar": str(jar)}),
            encoding="utf-8",
        )

    def _read_pid(self, server_id: str) -> dict | None:
        path = self._pid_path(server_id)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or "pid" not in data:
            return None
        return data

    def _refuse_root(self) -> None:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            raise ApiError(403, "root_forbidden", "Refusing to start a server process as root.")


def _archive(root: Path, destination: Path) -> None:
    with tarfile.open(destination, "w:gz") as archive:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            kept = []
            for name in dirnames:
                path = Path(dirpath) / name
                if not path.is_symlink():
                    kept.append(name)
            dirnames[:] = kept
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    path.resolve().relative_to(root)
                except ValueError:
                    continue
                archive.add(path, arcname=str(path.relative_to(root)), recursive=False)


def _owned(pid: int, jar: Path) -> bool:
    text = _cmdline(pid)
    return bool(text) and str(jar) in text and " -jar " in f" {text} "


def _cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\0", b" ").decode("utf-8", "replace")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _metrics(pid: int) -> dict | None:
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        uptime = float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
    except (OSError, IndexError, ValueError):
        return None
    rest = text.rsplit(")", 1)[-1].split()
    if len(rest) < 22:
        return None
    start_ticks = int(rest[19])
    rss_pages = int(rest[21])
    ticks = os.sysconf("SC_CLK_TCK")
    page = os.sysconf("SC_PAGE_SIZE")
    return {
        "uptime_seconds": max(0, int(uptime - (start_ticks / ticks))),
        "rss_kb": rss_pages * page // 1024,
    }


def _json_list(value: object) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            loaded = json.loads(value)
        except json.JSONDecodeError:
            return []
        return loaded if isinstance(loaded, list) else []
    return []
