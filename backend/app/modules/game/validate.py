from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from app.core.errors import ApiError

JVM_ARG = re.compile(r"^-[A-Za-z0-9:._=+/,]+$")
SERVER_ARG = re.compile(r"^[A-Za-z0-9:._=+/-]+$")
JAR_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}\.jar$")


def validate_directory(path: str, data_dir: Path) -> Path:
    try:
        resolved = Path(path).expanduser().resolve()
    except OSError as exc:
        raise ApiError(400, "invalid_directory", "Server directory could not be resolved.") from exc
    if not resolved.is_dir():
        raise ApiError(400, "invalid_directory", "Server directory does not exist.")
    if len(resolved.parts) < 3:
        raise ApiError(
            400,
            "invalid_directory",
            "Choose a specific server directory, not a top-level path.",
        )
    home = Path.home().resolve()
    if resolved in {home, data_dir.resolve()}:
        raise ApiError(400, "invalid_directory", "That directory is too broad to use as a server directory.")
    try:
        data_dir.resolve().relative_to(resolved)
    except ValueError:
        pass
    else:
        raise ApiError(
            400,
            "invalid_directory",
            "The server directory cannot contain the NEXUS data directory.",
        )
    if not os.access(resolved, os.W_OK):
        raise ApiError(400, "invalid_directory", "Server directory is not writable by this user.")
    return resolved


def validate_jar_name(name: str) -> str:
    if not JAR_NAME.fullmatch(name):
        raise ApiError(400, "invalid_jar", "JAR name must be a file name ending in .jar, without a path.")
    return name


def validate_args(jvm_args: object, server_args: object) -> tuple[list[str], list[str]]:
    return (
        _args(jvm_args, JVM_ARG, "JVM"),
        _args(server_args, SERVER_ARG, "server"),
    )


def inspect_java(path: str) -> dict:
    if not path or not isinstance(path, str):
        return {"ok": False, "path": "", "reason": "Java executable is not set."}
    candidate = Path(path).expanduser()
    if candidate.name not in {"java", "java.exe"}:
        return {"ok": False, "path": str(candidate), "reason": "The executable must be named java."}
    if not candidate.is_absolute():
        found = shutil.which(str(candidate))
        if not found:
            return {"ok": False, "path": path, "reason": "Java was not found on PATH."}
        candidate = Path(found)
    if not candidate.is_file():
        return {"ok": False, "path": str(candidate), "reason": "Java executable does not exist."}
    resolved = candidate.resolve()
    if resolved.name not in {"java", "java.exe"} or not os.access(resolved, os.X_OK):
        return {"ok": False, "path": str(resolved), "reason": "Java executable is not executable."}
    return {"ok": True, "path": str(resolved), "reason": ""}


def jar_path(directory: Path, jar_name: str) -> Path:
    path = (directory / jar_name).resolve()
    try:
        path.relative_to(directory)
    except ValueError as exc:
        raise ApiError(400, "invalid_jar", "JAR path escapes the server directory.") from exc
    return path


def _args(values: object, pattern: re.Pattern[str], label: str) -> list[str]:
    if not isinstance(values, list) or len(values) > 32:
        raise ApiError(400, "invalid_argument", f"{label} arguments must be a list of at most 32 items.")
    cleaned = []
    for value in values:
        if not isinstance(value, str) or not pattern.fullmatch(value) or value == "-jar":
            raise ApiError(400, "invalid_argument", f"Unsupported {label} argument.")
        cleaned.append(value)
    return cleaned
