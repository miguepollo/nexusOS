from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from app.core.db import Database
from app.core.errors import ApiError
from app.core.netpolicy import assert_local_http_url, validate_allow_cidr, validate_target_host
from app.core.clock import iso

WIDGETS = {"health", "cpu", "memory", "disks", "battery", "notifications", "modules"}
SECRET_KEYS = {"security.nvd_api_key"}
TTS_VOICES = {"es_ES-davefx-medium", "es_ES-sharvard-medium"}
STT_MODELS = {"base", "small", "large-v3-turbo"}
VOICE_PROFILE_DEFAULTS = {
    "lightweight": {
        "voice.planner_model": "qwen3:1.7b",
        "voice.stt_model": "base",
        "voice.num_ctx": 2048,
    },
    "default": {
        "voice.planner_model": "qwen3:4b",
        "voice.stt_model": "small",
        "voice.num_ctx": 4096,
    },
    "quality": {
        "voice.planner_model": "qwen2.5:7b",
        "voice.stt_model": "large-v3-turbo",
        "voice.num_ctx": 4096,
    },
}

DEFAULTS: dict[str, object] = {
    "hardware.poll_interval_seconds": 3,
    "hardware.history_limit": 240,
    "hardware.temp_warning_c": 85,
    "network.allowed_cidrs": [],
    "network.targets": [],
    "ai.max_concurrent_tasks": 1,
    "ai.ollama_base_url": "",
    "ai.request_timeout_seconds": 180,
    "security.nvd_api_key": "",
    "dashboard.widgets": ["health", "cpu", "memory", "disks", "battery", "notifications", "modules"],
    "game.max_running": 1,
    "voice.enabled": False,
    "voice.activation": "ptt",
    "voice.model_profile": "default",
    "voice.planner_model": "qwen3:4b",
    "voice.planner_fallback_model": "qwen2.5:3b",
    "voice.stt_model": "small",
    "voice.stt_device": "cpu",
    "voice.tts_voice": "es_ES-davefx-medium",
    "voice.endpoint_silence_ms": 450,
    "voice.conversation_timeout_seconds": 12,
    "voice.wake_threshold": 0.6,
    "voice.num_ctx": 4096,
    "voice.allowed_directories": [],
    "voice.launcher_commands": {},
}


def _copy_setting(value: object) -> object:
    if isinstance(value, list):
        return [_copy_setting(item) for item in value]
    if isinstance(value, dict):
        return {key: _copy_setting(item) for key, item in value.items()}
    return value


class SettingsStore:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.Lock()
        self._cache: dict[str, object] | None = None
        self._generation = 0

    def get(self, key: str) -> object:
        if key not in DEFAULTS:
            raise ApiError(404, "unknown_setting", "Unknown setting.")
        return _copy_setting(self._load_cache()[key])

    def _load_cache(self) -> dict[str, object]:
        loaded: dict[str, object] = dict(DEFAULTS)
        for _attempt in range(3):
            with self._lock:
                if self._cache is not None:
                    return self._cache
                generation = self._generation
            loaded = dict(DEFAULTS)
            for row in self.db.query("SELECT key, value FROM settings"):
                row_key = str(row["key"])
                if row_key in DEFAULTS:
                    loaded[row_key] = json.loads(row["value"])
            with self._lock:
                if self._cache is not None:
                    return self._cache
                if self._generation == generation:
                    self._cache = loaded
                    return loaded
        with self._lock:
            if self._cache is None:
                self._cache = loaded
            return self._cache

    def _remember(self, key: str, value: object) -> None:
        with self._lock:
            self._generation += 1
            if self._cache is not None:
                self._cache[key] = value

    def public_view(self) -> dict[str, object]:
        view: dict[str, object] = {}
        for key in DEFAULTS:
            value = self.get(key)
            if key in SECRET_KEYS:
                view[key] = {"configured": bool(value)}
            else:
                view[key] = value
        return view

    def set(self, key: str, value: object) -> object:
        if key not in DEFAULTS:
            raise ApiError(404, "unknown_setting", "Unknown setting.")
        cleaned = validate_setting(key, value)
        self._write(key, cleaned)
        self._remember(key, cleaned)
        if key == "voice.model_profile":
            for dependent, dependent_value in VOICE_PROFILE_DEFAULTS[str(cleaned)].items():
                self._write(dependent, dependent_value)
                self._remember(dependent, dependent_value)
        if key in SECRET_KEYS:
            return {"configured": bool(cleaned)}
        return cleaned

    def _write(self, key: str, value: object) -> None:
        self.db.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(value), iso()),
        )


