from __future__ import annotations

from pathlib import Path

from app.modules.voice.tools import apps, files, minecraft, registry, runner


def test_desktop_exec_becomes_argv(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(apps.shutil, "which", lambda name: f"/usr/bin/{name}")
    desktop = tmp_path / "modrinth-app.desktop"
    desktop.write_text(
        "[Desktop Entry]\nType=Application\nName=Modrinth App\nExec=modrinth-app %u\n",
        encoding="utf-8",
    )
    entry = apps.parse_desktop_file(desktop)
    assert entry is not None
    assert entry["id"] == "modrinth-app"
    assert entry["argv"] == ["modrinth-app"]


def test_hostile_desktop_exec_is_dropped(tmp_path) -> None:
    desktop = tmp_path / "hostile.desktop"
    desktop.write_text(
        "[Desktop Entry]\nType=Application\nName=Hostile\nExec=modrinth-app; rm -rf / %u\n",
        encoding="utf-8",
    )
    assert apps.parse_desktop_file(desktop) is None


def test_symlink_escape_fails(tmp_path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    inside = home / "documents"
    inside.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = home / "escape"
    link.symlink_to(outside, target_is_directory=True)
    assert files.resolve_allowlisted({"path": str(inside)}, home=home) == inside.resolve()
    assert files.resolve_allowlisted({"path": str(link)}, home=home) is None


def test_brightness_floor_and_volume_zero() -> None:
    assert registry.validate_arguments("display.set_brightness", {"percent": 0})[0] is None
    assert registry.validate_arguments("display.set_brightness", {"percent": 4})[0] is None
    assert registry.validate_arguments("display.set_brightness", {"percent": 5})[0] == {"percent": 5}
    assert registry.validate_arguments("audio.set_volume", {"percent": 0})[0] == {"percent": 0}


def test_power_profile_must_be_in_the_cache() -> None:
    from app.modules.voice.tools.power import parse_powerprofiles

    parsed = parse_powerprofiles(
        "* performance:\n  Driver: amd-pstate\n  balanced:\n  power-saver:\n"
    )
    assert parsed == {"active": "performance", "profiles": ["performance", "balanced", "power-saver"]}
    cache = {"binaries": {"powerprofilesctl": True}, "power": {"profiles": ["performance", "balanced"]}}
    ready, _reason, _level, _args, _timeout = registry.lint_action(
        "power.set_profile", {"profile_id": "performance"}, cache
    )
    blocked, _reason, _level, _args, _timeout = registry.lint_action(
        "power.set_profile", {"profile_id": "turbo"}, cache
    )
    assert ready.value == "ready"
    assert blocked.value == "blocked"


def test_modrinth_profiles_are_listed_not_launched(tmp_path) -> None:
    profiles = tmp_path / "profiles"
    (profiles / "Fabric 1.21.11").mkdir(parents=True)
    names = minecraft.list_profiles(profiles)
    assert names == ["Fabric 1.21.11"]
    assert minecraft.launcher_argv({"modrinth": ["modrinth-app", "--profile", "{profile}"]}, "Fabric 1.21.11") == [
        "modrinth-app",
        "--profile",
        "Fabric 1.21.11",
    ]
    cache = {
        "minecraft": {"profiles": names, "profiles_dir": str(profiles)},
        "launcher_commands": {},
    }
    lint, reason, _level, _args, _timeout = registry.lint_action(
        "minecraft.launch_profile", {"profile_name": "Fabric 1.21.11"}, cache
    )
    assert lint.value == "blocked"
    assert "command" in reason.casefold()


def test_hardware_memory_returns_the_sample_object() -> None:
    memory = {"total_bytes": 100, "available_bytes": 40, "used_bytes": 60, "usage_percent": 60.0}
    sample = {"memory": memory, "cpu": {}, "gpu": {}, "disks": [], "temperatures": []}

    class Hardware:
        def sample(self):
            return sample

    context = runner.ToolContext(cache={}, hardware=Hardware())
    result = runner.execute("hardware.memory", {}, context)
    assert result.ok
    assert result.payload["memory"] is memory


def test_apps_launch_uses_the_cached_argv_and_fake_spawn() -> None:
    spawned = []

    def spawn(argv):
        spawned.append(argv)
        return 4321

    cache = {"apps": {"modrinth-app": {"id": "modrinth-app", "name": "Modrinth App", "argv": ["modrinth-app"]}}}
    context = runner.ToolContext(cache=cache, spawn=spawn)
    result = runner.execute("apps.launch", {"app_id": "modrinth-app"}, context)
    assert result.ok
    assert spawned == [["modrinth-app"]]
    assert result.payload["pid"] == 4321


def test_game_server_start_passes_the_existing_confirmation() -> None:
    calls = []

    class Game:
        def start(self, server_id, actor, confirmation_id):
            calls.append((server_id, actor, confirmation_id))
            return {"id": server_id, "running": True}

        def stop(self, server_id, actor, confirmation_id):
            raise AssertionError("stop must not be called")

    cache = {"servers": [{"id": "s1", "name": "One", "running": False}]}
    context = runner.ToolContext(
        cache=cache,
        game=Game(),
        confirmation_ids={("game.server.start", "s1"): "conf-1"},
    )
    result = runner.execute("game.server_start", {"server_id": "s1"}, context)
    assert result.ok
    assert calls == [("s1", "user", "conf-1")]


def test_missing_window_adapter_is_blocked() -> None:
    lint, reason, _level, _args, _timeout = registry.lint_action(
        "windows.focus", {"address": "0x123"}, {"binaries": {"hyprctl": False}}
    )
    assert lint.value == "blocked"
    assert "adapter" in reason.casefold()
