from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Callable

from app.core.http import CancelToken, CancelledRequest
from app.core.settings import SettingsStore
from app.modules.ai import ollama
from app.modules.voice.contracts import ModelOutput, normalize
from app.modules.voice.tools import registry

PLANNER_MIN_INTERVAL_MS = 700
PLANNER_MIN_CHARS = 8
EXTENSION_IGNORE_CHARS = 12
FINAL_TIMEOUT_S = 2.5
SPECULATIVE_TIMEOUT_S = 1.8
FINAL_BEAM_SIZE = 5
CONFORMANCE_TRANSCRIPT = "abre Modrinth y pon el perfil de energía en rendimiento"

PLANNER_SYSTEM_PROMPT = """You are the NEXUS planner. You only choose tools from the catalog in the user message.
You never write shell commands, paths that were not in the catalog, or tool ids that are not listed.
If the user is still speaking, the user message starts with MODE: SPECULATIVE. Prefer actions that remain valid if more words arrive. Leave actions empty when the verb has no object yet.
If the user has stopped, the user message starts with MODE: FINAL.
Return only the JSON object defined by the schema.
Do not claim an action has already run.
The say field must be Spanish from Spain, informal, one or two short sentences, and must not contain markdown.

The arguments object contains only the argument names shown after args= in the catalog line. Never put level, args, available, or other catalog metadata inside arguments.
Examples:
- "abre Modrinth y pon el perfil de energía en rendimiento" -> apps.launch with arguments {"app_id": "modrinth-app"} and power.set_profile with arguments {"profile_id": "performance"}.
- "abre Modrinth" -> apps.launch with arguments {"app_id": "modrinth-app"}. Do not list Minecraft profiles just because the app is Modrinth.
- "ejecuta mi perfil PvP" -> minecraft.launch_profile with arguments {"profile_name": "PvP"} only when that profile id appears in the capabilities.
- "cuánta RAM estoy utilizando" -> hardware.memory with arguments {}.
Spanish power words: rendimiento means performance, equilibrado means balanced, ahorro means power-saver."""


@dataclass
class PlannerResult:
    object: dict | None
    requested_text: str
    generation: int
    utterance_id: str
    mode: str
    error: str | None = None


@dataclass
class InFlight:
    text: str
    token: CancelToken
    started_at: float


@dataclass
class SchedulerDecision:
    kind: str
    text: str = ""
    deferred: str | None = None


class PlannerScheduler:
    """Single-flight scheduler. It never runs tools."""

    def __init__(
        self,
        *,
        min_interval_ms: int = PLANNER_MIN_INTERVAL_MS,
        min_chars: int = PLANNER_MIN_CHARS,
        extension_ignore: int = EXTENSION_IGNORE_CHARS,
        clock: Callable[[], float] = time.monotonic,
        chat_busy: Callable[[], bool] | None = None,
    ) -> None:
        self.min_interval_s = min_interval_ms / 1000.0
        self.min_chars = min_chars
        self.extension_ignore = extension_ignore
        self.clock = clock
        self.chat_busy = chat_busy or (lambda: False)
        self._lock = threading.Lock()
        self.in_flight: InFlight | None = None
        self.pending: str | None = None
        self.last_requested_text = ""
        self.last_request_at = 0.0
        self.deferred: str | None = None

    def cancel(self) -> None:
        with self._lock:
            if self.in_flight is not None:
                self.in_flight.token.cancel()
                self.in_flight = None

    def cancel_if_diverged(self, text: str) -> bool:
        with self._lock:
            if self.in_flight is None:
                return False
            requested = normalize(self.in_flight.text)
            current = normalize(text)
            if current.startswith(requested):
                extra = current[len(requested) :].strip()
                if len(extra) <= self.extension_ignore:
                    self.pending = text
                    return False
            self.in_flight.token.cancel()
            self.in_flight = None
            self.pending = text
            return True

    def note_snapshot(self, text: str, now: float | None = None) -> SchedulerDecision:
        moment = self.clock() if now is None else now
        normalized = normalize(text)
        with self._lock:
            if len(normalized) < self.min_chars:
                return SchedulerDecision("skip")
            if normalized == self.last_requested_text:
                return SchedulerDecision("duplicate")
            if self.in_flight is not None:
                requested = normalize(self.in_flight.text)
                if normalized.startswith(requested):
                    extra = normalized[len(requested) :].strip()
                    if len(extra) <= self.extension_ignore:
                        self.pending = text
                        return SchedulerDecision("pending", text)
                self.in_flight.token.cancel()
                self.in_flight = None
                self.pending = text
                return SchedulerDecision("cancel", text)
            if moment - self.last_request_at < self.min_interval_s:
                self.pending = text
                return SchedulerDecision("pending", text)
            if self.chat_busy():
                self.deferred = "ai_task_running"
                return SchedulerDecision("skip", text, self.deferred)
            self.deferred = None
            return SchedulerDecision("start", text)

    def begin(self, text: str, now: float | None = None) -> CancelToken:
        moment = self.clock() if now is None else now
        token = CancelToken()
        with self._lock:
            self.in_flight = InFlight(text=text, token=token, started_at=moment)
            self.last_requested_text = normalize(text)
            self.last_request_at = moment
            self.pending = None
        return token

    def finish(self, token: CancelToken) -> None:
        with self._lock:
            if self.in_flight is not None and self.in_flight.token is token:
                self.in_flight = None

    def take_pending(self) -> str | None:
        with self._lock:
            text = self.pending
            self.pending = None
            return text

    def reset(self) -> None:
        with self._lock:
            if self.in_flight is not None:
                self.in_flight.token.cancel()
            self.in_flight = None
            self.pending = None
            self.last_requested_text = ""
            self.last_request_at = 0.0
            self.deferred = None

    on_stable_snapshot = note_snapshot


