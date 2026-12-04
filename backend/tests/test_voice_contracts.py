from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.voice.contracts import (
    MODEL_SCHEMA,
    ModelOutput,
    normalize,
    same_request,
    transcript_hash,
)
from app.modules.voice.snapshots import SnapshotBuffer


def test_normalize_strips_wake_word_once_and_accents() -> None:
    assert normalize("NEXUS, abre Modrinth.") == "abre modrinth"
    assert normalize("néxus abre módulo") == "abre modulo"
    assert normalize("abre nexus") == "abre nexus"
    assert normalize("eh, em, um, mmm") == ""


def test_filler_suffixes_do_not_change_the_request() -> None:
    assert same_request("abre modrinth", "abre modrinth por favor")
    assert same_request("abre modrinth", "abre modrinth vale")
    assert not same_request("abre modrinth y pon rendimiento", "abre modrinth")
    assert not same_request("abre modrinth", "abre modrinth y pon rendimiento")


def test_model_schema_rejects_an_extra_property() -> None:
    with pytest.raises(ValidationError):
        ModelOutput.model_validate(
            {"say": "Vale.", "clarification": None, "actions": [], "extra": True}
        )
    assert MODEL_SCHEMA["additionalProperties"] is False
    assert set(MODEL_SCHEMA["required"]) == {"say", "actions", "clarification"}


def test_transcript_hash_is_stable_and_normalized() -> None:
    assert transcript_hash("NEXUS, abre Modrinth") == transcript_hash("abre modrinth")


def test_two_identical_partials_become_stable() -> None:
    buffer = SnapshotBuffer()
    first = buffer.add("abre modrinth", now=0.0)
    assert first.stable is False
    second = buffer.add("abre modrinth", now=0.1)
    assert second.stable is True


def test_a_changing_partial_does_not_become_stable() -> None:
    buffer = SnapshotBuffer()
    buffer.add("abre modrinth", now=0.0)
    buffer.add("abre modrinth y", now=0.1)
    changed = buffer.add("abre modrinth y pon", now=0.2)
    assert changed.stable is False


def test_unchanged_text_becomes_stable_after_500_ms() -> None:
    buffer = SnapshotBuffer()
    first = buffer.add("hola", now=0.0)
    assert first.stable is False
    second = buffer.add("hola", now=0.6)
    assert second.stable is True
