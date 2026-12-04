from __future__ import annotations

from pathlib import Path

MAX_PROFILE_NAME = 80
SHELL_METACHARACTERS = frozenset({";", "|", "&", "`", "$", ">", "<", "\n", "\r", "\x00"})


def profiles_dir(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".local" / "share" / "ModrinthApp" / "profiles"


def list_profiles(directory: Path | None = None) -> list[str]:
    root = directory or profiles_dir()
    if not root.is_dir():
        return []
    try:
        names = sorted(
            entry.name[:MAX_PROFILE_NAME]
            for entry in root.iterdir()
            if entry.is_dir() and not entry.is_symlink()
        )
    except OSError:
        return []
    return names


def launcher_argv(commands: object, profile_name: str) -> list[str] | None:
    if not isinstance(commands, dict):
        return None
    raw = commands.get("modrinth")
    if not isinstance(raw, list) or not raw:
        return None
    argv = []
    for part in raw:
        if not isinstance(part, str):
            return None
        if any(char in part for char in SHELL_METACHARACTERS):
            return None
        argv.append(part.replace("{profile}", profile_name))
    if argv and argv[0].rsplit("/", 1)[-1] in {"sudo", "pkexec", "doas", "su", "sh", "bash", "systemd-run"}:
        return None
    return argv or None
