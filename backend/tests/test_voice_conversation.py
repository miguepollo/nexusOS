from __future__ import annotations

from app.modules.voice.conversation import (
    Conversation,
    FIXED_CANNOT,
    format_bytes,
    format_percent,
    speak_memory,
)


def test_memory_formatter_uses_used_bytes_by_default() -> None:
    payload = {
        "memory": {
            "total_bytes": 32 * 1024**3,
            "available_bytes": 20 * 1024**3,
            "used_bytes": 8 * 1024**3,
            "usage_percent": 25.0,
        }
    }
    sentence = speak_memory(payload, "cuánta RAM estoy utilizando")
    assert "8.0 GB" in sentence
    assert "25 por ciento" in sentence


def test_follow_up_with_libre_uses_available_bytes() -> None:
    payload = {
        "memory": {
            "total_bytes": 32 * 1024**3,
            "available_bytes": 20 * 1024**3,
            "used_bytes": 12 * 1024**3,
            "usage_percent": 37.5,
        }
    }
    sentence = speak_memory(payload, "y cuánto me queda libre")
    assert "20.0 GB" in sentence
    assert "12.0 GB" not in sentence


def test_formatters_are_spanish_and_stable() -> None:
    assert format_bytes(1536 * 1024**2) == "1.5 GB"
    assert format_bytes(512 * 1024**2) == "512 MB"
    assert format_percent(27.4) == "27 por ciento"


def test_conversation_expires_and_clears_slots() -> None:
    conversation = Conversation()
    conversation.reset(12)
    conversation.set_slot("last_subject", "memory")
    conversation.add_turn("cuánta ram", ["hardware.memory"], "Estás usando 8 GB.")
    assert conversation.is_open()
    conversation.expires_at = 0.0
    assert conversation.is_open(now=1.0) is False
    conversation.clear()
    assert conversation.slots == {}
    assert conversation.turns == []


def test_conversation_keeps_at_most_six_turns() -> None:
    conversation = Conversation()
    for index in range(10):
        conversation.add_turn(f"turno {index}", [], f"dicho {index}")
    assert len(conversation.turns) == 6
    assert conversation.turns[0].transcript == "turno 4"
    assert len(conversation.summary()) == 3
