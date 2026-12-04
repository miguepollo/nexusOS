from __future__ import annotations

import configparser
import shlex
import shutil
from pathlib import Path

SHELL_METACHARACTERS = frozenset({";", "|", "&", "`", "$", ">", "<", "\n", "\r", "\x00"})
FIELD_CODES = frozenset({"%f", "%F", "%u", "%U", "%i", "%c", "%k", "%%"})


def desktop_field_codes(argv: list[str]) -> list[str]:
    cleaned = []
    for part in argv:
        if part in FIELD_CODES or part.startswith("%"):
            continue
        cleaned.append(part)
    return cleaned


def split_desktop_exec(value: str) -> list[str] | None:
    try:
        parts = shlex.split(value)
    except ValueError:
        return None
    cleaned = desktop_field_codes(parts)
    if not cleaned:
        return None
    if any(any(char in part for char in SHELL_METACHARACTERS) for part in cleaned):
        return None
    first = cleaned[0]
    if not (Path(first).is_absolute() or shutil.which(first)):
        return None
    return cleaned


def parse_desktop_file(path: Path) -> dict | None:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error):
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    entry = parser["Desktop Entry"]
    if entry.get("Type", "Application") != "Application":
        return None
    if entry.get("NoDisplay", "false").strip().lower() in {"true", "1", "yes"}:
        return None
    exec_value = entry.get("Exec", "").strip()
    if not exec_value:
        return None
    argv = split_desktop_exec(exec_value)
    if argv is None:
        return None
    return {
        "id": path.stem,
        "name": entry.get("Name", path.stem).strip()[:120] or path.stem,
        "argv": argv,
        "path": str(path),
    }


def scan_desktop_dirs(directories: list[Path]) -> dict[str, dict]:
    apps: dict[str, dict] = {}
    for directory in directories:
        if not directory.is_dir():
            continue
        try:
            paths = sorted(directory.glob("*.desktop"))
        except OSError:
            continue
        for path in paths:
            entry = parse_desktop_file(path)
            if entry is not None:
                apps[entry["id"]] = entry
    return apps


def default_desktop_dirs(home: Path | None = None) -> list[Path]:
    user_home = home or Path.home()
    return [
        Path("/usr/share/applications"),
        Path("/usr/local/share/applications"),
        user_home / ".local" / "share" / "applications",
    ]
