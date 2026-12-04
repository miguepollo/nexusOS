from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from app.modules.voice.contracts import ToolResult
from app.modules.voice.tools import apps, audio_out, display, files, minecraft, power, registry, windows

ALLOW_BINARIES = frozenset(
    {
        "hyprctl",
        "wpctl",
        "pactl",
        "powerprofilesctl",
        "brightnessctl",
        "xdg-open",
        "gio",
    }
)
SHELL_METACHARACTERS = apps.SHELL_METACHARACTERS
MAX_OUTPUT = 200_000


@dataclass
class ToolContext:
    cache: dict
    hardware: object | None = None
    ai: object | None = None
    game: object | None = None
    notifications: object | None = None
    confirmation_ids: dict[tuple[str, str], str] = field(default_factory=dict)
    actor: str = "user"
    run_argv: Callable[..., tuple[int, str, str]] | None = None
    spawn: Callable[[list[str]], int] | None = None

    def run(self, argv: list[str], timeout: float) -> tuple[int, str, str]:
        runner = self.run_argv or run_argv
        return runner(argv, timeout)

    def launch(self, argv: list[str]) -> int:
        launcher = self.spawn or spawn_argv
        return launcher(argv)


def run_argv(argv: list[str], timeout: float) -> tuple[int, str, str]:
    if not isinstance(argv, (list, tuple)) or not argv:
        raise ValueError("argv must be a non-empty list.")
    command = list(argv)
    if any(not isinstance(part, str) for part in command):
        raise ValueError("argv elements must be strings.")
    if command[0] not in ALLOW_BINARIES:
        raise PermissionError("That binary is not allowlisted.")
    if command[0] == "hyprctl" and any(windows.dispatch_is_forbidden(part) for part in command[1:]):
        raise PermissionError("That Hyprland dispatcher is forbidden.")
    if any(char in part for part in command[1:] for char in SHELL_METACHARACTERS):
        raise PermissionError("Shell metacharacters are not allowed in arguments.")
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            shell=False,
        )
    except FileNotFoundError:
        return 127, "", f"{command[0]} is not installed."
    except subprocess.TimeoutExpired:
        return 124, "", "The command timed out."
    stdout = (completed.stdout or "")[:MAX_OUTPUT]
    stderr = (completed.stderr or "")[:MAX_OUTPUT]
    return completed.returncode, stdout, stderr


