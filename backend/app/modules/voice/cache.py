from __future__ import annotations

import copy
import shutil
import threading
import time
from pathlib import Path

from app.core.settings import SettingsStore
from app.modules.voice.tools import apps, display, minecraft, power, runner, windows

CACHE_SECONDS = 30
BINARY_NAMES = ("hyprctl", "wpctl", "pactl", "powerprofilesctl", "brightnessctl", "xdg-open")


class CapabilityCache:
    """Plain data read by the planner. A cache hit is never permission to run."""

    def __init__(
        self,
        settings: SettingsStore,
        *,
        game: object | None = None,
        ai: object | None = None,
        home: Path | None = None,
    ) -> None:
        self.settings = settings
        self.game = game
        self.ai = ai
        self.home = home or Path.home()
        self._lock = threading.RLock()
        self._data: dict[str, object] = {}
        self._updated_at = 0.0
        self._windows_probed = False
        self._brightness_write: bool | None = None
        self._brightness_failed_at = 0.0

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def age(self) -> float:
        with self._lock:
            if not self._updated_at:
                return float("inf")
            return max(0.0, time.monotonic() - self._updated_at)

    def refresh(self) -> dict:
        binaries = {name: bool(shutil.which(name)) for name in BINARY_NAMES}
        app_entries = apps.scan_desktop_dirs(apps.default_desktop_dirs(self.home))

        power_data: dict = {}
        if binaries.get("powerprofilesctl"):
            power_data = self._run_power()

        profiles_directory = minecraft.profiles_dir(self.home)
        profile_names = minecraft.list_profiles(profiles_directory)

        audio_data = {"sink": self._default_sink(binaries)}

        brightness = self._brightness(binaries)

        directories = self._directories()
        launcher_commands = self.settings.get("voice.launcher_commands")
        if not isinstance(launcher_commands, dict):
            launcher_commands = {}

        servers = []
        if self.game is not None:
            try:
                servers = [
                    {"id": item.get("id"), "name": item.get("name"), "running": bool(item.get("running"))}
                    for item in self.game.list_servers()
                ]
            except Exception:
                servers = []

        profiles = []
        if self.ai is not None:
            try:
                profiles = [
                    {"id": item.get("id"), "name": item.get("name"), "model": item.get("model")}
                    for item in self.ai.list_profiles()
                ]
            except Exception:
                profiles = []

        refreshed = {
            "apps": app_entries,
            "windows": None if not self._windows_probed else self.snapshot().get("windows") or {},
            "power": power_data,
            "audio": audio_data,
            "brightness": brightness,
            "minecraft": {
                "modrinth_app": "modrinth-app" in app_entries,
                "profiles_dir": str(profiles_directory) if profiles_directory.is_dir() else None,
                "profiles": profile_names,
            },
            "servers": servers,
            "ai_profiles": profiles,
            "directories": directories,
            "launcher_commands": launcher_commands,
            "binaries": binaries,
        }
        with self._lock:
            self._data = refreshed
            self._updated_at = time.monotonic()
            return copy.deepcopy(self._data)

    def refresh_windows(self) -> dict:
        binaries = shutil.which("hyprctl")
        entries: dict[str, dict] = {}
        if binaries:
            try:
                code, out, _err = runner.run_argv(["hyprctl", "clients", "-j"], 1.0)
                if code == 0 and out.strip():
                    import json

                    entries = {
                        item["address"]: item
                        for item in windows.parse_clients(json.loads(out))
                    }
            except (OSError, ValueError):
                entries = {}
        with self._lock:
            self._windows_probed = True
            self._data["windows"] = entries
            return copy.deepcopy(entries)

    def mark_brightness_write(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._brightness_write = True
                self._brightness_failed_at = 0.0
                brightness = dict(self._data.get("brightness") or {})
                brightness["write"] = True
                self._data["brightness"] = brightness
                return
            self._brightness_write = False
            self._brightness_failed_at = time.monotonic()
            brightness = dict(self._data.get("brightness") or {})
            brightness["write"] = False
            self._data["brightness"] = brightness

    def _run_power(self) -> dict:
        try:
            code, out, _err = runner.run_argv(["powerprofilesctl", "list"], 1.0)
        except (OSError, ValueError, PermissionError):
            return {}
        if code != 0:
            return {}
        return power.parse_powerprofiles(out)

    def _default_sink(self, binaries: dict) -> str:
        if binaries.get("wpctl"):
            try:
                code, out, _err = runner.run_argv(["wpctl", "status"], 1.0)
                if code == 0:
                    inside = False
                    for line in out.splitlines():
                        stripped = line.strip()
                        if stripped.startswith("Sinks:"):
                            inside = True
                            continue
                        if inside and stripped.endswith(":"):
                            break
                        if inside and "*" in line:
                            name = stripped.lstrip("*").strip()
                            return name[:120]
            except (OSError, ValueError, PermissionError):
                pass
        if binaries.get("pactl"):
            try:
                code, out, _err = runner.run_argv(["pactl", "info"], 1.0)
                if code == 0:
                    for line in out.splitlines():
                        if line.lower().startswith("default sink:"):
                            return line.split(":", 1)[1].strip()[:120]
            except (OSError, ValueError, PermissionError):
                pass
        return ""

    def _brightness(self, binaries: dict) -> dict:
        device = display.DEFAULT_DEVICE
        sysfs = Path("/sys/class/backlight") / device
        if not sysfs.is_dir():
            device = ""
        write = self._brightness_write
        if write is False and time.monotonic() - self._brightness_failed_at > 600:
            write = None
        return {"device": device, "write": write, "available": bool(binaries.get("brightnessctl"))}

    def _directories(self) -> dict:
        configured = self.settings.get("voice.allowed_directories")
        if not isinstance(configured, list):
            return {}
        root = self.home.resolve()
        entries: dict[str, dict] = {}
        for item in configured:
            if not isinstance(item, dict):
                continue
            directory_id = str(item.get("id") or "")
            path = str(item.get("path") or "")
            try:
                resolved = Path(path).expanduser().resolve(strict=True)
                resolved.relative_to(root)
                exists = resolved.is_dir()
            except (OSError, ValueError):
                exists = False
                resolved = Path(path)
            entries[directory_id] = {
                "id": directory_id,
                "path": str(resolved),
                "exists": exists,
            }
        return entries
