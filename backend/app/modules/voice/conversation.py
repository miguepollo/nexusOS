from __future__ import annotations

import time
from dataclasses import dataclass, field
from uuid import uuid4

FIXED_CANNOT = "No puedo hacer eso con las herramientas disponibles."
FIXED_OLLAMA_DOWN = "Ollama no está en marcha."
FIXED_CONFIRM = "Necesito que lo confirmes en pantalla."
FIXED_STOPPED = "Parado."
FIXED_PROFILE_MISSING = "El perfil de Minecraft no está disponible."
MAX_TURNS = 6
MAX_SUMMARY = 300


def format_bytes(value: int | float | None) -> str:
    if value is None:
        raise ValueError("No byte count to format.")
    number = float(value)
    if number >= 1024**3:
        return f"{number / 1024**3:.1f} GB"
    return f"{number / 1024**2:.0f} MB"


def format_percent(value: int | float | None) -> str:
    if value is None:
        raise ValueError("No percentage to format.")
    return f"{float(value):.0f} por ciento"


def speak_memory(payload: dict, transcript: str = "") -> str:
    memory = payload.get("memory") if isinstance(payload.get("memory"), dict) else payload
    available = memory.get("available_bytes")
    used = memory.get("used_bytes")
    percent = memory.get("usage_percent")
    translated = transcript.casefold()
    if ("libre" in translated or "queda" in translated) and available is not None:
        return f"Te quedan {format_bytes(available)} libres."
    if used is not None and percent is not None:
        return f"Estás usando {format_bytes(used)}, un {format_percent(percent)}."
    if available is not None:
        return f"Te quedan {format_bytes(available)} libres."
    return FIXED_CANNOT


def answer_from_result(tool: str, payload: dict, transcript: str) -> str | None:
    if tool == "hardware.memory":
        return speak_memory(payload, transcript)
    if tool == "hardware.cpu":
        cpu = payload.get("cpu") if isinstance(payload.get("cpu"), dict) else payload
        usage = cpu.get("usage_percent")
        if usage is not None:
            return f"La CPU está al {format_percent(usage)}."
        return None
    if tool == "power.get":
        active = payload.get("active")
        if active:
            return f"El perfil de energía activo es {active}."
        return None
    if tool == "audio.get":
        volume = payload.get("volume")
        if volume is not None:
            return f"El volumen está al {format_percent(float(volume) * 100)}."
        return None
    return None


@dataclass
class TurnSummary:
    transcript: str
    tools: list[str]
    say: str
    interrupted: bool = False


@dataclass
class Conversation:
    session_id: str = ""
    expires_at: float = 0.0
    turns: list[TurnSummary] = field(default_factory=list)
    slots: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.session_id:
            self.session_id = str(uuid4())

    def reset(self, timeout_seconds: int = 12) -> None:
        self.turns = []
        self.slots = {}
        self.expires_at = time.monotonic() + timeout_seconds

    def clear(self) -> None:
        self.turns = []
        self.slots = {}
        self.expires_at = 0.0

    def is_open(self, now: float | None = None) -> bool:
        moment = time.monotonic() if now is None else now
        return bool(self.turns or self.slots) and moment <= self.expires_at

    def add_turn(self, transcript: str, tools: list[str], say: str, *, interrupted: bool = False) -> None:
        summary = say[:MAX_SUMMARY]
        if interrupted:
            summary = f"interrupted: {summary}"[:MAX_SUMMARY]
        self.turns.append(
            TurnSummary(
                transcript=transcript[:MAX_SUMMARY],
                tools=tools[:8],
                say=summary,
                interrupted=interrupted,
            )
        )
        self.turns = self.turns[-MAX_TURNS:]

    def summary(self) -> list[dict]:
        return [
            {
                "transcript": turn.transcript,
                "tools": list(turn.tools),
                "say": turn.say,
                "interrupted": turn.interrupted,
            }
            for turn in self.turns[-3:]
        ]

    def set_slot(self, name: str, value: str) -> None:
        if len(value) <= 300:
            self.slots[name] = value

    def apply_tool_slots(self, tool: str, payload: dict, transcript: str) -> None:
        if tool in {"hardware.memory", "hardware.cpu", "hardware.gpu", "hardware.disks", "audio.get", "power.get"}:
            self.set_slot("last_subject", tool.split(".", 1)[1])
        if tool == "hardware.memory":
            memory = payload.get("memory") if isinstance(payload.get("memory"), dict) else payload
            available = memory.get("available_bytes")
            if available is not None:
                self.set_slot("last_memory_available_bytes", str(available))
        if tool == "apps.launch":
            app_id = payload.get("app_id")
            if app_id:
                self.set_slot("last_app_id", str(app_id))
        if tool == "power.set_profile":
            profile_id = payload.get("profile_id")
            if profile_id:
                self.set_slot("last_profile_id", str(profile_id))
        if tool == "power.get":
            active = payload.get("active")
            if active:
                self.set_slot("last_profile_id", str(active))