def spawn_argv(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not argv:
        raise ValueError("argv must be a non-empty list.")
    command = list(argv)
    if any(not isinstance(part, str) for part in command):
        raise ValueError("argv elements must be strings.")
    if any(char in part for part in command for char in SHELL_METACHARACTERS):
        raise PermissionError("Shell metacharacters are not allowed in an application command.")
    first = command[0]
    if os.path.isabs(first):
        if not Path(first).is_file():
            raise FileNotFoundError(first)
    elif shutil.which(first) is None:
        raise FileNotFoundError(first)
    process = subprocess.Popen(
        command,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        shell=False,
    )
    if process.pid <= 0:
        raise OSError("The process did not start.")
    return process.pid


def execute(
    tool_id: str,
    arguments: dict,
    ctx: ToolContext,
    timeout: float | None = None,
) -> ToolResult:
    cleaned, reason = registry.validate_arguments(tool_id, arguments)
    if cleaned is None:
        return ToolResult(ok=False, code="invalid_arguments", message=reason)
    try:
        handler = _HANDLERS.get(tool_id)
        if handler is None:
            return ToolResult(ok=False, code="unknown_tool", message="Unknown tool.")
        return handler(cleaned, ctx)
    except PermissionError as exc:
        return ToolResult(ok=False, code="forbidden", message=str(exc)[:200])
    except FileNotFoundError as exc:
        return ToolResult(ok=False, code="unavailable", message=str(exc)[:200])
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return ToolResult(ok=False, code="failed", message=f"{exc.__class__.__name__}: {str(exc)[:200]}")
    except Exception as exc:  # Adapters must never crash the executor thread.
        return ToolResult(ok=False, code="failed", message=f"{exc.__class__.__name__}: {str(exc)[:200]}")


def _cached_apps(ctx: ToolContext) -> dict:
    apps = ctx.cache.get("apps") or {}
    return apps if isinstance(apps, dict) else {}


def _apps_list(_args: dict, ctx: ToolContext) -> ToolResult:
    apps = _cached_apps(ctx)
    items = [
        {"id": app_id, "name": str(entry.get("name") or app_id)}
        for app_id, entry in sorted(apps.items())
        if isinstance(entry, dict)
    ][:200]
    return ToolResult(ok=True, code="ok", message="Listed desktop applications.", payload={"apps": items})


def _apps_launch(args: dict, ctx: ToolContext) -> ToolResult:
    entry = _cached_apps(ctx).get(args["app_id"])
    if not isinstance(entry, dict):
        return ToolResult(ok=False, code="unavailable", message="Application is not installed.")
    argv = entry.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(part, str) for part in argv):
        return ToolResult(ok=False, code="unavailable", message="Desktop entry has no launch command.")
    if any(char in part for part in argv for char in SHELL_METACHARACTERS):
        return ToolResult(ok=False, code="forbidden", message="Desktop entry contains shell operators.")
    pid = ctx.launch([str(part) for part in argv])
    if pid <= 0:
        return ToolResult(ok=False, code="failed", message="The application did not start.")
    return ToolResult(ok=True, code="ok", message="Application launched.", payload={"pid": pid})


def _windows_list(_args: dict, ctx: ToolContext) -> ToolResult:
    code, out, err = ctx.run(["hyprctl", "clients", "-j"], 1.0)
    if code != 0:
        return ToolResult(ok=False, code="unavailable", message=(err or "hyprctl failed.")[:200])
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return ToolResult(ok=False, code="failed", message="hyprctl returned invalid JSON.")
    return ToolResult(
        ok=True,
        code="ok",
        message="Listed windows.",
        payload={"windows": windows.parse_clients(data)},
    )


def _window_dispatch(args: dict, ctx: ToolContext, template: str) -> ToolResult:
    address = str(args.get("address") or "")
    if not windows.address_is_valid(address):
        return ToolResult(ok=False, code="invalid_address", message="Window address is not valid.")
    if windows.dispatch_is_forbidden(template):
        return ToolResult(ok=False, code="forbidden", message="That dispatcher is forbidden.")
    code, out, err = ctx.run(["hyprctl", "dispatch", template], 1.0)
    if code != 0 or out.strip() != "ok":
        return ToolResult(ok=False, code="failed", message=(err or out or "hyprctl did not return ok.")[:200])
    return ToolResult(ok=True, code="dispatched", message="Window dispatcher accepted.", payload={"address": address})


def _windows_focus(args: dict, ctx: ToolContext) -> ToolResult:
    return _window_dispatch(args, ctx, windows.focus_argv(args["address"])[2])


def _windows_close(args: dict, ctx: ToolContext) -> ToolResult:
    return _window_dispatch(args, ctx, windows.close_argv(args["address"])[2])


def _windows_maximize(args: dict, ctx: ToolContext) -> ToolResult:
    return _window_dispatch(args, ctx, windows.maximize_argv(args["address"], args["enabled"])[2])


def _windows_minimize(_args: dict, _ctx: ToolContext) -> ToolResult:
    return ToolResult(ok=False, code="unavailable", message="Hyprland has no minimize dispatcher.")


def _power_get(_args: dict, ctx: ToolContext) -> ToolResult:
    code, out, err = ctx.run(["powerprofilesctl", "list"], 1.0)
    if code != 0:
        return ToolResult(ok=False, code="unavailable", message=(err or "powerprofilesctl failed.")[:200])
    parsed = power.parse_powerprofiles(out)
    return ToolResult(ok=True, code="ok", message="Read the power profile.", payload=parsed)


