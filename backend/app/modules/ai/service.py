from __future__ import annotations

import json
import threading
import time
from uuid import uuid4

from app.core.clock import iso, utcnow
from app.core.config import Config
from app.core.db import Database, as_dict
from app.core.errors import ApiError
from app.core.events import Event, EventBus
from app.core.http import CancelToken, CancelledRequest
from app.core.hub import ChannelHub
from app.core.netpolicy import assert_local_http_url
from app.core.records import NotificationService
from app.core.settings import SettingsStore
from app.modules.ai import ollama

SAFE_TOOLS = (
    "clock.now",
    "hardware.summary",
    "system.overview",
    "notifications.unread",
)
TOOL_DESCRIPTIONS = {
    "clock.now": "Return the current UTC time.",
    "hardware.summary": "Return the latest local CPU, memory, disk, and temperature summary.",
    "system.overview": "Return distro, kernel, and uptime.",
    "notifications.unread": "Return unread notification titles.",
}


class AiService:
    def __init__(
        self,
        db: Database,
        settings: SettingsStore,
        bus: EventBus,
        hub: ChannelHub,
        notifications: NotificationService,
        config: Config,
    ) -> None:
        self.db = db
        self.settings = settings
        self.bus = bus
        self.hub = hub
        self.notifications = notifications
        self.config = config
        self._lock = threading.Lock()
        self._active = 0
        self._tokens: dict[str, CancelToken] = {}
        self._threads: list[threading.Thread] = []
        self._tags_lock = threading.Lock()
        self._tags_at = 0.0
        self._tags_timeout = 0.0
        self._tags_base = ""
        self._tags_status: dict | None = None
        self._tags_payload: dict | None = None

    def ensure_default_profile(self) -> None:
        row = self.db.query_one("SELECT COUNT(*) AS n FROM ai_profiles")
        if row and int(row["n"]) > 0:
            return
        now = iso()
        self.db.execute(
            "INSERT INTO ai_profiles (id, name, instructions, model, allowed_tools, created_at, updated_at) "
            "VALUES (?, ?, ?, '', ?, ?, ?)",
            (
                str(uuid4()),
                "Local assistant",
                "You are a concise local assistant. Answer from the conversation only. "
                "Do not claim that a tool ran unless the user ran it.",
                json.dumps(list(SAFE_TOOLS)),
                now,
                now,
            ),
        )

    def base_url(self) -> str:
        configured = str(self.settings.get("ai.ollama_base_url") or "")
        return assert_local_http_url(configured or self.config.ollama_base_url)

    def provider_status(self, timeout: float = 0.8) -> dict:
        status, _payload = self._load_tags(timeout)
        return status

    def _load_tags(self, timeout: float) -> tuple[dict, dict | None]:
        try:
            base = self.base_url()
        except ApiError:
            base = ""
        now = time.monotonic()
        with self._tags_lock:
            if (
                self._tags_status is not None
                and self._tags_base == base
                and now - self._tags_at < 3
                and self._tags_timeout >= timeout
            ):
                return self._tags_status, self._tags_payload
        status, payload = self._request_tags(timeout)
        with self._tags_lock:
            self._tags_status = status
            self._tags_payload = payload
            self._tags_base = base
            self._tags_timeout = timeout
            self._tags_at = time.monotonic()
            return status, payload

    def _request_tags(self, timeout: float) -> tuple[dict, dict | None]:
        try:
            base = self.base_url()
            status, payload = ollama.get_tags(base, timeout=timeout)
        except (ApiError, ConnectionError, OSError, TimeoutError) as exc:
            reason = getattr(exc, "reason", None)
            text = str(reason or exc)
            if "Connection refused" in text or "Errno 111" in text:
                text = "Ollama is not running."
            return {
                "id": "ollama",
                "available": False,
                "base_url": str(self.settings.get("ai.ollama_base_url") or self.config.ollama_base_url),
                "reason": text[:300],
            }, None
        if status != 200:
            return {"id": "ollama", "available": False, "base_url": base, "reason": f"Ollama returned HTTP {status}."}, None
        if not isinstance(payload, dict):
            payload = {}
        return {"id": "ollama", "available": True, "base_url": base, "reason": ""}, payload

    def models(self) -> dict:
        status, payload = self._load_tags(2)
        if not status["available"] or not isinstance(payload, dict):
            return {"available": False, "base_url": status["base_url"], "reason": status["reason"], "models": []}
        models = []
        for item in payload.get("models") or []:
            if not isinstance(item, dict):
                continue
            models.append(
                {
                    "name": item.get("name"),
                    "size": item.get("size"),
                    "modified_at": item.get("modified_at"),
                    "digest": item.get("digest"),
                }
            )
        return {"available": True, "base_url": status["base_url"], "reason": "", "models": models}

    def delete_model(self, name: str) -> str:
        cleaned = normalize_model_name(name)
        try:
            ollama.delete_model(self.base_url(), cleaned)
        except (ConnectionError, OSError, TimeoutError) as exc:
            status, code, message = _ollama_failure(exc)
            raise ApiError(status, code, message) from exc
        with self._tags_lock:
            self._tags_at = 0.0
        return cleaned

    def list_profiles(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM ai_profiles ORDER BY created_at")
        return [_profile(row) for row in rows]

    def create_profile(self, name: str, instructions: str, model: str, allowed_tools: list[str]) -> dict:
        _validate_text(name, 1, 80, "Profile name must be 1-80 characters.")
        _validate_text(instructions, 0, 8000, "Instructions must be 8000 characters or fewer.")
        _validate_text(model, 0, 120, "Model name must be 120 characters or fewer.")
        tools = _validate_tools(allowed_tools)
        now = iso()
        profile_id = str(uuid4())
        self.db.execute(
            "INSERT INTO ai_profiles (id, name, instructions, model, allowed_tools, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (profile_id, name, instructions, model, json.dumps(tools), now, now),
        )
        return self.get_profile(profile_id)

    def update_profile(self, profile_id: str, fields: dict) -> dict:
        current = self.get_profile(profile_id)
        name = fields.get("name", current["name"])
        instructions = fields.get("instructions", current["instructions"])
        model = fields.get("model", current["model"])
        allowed = fields.get("allowed_tools", current["allowed_tools"])
        _validate_text(name, 1, 80, "Profile name must be 1-80 characters.")
        _validate_text(instructions, 0, 8000, "Instructions must be 8000 characters or fewer.")
        _validate_text(model, 0, 120, "Model name must be 120 characters or fewer.")
        tools = _validate_tools(allowed)
        self.db.execute(
            "UPDATE ai_profiles SET name = ?, instructions = ?, model = ?, allowed_tools = ?, updated_at = ? "
            "WHERE id = ?",
            (name.strip(), instructions.strip(), model.strip(), json.dumps(tools), iso(), profile_id),
        )
        return self.get_profile(profile_id)

    def delete_profile(self, profile_id: str) -> None:
        self.get_profile(profile_id)
        self.db.execute("DELETE FROM ai_profiles WHERE id = ?", (profile_id,))

    def get_profile(self, profile_id: str) -> dict:
        row = self.db.query_one("SELECT * FROM ai_profiles WHERE id = ?", (profile_id,))
        if row is None:
            raise ApiError(404, "not_found", "Agent profile not found.")
        return _profile(row)

    def create_task(self, *, profile_id: str | None, model: str, prompt: str) -> dict:
        prompt = prompt.strip()
        if not prompt or len(prompt) > 16000:
            raise ApiError(400, "invalid_prompt", "Prompt must be 1-16000 characters.")
        profile = self.get_profile(profile_id) if profile_id else None
        chosen = (model or (profile["model"] if profile else "")).strip()
        if not chosen or len(chosen) > 120:
            raise ApiError(400, "model_required", "Select a model.")
        limit = int(self.settings.get("ai.max_concurrent_tasks"))
        with self._lock:
            if self._active >= limit:
                raise ApiError(429, "busy", "The AI concurrency limit has been reached.")
            self._active += 1
        task_id = str(uuid4())
        now = iso()
        self.db.execute(
            "INSERT INTO ai_tasks (id, profile_id, model, prompt, status, response, error, log, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'queued', '', NULL, ?, ?, ?)",
            (task_id, profile_id, chosen, prompt, "queued", now, now),
        )
        token = CancelToken()
        self._tokens[task_id] = token
        self._emit(task_id, "ai.task.started")
        thread = threading.Thread(
            target=self._execute,
            args=(task_id, profile, chosen, prompt, token),
            daemon=True,
        )
        with self._lock:
            self._threads.append(thread)
        thread.start()
        return self.get_task(task_id)

    def list_tasks(self, limit: int, offset: int) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM ai_tasks ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [_task(row) for row in rows]

    def get_task(self, task_id: str) -> dict:
        row = self.db.query_one("SELECT * FROM ai_tasks WHERE id = ?", (task_id,))
        if row is None:
            raise ApiError(404, "not_found", "Task not found.")
        return _task(row)

    def cancel(self, task_id: str) -> dict:
        task = self.get_task(task_id)
        if task["status"] in {"completed", "failed", "cancelled"}:
            return task
        token = self._tokens.get(task_id)
        if token is not None:
            token.cancel()
        self._update(task_id, status="cancelled", error="Cancelled.")
        self._emit(task_id, "ai.task.failed")
        return self.get_task(task_id)

    def shutdown(self) -> None:
        for token in list(self._tokens.values()):
            token.cancel()
        for thread in list(self._threads):
            thread.join(timeout=1)

    def run_tool(self, profile_id: str, name: str, hardware_summary, system_summary, unread) -> dict:
        if name not in SAFE_TOOLS:
            raise ApiError(
                403,
                "tool_forbidden",
                "That tool is not available. NEXUS does not provide a shell or arbitrary command tool.",
            )
        profile = self.get_profile(profile_id)
        if name not in profile["allowed_tools"]:
            raise ApiError(403, "tool_forbidden", "This profile is not allowed to run that tool.")
        if name == "clock.now":
            return {"utc": iso(utcnow())}
        if name == "hardware.summary":
            return hardware_summary()
        if name == "system.overview":
            return system_summary()
        if name == "notifications.unread":
            return unread()
        raise ApiError(403, "tool_forbidden", "That tool is not available.")

    def _execute(self, task_id: str, profile: dict | None, model: str, prompt: str, token: CancelToken) -> None:
        try:
            if not self._update(task_id, status="running", log_line="running"):
                return
            messages = []
            if profile and profile["instructions"]:
                messages.append({"role": "system", "content": profile["instructions"]})
            messages.append({"role": "user", "content": prompt})
            parts: list[str] = []
            last_write = 0.0

            def on_chunk(piece: str) -> None:
                nonlocal last_write
                parts.append(piece)
                now = time.monotonic()
                if now - last_write > 0.4:
                    last_write = now
                    self._update(task_id, response="".join(parts)[:200_000])

            try:
                ollama.stream_chat(
                    self.base_url(),
                    model,
                    messages,
                    float(self.settings.get("ai.request_timeout_seconds")),
                    token,
                    on_chunk,
                )
            except CancelledRequest:
                if self._update(task_id, status="cancelled", response="".join(parts)[:200_000], error="Cancelled."):
                    self._emit(task_id, "ai.task.failed")
                return
            if token.cancelled:
                if self._update(task_id, status="cancelled", response="".join(parts)[:200_000], error="Cancelled."):
                    self._emit(task_id, "ai.task.failed")
                return
            wrote = self._update(
                task_id,
                status="completed",
                response="".join(parts)[:200_000],
                log_line="completed",
            )
            if wrote:
                self._emit(task_id, "ai.task.completed")
            self.notifications.create(
                level="INFO",
                module_id="ai",
                title="AI task completed",
                body=f"{model} finished a task.",
                link="/ai",
                dedupe_key=None,
            )
        except Exception as exc:
            if token.cancelled:
                wrote = self._update(task_id, status="cancelled", error="Cancelled.", log_line="cancelled")
            else:
                wrote = self._update(task_id, status="failed", error=str(exc)[:500], log_line="failed")
            if wrote:
                self._emit(task_id, "ai.task.failed")
            self.notifications.create(
                level="WARNING",
                module_id="ai",
                title="AI task failed",
                body=str(exc)[:300] or "The model request failed.",
                link="/ai",
            )
        finally:
            with self._lock:
                self._active = max(0, self._active - 1)
            self._tokens.pop(task_id, None)

    def _update(
        self,
        task_id: str,
        *,
        status: str | None = None,
        response: str | None = None,
        error: str | None = None,
        log_line: str | None = None,
    ) -> bool:
        current = self.db.query_one("SELECT status, log FROM ai_tasks WHERE id = ?", (task_id,))
        if current is None or current["status"] in {"completed", "failed", "cancelled"}:
            return False
        assignments = ["updated_at = ?"]
        params: list[object] = [iso()]
        if status is not None:
            assignments.append("status = ?")
            params.append(status)
        if response is not None:
            assignments.append("response = ?")
            params.append(response)
        if error is not None:
            assignments.append("error = ?")
            params.append(error)
        if log_line is not None:
            assignments.append("log = ?")
            params.append((current["log"] + "\n" + log_line).strip())
        params.append(task_id)
        cursor = self.db.execute(
            f"UPDATE ai_tasks SET {', '.join(assignments)} WHERE id = ? AND status IN ('queued', 'running')",
            tuple(params),
        )
        return cursor.rowcount == 1

    def _emit(self, task_id: str, name: str) -> None:
        task = self.get_task(task_id)
        payload = {"id": task_id, "status": task["status"], "model": task["model"]}
        event = self.bus.publish(Event(name=name, source="ai", payload=payload, persist=True))
        self.hub.publish("agents", {"type": "task", "event": event.to_dict()})


def normalize_model_name(name: str) -> str:
    if not isinstance(name, str):
        raise ApiError(400, "invalid_model", "Model name is required.")
    cleaned = name.strip()
    if not cleaned:
        raise ApiError(400, "invalid_model", "Model name is required.")
    if len(cleaned) > 300:
        raise ApiError(400, "invalid_model", "Model name must be 300 characters or fewer.")
    if any(char.isspace() or ord(char) < 32 for char in cleaned):
        raise ApiError(400, "invalid_model", "Model name cannot contain spaces.")
    return cleaned


def _ollama_failure(exc: BaseException) -> tuple[int, str, str]:
    status = getattr(exc, "status", None)
    text = str(exc).strip()[:300]
    if status == 404:
        return 404, "not_found", text or "That model is not installed."
    if isinstance(status, int) and 400 <= status < 500:
        return status, "invalid_model", text or "Ollama rejected that model name."
    if isinstance(exc, TimeoutError) or "timed out" in text.lower():
        return 503, "ollama_unavailable", "Ollama did not respond in time."
    if "Connection refused" in text or "Errno 111" in text or "Network is unreachable" in text:
        return 503, "ollama_unavailable", "Ollama is not running."
    if not text:
        text = "Ollama is not running."
    return 503, "ollama_unavailable", text


def _validate_tools(tools: object) -> list[str]:
    if not isinstance(tools, list):
        raise ApiError(400, "invalid_tools", "Allowed tools must be a list.")
    cleaned = []
    for name in tools:
        if name not in SAFE_TOOLS:
            raise ApiError(
                400,
                "invalid_tools",
                "Profiles can only enable the built-in read-only tools.",
            )
        cleaned.append(str(name))
    return list(dict.fromkeys(cleaned))


def _validate_text(value: object, low: int, high: int, message: str) -> None:
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise ApiError(400, "invalid_profile", message)


def _profile(row) -> dict:
    item = as_dict(row) or {}
    item["allowed_tools"] = json.loads(item.pop("allowed_tools") or "[]")
    return item


def _task(row) -> dict:
    item = as_dict(row) or {}
    return item
