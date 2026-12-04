from __future__ import annotations

from uuid import uuid4

import pytest

from app.modules.voice.contracts import ActionLint, PlanAction, PlanState, ToolResult, VoicePlan
from app.modules.voice.executor import Executor
from app.modules.voice.planner import PlannerResult, PlannerScheduler
from app.modules.voice.reconcile import Reconciler, lint_plan
from app.modules.voice.tools import runner

CACHE = {
    "apps": {"modrinth-app": {"id": "modrinth-app", "name": "Modrinth App", "argv": ["modrinth-app"]}},
    "binaries": {"powerprofilesctl": True, "hyprctl": True, "wpctl": True},
    "power": {"active": "balanced", "profiles": ["performance", "balanced", "power-saver"]},
    "minecraft": {"modrinth_app": True, "profiles_dir": "/tmp/profiles", "profiles": ["Fabric 1.21.11"]},
    "launcher_commands": {},
    "windows": {"0x123abc": {"address": "0x123abc", "title": "Editor"}},
}


def _raw(*actions: dict) -> dict:
    return {"say": "Vale, lo preparo.", "clarification": None, "actions": list(actions)}


def _speculative(text: str = "abre modrinth ejecuta mi perfil pvp y pon el ordenador en rendimiento") -> VoicePlan:
    return lint_plan(
        _raw(
            {"tool": "apps.launch", "arguments": {"app_id": "modrinth-app"}},
            {"tool": "minecraft.launch_profile", "arguments": {"profile_name": "PvP"}},
            {"tool": "power.set_profile", "arguments": {"profile_id": "performance"}},
        ),
        mode="SPECULATIVE",
        transcript=text,
        cache=CACHE,
        generation=4,
        utterance_id="u1",
        snapshot_id=3,
    )


def test_scheduler_ignores_a_short_extension_and_cancels_a_long_one() -> None:
    scheduler = PlannerScheduler(min_interval_ms=0)
    token = scheduler.begin("abre modrinth")
    assert scheduler.cancel_if_diverged("abre modrinth y") is False
    assert token.cancelled is False
    assert scheduler.take_pending() == "abre modrinth y"
    assert scheduler.cancel_if_diverged("abre modrinth y pon el ordenador en rendimiento") is True
    assert token.cancelled is True


def test_scheduler_does_not_repeat_the_same_normalized_text() -> None:
    scheduler = PlannerScheduler(min_interval_ms=0)
    scheduler.begin("abre modrinth")
    scheduler.finish(scheduler.in_flight.token)
    decision = scheduler.note_snapshot("NEXUS, abre Modrinth.")
    assert decision.kind == "duplicate"


def test_worked_example_runs_only_after_commit() -> None:
    speculative = _speculative()
    spawns: list[str] = []

    def planner_call(_text: str) -> PlannerResult:
        raise AssertionError("a matching final transcript must not call the planner again")

    reconciler = Reconciler(lambda: CACHE, planner_call)
    committed = reconciler.commit(
        final_text="abre Modrinth ejecuta mi perfil PvP y pon el ordenador en rendimiento",
        speculative=speculative,
        generation=4,
        utterance_id="u1",
        snapshot_id=3,
    )
    assert committed.state == PlanState.COMMITTED
    assert spawns == []
    assert [action.lint for action in committed.actions] == [
        ActionLint.READY,
        ActionLint.BLOCKED,
        ActionLint.READY,
    ]

    def run_action(action):
        spawns.append(action.tool)
        return ToolResult(ok=True, code="ok", message="ok", payload={})

    executor = Executor(run_action, lambda: committed.generation)
    result = executor.run(committed)
    assert result.state == PlanState.COMPLETED
    assert spawns == ["apps.launch", "power.set_profile"]
    assert not any("PvP" in item for item in spawns)


def test_shortened_final_transcript_uses_a_final_planner_call() -> None:
    calls: list[str] = []

    def planner_call(text: str) -> PlannerResult:
        calls.append(text)
        return PlannerResult(
            object=_raw({"tool": "apps.launch", "arguments": {"app_id": "modrinth-app"}}),
            requested_text=text,
            generation=9,
            utterance_id="u2",
            mode="FINAL",
        )

    reconciler = Reconciler(lambda: CACHE, planner_call)
    committed = reconciler.commit(
        final_text="abre Modrinth",
        speculative=_speculative(),
        generation=8,
        utterance_id="u2",
        snapshot_id=2,
    )
    assert calls == ["abre Modrinth"]
    assert committed.state == PlanState.COMMITTED
    assert [action.tool for action in committed.actions] == ["apps.launch"]


def test_executor_refuses_a_speculative_plan() -> None:
    plan = _speculative()
    assert plan.state == PlanState.SPECULATIVE
    executor = Executor(lambda _action: ToolResult(ok=True, code="ok", message="ok", payload={}), lambda: plan.generation)
    with pytest.raises(RuntimeError):
        executor.run(plan)