def _power_set(args: dict, ctx: ToolContext) -> ToolResult:
    cached = ctx.cache.get("power") or {}
    if args["profile_id"] not in (cached.get("profiles") or []):
        return ToolResult(ok=False, code="unavailable", message="Power profile is not available.")
    code, _out, err = ctx.run(["powerprofilesctl", "set", args["profile_id"]], 2.0)
    if code != 0:
        return ToolResult(ok=False, code="unavailable", message=(err or "powerprofilesctl set failed.")[:200])
    observed = _power_get({}, ctx)
    if not observed.ok or observed.payload.get("active") != args["profile_id"]:
        return ToolResult(ok=False, code="verify_failed", message="The active profile did not change.")
    return ToolResult(ok=True, code="ok", message="Power profile set.", payload={"profile_id": args["profile_id"]})


def _audio_get(_args: dict, ctx: ToolContext) -> ToolResult:
    binaries = ctx.cache.get("binaries") or {}
    if binaries.get("wpctl"):
        code, out, err = ctx.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], 1.0)
        if code != 0:
            return ToolResult(ok=False, code="unavailable", message=(err or "wpctl failed.")[:200])
        volume, muted = audio_out.parse_volume(out)
        sink = str((ctx.cache.get("audio") or {}).get("sink") or "")
        return ToolResult(
            ok=True,
            code="ok",
            message="Read the default sink.",
            payload={"volume": volume, "muted": muted, "sink": sink},
        )
    if binaries.get("pactl"):
        code, out, err = ctx.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], 1.0)
        if code != 0:
            return ToolResult(ok=False, code="degraded", message=(err or "pactl failed.")[:200])
        returned = audio_out.parse_pactl_volume(out)
        muted = "muted: yes" in out.lower()
        return ToolResult(
            ok=True,
            code="degraded",
            message="Read the default sink with the pactl fallback.",
            payload={"volume": returned, "muted": muted, "sink": ""},
        )
    return ToolResult(ok=False, code="unavailable", message="No audio control binary is installed.")


def _audio_set_volume(args: dict, ctx: ToolContext) -> ToolResult:
    binaries = ctx.cache.get("binaries") or {}
    if binaries.get("wpctl"):
        value = f"{args['percent'] / 100:.2f}"
        code, _out, err = ctx.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", value], 1.0)
        if code != 0:
            return ToolResult(ok=False, code="unavailable", message=(err or "wpctl failed.")[:200])
        observed = _audio_get({}, ctx)
        volume = observed.payload.get("volume") if observed.ok else None
        if volume is None or abs(float(volume) - args["percent"] / 100) > 0.02:
            return ToolResult(ok=False, code="verify_failed", message="The sink volume did not change.")
        return ToolResult(ok=True, code="ok", message="Volume set.", payload={"percent": args["percent"]})
    if binaries.get("pactl"):
        code, _out, err = ctx.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{args['percent']}%"], 1.0)
        if code != 0:
            return ToolResult(ok=False, code="unavailable", message=(err or "pactl failed.")[:200])
        return ToolResult(ok=True, code="degraded", message="Volume set with the pactl fallback.", payload={"percent": args["percent"]})
    return ToolResult(ok=False, code="unavailable", message="No audio control binary is installed.")


