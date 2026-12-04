from __future__ import annotations

import re

PROFILE_IDS = ("performance", "balanced", "power-saver")
_PROFILE_RE = re.compile(r"^[* ] ([a-z-]+):")


def parse_powerprofiles(text: str) -> dict:
    active = ""
    profiles: list[str] = []
    for line in text.splitlines():
        match = _PROFILE_RE.match(line)
        if match is None:
            continue
        name = match.group(1)
        profiles.append(name)
        if line.startswith("*"):
            active = name
    return {"active": active, "profiles": profiles}