def test_ready_level_two_action_wait_for_confirmation() -> None:
    raw = _raw({"tool": "windows.close", "arguments": {"address": "0x123abc"}})
    speculative = lint_plan(
        raw,
        mode="SPECULATIVE",
        transcript="cierra el editor",
        cache=CACHE,
        generation=1,
        utterance_id="u3",
    )
    created = []

    def confirmations(plan):
        created.append(plan.plan_id)
        return [{"id": "c1", "action": "voice.plan.confirm", "target": plan.plan_id}]

    reconciler = Reconciler(lambda: CACHE, lambda text: PlannerResult(raw, text, 1, "u3", "FINAL"), confirmations)
    committed = reconciler.commit(
        final_text="cierra el editor",
        speculative=speculative,
        generation=1,
        utterance_id="u3",
        snapshot_id=1,
    )
    assert committed.state == PlanState.AWAITING_CONFIRMATION
    assert created == [committed.plan_id]
    executor = Executor(lambda _action: ToolResult(ok=True, code="ok", message="ok", payload={}), lambda: 1)
    with pytest.raises(RuntimeError):
        executor.run(committed)


def test_blocked_level_two_does_not_block_the_rest() -> None:
    raw = _raw(
        {"tool": "apps.launch", "arguments": {"app_id": "modrinth-app"}},
        {"tool": "minecraft.launch_profile", "arguments": {"profile_name": "PvP"}},
    )
    plan = lint_plan(
        raw,
        mode="FINAL",
        transcript="abre modrinth y ejecuta pvp",
        cache=CACHE,
        generation=2,
        utterance_id="u4",
    )
    reconciler = Reconciler(lambda: CACHE, lambda text: PlannerResult(raw, text, 2, "u4", "FINAL"))
    committed = reconciler.commit(
        final_text="abre modrinth y ejecuta pvp",
        speculative=None,
        generation=2,
        utterance_id="u4",
        snapshot_id=1,
    )
    assert committed.state == PlanState.COMMITTED
    assert plan.actions[1].lint == ActionLint.BLOCKED


def test_generation_change_stops_before_the_second_action() -> None:
    generation = [0]

    def run_action(action):
        generation[0] += 1
        return ToolResult(ok=True, code="ok", message="ok", payload={})

    plan = VoicePlan(
        plan_id=str(uuid4()),
        utterance_id="u5",
        generation=0,
        state=PlanState.COMMITTED,
        actions=[
            PlanAction(
                action_id="a1",
                tool="apps.launch",
                arguments={"app_id": "modrinth-app"},
                lint=ActionLint.READY,
                level=1,
            ),
            PlanAction(
                action_id="a2",
                tool="power.set_profile",
                arguments={"profile_id": "performance"},
                lint=ActionLint.READY,
                level=1,
            ),
        ],
    )
    result = Executor(run_action, lambda: generation[0]).run(plan)
    assert result.state == PlanState.CANCELLED
    assert len(plan.results) == 1


def test_speculative_partial_does_not_spawn_modrinth_or_powerprofilesctl() -> None:
    spawned: list[list[str]] = []
    run_calls: list[list[str]] = []

    def spawn(argv):
        spawned.append(list(argv))
        return 999

    def run(argv, _timeout):
        run_calls.append(list(argv))
        if argv[:2] == ["powerprofilesctl", "set"]:
            return 0, "", ""
        return 0, "* performance:\n  balanced:\n  power-saver:\n", ""

    raw = _raw(
        {"tool": "apps.launch", "arguments": {"app_id": "modrinth-app"}},
        {"tool": "power.set_profile", "arguments": {"profile_id": "performance"}},
    )
    speculative = lint_plan(
        raw,
        mode="SPECULATIVE",
        transcript="abre Modrinth y pon el ordenador en rendimiento",
        cache=CACHE,
        generation=7,
        utterance_id="u7",
    )
    assert spawned == []
    assert run_calls == []
    assert all(action.lint == ActionLint.READY for action in speculative.actions)

    reconciler = Reconciler(lambda: CACHE, lambda _text: PlannerResult(None, "", 7, "u7", "FINAL"))
    committed = reconciler.commit(
        final_text="abre Modrinth y pon el ordenador en rendimiento",
        speculative=speculative,
        generation=7,
        utterance_id="u7",
        snapshot_id=2,
    )
    assert committed.state == PlanState.COMMITTED
    assert spawned == []
    assert run_calls == []

    context = runner.ToolContext(cache=CACHE, spawn=spawn, run_argv=run)
    executed = Executor(
        lambda action: runner.execute(action.tool, action.arguments, context),
        lambda: committed.generation,
    ).run(committed)
    assert executed.state == PlanState.COMPLETED
    assert spawned == [["modrinth-app"]]
    assert ["powerprofilesctl", "set", "performance"] in run_calls
    assert not any("PvP" in part for argv in spawned for part in argv)