def cache_digest(cache: dict) -> dict:
    apps = cache.get("apps") or {}
    power = cache.get("power") or {}
    minecraft = cache.get("minecraft") or {}
    directories = cache.get("directories") or {}
    servers = cache.get("servers") or []
    profiles = cache.get("ai_profiles") or []
    brightness = cache.get("brightness") or {}
    return {
        "apps": sorted(list(apps)[:80]),
        "power_profiles": list(power.get("profiles") or []),
        "power_active": power.get("active") or "",
        "modrinth_profiles": list(minecraft.get("profiles") or [])[:30],
        "modrinth_launch_configured": bool((cache.get("launcher_commands") or {}).get("modrinth")),
        "directories": sorted(list(directories))[:16],
        "servers": [{"id": item.get("id"), "name": item.get("name")} for item in servers[:16]],
        "agents": [{"id": item.get("id"), "name": item.get("name")} for item in profiles[:16]],
        "brightness_write": brightness.get("write"),
        "windows_cached": bool(cache.get("windows")),
    }


def build_user_message(
    *,
    mode: str,
    transcript: str,
    cache: dict,
    slots: dict | None = None,
    turns: list[dict] | None = None,
    repair: bool = False,
) -> str:
    lines = [
        f"MODE: {mode}",
        f"TRANSCRIPT: {transcript}",
        f"SLOTS: {json.dumps(slots or {}, ensure_ascii=False)}",
        f"RECENT_TURNS: {json.dumps(turns or [], ensure_ascii=False)}",
        f"CAPABILITIES: {json.dumps(cache_digest(cache), ensure_ascii=False)}",
        "TOOLS:",
        *registry.prompt_catalog(cache),
    ]
    if repair:
        lines.append("The previous answer was not valid JSON. Return only the object.")
    return "\n".join(lines)


