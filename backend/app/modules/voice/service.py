from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from app.core.clock import iso
from app.core.config import Config
from app.core.db import Database
from app.core.errors import ApiError
from app.core.events import Event, EventBus
from app.core.hub import ChannelHub
from app.core.http import CancelToken
from app.core.records import AuditLog, ConfirmationService, NotificationService
from app.core.settings import SettingsStore
from app.modules.ai import ollama
from app.modules.ai.service import AiService
from app.modules.game.manager import GameManager
from app.modules.hardware.collector import HardwareService
from app.modules.voice.audio.devices import EngineCallbacks, LocalEngine
from app.modules.voice.cache import CapabilityCache
from app.modules.voice.contracts import ActionLint, PlanState, VoicePlan
from app.modules.voice.conversation import FIXED_CONFIRM
from app.modules.voice.executor import Executor
from app.modules.voice.planner import FINAL_TIMEOUT_S, PlannerEngine
from app.modules.voice.reconcile import Reconciler
from app.modules.voice.runtime import VoiceRuntime
from app.modules.voice.tools import registry, runner

TURN_LIMIT = 200


class VoiceService:
    def __init__(
        self,
        db: Database,
        settings: SettingsStore,
        bus: EventBus,
        hub: ChannelHub,
        notifications: NotificationService,
        audit: AuditLog,
        confirmations: ConfirmationService,
        hardware: HardwareService,
        ai: AiService,
        game: GameManager,
        config: Config,
        engine: object | None = None,
        planner_transport: object | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.bus = bus
        self.hub = hub
        self.notifications = notifications
        self.audit = audit
        self.confirmations = confirmations
        self.hardware = hardware
        self.ai = ai
        self.game = game
        self.config = config
        self.data_dir = config.data_dir
        self._started = False
        self._final_token: CancelToken | None = None
        self._probe_lock = threading.Lock()
        self._probe_at = 0.0
        self._probe: dict = {"available": False, "reason": "Voice is off.", "models": []}
        self._conformance_checked = False
        self._conformance_failed = False
        self._conformance_reason = ""
        self._probe_thread: threading.Thread | None = None
        self.cache = CapabilityCache(settings, game=game, ai=ai)
        self.planner = PlannerEngine(
            settings,
            ai.base_url,
            transport=planner_transport,  # type: ignore[arg-type]
            vram_free_mb=self._vram_free_mb,
        )
        self.reconciler = Reconciler(self.cache.snapshot, self._planner_call, self._create_confirmations)
        self.executor = Executor(self._run_action, self._generation, self._on_action)
        self.callbacks = EngineCallbacks(
            on_partial=lambda text: self.runtime.on_partial(text),
            on_levels=lambda value: self.runtime.on_levels(value),
            on_endpoint=lambda: self.runtime.on_endpoint(),
            on_wake=lambda: self.runtime.on_wake(),
            on_error=lambda reason: self.runtime.on_error(reason),
        )
        self.engine = engine or LocalEngine(settings, self.data_dir, self.callbacks)
        self.runtime = VoiceRuntime(
            settings=settings,
            bus=bus,
            hub=hub,
            engine=self.engine,
            cache=self.cache,
            planner=self.planner,
            reconciler=self.reconciler,
            executor=self.executor,
            persist_turn=self._persist_turn,
            run_action=self._run_action,
            chat_busy=self._chat_busy,
            data_dir=self.data_dir,
        )
        self._wire_engine_callbacks()

    # ----- lifecycle -----------------------------------------------------

    def _wire_engine_callbacks(self) -> None:
        callbacks = getattr(self.engine, "callbacks", None)
        if callbacks is None:
            return
        callbacks.on_partial = lambda text: self.runtime.on_partial(text)
        callbacks.on_levels = lambda value: self.runtime.on_levels(value)
        callbacks.on_endpoint = lambda: self.runtime.on_endpoint()
        callbacks.on_wake = lambda: self.runtime.on_wake()
        callbacks.on_error = lambda reason: self.runtime.on_error(reason)

    def start(self) -> None:
        if not bool(self.settings.get("voice.enabled")):
            return
        self.runtime.start()
        self._started = True
        probe = self._probe_planner(force=True)
        if (
            probe.get("available")
            and not self._conformance_checked
            and self._real_transport()
            and self._conformance_models_present(probe)
        ):
            try:
                self.cache.refresh()
            except Exception:
                pass
            self._run_conformance()

    def shutdown(self) -> None:
        if self._final_token is not None:
            self._final_token.cancel()
        self.runtime.shutdown()
        self._started = False

    def enable(self) -> dict:
        self.settings.set("voice.enabled", True)
        if self._final_token is not None:
            self._final_token.cancel()
        self.runtime.start()
        self._started = True
        probe = self._probe_planner(force=True)
        if (
            probe.get("available")
            and not self._conformance_checked
            and self._real_transport()
            and self._conformance_models_present(probe)
        ):
            try:
                self.cache.refresh()
            except Exception:
                pass
            self._run_conformance()
        return self.status()

    def disable(self) -> dict:
        self.settings.set("voice.enabled", False)
        if self._final_token is not None:
            self._final_token.cancel()
        self.runtime.disable()
        self._started = False
        return self.status()

    def stop(self) -> dict:
        if self._final_token is not None:
            self._final_token.cancel()
        return self.runtime.emergency_stop()

    def ptt_down(self) -> dict:
        if not bool(self.settings.get("voice.enabled")):
            raise ApiError(409, "voice_disabled", "Enable voice before using push-to-talk.")
        return self.runtime.ptt_down()

    def ptt_up(self) -> dict:
        return self.runtime.ptt_up()

    # ----- read models ---------------------------------------------------

    def tools(self) -> list[dict]:
        return registry.catalog()

    def turns(self, limit: int) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM voice_turns ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [_turn(row) for row in rows]

    def status(self) -> dict:
        enabled = bool(self.settings.get("voice.enabled"))
        runtime = self.runtime.status()
        probe = self._probe_planner(force=False)
        engine = runtime.get("engine") or {}
        stt = engine.get("stt") or {}
        tts = engine.get("tts") or {}
        wake = engine.get("wake") or {}
        capture = engine.get("capture") or {}
        planner_ready = bool(probe.get("available")) and str(self.settings.get("voice.planner_model")) in probe.get("models", [])
        planner_reason = (
            str(probe.get("reason") or "")
            or self.planner.memory_reason
            or self._conformance_reason
        )
        capture_ready = bool(capture.get("available")) and int(capture.get("open_count") or 0) > 0
        degraded_reason = ""
        if not enabled:
            degraded_reason = "Voice is off."
        elif not stt.get("available"):
            degraded_reason = str(stt.get("reason") or "STT is unavailable.")
        elif not probe.get("available"):
            degraded_reason = str(probe.get("reason") or "Ollama is unavailable.")
        elif self._conformance_failed:
            degraded_reason = self._conformance_reason or "The planner failed the conformance check."
        elif not planner_ready:
            degraded_reason = "The planner model is not installed."
        elif not tts.get("available"):
            degraded_reason = str(tts.get("reason") or "TTS is unavailable.")
        if not enabled:
            overall = "unavailable"
        elif not stt.get("available") or not probe.get("available") or self._conformance_failed:
            overall = "degraded"
        elif not capture_ready:
            overall = "degraded"
        else:
            overall = "ok"
        return {
            "enabled": enabled,
            "status": overall,
            "state": runtime.get("state"),
            "mode": str(self.settings.get("voice.activation")),
            "reason": runtime.get("reason") or degraded_reason,
            "degraded_reason": degraded_reason,
            "activation": str(self.settings.get("voice.activation")),
            "model_profile": str(self.settings.get("voice.model_profile")),
            "planner_model": str(self.settings.get("voice.planner_model")),
            "planner_fallback_model": str(self.settings.get("voice.planner_fallback_model")),
            "stt_model": str(self.settings.get("voice.stt_model")),
            "stt_device": str(self.settings.get("voice.stt_device")),
            "tts_voice": str(self.settings.get("voice.tts_voice")),
            "model_ready": planner_ready and bool(stt.get("available")),
            "planner": {
                "available": bool(probe.get("available")),
                "model": str(self.settings.get("voice.planner_model")),
                "reason": planner_reason,
                "models": probe.get("models", []),
                "conformance_failed": self._conformance_failed,
            },
            "stt": stt,
            "tts": tts,
            "vad": engine.get("vad") or {},
            "wake": wake,
            "capture": capture,
            "devices": {
                "input": runtime.get("devices", {}).get("input") or "",
                "output": runtime.get("devices", {}).get("output") or "",
                "sink": (self.cache.snapshot().get("audio") or {}).get("sink") or runtime.get("devices", {}).get("sink") or "",
            },
            "partial": runtime.get("partial") or "",
            "stable": runtime.get("stable") or "",
            "final": runtime.get("final") or "",
            "last_plan": runtime.get("last_plan"),
            "latency": runtime.get("latency") or {},
            "generation": runtime.get("generation") or 0,
            "dropped_overlap": bool(runtime.get("dropped_overlap")),
            "deferred": runtime.get("deferred"),
        }

    def health(self) -> dict:
        if not bool(self.settings.get("voice.enabled")):
            return {"status": "unavailable", "detail": "Voice is off."}
        if not self._started:
            return {"status": "degraded", "detail": "The voice runtime is stopped."}
        runtime = self.runtime.status()
        engine = runtime.get("engine") or {}
        stt = engine.get("stt") or {}
        if not stt.get("available"):
            return {"status": "degraded", "detail": str(stt.get("reason") or "STT is unavailable.")[:200]}
        probe = self._probe
        if not probe.get("available"):
            return {"status": "degraded", "detail": str(probe.get("reason") or "Ollama is unavailable.")[:200]}
        if str(self.settings.get("voice.planner_model")) not in probe.get("models", []):
            return {"status": "degraded", "detail": "The planner model is not installed."}
        capture = engine.get("capture") or {}
        if int(capture.get("open_count") or 0) <= 0:
            return {"status": "degraded", "detail": "The capture device has not opened yet."}
        return {"status": "ok", "detail": "Voice is ready."}

    # ----- commit and confirmations -------------------------------------

    def _planner_call(self, text: str):
        token = CancelToken()
        self._final_token = token
        runtime = self.runtime
        try:
            return self.planner.request(
                mode="FINAL",
                text=text,
                generation=runtime.generation,
                utterance_id=runtime.utterance_id,
                timeout=FINAL_TIMEOUT_S,
                token=token,
                cache=self.cache.snapshot(),
                slots=runtime.conversation.slots,
                turns=runtime.conversation.summary(),
            )
        finally:
            if self._final_token is token:
                self._final_token = None

    def _create_confirmations(self, plan: VoicePlan) -> list[dict]:
        summary = (plan.say or FIXED_CONFIRM).strip()[:300]
        if not summary:
            summary = FIXED_CONFIRM
        entries: list[dict] = []
        voice_plan_needed = False
        for action in plan.actions:
            if action.lint != ActionLint.READY or action.level < 2:
                continue
            if action.tool == "game.server_start":
                record = self.confirmations.create(
                    action="game.server.start",
                    target=str(action.arguments.get("server_id") or ""),
                    summary=summary,
                    actor="user",
                )
                entries.append({"id": record["id"], "action": record["action"], "target": record["target"]})
            elif action.tool == "game.server_stop":
                record = self.confirmations.create(
                    action="game.server.stop",
                    target=str(action.arguments.get("server_id") or ""),
                    summary=summary,
                    actor="user",
                )
                entries.append({"id": record["id"], "action": record["action"], "target": record["target"]})
            else:
                voice_plan_needed = True
        if voice_plan_needed:
            record = self.confirmations.create(
                action="voice.plan.confirm",
                target=plan.plan_id,
                summary=summary,
                actor="user",
            )
            entries.append({"id": record["id"], "action": record["action"], "target": record["target"]})
        return entries

    def execute_plan(self, plan_id: str, actor: str) -> dict:
        plan = self.runtime.last_plan
        if plan is None or plan.plan_id != plan_id:
            raise ApiError(404, "not_found", "Voice plan not found.")
        if plan.state != PlanState.AWAITING_CONFIRMATION:
            raise ApiError(409, "not_awaiting", "That plan is not waiting for confirmation.")
        if not plan.confirmations:
            raise ApiError(409, "confirmation_mismatch", "The plan has no confirmation to consume.")
        for item in plan.confirmations:
            action = str(item.get("action") or "")
            target = str(item.get("target") or "")
            confirmation_id = str(item.get("id") or "")
            if action == "voice.plan.confirm":
                continue
            if action in {"game.server.start", "game.server.stop"}:
                row = self.db.query_one("SELECT * FROM confirmations WHERE id = ?", (confirmation_id,))
                if row is None or row["status"] != "approved" or row["actor"] != actor or row["action"] != action or row["target"] != target:
                    raise ApiError(428, "confirmation_required", "Approve every confirmation before continuing.")
                if row["expires_at"] < iso():
                    raise ApiError(428, "confirmation_expired", "Confirmation expired. Request it again.")
                continue
            raise ApiError(409, "confirmation_mismatch", "The plan has an unknown confirmation.")
        for item in plan.confirmations:
            if str(item.get("action") or "") == "voice.plan.confirm":
                self.confirmations.consume(
                    str(item.get("id") or ""),
                    "voice.plan.confirm",
                    str(item.get("target") or ""),
                    "user",
                )
        self.runtime.execute_plan(plan_id)
        return {"plan": self.runtime.last_plan.public_dict() if self.runtime.last_plan else plan.public_dict()}

    # ----- execution -----------------------------------------------------

    def _generation(self) -> int:
        return self.runtime.generation

    def _chat_busy(self) -> bool:
        return bool(getattr(self.ai, "_active", 0))

    def _run_action(self, action) -> runner.ToolResult:  # noqa: ANN001
        plan = self.runtime.current_plan
        confirmations: dict[tuple[str, str], str] = {}
        if plan is not None:
            for item in plan.confirmations:
                confirmations[(str(item.get("action")), str(item.get("target")))] = str(item.get("id"))
        context = runner.ToolContext(
            cache=self.cache.snapshot(),
            hardware=self.hardware,
            ai=self.ai,
            game=self.game,
            notifications=self.notifications,
            confirmation_ids=confirmations,
            actor="user",
        )
        return runner.execute(action.tool, action.arguments, context, timeout=action.timeout_s)

    def _on_action(self, plan: VoicePlan, action, result) -> None:  # noqa: ANN001
        if action.tool == "display.set_brightness":
            self.cache.mark_brightness_write(result.ok)
        confirmation_id = ""
        for item in plan.confirmations:
            if item.get("action") in {"game.server.start", "game.server.stop"}:
                if str(item.get("target")) == str(action.arguments.get("server_id")):
                    confirmation_id = str(item.get("id"))
                    break
            if item.get("action") == "voice.plan.confirm":
                confirmation_id = str(item.get("id"))
                break
        self.audit.record(
            "voice",
            action.tool,
            str(action.arguments.get("server_id") or action.arguments.get("app_id") or action.action_id),
            "ok" if result.ok else "error",
            confirmation_id=confirmation_id or None,
            details={
                "utterance_id": plan.utterance_id,
                "plan_id": plan.plan_id,
                "tool": action.tool,
            },
        )
        self.bus.publish(
            Event(
                name="voice.action.finished",
                source="voice",
                payload={
                    "plan_id": plan.plan_id,
                    "action_id": action.action_id,
                    "tool": action.tool,
                    "outcome": "ok" if result.ok else result.code,
                    "code": result.code,
                    "message": result.message,
                },
                persist=True,
            )
        )
        self.hub.publish(
            "voice",
            {
                "type": "action",
                "plan_id": plan.plan_id,
                "action_id": action.action_id,
                "tool": action.tool,
                "outcome": "ok" if result.ok else result.code,
                "code": result.code,
                "message": result.message,
            },
        )
        if self.runtime._first_action_at == 0.0:
            self.runtime._first_action_at = time.monotonic()

    # ----- persistence ---------------------------------------------------

    def _persist_turn(self, plan: VoicePlan, outcome: str) -> None:
        now = iso()
        payload = json.dumps(plan.public_dict(), ensure_ascii=False)
        existing = self.db.query_one("SELECT id FROM voice_turns WHERE id = ?", (plan.plan_id,))
        if existing is None:
            self.db.execute(
                "INSERT INTO voice_turns (id, utterance_id, session_id, state, final_transcript, plan_json, outcome, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    plan.plan_id,
                    plan.utterance_id,
                    self.runtime.session_id,
                    plan.state.value,
                    plan.transcript,
                    payload,
                    outcome,
                    now,
                    now,
                ),
            )
            self.db.execute(
                "DELETE FROM voice_turns WHERE id NOT IN ("
                "SELECT id FROM voice_turns ORDER BY created_at DESC LIMIT ?)",
                (TURN_LIMIT,),
            )
            return
        self.db.execute(
            "UPDATE voice_turns SET state = ?, final_transcript = ?, plan_json = ?, outcome = ?, updated_at = ? WHERE id = ?",
            (plan.state.value, plan.transcript, payload, outcome, now, plan.plan_id),
        )

    # ----- planner probe -------------------------------------------------

    def _probe_planner(self, *, force: bool) -> dict:
        enabled = bool(self.settings.get("voice.enabled"))
        if not enabled:
            self._probe = {"available": False, "reason": "Voice is off.", "models": []}
            return self._probe
        with self._probe_lock:
            if not force and time.monotonic() - self._probe_at < 30.0:
                return self._probe
            if not force:
                if self._probe_thread is None or not self._probe_thread.is_alive():
                    self._probe_thread = threading.Thread(
                        target=lambda: self._probe_planner(force=True),
                        name="voice-planner-probe",
                        daemon=True,
                    )
                    self._probe_thread.start()
                return self._probe
            try:
                status = self.ai.provider_status(timeout=0.5)
            except Exception as exc:
                status = {"available": False, "reason": exc.__class__.__name__}
            models: list[str] = []
            if status.get("available"):
                try:
                    _code, payload = ollama.get_tags(self.ai.base_url(), timeout=0.5)
                    models = [
                        str(item.get("name") or "")
                        for item in payload.get("models") or []
                        if isinstance(item, dict)
                    ]
                except Exception:
                    models = []
            self._probe = {
                "available": bool(status.get("available")),
                "reason": str(status.get("reason") or ""),
                "models": models,
            }
            self._probe_at = time.monotonic()
            return self._probe

    def _real_transport(self) -> bool:
        return getattr(self.planner, "transport", None) is ollama.voice_chat

    def _conformance_models_present(self, probe: dict) -> bool:
        models = set(probe.get("models") or [])
        return (
            str(self.settings.get("voice.planner_model")) in models
            or str(self.settings.get("voice.planner_fallback_model")) in models
        )

    def _vram_free_mb(self) -> float | None:
        try:
            sample = self.hardware.sample()
        except Exception:
            return None
        gpu = sample.get("gpu") if isinstance(sample, dict) else None
        if not isinstance(gpu, dict) or not gpu.get("available"):
            return None
        total = gpu.get("memory_total_mb")
        used = gpu.get("memory_used_mb")
        if total is None or used is None:
            return None
        return max(0.0, float(total) - float(used))

    def _run_conformance(self) -> None:
        if self._conformance_checked:
            return
        self._conformance_checked = True
        for model in (
            str(self.settings.get("voice.planner_model")),
            str(self.settings.get("voice.planner_fallback_model")),
        ):
            try:
                result = self.planner.request(
                    mode="FINAL",
                    text="abre Modrinth y pon el perfil de energía en rendimiento",
                    generation=0,
                    utterance_id="conformance",
                    timeout=6.0,
                    token=CancelToken(),
                    cache=self.cache.snapshot(),
                )
            except Exception as exc:
                self._conformance_reason = exc.__class__.__name__
                continue
            if _conformance_passes(result.object):
                if model != str(self.settings.get("voice.planner_model")):
                    self.settings.set("voice.planner_model", model)
                self._conformance_failed = False
                self._conformance_reason = ""
                return
            self._conformance_reason = "Planner did not return the expected conformance plan."
        self._conformance_failed = True
        self.planner.blocked = True


def _conformance_passes(raw: object) -> bool:
    if not isinstance(raw, dict):
        return False
    actions = raw.get("actions")
    if not isinstance(actions, list) or len(actions) != 2:
        return False
    tools = {str((item or {}).get("tool")) for item in actions if isinstance(item, dict)}
    if tools != {"apps.launch", "power.set_profile"}:
        return False
    arguments = {
        str(item.get("tool")): item.get("arguments")
        for item in actions
        if isinstance(item, dict)
    }
    app = arguments.get("apps.launch") or {}
    power = arguments.get("power.set_profile") or {}
    return app.get("app_id") == "modrinth-app" and power.get("profile_id") == "performance"


def _turn(row) -> dict:  # noqa: ANN001
    item = {key: row[key] for key in row.keys()}
    try:
        item["plan"] = json.loads(item.pop("plan_json"))
    except (KeyError, json.JSONDecodeError):
        item["plan"] = None
    return item
