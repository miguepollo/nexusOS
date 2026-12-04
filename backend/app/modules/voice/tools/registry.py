from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.modules.voice.contracts import ActionLint

WINDOW_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]+$")
DIRECTORY_ID_RE = re.compile(r"^[a-z0-9-]{1,32}$")

FORBIDDEN_TOOL_IDS = frozenset(
    {
        "shell",
        "terminal",
        "sudo",
        "pkexec",
        "bash",
        "sh",
        "system.run",
        "files.delete",
        "files.write",
        "network.discover",
        "ai.model.delete",
        "hyprctl",
        "exec",
    }
)


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AppsListArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AppLaunchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_id: str = Field(min_length=1, max_length=80)


class WindowAddressArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str = Field(min_length=3, max_length=32)


class WindowMaximizeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str = Field(min_length=3, max_length=32)
    enabled: bool


class PowerSetArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1, max_length=40)


class AudioVolumeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    percent: int = Field(ge=0, le=100)


class AudioMuteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    muted: bool


class BrightnessSetArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    percent: int = Field(ge=5, le=100)


class FileOpenArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    directory_id: str = Field(min_length=1, max_length=32)


class FileSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    directory_id: str = Field(min_length=1, max_length=32)
    query: str = Field(min_length=1, max_length=40)

    def model_post_init(self, _context: object) -> None:
        if "/" in self.query or "\x00" in self.query:
            raise ValueError("query cannot contain a slash or a null character")


class MinecraftLaunchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_name: str = Field(min_length=1, max_length=80)


class ServerArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_id: str = Field(min_length=1, max_length=64)


class AgentLaunchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1, max_length=64)
    prompt: str = Field(min_length=1, max_length=2000)


class TasksArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=5, ge=1, le=10)


@dataclass(frozen=True)
class ToolSpec:
    id: str
    level: int
    timeout_s: float
    platforms: str
    args_model: type[BaseModel]
    description: str

    def catalog_entry(self) -> dict:
        return {
            "id": self.id,
            "level": self.level,
            "timeout_s": self.timeout_s,
            "platforms": self.platforms,
            "description": self.description,
            "arguments": self.args_model.model_json_schema(),
        }