class PlannerEngine:
    """One cancellable Ollama call at a time. It never runs a tool."""

    def __init__(
        self,
        settings: SettingsStore,
        base_url: Callable[[], str],
        *,
        transport: Callable[..., dict] | None = None,
        unload: Callable[..., None] | None = None,
        vram_free_mb: Callable[[], float | None] | None = None,
    ) -> None:
        self.settings = settings
        self.base_url = base_url
        self.transport = transport or ollama.voice_chat
        self.unload = unload or ollama.unload_model
        self.vram_free_mb = vram_free_mb
        self.last_model = ""
        self.memory_reason = ""
        self.blocked = False
        self.errors: list[str] = []
        self._lock = threading.Lock()

    def request(
        self,
        *,
        mode: str,
        text: str,
        generation: int,
        utterance_id: str,
        timeout: float,
        token: CancelToken,
        cache: dict,
        slots: dict | None = None,
        turns: list[dict] | None = None,
    ) -> PlannerResult:
        with self._lock:
            return self._request_locked(
                mode=mode,
                text=text,
                generation=generation,
                utterance_id=utterance_id,
                timeout=timeout,
                token=token,
                cache=cache,
                slots=slots,
                turns=turns,
            )

    def _request_locked(
        self,
        *,
        mode: str,
        text: str,
        generation: int,
        utterance_id: str,
        timeout: float,
        token: CancelToken,
        cache: dict,
        slots: dict | None = None,
        turns: list[dict] | None = None,
    ) -> PlannerResult:
        if self.blocked:
            return PlannerResult(None, text, generation, utterance_id, mode, "conformance_failed")
        model = str(self.settings.get("voice.planner_model"))
        num_ctx = int(self.settings.get("voice.num_ctx"))
        fallback = str(self.settings.get("voice.planner_fallback_model"))
        if model != self.last_model and self.last_model:
            self._unload(self.last_model)
        self.memory_reason = ""
        if model == "qwen2.5:7b" and self.vram_free_mb is not None:
            free = self.vram_free_mb()
            if free is not None and free < 1500:
                self.memory_reason = "Not enough free VRAM for the quality model."
                model = "qwen3:4b"
        messages = [
            {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_user_message(
                    mode=mode,
                    transcript=text,
                    cache=cache,
                    slots=slots,
                    turns=turns,
                ),
            },
        ]
        schema = _schema()
        options = {"temperature": 0, "num_ctx": num_ctx, "num_predict": 400}
        think = _think_for(model)
        attempts = [
            (model, options, think),
            (model, {**options, "num_ctx": 2048}, think),
            (fallback, {**options, "num_ctx": 2048}, _think_for(fallback)),
            (fallback, {**options, "num_ctx": 2048, "num_gpu": 0}, _think_for(fallback)),
        ]
        last_error = ""
        deadline = time.monotonic() + timeout
        for index, (candidate, candidate_options, candidate_think) in enumerate(attempts):
            if token.cancelled:
                return PlannerResult(None, text, generation, utterance_id, mode, "cancelled")
            if index == 2:
                self._unload(model)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                last_error = "timed out"
                break
            try:
                payload = self.transport(
                    self.base_url(),
                    candidate,
                    messages,
                    schema,
                    candidate_think,
                    "30m",
                    candidate_options,
                    remaining,
                    token,
                )
            except CancelledRequest:
                return PlannerResult(None, text, generation, utterance_id, mode, "cancelled")
            except Exception as exc:
                last_error = str(exc)[:300]
                if _is_memory_error(exc):
                    if index == 0:
                        self._unload(model)
                    continue
                break
            try:
                output = ModelOutput.model_validate(payload)
            except Exception as exc:
                last_error = f"invalid_json: {exc.__class__.__name__}"
                if mode == "FINAL":
                    repair_timeout = deadline - time.monotonic()
                    if repair_timeout <= 0:
                        break
                    try:
                        repaired = self.transport(
                            self.base_url(),
                            candidate,
                            [
                                messages[0],
                                {
                                    "role": "user",
                                    "content": build_user_message(
                                        mode=mode,
                                        transcript=text,
                                        cache=cache,
                                        slots=slots,
                                        turns=turns,
                                        repair=True,
                                    ),
                                },
                            ],
                            schema,
                            candidate_think,
                            "30m",
                            candidate_options,
                            repair_timeout,
                            token,
                        )
                        output = ModelOutput.model_validate(repaired)
                    except Exception as retry_exc:
                        last_error = f"invalid_json: {retry_exc.__class__.__name__}"
                        break
                else:
                    break
            self.last_model = candidate
            return PlannerResult(
                object=output.model_dump(),
                requested_text=text,
                generation=generation,
                utterance_id=utterance_id,
                mode=mode,
            )
        self.errors.append(last_error)
        return PlannerResult(None, text, generation, utterance_id, mode, last_error or "planner_failed")

    def _unload(self, model: str) -> None:
        try:
            self.unload(self.base_url(), model, timeout=2.0)
        except Exception:
            return


def _schema() -> dict:
    from app.modules.voice.contracts import MODEL_SCHEMA

    return MODEL_SCHEMA


def _is_memory_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "memory" in text or "out of memory" in text or getattr(exc, "status", None) == 500


def _think_for(model: str) -> bool | None:
    return False if model.startswith("qwen3") else None
