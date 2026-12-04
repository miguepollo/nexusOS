from __future__ import annotations

from fastapi.testclient import TestClient

from app.modules.voice.audio.devices import EngineCallbacks
from app.modules.voice.contracts import ActionLint, PlanAction, PlanState, VoicePlan
from app.modules.voice.tools import registry


class FakeEngine:
    def __init__(self, final_text: str = "abre Modrinth") -> None:
        self.open_count = 0
        self.final_text = final_text
        self.spoken: list[str] = []
        self.stop_calls = 0
        self.shutdown_called = False
        self.callbacks = EngineCallbacks()

    def status(self) -> dict:
        return {
            "capture": {
                "available": True,
                "reason": "",
                "input": "Fake microphone",
                "open_count": self.open_count,
            },
            "stt": {"available": True, "reason": "", "model": "small"},
            "tts": {"available": False, "reason": "espeak-ng is not installed.", "voice": "es_ES-davefx-medium"},
            "vad": {"available": True, "kind": "energy"},
            "wake": {"present": False, "available": False, "reason": "Wake model is not installed."},
            "playback": {"available": False, "reason": "", "output": "Fake sink"},
            "sink": "Fake sink",
        }

    def open_capture(self, mode: str = "ptt") -> None:
        self.open_count += 1

    def close_capture(self) -> None:
        return

    def final_transcript(self) -> str:
        return self.final_text

    def speak(self, text: str) -> bool:
        self.spoken.append(text)
        return False

    def stop_playback(self) -> None:
        self.stop_calls += 1

    def is_speaking(self) -> bool:
        return False

    def shutdown(self) -> None:
        self.shutdown_called = True


def use_fake_engine(client: TestClient) -> FakeEngine:
    engine = FakeEngine()
    voice = client.app.state.ctx.voice
    voice.engine = engine
    voice.runtime.engine = engine
    voice._wire_engine_callbacks()
    return engine


def use_fake_planner(client: TestClient, actions: list[dict] | None = None) -> None:
    body = {
        "say": "Vale.",
        "clarification": None,
        "actions": actions if actions is not None else [{"tool": "hardware.memory", "arguments": {}}],
    }

    def transport(*_args, **_kwargs):
        return body

    client.app.state.ctx.voice.planner.transport = transport


def test_voice_is_disabled_by_default_and_opens_no_device(client: TestClient) -> None:
    body = client.get("/api/v1/voice/status").json()
    assert body["enabled"] is False
    assert body["state"] == "OFF"
    assert body["status"] == "unavailable"
    voice = client.app.state.ctx.voice
    assert voice.engine.open_count == 0
    assert voice.runtime.state.value == "OFF"
    assert client.get("/health").status_code == 200


def test_agent_actor_cannot_use_voice_writes(client: TestClient) -> None:
    response = client.post("/api/v1/voice/stop", headers={"X-Nexus-Actor": "agent:voice"})
    assert response.status_code == 403
    response = client.post("/api/v1/voice/ptt/down", headers={"X-Nexus-Actor": "agent:voice"})
    assert response.status_code == 403


def test_enable_ptt_and_finalize_without_opening_the_mic_at_enable(client: TestClient) -> None:
    engine = use_fake_engine(client)
    use_fake_planner(client)
    enabled = client.post("/api/v1/voice/enable")
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True
    assert enabled.json()["status"] in {"degraded", "unavailable"}
    assert client.get("/health").status_code == 200
    assert engine.open_count == 0
    down = client.post("/api/v1/voice/ptt/down")
    assert down.status_code == 200
    assert engine.open_count == 1
    assert down.json()["state"] == "CAPTURING"
    up = client.post("/api/v1/voice/ptt/up")
    assert up.status_code == 200
    plan = up.json()["last_plan"]
    assert plan is not None
    assert plan["state"] == "COMPLETED"
    assert plan["actions"][0]["tool"] == "hardware.memory"
    assert client.post("/api/v1/voice/disable").json()["enabled"] is False


def test_tools_catalog_is_the_registry(client: TestClient) -> None:
    response = client.get("/api/v1/voice/tools")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["tools"]}
    assert ids == set(registry.TOOLS)
    assert "shell" not in ids


