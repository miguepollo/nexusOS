from __future__ import annotations

DEFAULT_DEVICE = "amdgpu_bl2"


def parse_brightness(text: str) -> int | None:
    for token in text.replace(",", " ").split():
        cleaned = token.strip()
        if cleaned.endswith("%"):
            try:
                return int(float(cleaned[:-1]))
            except ValueError:
                continue
    return None