_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec("apps.list", 0, 1.0, "linux", AppsListArgs, "List installed desktop applications."),
    ToolSpec("apps.launch", 1, 2.0, "linux", AppLaunchArgs, "Launch a desktop application by its desktop id."),
    ToolSpec("windows.list", 0, 1.0, "hyprland", EmptyArgs, "List mapped Hyprland windows."),
    ToolSpec("windows.focus", 1, 1.0, "hyprland", WindowAddressArgs, "Focus one Hyprland window."),
    ToolSpec("windows.maximize", 1, 1.0, "hyprland", WindowMaximizeArgs, "Set or unset a Hyprland window maximized."),
    ToolSpec("windows.minimize", 1, 1.0, "hyprland", WindowAddressArgs, "Minimize a window when the adapter supports it."),
    ToolSpec("windows.close", 2, 1.0, "hyprland", WindowAddressArgs, "Ask a window to close gracefully."),
    ToolSpec("power.get", 0, 1.0, "linux", EmptyArgs, "Read the active power profile."),
    ToolSpec("power.set_profile", 1, 2.0, "linux", PowerSetArgs, "Set an available power profile."),
    ToolSpec("audio.get", 0, 1.0, "pipewire", EmptyArgs, "Read the default sink volume."),
    ToolSpec("audio.set_volume", 1, 1.0, "pipewire", AudioVolumeArgs, "Set the default sink volume percent."),
    ToolSpec("audio.mute", 1, 1.0, "pipewire", AudioMuteArgs, "Mute or unmute the default sink."),
    ToolSpec("display.get_brightness", 0, 1.0, "linux", EmptyArgs, "Read the display brightness percent."),
    ToolSpec("display.set_brightness", 1, 1.5, "linux", BrightnessSetArgs, "Set the display brightness percent."),
    ToolSpec("hardware.summary", 0, 2.0, "linux", EmptyArgs, "Return the hardware sample unchanged."),
    ToolSpec("hardware.cpu", 0, 2.0, "linux", EmptyArgs, "Return the CPU part of the hardware sample."),
    ToolSpec("hardware.memory", 0, 2.0, "linux", EmptyArgs, "Return the memory part of the hardware sample."),
    ToolSpec("hardware.gpu", 0, 2.0, "linux", EmptyArgs, "Return the GPU part of the hardware sample."),
    ToolSpec("hardware.disks", 0, 2.0, "linux", EmptyArgs, "Return the disks part of the hardware sample."),
    ToolSpec("hardware.temperatures", 0, 2.0, "linux", EmptyArgs, "Return the temperatures part of the hardware sample."),
    ToolSpec("files.open_directory", 1, 2.0, "linux", FileOpenArgs, "Open one allowlisted directory."),
    ToolSpec("files.search", 0, 2.0, "linux", FileSearchArgs, "Search file names inside one allowlisted directory."),
    ToolSpec("minecraft.launchers", 0, 0.5, "linux", EmptyArgs, "Report the Modrinth application and profiles directory."),
    ToolSpec("minecraft.profiles", 0, 0.5, "linux", EmptyArgs, "List Modrinth profile directory names."),
    ToolSpec("minecraft.launch_profile", 2, 3.0, "linux", MinecraftLaunchArgs, "Launch a Modrinth profile with the saved command."),
    ToolSpec("game.servers", 0, 0.5, "linux", EmptyArgs, "List NEXUS Minecraft server profiles."),
    ToolSpec("game.server_start", 2, 8.0, "linux", ServerArgs, "Start a NEXUS Minecraft server after confirmation."),
    ToolSpec("game.server_stop", 2, 6.0, "linux", ServerArgs, "Stop a NEXUS Minecraft server after confirmation."),
    ToolSpec("nexus.agents", 0, 0.5, "linux", EmptyArgs, "List local agent profiles."),
    ToolSpec("nexus.agent_launch", 1, 1.0, "linux", AgentLaunchArgs, "Start a read-only agent task."),
    ToolSpec("nexus.tasks", 0, 0.5, "linux", TasksArgs, "List recent agent tasks."),
    ToolSpec("nexus.alerts", 0, 0.5, "linux", EmptyArgs, "Read unread notifications."),
)

TOOLS: dict[str, ToolSpec] = {spec.id: spec for spec in _SPECS}

PLATFORMS = {
    "apps.list": "Any Linux with desktop application directories",
    "apps.launch": "Linux with a parsed desktop file",
    "windows.list": "Hyprland 0.57 adapter",
    "windows.focus": "Hyprland 0.57 adapter",
    "windows.maximize": "Hyprland 0.57 adapter",
    "windows.minimize": "No supported adapter",
    "windows.close": "Hyprland 0.57 adapter",
    "power.get": "powerprofilesctl",
    "power.set_profile": "powerprofilesctl",
    "audio.get": "wpctl or pactl",
    "audio.set_volume": "wpctl or pactl",
    "audio.mute": "wpctl or pactl",
    "display.get_brightness": "brightnessctl",
    "display.set_brightness": "brightnessctl",
    "hardware.summary": "Linux /proc and /sys",
    "hardware.cpu": "Linux /proc and /sys",
    "hardware.memory": "Linux /proc and /sys",
    "hardware.gpu": "Linux /proc and /sys",
    "hardware.disks": "Linux /proc and /sys",
    "hardware.temperatures": "Linux /proc and /sys",
    "files.open_directory": "Linux with xdg-open",
    "files.search": "Linux",
    "minecraft.launchers": "Linux",
    "minecraft.profiles": "Linux",
    "minecraft.launch_profile": "Linux with a saved launcher command",
    "game.servers": "NEXUS game module",
    "game.server_start": "NEXUS game module",
    "game.server_stop": "NEXUS game module",
    "nexus.agents": "NEXUS AI module",
    "nexus.agent_launch": "NEXUS AI module",
    "nexus.tasks": "NEXUS AI module",
    "nexus.alerts": "NEXUS notifications",
}


def get(tool_id: str) -> ToolSpec | None:
    return TOOLS.get(tool_id)