def test_settings_profile_updates_dependent_keys(client: TestClient) -> None:
    saved = client.put("/api/v1/settings/voice.model_profile", json={"value": "lightweight"})
    assert saved.status_code == 200
    settings = client.get("/api/v1/settings").json()["settings"]
    assert settings["voice.planner_model"] == "qwen3:1.7b"
    assert settings["voice.stt_model"] == "base"
    assert settings["voice.num_ctx"] == 2048
    rejected = client.put("/api/v1/settings/voice.activation", json={"value": "always"})
    assert rejected.status_code == 400
    rejected = client.put("/api/v1/settings/voice.tts_voice", json={"value": "english"})
    assert rejected.status_code == 400


def test_confirmation_route_executes_only_after_approval(client: TestClient) -> None:
    use_fake_engine(client)
    voice = client.app.state.ctx.voice
    plan = VoicePlan(
        plan_id="plan-confirm-1",
        utterance_id="u-confirm",
        generation=voice.runtime.generation,
        state=PlanState.AWAITING_CONFIRMATION,
        mode="FINAL",
        transcript="lee la memoria",
        actions=[
            PlanAction(
                action_id="a1",
                tool="hardware.memory",
                arguments={},
                lint=ActionLint.READY,
                level=0,
                timeout_s=2.0,
            )
        ],
        confirmations=[],
    )
    created = client.post(
        "/api/v1/confirmations",
        json={"action": "voice.plan.confirm", "target": plan.plan_id, "summary": "Confirma el plan"},
    )
    assert created.status_code == 200
    plan.confirmations = [
        {"id": created.json()["id"], "action": "voice.plan.confirm", "target": plan.plan_id}
    ]
    voice.runtime.last_plan = plan
    voice.runtime.current_plan = plan
    denied = client.post(
        f"/api/v1/voice/plans/{plan.plan_id}/execute",
        headers={"X-Nexus-Actor": "agent:voice"},
    )
    assert denied.status_code == 403
    unapproved = client.post(f"/api/v1/voice/plans/{plan.plan_id}/execute")
    assert unapproved.status_code == 428
    approved = client.post(f"/api/v1/confirmations/{created.json()['id']}/approve")
    assert approved.status_code == 200
    executed = client.post(f"/api/v1/voice/plans/{plan.plan_id}/execute")
    assert executed.status_code == 200, executed.text
    assert executed.json()["plan"]["state"] == "COMPLETED"


def test_turns_endpoint_is_bounded(client: TestClient) -> None:
    assert client.get("/api/v1/voice/turns").status_code == 200
    assert client.get("/api/v1/voice/turns", params={"limit": 0}).status_code == 400
    assert client.get("/api/v1/voice/turns", params={"limit": 51}).status_code == 400


def test_speculative_plan_waits_for_release_before_running_a_tool(client: TestClient) -> None:
    import time

    calls: list[str] = []
    voice = client.app.state.ctx.voice
    original_sample = voice.hardware.sample

    def tracked_sample():
        calls.append("sample")
        return original_sample()

    voice.hardware.sample = tracked_sample
    engine = use_fake_engine(client)
    engine.final_text = "cuanta memoria estoy usando"
    use_fake_planner(client, [{"tool": "hardware.memory", "arguments": {}}])
    assert client.post("/api/v1/voice/enable").status_code == 200
    assert client.post("/api/v1/voice/ptt/down").status_code == 200
    voice.runtime.on_partial("cuanta memoria estoy usando")
    voice.runtime.on_partial("cuanta memoria estoy usando")
    for _ in range(50):
        plan = voice.runtime.last_plan
        if plan is not None and plan.state.value == "SPECULATIVE":
            break
        time.sleep(0.02)
    plan = voice.runtime.last_plan
    assert plan is not None
    assert plan.state.value == "SPECULATIVE"
    assert calls == []
    up = client.post("/api/v1/voice/ptt/up")
    assert up.status_code == 200
    assert up.json()["last_plan"]["state"] == "COMPLETED"
    assert calls
