from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from app.core.errors import ApiError
from app.core.events import Event, EventBus
from app.core.hub import ChannelHub
from app.core.settings import SettingsStore
from app.modules.voice.contracts import (
    PlanState,
    SessionState,
    TERMINAL_PLAN_STATES,
    ToolResult,
    VoicePlan,
)
from app.modules.voice.conversation import (
    FIXED_CANNOT,
    FIXED_CONFIRM,
    FIXED_PROFILE_MISSING,
    FIXED_STOPPED,
    Conversation,
    answer_from_result,
)
from app.modules.voice.executor import Executor
from app.modules.voice.planner import PlannerEngine, PlannerResult, PlannerScheduler, SPECULATIVE_TIMEOUT_S
from app.modules.voice.reconcile import Reconciler
from app.modules.voice.snapshots import SnapshotBuffer

LEVEL_INTERVAL_S = 1.0 / 15.0


class VoiceRuntime:
    def __init__(
        self,
        *,
        settings: SettingsStore,
        bus: EventBus,
        hub: ChannelHub,
        engine: object,
        cache: object,
        planner: PlannerEngine,
        reconciler: Reconciler,
        executor: Executor,
        persist_turn: Callable[[VoicePlan, str], None],
        run_action: Callable[[object], ToolResult],
        chat_busy: Callable[[], bool] | None = None,
        data_dir: Path,
    ) -> None:
        self.settings = settings
        self.bus = bus
        self.hub = hub
        self.engine = engine
        self.cache = cache
        self.planner = planner
        self.reconciler = reconciler
        self.executor = executor
        self.persist_turn = persist_turn
        self.run_action = run_action
        self.chat_busy = chat_busy or (lambda: False)
        self.data_dir = data_dir

        self._lock = threading.RLock()
        self._running = False
        self._stop = threading.Event()
        self.state = SessionState.OFF
        self.generation = 0
        self.session_id = ""
        self.utterance_id = ""
        self.snapshot_id = 0
        self.partial_text = ""
        self.stable_text = ""
        self.final_text = ""
        self.reason = ""
        self.dropped_overlap = False
        self.deferred: str | None = None
        self.mode = "ptt"
        self.last_plan: VoicePlan | None = None
        self.current_plan: VoicePlan | None = None
        self.conversation = Conversation()
        self.snapshots = SnapshotBuffer()
        self.scheduler = PlannerScheduler(chat_busy=self.chat_busy)
        self._plan_queue: list[tuple[str, int, str, int]] = []
        self._plan_condition = threading.Condition()
        self._planner_thread: threading.Thread | None = None
        self._cache_thread: threading.Thread | None = None
        self._conversation_thread: threading.Thread | None = None
        self._speech_thread: threading.Thread | None = None
        self._last_level_at = 0.0
        self.latency = {
            "last_partial_ms": None,
            "last_planner_ms": None,
            "last_endpoint_to_action_ms": None,
        }
        self._speech_started_at = 0.0
        self._endpoint_at = 0.0
        self._first_action_at = 0.0

    # ----- lifecycle -----------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._stop.clear()
        self._planner_thread = threading.Thread(target=self._planner_loop, name="voice-planner", daemon=True)
        self._planner_thread.start()
        self._cache_thread = threading.Thread(target=self._cache_loop, name="voice-cache", daemon=True)
        self._cache_thread.start()
        self.mode = str(self.settings.get("voice.activation"))
        self.reason = ""
        if self.mode == "wake":
            wake_status = _engine_status(self.engine).get("wake") or {}
            if not wake_status.get("available"):
                self.reason = str(wake_status.get("reason") or "Wake model is not installed.")
                self.state = SessionState.OFF
                return
            self.state = SessionState.ARMED
            try:
                self.engine.open_capture("wake")
            except Exception as exc:
                self.reason = str(exc)[:200] or exc.__class__.__name__
                self.state = SessionState.OFF
        else:
            self.state = SessionState.OFF
        self._publish_state()

    def shutdown(self) -> None:
        with self._lock:
            self._running = False
            self._stop.set()
            self.generation += 1
            self.state = SessionState.OFF
        self.scheduler.reset()
        try:
            self.engine.stop_playback()
            self.engine.shutdown()
        except Exception:
            pass
        with self._plan_condition:
            self._plan_queue.clear()
            self._plan_condition.notify_all()
        for thread in (self._planner_thread, self._cache_thread, self._speech_thread):
            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)

    def enable(self) -> None:
        self.start()

    def disable(self) -> None:
        self.shutdown()
        self.conversation.clear()
        with self._lock:
            self.last_plan = None
            self.partial_text = ""
            self.stable_text = ""
            self.final_text = ""
            self.reason = ""

    def emergency_stop(self) -> dict:
        with self._lock:
            self.generation += 1
            self._stop_playback()
            self._close_capture()
            plan = self.current_plan or self.last_plan
            if plan is not None and plan.state not in TERMINAL_PLAN_STATES:
                plan.state = PlanState.CANCELLED
                plan.error = "emergency_stop"
                self.persist_turn(plan, "cancelled")
            self.current_plan = None
            self.conversation.clear()
            self.scheduler.cancel()
            self.state = SessionState.STOPPED
        self._publish("voice.emergency_stop", {"generation": self.generation}, persist=True)
        self._publish_state()
        with self._lock:
            if self._running:
                self.state = SessionState.ARMED if self.mode == "wake" and self._wake_available() else SessionState.OFF
            else:
                self.state = SessionState.OFF
            self.reason = FIXED_STOPPED
        self._publish_state()
        return self.status()

    # ----- push to talk --------------------------------------------------

    def ptt_down(self) -> dict:
        with self._lock:
            if not self._running:
                raise ApiError(409, "voice_disabled", "Enable voice before using push-to-talk.")
            if self.state in {SessionState.FINALIZING}:
                self.dropped_overlap = True
                return self.status()
            if self.state == SessionState.SPEAKING:
                self._stop_playback()
            self.generation += 1
            self.scheduler.reset()
            self.utterance_id = str(uuid4())
            if not self.session_id:
                self.session_id = str(uuid4())
            self.snapshots.reset()
            self.snapshot_id = 1
            self.partial_text = ""
            self.stable_text = ""
            self.final_text = ""
            self.reason = ""
            self.dropped_overlap = False
            self.current_plan = None
            self.state = SessionState.CAPTURING
            self._speech_started_at = time.monotonic()
            self._endpoint_at = 0.0
            try:
                self.engine.open_capture("ptt")
            except Exception as exc:
                self.state = SessionState.OFF
                self.reason = str(exc)[:200] or exc.__class__.__name__
                self._publish_state()
                raise ApiError(503, "capture_unavailable", self.reason) from exc
        self._publish("voice.session.started", {"session_id": self.session_id, "mode": "ptt"}, persist=False)
        self._publish_state()
        return self.status()

    def ptt_up(self) -> dict:
        with self._lock:
            if self.state != SessionState.CAPTURING:
                return self.status()
            self.state = SessionState.FINALIZING
            self._endpoint_at = time.monotonic()
        self._publish_state()
        try:
            final = self.engine.final_transcript()
        except Exception as exc:
            final = self.partial_text
            self.reason = exc.__class__.__name__
        self.final_text = final or self.partial_text
        self._finalize(self.final_text)
        return self.status()

    # ----- audio callbacks ----------------------------------------------

    def on_partial(self, text: str) -> None:
        with self._lock:
            if self.state != SessionState.CAPTURING:
                return
            self.partial_text = text
        snapshot = self.snapshots.add(text)
        self.snapshot_id = snapshot.snapshot_id
        self.latency["last_partial_ms"] = _ms_since(self._speech_started_at)
        self.bus.publish(
            Event(
                name="voice.snapshot.partial",
                source="voice",
                payload={
                    "utterance_id": self.utterance_id,
                    "snapshot_id": snapshot.snapshot_id,
                    "text": text,
                    "stable": snapshot.stable,
                },
                persist=False,
            )
        )
        self.hub.publish(
            "voice",
            {
                "type": "partial",
                "utterance_id": self.utterance_id,
                "snapshot_id": snapshot.snapshot_id,
                "text": text,
                "stable": snapshot.stable,
            },
        )
        if not snapshot.stable:
            return
        with self._lock:
            self.stable_text = text
        if self.scheduler.cancel_if_diverged(text):
            with self._lock:
                self.generation += 1
            self._invalidate("transcript_diverged")
        self._queue_plan(text)

    def on_levels(self, value: float) -> None:
        now = time.monotonic()
        if now - self._last_level_at < LEVEL_INTERVAL_S:
            return
        self._last_level_at = now
        self.hub.publish("voice", {"type": "levels", "rms": round(max(0.0, min(1.0, value)), 4)})

    def on_endpoint(self) -> None:
        with self._lock:
            if self.state != SessionState.CAPTURING:
                return
            self.state = SessionState.FINALIZING
            self._endpoint_at = time.monotonic()
        self._publish_state()
        try:
            final = self.engine.final_transcript()
        except Exception:
            final = self.partial_text
        self.final_text = final or self.partial_text
        self._finalize(self.final_text)

    def on_wake(self) -> None:
        with self._lock:
            if self.state != SessionState.ARMED:
                return
            self.generation += 1
            self.utterance_id = str(uuid4())
            self.snapshots.reset()
            self.snapshot_id = 1
            self.partial_text = ""
            self.stable_text = ""
            self.final_text = ""
            self.current_plan = None
            self.state = SessionState.CAPTURING
            self._speech_started_at = time.monotonic()
        self._publish("voice.session.started", {"session_id": self.session_id or self.utterance_id, "mode": "wake"}, persist=False)
        self._publish_state()

    def on_error(self, reason: str) -> None:
        self.reason = reason[:200]
        self._publish_state()

    # ----- planner -------------------------------------------------------

    def _queue_plan(self, text: str) -> None:
        with self._lock:
            generation = self.generation
            utterance_id = self.utterance_id
            snapshot_id = self.snapshot_id
        with self._plan_condition:
            self._plan_queue.append((text, generation, utterance_id, snapshot_id))
            if len(self._plan_queue) > 2:
                del self._plan_queue[:-2]
            self._plan_condition.notify()

    def _planner_loop(self) -> None:
        while not self._stop.is_set():
            with self._plan_condition:
                if not self._plan_queue:
                    self._plan_condition.wait(timeout=0.2)
                if not self._plan_queue:
                    continue
                text, generation, utterance_id, snapshot_id = self._plan_queue.pop(0)
            if generation != self.generation or utterance_id != self.utterance_id:
                continue
            decision = self.scheduler.note_snapshot(text)
            if decision.kind == "cancel":
                with self._lock:
                    self.generation += 1
                self._invalidate("transcript_diverged")
                continue
            if decision.kind != "start":
                if decision.deferred:
                    self.deferred = decision.deferred
                continue
            self.deferred = None
            token = self.scheduler.begin(text)
            started = time.monotonic()
            try:
                result = self.planner.request(
                    mode="SPECULATIVE",
                    text=text,
                    generation=generation,
                    utterance_id=utterance_id,
                    timeout=SPECULATIVE_TIMEOUT_S,
                    token=token,
                    cache=self.cache.snapshot(),
                    slots=self.conversation.slots,
                    turns=self.conversation.summary(),
                )
            except Exception as exc:
                result = PlannerResult(None, text, generation, utterance_id, "SPECULATIVE", exc.__class__.__name__)
            finally:
                self.scheduler.finish(token)
            self.latency["last_planner_ms"] = int((time.monotonic() - started) * 1000)
            self._on_planner_result(result, snapshot_id)
            pending = self.scheduler.take_pending()
            if pending:
                with self._lock:
                    current_generation = self.generation
                    current_utterance = self.utterance_id
                if current_utterance and current_generation == generation:
                    self._queue_plan(pending)

    def _on_planner_result(self, result: PlannerResult, snapshot_id: int) -> None:
        with self._lock:
            if result.generation != self.generation or result.utterance_id != self.utterance_id:
                return
            current = self.stable_text
        if result.object is None:
            if result.error and result.error != "cancelled":
                self.reason = result.error[:200]
            return
        if not _compatible(result.requested_text, current):
            self._invalidate("transcript_diverged")
            return
        try:
            from app.modules.voice.reconcile import lint_plan

            previous = self.last_plan
            keep_id = (
                previous is not None
                and previous.state == PlanState.SPECULATIVE
                and previous.generation == result.generation
                and previous.utterance_id == result.utterance_id
                and _is_prefix(previous.transcript, result.requested_text)
            )
            plan = lint_plan(
                result.object,
                mode="SPECULATIVE",
                transcript=result.requested_text,
                cache=self.cache.snapshot(),
                generation=result.generation,
                utterance_id=result.utterance_id,
                plan_id=previous.plan_id if keep_id and previous is not None else None,
                revision=(previous.revision + 1) if keep_id and previous is not None else 1,
                snapshot_id=snapshot_id,
            )
        except Exception as exc:
            self.reason = f"invalid_plan: {exc.__class__.__name__}"
            return
        plan.state = PlanState.SPECULATIVE
        self.last_plan = plan
        self.bus.publish(
            Event(name="voice.plan.updated", source="voice", payload=plan.public_dict(), persist=False)
        )
        self.hub.publish("voice", {"type": "plan", "plan": plan.public_dict()})

    def _invalidate(self, reason: str) -> None:
        plan = self.last_plan
        if plan is None or plan.state in TERMINAL_PLAN_STATES:
            return
        plan.state = PlanState.INVALIDATED
        plan.error = reason
        self.bus.publish(
            Event(name="voice.plan.updated", source="voice", payload=plan.public_dict(), persist=False)
        )
        self.hub.publish("voice", {"type": "plan", "plan": plan.public_dict()})

    # ----- commit and execution -----------------------------------------

    def _finalize(self, final_text: str) -> None:
        with self._lock:
            speculative = self.last_plan
            generation = self.generation
            utterance_id = self.utterance_id
            snapshot_id = self.snapshot_id
        self.scheduler.cancel()
        try:
            self.cache.refresh_windows()
        except Exception:
            pass
        matches = (
            speculative is not None
            and speculative.state == PlanState.SPECULATIVE
            and speculative.generation == generation
            and _same_final(speculative.transcript, final_text)
        )
        if not matches:
            with self._lock:
                self.generation += 1
                generation = self.generation
        plan = self.reconciler.commit(
            final_text=final_text,
            speculative=speculative if matches else None,
            generation=generation,
            utterance_id=utterance_id,
            snapshot_id=snapshot_id,
        )
        self.last_plan = plan
        self.current_plan = plan
        if plan.state == PlanState.COMMITTED:
            self.persist_turn(plan, "committed")
            self.bus.publish(
                Event(name="voice.plan.committed", source="voice", payload=plan.public_dict(), persist=True)
            )
            self.hub.publish("voice", {"type": "plan", "plan": plan.public_dict()})
            self._execute(plan)
            return
        if plan.state == PlanState.AWAITING_CONFIRMATION:
            self.bus.publish(
                Event(
                    name="voice.plan.awaiting_confirmation",
                    source="voice",
                    payload={
                        "plan_id": plan.plan_id,
                        "confirmations": plan.confirmations,
                        "summary": plan.say,
                    },
                    persist=True,
                )
            )
            self.hub.publish("voice", {"type": "plan", "plan": plan.public_dict()})
            self._finish_turn(plan, speak=plan.say or FIXED_CONFIRM)
            return
        self.persist_turn(plan, plan.state.value.lower())
        self.bus.publish(
            Event(
                name="voice.turn.finished",
                source="voice",
                payload={"utterance_id": plan.utterance_id, "state": plan.state.value},
                persist=True,
            )
        )
        self._finish_turn(plan, speak=plan.say or FIXED_CANNOT)

    def execute_plan(self, plan_id: str) -> VoicePlan:
        plan = self.last_plan
        if plan is None or plan.plan_id != plan_id:
            raise ApiError(404, "not_found", "Voice plan not found.")
        if plan.state != PlanState.AWAITING_CONFIRMATION:
            raise ApiError(409, "not_awaiting", "That plan is not waiting for confirmation.")
        with self._lock:
            plan.state = PlanState.COMMITTED
            self.current_plan = plan
            self.generation = plan.generation
        self.persist_turn(plan, "committed")
        self.bus.publish(Event(name="voice.plan.committed", source="voice", payload=plan.public_dict(), persist=True))
        self.hub.publish("voice", {"type": "plan", "plan": plan.public_dict()})
        self._execute(plan)
        return plan

    def _execute(self, plan: VoicePlan) -> None:
        self._first_action_at = 0.0
        result = self.executor.run(plan)
        if self._first_action_at and self._endpoint_at:
            self.latency["last_endpoint_to_action_ms"] = int((self._first_action_at - self._endpoint_at) * 1000)
        self.last_plan = result
        self.current_plan = None
        self.persist_turn(result, result.state.value.lower())
        self.bus.publish(Event(name="voice.turn.finished", source="voice", payload={"utterance_id": result.utterance_id, "state": result.state.value}, persist=True))
        self.hub.publish("voice", {"type": "plan", "plan": result.public_dict()})
        if result.state == PlanState.CANCELLED:
            self._finish_turn(result, speak=FIXED_STOPPED)
        else:
            self._finish_turn(result, speak=self._spoken_text(result))

    def _spoken_text(self, plan: VoicePlan) -> str:
        say = plan.say or FIXED_CANNOT
        for result in plan.results:
            if not result.get("ok"):
                continue
            sentence = answer_from_result(str(result.get("tool")), result.get("payload") or {}, plan.transcript)
            if sentence:
                say = sentence
        blocked_profile = any(
            action.tool == "minecraft.launch_profile" and action.lint.value == "blocked"
            for action in plan.actions
        )
        if blocked_profile and "perfil" not in say.casefold():
            say = f"{say} {FIXED_PROFILE_MISSING}".strip()
        return say[:280]

    def _finish_turn(self, plan: VoicePlan, *, speak: str) -> None:
        tools = [result.get("tool") for result in plan.results if result.get("tool")]
        self.conversation.add_turn(plan.transcript, [str(tool) for tool in tools], speak, interrupted=False)
        for result in plan.results:
            if not result.get("ok"):
                continue
            payload = result.get("payload") or {}
            if not isinstance(payload, dict):
                payload = {}
            self.conversation.apply_tool_slots(str(result.get("tool")), payload, plan.transcript)
            if result.get("tool") == "apps.launch":
                arguments = result.get("arguments") or {}
                if isinstance(arguments, dict) and arguments.get("app_id"):
                    self.conversation.set_slot("last_app_id", str(arguments["app_id"]))
        if self._running and speak:
            started = False
            try:
                started = bool(self.engine.speak(speak))
            except Exception:
                started = False
            if started:
                with self._lock:
                    self.state = SessionState.SPEAKING
                self._publish_state()
                self._speech_thread = threading.Thread(
                    target=self._wait_speech,
                    args=(self.conversation.expires_at,),
                    name="voice-speech",
                    daemon=True,
                )
                self._speech_thread.start()
                return
        self._enter_conversation()

    def _wait_speech(self, _unused: float) -> None:
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline and not self._stop.is_set():
            is_speaking = getattr(self.engine, "is_speaking", None)
            if callable(is_speaking) and not is_speaking():
                break
            if not callable(is_speaking):
                break
            time.sleep(0.05)
        self._enter_conversation()

    def _enter_conversation(self) -> None:
        timeout = int(self.settings.get("voice.conversation_timeout_seconds"))
        with self._lock:
            if self._stop.is_set():
                return
            self.conversation.expires_at = time.monotonic() + timeout
            self.state = SessionState.CONVERSATION
        self._publish_state()
        self._conversation_thread = threading.Thread(
            target=self._conversation_timeout,
            args=(self.conversation.expires_at,),
            name="voice-conversation",
            daemon=True,
        )
        self._conversation_thread.start()

    def _conversation_timeout(self, expires_at: float) -> None:
        while not self._stop.is_set():
            remaining = expires_at - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 0.25))
        with self._lock:
            if self.state != SessionState.CONVERSATION or self.conversation.expires_at != expires_at:
                return
            self.conversation.clear()
            self.state = SessionState.ARMED if self.mode == "wake" and self._wake_available() else SessionState.OFF
        self._publish_state()

    # ----- helpers -------------------------------------------------------

    def _close_capture(self) -> None:
        try:
            self.engine.close_capture()
        except Exception:
            pass

    def _stop_playback(self) -> None:
        try:
            self.engine.stop_playback()
        except Exception:
            pass

    def _wake_available(self) -> bool:
        status = _engine_status(self.engine).get("wake") or {}
        return bool(status.get("present"))

    def _cache_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.cache.refresh()
            except Exception:
                pass
            self._stop.wait(30.0)

    def _publish(self, name: str, payload: dict, *, persist: bool) -> None:
        self.bus.publish(Event(name=name, source="voice", payload=payload, persist=persist))

    def _publish_state(self) -> None:
        self.hub.publish("voice", {"type": "state", "status": self.status()})

    def status(self) -> dict:
        engine = _engine_status(self.engine)
        plan = self.last_plan.public_dict() if self.last_plan is not None else None
        return {
            "state": self.state.value,
            "mode": self.mode,
            "reason": self.reason,
            "generation": self.generation,
            "session_id": self.session_id,
            "utterance_id": self.utterance_id,
            "snapshot_id": self.snapshot_id,
            "dropped_overlap": self.dropped_overlap,
            "deferred": self.deferred,
            "partial": self.partial_text,
            "stable": self.stable_text,
            "final": self.final_text,
            "last_plan": plan,
            "latency": dict(self.latency),
            "devices": {
                "input": (engine.get("capture") or {}).get("input") or "",
                "output": (engine.get("playback") or {}).get("output") or "",
                "sink": engine.get("sink") or "",
            },
            "engine": engine,
        }


def _engine_status(engine: object) -> dict:
    status = getattr(engine, "status", None)
    if not callable(status):
        return {}
    try:
        value = status()
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _ms_since(started_at: float) -> int:
    if not started_at:
        return 0
    return int((time.monotonic() - started_at) * 1000)


def _compatible(requested: str, current: str) -> bool:
    from app.modules.voice.contracts import normalize

    left = normalize(requested)
    right = normalize(current)
    return right.startswith(left) or left.startswith(right)


def _same_final(speculative: str, final: str) -> bool:
    from app.modules.voice.contracts import normalize, same_request

    return same_request(speculative, normalize(final))


def _is_prefix(previous: str, current: str) -> bool:
    from app.modules.voice.contracts import normalize

    left = normalize(previous)
    right = normalize(current)
    return bool(left) and right.startswith(left)