def validate_setting(key: str, value: object) -> object:
    if key == "hardware.poll_interval_seconds":
        return _int(value, 2, 30, "Poll interval must be 2-30 seconds.")
    if key == "hardware.history_limit":
        return _int(value, 30, 1000, "History limit must be 30-1000 samples.")
    if key == "hardware.temp_warning_c":
        return _int(value, 40, 110, "Temperature warning must be 40-110 C.")
    if key == "ai.max_concurrent_tasks":
        return _int(value, 1, 2, "AI concurrency must be 1 or 2.")
    if key == "ai.request_timeout_seconds":
        return _int(value, 10, 300, "AI timeout must be 10-300 seconds.")
    if key == "game.max_running":
        return _int(value, 1, 2, "Running server limit must be 1 or 2.")
    if key == "security.nvd_api_key":
        if value is None:
            return ""
        if not isinstance(value, str) or len(value) > 200 or any(char in value for char in "\r\n"):
            raise ApiError(400, "invalid_setting", "API key must be a single line under 200 characters.")
        return value.strip()
    if key == "ai.ollama_base_url":
        if value in {"", None}:
            return ""
        if not isinstance(value, str):
            raise ApiError(400, "invalid_setting", "Ollama URL must be a string.")
        return assert_local_http_url(value)
    if key == "network.allowed_cidrs":
        if not isinstance(value, list) or len(value) > 16:
            raise ApiError(400, "invalid_setting", "Allowlist must be a list of at most 16 CIDR ranges.")
        return [validate_allow_cidr(str(item)) for item in value]
    if key == "network.targets":
        return _targets(value)
    if key == "dashboard.widgets":
        if not isinstance(value, list) or not value:
            raise ApiError(400, "invalid_setting", "Choose at least one dashboard widget.")
        if any(item not in WIDGETS for item in value):
            raise ApiError(400, "invalid_setting", "Unknown dashboard widget.")
        return list(dict.fromkeys(str(item) for item in value))
    if key == "voice.enabled":
        if not isinstance(value, bool):
            raise ApiError(400, "invalid_setting", "Voice enabled must be true or false.")
        return value
    if key == "voice.activation":
        if value not in {"ptt", "wake"}:
            raise ApiError(400, "invalid_setting", "Activation must be ptt or wake.")
        return value
    if key == "voice.model_profile":
        if value not in {"lightweight", "default", "quality"}:
            raise ApiError(400, "invalid_setting", "Model profile must be lightweight, default, or quality.")
        return value
    if key in {"voice.planner_model", "voice.planner_fallback_model"}:
        if not isinstance(value, str):
            raise ApiError(400, "invalid_setting", "Model name must be a string.")
        cleaned = value.strip()
        if not 1 <= len(cleaned) <= 120 or any(char.isspace() for char in cleaned):
            raise ApiError(400, "invalid_setting", "Model name must be 1-120 characters without spaces.")
        return cleaned
    if key == "voice.stt_model":
        if value not in STT_MODELS:
            raise ApiError(400, "invalid_setting", "STT model must be base, small, or large-v3-turbo.")
        return value
    if key == "voice.stt_device":
        if value not in {"cpu", "cuda"}:
            raise ApiError(400, "invalid_setting", "STT device must be cpu or cuda.")
        return value
    if key == "voice.tts_voice":
        if value not in TTS_VOICES:
            raise ApiError(400, "invalid_setting", "Unknown TTS voice.")
        return value
    if key == "voice.endpoint_silence_ms":
        return _int(value, 240, 700, "Endpoint silence must be 240-700 ms.")
    if key == "voice.conversation_timeout_seconds":
        return _int(value, 5, 60, "Conversation timeout must be 5-60 seconds.")
    if key == "voice.wake_threshold":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.2 <= float(value) <= 0.95:
            raise ApiError(400, "invalid_setting", "Wake threshold must be 0.2-0.95.")
        return float(value)
    if key == "voice.num_ctx":
        if value not in {1024, 2048, 4096}:
            raise ApiError(400, "invalid_setting", "Context size must be 1024, 2048, or 4096.")
        return value
    if key == "voice.allowed_directories":
        return _voice_directories(value)
    if key == "voice.launcher_commands":
        return _launcher_commands(value)
    raise ApiError(404, "unknown_setting", "Unknown setting.")


