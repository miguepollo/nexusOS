from __future__ import annotations

from pathlib import Path

import pytest

from app.core.records import SENSITIVE_ACTIONS
from app.modules.ai.service import SAFE_TOOLS
from app.modules.voice.contracts import ActionLint, PlanState, ToolResult
from app.modules.voice.executor import Executor
from app.modules.voice.reconcile import Reconciler, lint_plan
from app.modules.voice.tools import registry, runner, windows

VOICE_ROOT = Path(__file__).resolve().parents[1] / "app" / "modules" / "voice"


def test_no_shell_true_anywhere_in_voice() -> None:
    offenders = []
    for path in VOICE_ROOT.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "shell=True" in text:
            offenders.append(str(path))
    assert offenders == []


def test_planner_source_does_not_reference_execution_modules() -> None:
    source = (VOICE_ROOT / "planner.py").read_text(encoding="utf-8")
    assert "tools.runner" not in source
    assert "executor" not in source


def test_runner_rejects_sudo_and_unlisted_binaries() -> None:
    with pytest.raises(PermissionError):
        runner.run_argv(["sudo", "powerprofilesctl", "set", "performance"], 1.0)
    with pytest.raises(PermissionError):
        runner.run_argv(["bash", "-c", "true"], 1.0)
    assert "sudo" not in runner.ALLOW_BINARIES


def test_window_address_regex_rejects_shell_text() -> None:
    cache = {
        "binaries": {"hyprctl": True},
        "windows": {"0x123abc": {"address": "0x123abc"}},
    }
    lint, reason, level, _cleaned, _timeout = registry.lint_action(
        "windows.close", {"address": "0x12; rm -rf /"}, cache
    )
    assert lint.value == "blocked"
    assert level == 2
    assert "address" in reason.casefold()
    assert not windows.address_is_valid("0x12; rm")


def test_hyprland_forbidden_dispatchers_cannot_be_built() -> None:
    assert windows.dispatch_is_forbidden("hl.dsp.exec_cmd({ command = 'rm -rf /' })")
    assert windows.dispatch_is_forbidden("hl.dsp.window.kill({ window = '0x1' })")
    assert windows.dispatch_is_forbidden("hl.dsp.window.signal({ window = '0x1' })")
    assert not windows.dispatch_is_forbidden(windows.focus_argv("0xabc")[2])


def test_sensitive_actions_and_safe_tools_are_separate() -> None:
    assert "voice.plan.confirm" in SENSITIVE_ACTIONS
    assert "shell" not in SAFE_TOOLS
    assert set(SAFE_TOOLS) == {"clock.now", "hardware.summary", "system.overview", "notifications.unread"}


def test_registry_has_no_shell_tool() -> None:
    assert registry.get("shell") is None
    assert registry.get("exec") is None
    assert "sudo" not in registry.TOOLS


def test_speculative_partial_spawns_nothing() -> None:
    cache = {
        "apps": {"modrinth-app": {"id": "modrinth-app", "name": "Modrinth App", "argv": ["modrinth-app"]}},
        "binaries": {"powerprofilesctl": True},
        "power": {"active": "balanced", "profiles": ["performance", "balanced"]},
    }
    raw = {
        "say": "Vale.",
        "clarification": None,
        "actions": [
            {"tool": "apps.launch", "arguments": {"app_id": "modrinth-app"}},
            {"tool": "power.set_profile", "arguments": {"profile_id": "performance"}},
        ],
    }
    plan = lint_plan(
        raw,
        mode="SPECULATIVE",
        transcript="abre modrinth y pon rendimiento",
        cache=cache,
        generation=3,
        utterance_id="u-sec",
    )
    assert plan.state == PlanState.SPECULATIVE
    assert all(action.lint == ActionLint.READY for action in plan.actions)

    spawned: list[list[str]] = []
    commands: list[list[str]] = []

    def spawn(argv):
        spawned.append(list(argv))
        return 1

    def run(argv, _timeout):
        commands.append(list(argv))
        return 0, "* performance:\n  balanced:\n", ""

    assert spawned == []
    assert commands == []
    context = runner.ToolContext(cache=cache, spawn=spawn, run_argv=run)
    committed = Reconciler(
        lambda: cache,
        lambda _text: (_ for _ in ()).throw(AssertionError("planner must not be called")),
    ).commit(
        final_text="abre modrinth y pon rendimiento",
        speculative=plan,
        generation=3,
        utterance_id="u-sec",
        snapshot_id=1,
    )
    assert committed.state == PlanState.COMMITTED
    assert spawned == []
    assert commands == []
    result = Executor(
        lambda action: runner.execute(action.tool, action.arguments, context),
        lambda: 3,
    ).run(committed)
    assert result.state == PlanState.COMPLETED
    assert spawned == [["modrinth-app"]]
    assert ["powerprofilesctl", "set", "performance"] in commands