def _audio_mute(args: dict, ctx: ToolContext) -> ToolResult:
    binaries = ctx.cache.get("binaries") or {}
    if binaries.get("wpctl"):
        code, _out, err = ctx.run(
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if args["muted"] else "0"],
            1.0,
        )
        if code != 0:
            return ToolResult(ok=False, code="unavailable", message=(err or "wpctl failed.")[:200])
        observed = _audio_get({}, ctx)
        if not observed.ok or bool(observed.payload.get("muted")) != args["muted"]:
            return ToolResult(ok=False, code="verify_failed", message="The sink mute state did not change.")
        return ToolResult(ok=True, code="ok", message="Mute state set.", payload={"muted": args["muted"]})
    if binaries.get("pactl"):
        code, _out, err = ctx.run(
            ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if args["muted"] else "0"],
            1.0,
        )
        if code != 0:
            return ToolResult(ok=False, code="unavailable", message=(err or "pactl failed.")[:200])
        return ToolResult(ok=True, code="degraded", message="Mute state set with the pactl fallback.", payload={"muted": args["muted"]})
    return ToolResult(ok=False, code="unavailable", message="No audio control binary is installed.")


def _brightness_device(ctx: ToolContext) -> str:
    brightness = ctx.cache.get("brightness") or {}
    return str(brightness.get("device") or display.DEFAULT_DEVICE)


def _display_get(_args: dict, ctx: ToolContext) -> ToolResult:
    device = _brightness_device(ctx)
    code, out, err = ctx.run(["brightnessctl", "-d", device, "-m"], 1.0)
    if code != 0:
        code, out, err = ctx.run(["brightnessctl", "-m"], 1.0)
    if code != 0:
        return ToolResult(ok=False, code="unavailable", message=(err or "brightnessctl failed.")[:200])
    percent = display.parse_brightness(out)
    if percent is None:
        return ToolResult(ok=False, code="failed", message="brightnessctl output was not understood.")
    return ToolResult(ok=True, code="ok", message="Read the display brightness.", payload={"percent": percent, "device": device})


def _display_set(args: dict, ctx: ToolContext) -> ToolResult:
    device = _brightness_device(ctx)
    code, _out, err = ctx.run(["brightnessctl", "-d", device, "set", f"{args['percent']}%"], 1.5)
    if code != 0:
        return ToolResult(ok=False, code="unavailable", message=(err or "Brightness cannot be changed.")[:200])
    observed = _display_get({}, ctx)
    if not observed.ok or observed.payload.get("percent") != args["percent"]:
        return ToolResult(ok=False, code="verify_failed", message="The brightness did not change.")
    return ToolResult(ok=True, code="ok", message="Brightness set.", payload={"percent": args["percent"]})


def _sample(ctx: ToolContext) -> dict:
    if ctx.hardware is None:
        raise RuntimeError("Hardware service is not available.")
    sample = ctx.hardware.sample()
    return sample if isinstance(sample, dict) else {}


def _hardware_summary(_args: dict, ctx: ToolContext) -> ToolResult:
    return ToolResult(ok=True, code="ok", message="Hardware sample.", payload=_sample(ctx))


def _hardware_part(part: str):
    def read(_args: dict, ctx: ToolContext) -> ToolResult:
        sample = _sample(ctx)
        return ToolResult(ok=True, code="ok", message=f"Hardware {part}.", payload={part: sample.get(part)})

    return read


def _hardware_disks(_args: dict, ctx: ToolContext) -> ToolResult:
    sample = _sample(ctx)
    return ToolResult(ok=True, code="ok", message="Hardware disks.", payload={"disks": sample.get("disks") or []})


def _hardware_temperatures(_args: dict, ctx: ToolContext) -> ToolResult:
    sample = _sample(ctx)
    return ToolResult(ok=True, code="ok", message="Hardware temperatures.", payload={"temperatures": sample.get("temperatures") or []})


def _directories(ctx: ToolContext) -> dict:
    directories = ctx.cache.get("directories") or {}
    return directories if isinstance(directories, dict) else {}


def _resolve_directory(directory_id: str, ctx: ToolContext) -> Path | None:
    entry = _directories(ctx).get(directory_id)
    if not isinstance(entry, dict):
        return None
    return files.resolve_allowlisted(entry)


