from __future__ import annotations

import re

WINDOW_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]+$")
FORBIDDEN_DISPATCH_STRINGS = ("exec_cmd", "exec_raw", "kill(", "signal(", "exit(")
FOCUS_TEMPLATE = "hl.dsp.focus({{ window = '{address}' }})"
CLOSE_TEMPLATE = "hl.dsp.window.close({{ window = '{address}' }})"
MAXIMIZE_TEMPLATE = (
    "hl.dsp.window.fullscreen({{ window = '{address}', mode = 'maximized', action = '{action}' }})"
)


def address_is_valid(value: str) -> bool:
    return WINDOW_ADDRESS_RE.fullmatch(value) is not None


def focus_argv(address: str) -> list[str]:
    if not address_is_valid(address):
        raise ValueError("Window address is not valid.")
    return ["hyprctl", "dispatch", FOCUS_TEMPLATE.format(address=address)]


def close_argv(address: str) -> list[str]:
    if not address_is_valid(address):
        raise ValueError("Window address is not valid.")
    return ["hyprctl", "dispatch", CLOSE_TEMPLATE.format(address=address)]


def maximize_argv(address: str, enabled: bool) -> list[str]:
    if not address_is_valid(address):
        raise ValueError("Window address is not valid.")
    action = "set" if enabled else "unset"
    return [
        "hyprctl",
        "dispatch",
        MAXIMIZE_TEMPLATE.format(address=address, action=action),
    ]


def dispatch_is_forbidden(value: str) -> bool:
    return any(fragment in value for fragment in FORBIDDEN_DISPATCH_STRINGS)


def parse_clients(payload: object) -> list[dict]:
    windows = []
    for item in payload if isinstance(payload, list) else []:
        if not isinstance(item, dict) or item.get("mapped") is False:
            continue
        windows.append(
            {
                "address": str(item.get("address") or ""),
                "title": str(item.get("title") or "")[:120],
                "class": str(item.get("class") or "")[:120],
                "fullscreen": bool(item.get("fullscreen")),
            }
        )
    return windows
