from __future__ import annotations

import os
from pathlib import Path

MAX_DEPTH = 4
MAX_VISITED = 2000
MAX_MATCHES = 20


def resolve_allowlisted(entry: dict, home: Path | None = None) -> Path | None:
    configured = Path(str(entry.get("path") or ""))
    try:
        resolved = configured.resolve(strict=True)
    except OSError:
        return None
    if not resolved.is_dir():
        return None
    root = (home or Path.home()).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    return resolved


def search_file_names(root: Path, query: str) -> list[str]:
    needle = query.casefold()
    matches: list[str] = []
    visited = 0
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack and visited < MAX_VISITED and len(matches) < MAX_MATCHES:
        directory, depth = stack.pop()
        if depth > MAX_DEPTH:
            continue
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            visited += 1
            if visited > MAX_VISITED:
                break
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append((Path(entry.path), depth + 1))
                    continue
                if entry.is_file(follow_symlinks=False) and needle in entry.name.casefold():
                    matches.append(str(Path(entry.path).relative_to(root))[:200])
                    if len(matches) >= MAX_MATCHES:
                        break
            except OSError:
                continue
    return matches