def _voice_directories(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 16:
        raise ApiError(400, "invalid_setting", "Save at most 16 allowed directories.")
    home = Path.home().resolve()
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            raise ApiError(400, "invalid_setting", "Each directory needs an id and a path.")
        directory_id = str(item.get("id", ""))
        if not re.fullmatch(r"[a-z0-9-]{1,32}", directory_id):
            raise ApiError(400, "invalid_setting", "Directory id must match [a-z0-9-].")
        raw_path = str(item.get("path", ""))
        if not raw_path:
            raise ApiError(400, "invalid_setting", "Directory path is required.")
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            raise ApiError(400, "invalid_setting", "Directory path must be absolute.")
        try:
            resolved = path.resolve(strict=True)
            resolved.relative_to(home)
        except (OSError, ValueError) as exc:
            raise ApiError(400, "invalid_setting", "Directory must exist inside the user home.") from exc
        if not resolved.is_dir():
            raise ApiError(400, "invalid_setting", "Directory path must be a directory.")
        cleaned.append({"id": directory_id, "path": str(resolved)})
    return cleaned


def _launcher_commands(value: object) -> dict:
    if not isinstance(value, dict) or len(value) > 8:
        raise ApiError(400, "invalid_setting", "Save at most 8 launcher commands.")
    cleaned = {}
    for key, raw in value.items():
        name = str(key)
        if not re.fullmatch(r"[a-z0-9-]{1,32}", name):
            raise ApiError(400, "invalid_setting", "Launcher name must match [a-z0-9-].")
        if not isinstance(raw, list) or not raw or len(raw) > 20:
            raise ApiError(400, "invalid_setting", "Each launcher command must be a non-empty list.")
        argv = []
        for part in raw:
            if not isinstance(part, str) or not part or len(part) > 240:
                raise ApiError(400, "invalid_setting", "Launcher parts must be short strings.")
            if any(char in part for char in ";&|`$><\n\r\x00"):
                raise ApiError(400, "invalid_setting", "Launcher commands cannot contain shell operators.")
            argv.append(part)
        if raw[0].rsplit("/", 1)[-1] in {"sudo", "pkexec", "doas", "su", "sh", "bash", "systemd-run"}:
            raise ApiError(400, "invalid_setting", "Launcher commands cannot use a privileged or shell binary.")
        cleaned[name] = argv
    return cleaned


def _int(value: object, low: int, high: int, message: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiError(400, "invalid_setting", message)
    return value


def _targets(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 20:
        raise ApiError(400, "invalid_setting", "Save at most 20 connectivity targets.")
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            raise ApiError(400, "invalid_setting", "Each target needs a host and port.")
        host = validate_target_host(str(item.get("host", "")))
        port = item.get("port")
        label = str(item.get("label", "")).strip()
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ApiError(400, "invalid_setting", "Target port must be 1-65535.")
        if len(label) > 60:
            raise ApiError(400, "invalid_setting", "Target label must be 60 characters or fewer.")
        cleaned.append({"host": host, "port": port, "label": label})
    return cleaned