def _files_open(args: dict, ctx: ToolContext) -> ToolResult:
    resolved = _resolve_directory(args["directory_id"], ctx)
    if resolved is None:
        return ToolResult(ok=False, code="unavailable", message="Directory is not allowlisted.")
    code, _out, err = ctx.run(["xdg-open", str(resolved)], 2.0)
    if code != 0:
        return ToolResult(ok=False, code="unavailable", message=(err or "xdg-open failed.")[:200])
    return ToolResult(ok=True, code="ok", message="Directory opened.", payload={"path": str(resolved)})


def _files_search(args: dict, ctx: ToolContext) -> ToolResult:
    root = _resolve_directory(args["directory_id"], ctx)
    if root is None:
        return ToolResult(ok=False, code="unavailable", message="Directory is not allowlisted.")
    return ToolResult(
        ok=True,
        code="ok",
        message="Search finished.",
        payload={"matches": files.search_file_names(root, args["query"])},
    )


def _minecraft_launchers(_args: dict, ctx: ToolContext) -> ToolResult:
    data = ctx.cache.get("minecraft") or {}
    return ToolResult(
        ok=True,
        code="ok",
        message="Modrinth launcher information.",
        payload={
            "modrinth_app": bool(data.get("modrinth_app")),
            "profiles_dir": data.get("profiles_dir"),
        },
    )


def _minecraft_profiles(_args: dict, ctx: ToolContext) -> ToolResult:
    data = ctx.cache.get("minecraft") or {}
    return ToolResult(
        ok=True,
        code="ok",
        message="Modrinth profile names.",
        payload={"profiles": list(data.get("profiles") or [])},
    )


def _launcher_argv(profile: str, ctx: ToolContext) -> list[str] | None:
    return minecraft.launcher_argv(ctx.cache.get("launcher_commands") or {}, profile)


def _minecraft_launch(args: dict, ctx: ToolContext) -> ToolResult:
    data = ctx.cache.get("minecraft") or {}
    if args["profile_name"] not in (data.get("profiles") or []):
        return ToolResult(ok=False, code="unavailable", message="Minecraft profile is not available.")
    argv = _launcher_argv(args["profile_name"], ctx)
    if argv is None:
        return ToolResult(ok=False, code="unavailable", message="No Modrinth launch command is configured.")
    pid = ctx.launch(argv)
    if pid <= 0:
        return ToolResult(ok=False, code="failed", message="The profile did not start.")
    return ToolResult(ok=True, code="ok", message="Minecraft profile launched.", payload={"pid": pid})


def _game_servers(_args: dict, ctx: ToolContext) -> ToolResult:
    if ctx.game is None:
        return ToolResult(ok=False, code="unavailable", message="Game service is not available.")
    servers = [
        {"id": item.get("id"), "name": item.get("name"), "running": bool(item.get("running"))}
        for item in ctx.game.list_servers()
    ]
    return ToolResult(ok=True, code="ok", message="Server profiles.", payload={"servers": servers})


def _game_server(args: dict, ctx: ToolContext, action: str) -> ToolResult:
    if ctx.game is None:
        return ToolResult(ok=False, code="unavailable", message="Game service is not available.")
    confirmation_id = ctx.confirmation_ids.get((action, args["server_id"]))
    if not confirmation_id:
        return ToolResult(ok=False, code="confirmation_required", message="This action needs confirmation.")
    if action == "game.server.start":
        record = ctx.game.start(args["server_id"], ctx.actor, confirmation_id)
    else:
        record = ctx.game.stop(args["server_id"], ctx.actor, confirmation_id)
    return ToolResult(ok=True, code="ok", message="Server action finished.", payload={"server": record})


def _nexus_agents(_args: dict, ctx: ToolContext) -> ToolResult:
    if ctx.ai is None:
        return ToolResult(ok=False, code="unavailable", message="AI service is not available.")
    profiles = [
        {"id": item.get("id"), "name": item.get("name"), "model": item.get("model")}
        for item in ctx.ai.list_profiles()
    ]
    return ToolResult(ok=True, code="ok", message="Agent profiles.", payload={"profiles": profiles})


