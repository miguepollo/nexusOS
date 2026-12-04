from __future__ import annotations

import re
import threading
from pathlib import Path

SAMPLE_RATE = 22_050
MAX_CHUNKS = 4
VOICES = ("es_ES-davefx-medium", "es_ES-sharvard-medium")
_SENTENCE_RE = re.compile(r"[^.!?;]+[.!?;]?")
_PIPER_STATE: tuple[bool, str] | None = None


def _piper_available() -> tuple[bool, str]:
    global _PIPER_STATE
    if _PIPER_STATE is not None:
        return _PIPER_STATE
    try:
        from piper import PiperVoice  # type: ignore  # noqa: F401

        _PIPER_STATE = (True, "")
    except Exception as exc:
        _PIPER_STATE = (False, exc.__class__.__name__)
    return _PIPER_STATE


def split_sentences(text: str, max_chunks: int = MAX_CHUNKS) -> list[str]:
    chunks = [match.group(0).strip() for match in _SENTENCE_RE.finditer(text) if match.group(0).strip()]
    if not chunks:
        return []
    if len(chunks) > max_chunks:
        chunks = chunks[: max_chunks - 1] + [" ".join(chunks[max_chunks - 1 :])]
    return chunks


class TextToSpeech:
    """Piper voice with espeak-ng phonemes. Availability is reported, not fixed."""

    def __init__(self, data_dir: Path, voice: str) -> None:
        self.voice = voice
        self.model_path = data_dir / "voice" / "models" / "tts" / f"{voice}.onnx"
        self.config_path = data_dir / "voice" / "models" / "tts" / f"{voice}.onnx.json"
        self._lock = threading.Lock()
        self._voice = None
        self._stop = threading.Event()
        self.reason = ""

    def status(self) -> dict:
        reason = ""
        if not self.model_path.is_file() or not self.config_path.is_file():
            reason = "TTS model files are not installed."
        else:
            available, detail = _piper_available()
            if not available:
                reason = f"Piper is not available: {detail}"
        return {
            "voice": self.voice,
            "available": not reason,
            "reason": reason,
            "sample_rate": SAMPLE_RATE,
        }

    def stop(self) -> None:
        self._stop.set()

    def reset(self) -> None:
        self._stop.clear()

    def _load(self):  # noqa: ANN202
        if self._voice is not None:
            return self._voice
        if not self.model_path.is_file():
            self.reason = "TTS model files are not installed."
            return None
        available, detail = _piper_available()
        if not available:
            self.reason = f"Piper is not available: {detail}"
            return None
        try:
            from piper import PiperVoice  # type: ignore

            self._voice = PiperVoice.load(str(self.model_path), config_path=str(self.config_path))
            self.reason = ""
            return self._voice
        except Exception as exc:
            self.reason = exc.__class__.__name__
            return None

    def synthesize(self, text: str) -> list[float]:
        with self._lock:
            voice = self._load()
            if voice is None or self._stop.is_set():
                return []
            try:
                chunks = []
                for chunk in voice.synthesize(text):
                    audio = getattr(chunk, "audio_float_array", None)
                    if audio is None:
                        audio = getattr(chunk, "audio_int16_array", None)
                    if audio is None:
                        continue
                    if hasattr(audio, "tolist"):
                        audio = audio.tolist()
                    chunks.extend(float(value) for value in audio)
                return chunks
            except Exception as exc:
                self.reason = exc.__class__.__name__
                return []