class Registry:
    """Small object facade for callers that prefer a registry instance."""

    def get(self, tool_id: str) -> ToolSpec | None:
        return get(tool_id)

    def catalog(self) -> list[dict]:
        return catalog()

    def lint_action(self, tool_id: str, arguments: object, cache: Mapping[str, object]):
        return lint_action(tool_id, arguments, cache)

    def prompt_catalog(self, cache: Mapping[str, object]) -> list[str]:
        return prompt_catalog(cache)


REGISTRY = Registry()
TOOL_REGISTRY = TOOLS
ToolRegistry = Registry


def catalog() -> list[dict]:
    entries = []
    for spec in _SPECS:
        entry = spec.catalog_entry()
        entry["platforms"] = PLATFORMS.get(spec.id, spec.platforms)
        entries.append(entry)
    return entries


def prompt_catalog(cache: Mapping[str, object]) -> list[str]:
    """One line per registered tool for the planner user message."""
    binaries = cache.get("binaries") or {}
    apps = cache.get("apps") or {}
    power = cache.get("power") or {}
    minecraft = cache.get("minecraft") or {}
    directories = cache.get("directories") or {}
    launch_commands = cache.get("launcher_commands") or {}
    servers = cache.get("servers") or []
    profiles = cache.get("ai_profiles") or []
    lines = []
    for spec in _SPECS:
        args = ",".join(spec.args_model.model_fields) or "-"
        available = True
        if spec.id.startswith("windows."):
            available = bool(binaries.get("hyprctl")) and spec.id != "windows.minimize"
        elif spec.id == "apps.launch":
            available = bool(apps)
        elif spec.id.startswith("power."):
            available = bool(binaries.get("powerprofilesctl"))
            if spec.id == "power.set_profile":
                available = available and bool(power.get("profiles"))
        elif spec.id.startswith("audio."):
            available = bool(binaries.get("wpctl") or binaries.get("pactl"))
        elif spec.id.startswith("display."):
            available = bool(binaries.get("brightnessctl"))
        elif spec.id in {"files.open_directory", "files.search"}:
            available = bool(directories)
        elif spec.id in {"minecraft.profiles", "minecraft.launchers"}:
            available = bool(minecraft.get("profiles_dir"))
        elif spec.id == "minecraft.launch_profile":
            available = bool(launch_commands.get("modrinth")) and bool(minecraft.get("profiles"))
        elif spec.id in {"game.server_start", "game.server_stop"}:
            available = bool(servers)
        elif spec.id in {"nexus.agents", "nexus.agent_launch"}:
            available = bool(profiles)
        lines.append(
            f"{spec.id} level={spec.level} args={args} available={'true' if available else 'false'}"
        )
    return lines



def validate_arguments(tool_id: str, arguments: object) -> tuple[dict | None, str]:
    spec = TOOLS.get(tool_id)
    if spec is None:
        return None, "Unknown tool."
    if not isinstance(arguments, dict):
        return None, "Arguments must be an object."
    try:
        model = spec.args_model.model_validate(arguments)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        message = str(first.get("msg", "Invalid arguments."))
        return None, message[:200]
    return model.model_dump(), ""


def lint_action(tool_id: str, arguments: object, cache: Mapping[str, object]) -> tuple[ActionLint, str, int, dict, float]:
    """Validate one model action against the registry and read-only cache."""
    if tool_id in FORBIDDEN_TOOL_IDS:
        return ActionLint.REJECTED, "That tool is not available.", 3, {}, 1.0
    spec = TOOLS.get(tool_id)
    if spec is None:
        return ActionLint.REJECTED, "Unknown tool.", 3, {}, 1.0
    cleaned, reason = validate_arguments(tool_id, arguments)
    if cleaned is None:
        return ActionLint.REJECTED, reason, spec.level, {}, spec.timeout_s
    lint, reason = _availability(tool_id, cleaned, cache)
    return lint, reason, spec.level, cleaned, spec.timeout_s


