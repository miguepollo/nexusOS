from __future__ import annotations


def parse_volume(text: str) -> tuple[float | None, bool]:
    volume = None
    for token in text.replace(":", " ").split():
        try:
            value = float(token)
        except ValueError:
            continue
        if 0.0 <= value <= 2.0:
            volume = value
            break
    return volume, "[MUTED]" in text.upper()


def parse_pactl_volume(text: str) -> float | None:
    for token in text.replace("/", " ").split():
        if token.endswith("%"):
            try:
                return round(float(token[:-1]) / 100, 4)
            except ValueError:
                continue
    return None