def _nexus_agent_launch(args: dict, ctx: ToolContext) -> ToolResult:
    if ctx.ai is None:
        return ToolResult(ok=False, code="unavailable", message="AI service is not available.")
    profile = next((item for item in ctx.ai.list_profiles() if item.get("id") == args["profile_id"]), None)
    if profile is None:
        return ToolResult(ok=False, code="unavailable", message="Agent profile is not available.")
    task = ctx.ai.create_task(
        profile_id=args["profile_id"],
        model=str(profile.get("model") or ""),
        prompt=args["prompt"],
    )
    return ToolResult(ok=True, code="ok", message="Agent task started.", payload={"task_id": task.get("id")})


def _nexus_tasks(args: dict, ctx: ToolContext) -> ToolResult:
    if ctx.ai is None:
        return ToolResult(ok=False, code="unavailable", message="AI service is not available.")
    tasks = [
        {"id": item.get("id"), "status": item.get("status"), "model": item.get("model")}
        for item in ctx.ai.list_tasks(args["limit"], 0)
    ]
    return ToolResult(ok=True, code="ok", message="Agent tasks.", payload={"tasks": tasks})


def _nexus_alerts(_args: dict, ctx: ToolContext) -> ToolResult:
    if ctx.notifications is None:
        return ToolResult(ok=False, code="unavailable", message="Notification service is not available.")
    items = [
        {"title": item.get("title"), "level": item.get("level")}
        for item in ctx.notifications.list_recent(limit=5, unread_only=True)
    ]
    return ToolResult(
        ok=True,
        code="ok",
        message="Unread notifications.",
        payload={"unread": ctx.notifications.unread_count(), "items": items},
    )


def _empty(handler):
    def run(_args: dict, ctx: ToolContext) -> ToolResult:
        return handler(_args, ctx)

    return run


_HANDLERS: dict[str, Callable[[dict, ToolContext], ToolResult]] = {
    "apps.list": _apps_list,
    "apps.launch": _apps_launch,
    "windows.list": _windows_list,
    "windows.focus": _windows_focus,
    "windows.maximize": _windows_maximize,
    "windows.minimize": _windows_minimize,
    "windows.close": _windows_close,
    "power.get": _power_get,
    "power.set_profile": _power_set,
    "audio.get": _audio_get,
    "audio.set_volume": _audio_set_volume,
    "audio.mute": _audio_mute,
    "display.get_brightness": _display_get,
    "display.set_brightness": _display_set,
    "hardware.summary": _hardware_summary,
    "hardware.cpu": _hardware_part("cpu"),
    "hardware.memory": _hardware_part("memory"),
    "hardware.gpu": _hardware_part("gpu"),
    "hardware.disks": _hardware_disks,
    "hardware.temperatures": _hardware_temperatures,
    "files.open_directory": _files_open,
    "files.search": _files_search,
    "minecraft.launchers": _minecraft_launchers,
    "minecraft.profiles": _minecraft_profiles,
    "minecraft.launch_profile": _minecraft_launch,
    "game.servers": _game_servers,
    "game.server_start": lambda args, ctx: _game_server(args, ctx, "game.server.start"),
    "game.server_stop": lambda args, ctx: _game_server(args, ctx, "game.server.stop"),
    "nexus.agents": _nexus_agents,
    "nexus.agent_launch": _nexus_agent_launch,
    "nexus.tasks": _nexus_tasks,
    "nexus.alerts": _nexus_alerts,
}


def desktop_field_codes(argv: Iterable[str]) -> list[str]:
    """Backwards-compatible alias for the desktop entry parser."""
    return apps.desktop_field_codes(list(argv))


def split_desktop_exec(value: str) -> list[str] | None:
    """Backwards-compatible alias for the desktop entry parser."""
    return apps.split_desktop_exec(value)


run = execute