def _availability(tool_id: str, args: dict, cache: Mapping[str, object]) -> tuple[ActionLint, str]:
    binaries = cache.get("binaries") or {}
    if not isinstance(binaries, Mapping):
        binaries = {}
    apps = cache.get("apps") or {}
    windows = cache.get("windows")
    power = cache.get("power") or {}
    minecraft = cache.get("minecraft") or {}
    servers = cache.get("servers") or []
    profiles = cache.get("ai_profiles") or []
    directories = cache.get("directories") or {}
    launch_commands = cache.get("launcher_commands") or {}

    if tool_id == "apps.list":
        return ActionLint.READY, ""
    if tool_id == "apps.launch":
        if args["app_id"] not in apps:
            return ActionLint.BLOCKED, "Application is not installed."
        return ActionLint.READY, ""
    if tool_id.startswith("windows."):
        if not binaries.get("hyprctl"):
            return ActionLint.BLOCKED, "No supported window adapter."
        if tool_id == "windows.list":
            return ActionLint.READY, ""
        if tool_id == "windows.minimize":
            return ActionLint.BLOCKED, "Hyprland has no minimize dispatcher."
        address = args["address"]
        if not WINDOW_ADDRESS_RE.fullmatch(address):
            return ActionLint.BLOCKED, "Window address is not valid."
        if windows is None or address not in windows:
            return ActionLint.BLOCKED, "Window is not in the current list."
        return ActionLint.READY, ""
    if tool_id == "power.get":
        if not binaries.get("powerprofilesctl"):
            return ActionLint.BLOCKED, "powerprofilesctl is not installed."
        return ActionLint.READY, ""
    if tool_id == "power.set_profile":
        if not binaries.get("powerprofilesctl"):
            return ActionLint.BLOCKED, "powerprofilesctl is not installed."
        if args["profile_id"] not in (power.get("profiles") or []):
            return ActionLint.BLOCKED, "Power profile is not available."
        return ActionLint.READY, ""
    if tool_id.startswith("audio."):
        if not (binaries.get("wpctl") or binaries.get("pactl")):
            return ActionLint.BLOCKED, "No audio control binary is installed."
        return ActionLint.READY, ""
    if tool_id.startswith("display."):
        if not binaries.get("brightnessctl"):
            return ActionLint.BLOCKED, "brightnessctl is not installed."
        if tool_id == "display.set_brightness":
            brightness = cache.get("brightness") or {}
            if brightness.get("write") is False:
                return ActionLint.BLOCKED, "Brightness cannot be changed for this user."
        return ActionLint.READY, ""
    if tool_id.startswith("hardware."):
        return ActionLint.READY, ""
    if tool_id in {"files.open_directory", "files.search"}:
        entry = directories.get(args["directory_id"])
        if entry is None:
            return ActionLint.BLOCKED, "Directory is not allowlisted."
        if not entry.get("exists"):
            return ActionLint.BLOCKED, "Directory is not readable."
        return ActionLint.READY, ""
    if tool_id == "minecraft.launchers":
        return ActionLint.READY, ""
    if tool_id == "minecraft.profiles":
        if not minecraft.get("profiles_dir"):
            return ActionLint.BLOCKED, "Modrinth profiles directory is not available."
        return ActionLint.READY, ""
    if tool_id == "minecraft.launch_profile":
        if not launch_commands.get("modrinth"):
            return ActionLint.BLOCKED, "No Modrinth launch command is configured."
        if args["profile_name"] not in (minecraft.get("profiles") or []):
            return ActionLint.BLOCKED, "Minecraft profile is not available."
        return ActionLint.READY, ""
    if tool_id == "game.servers":
        return ActionLint.READY, ""
    if tool_id in {"game.server_start", "game.server_stop"}:
        server = next((item for item in servers if item.get("id") == args["server_id"]), None)
        if server is None:
            return ActionLint.BLOCKED, "Server profile is not available."
        if tool_id == "game.server_start" and server.get("running"):
            return ActionLint.BLOCKED, "Server is already running."
        if tool_id == "game.server_stop" and not server.get("running"):
            return ActionLint.BLOCKED, "Server is not running."
        return ActionLint.READY, ""
    if tool_id == "nexus.agents":
        return ActionLint.READY, ""
    if tool_id == "nexus.agent_launch":
        if args["profile_id"] not in {item.get("id") for item in profiles if isinstance(item, dict)}:
            return ActionLint.BLOCKED, "Agent profile is not available."
        return ActionLint.READY, ""
    if tool_id == "nexus.tasks":
        return ActionLint.READY, ""
    if tool_id == "nexus.alerts":
        return ActionLint.READY, ""
    return ActionLint.REJECTED, "Unknown tool.", 
