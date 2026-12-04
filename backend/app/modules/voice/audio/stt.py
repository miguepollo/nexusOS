from __future__ import annotations

import threading
import time
from pathlib import Path

from app.core.settings import SettingsStore

MODEL_IDS = {
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}
PARTIAL_INTERVAL_MS = 480
MIN_SPEECH_BEFORE_PARTIAL_MS = 360
PARTIAL_BEAM_SIZE = 1
FINAL_BEAM_SIZE = 5
LANGUAGE = "es"


class PartialScheduler:
    def __init__(
        self,
        interval_ms: int = PARTIAL_INTERVAL_MS,
        minimum_ms: int = MIN_SPEECH_BEFORE_PARTIAL_MS,
    ) -> None:
        self.interval_s = interval_ms / 1000.0
        self.minimum_s = minimum_ms / 1000.0
        self._last_at = float("-inf")

    def reset(self) -> None:
        self._last_at = float("-inf")

    def should_run(self, speech_seconds: float, now: float | None = None) -> bool:
        moment = time.monotonic() if now is None else now
        if speech_seconds < self.minimum_s:
            return False
        if moment - self._last_at < self.interval_s:
            return False
        self._last_at = moment
        return True


class SpeechToText:
    """faster-whisper on CPU. Model files must already be on disk."""

    def __init__(self, settings: SettingsStore, data_dir: Path) -> None:
        self.settings = settings
        self.data_dir = data_dir
        self._lock = threading.Lock()
        self._models: dict[str, object] = {}
        self._reasons: dict[str, str] = {}
        self.reason = ""

    def model_dir(self, name: str) -> Path:
        return self.data_dir / "voice" / "models" / "stt" / name

    def status(self) -> dict:
        name = str(self.settings.get("voice.stt_model"))
        path = self.model_dir(name)
        available = path.is_dir() and any(path.iterdir()) if path.is_dir() else False
        reason = ""
        if not available:
            reason = "STT model files are not installed."
        elif name not in self._models and self._reasons.get(name):
            reason = self._reasons[name]
        return {
            "model": name,
            "model_id": MODEL_IDS.get(name, name),
            "device": str(self.settings.get("voice.stt_device")),
            "available": available and not (name not in self._models and bool(self._reasons.get(name))),
            "reason": reason,
        }

    def _load(self, name: str):  # noqa: ANN202
        device = str(self.settings.get("voice.stt_device"))
        if name in self._models:
            return self._models[name]
        path = self.model_dir(name)
        if not path.is_dir():
            self._reasons[name] = "STT model files are not installed."
            return None
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except Exception as exc:
            self._reasons[name] = exc.__class__.__name__
            return None
        compute = "int8"
        try:
            model = WhisperModel(str(path), device=device, compute_type=compute)
        except Exception as exc:
            self._reasons[name] = exc.__class__.__name__
            if device != "cpu":
                try:
                    model = WhisperModel(str(path), device="cpu", compute_type=compute)
                except Exception as retry_exc:
                    self._reasons[name] = retry_exc.__class__.__name__
                    return None
            else:
                return None
        self._models[name] = model
        self._reasons.pop(name, None)
        self.reason = ""
        return model

    def transcribe(
        self,
        samples: list[int],
        *,
        beam_size: int = PARTIAL_BEAM_SIZE,
        model_name: str | None = None,
    ) -> str:
        if not samples:
            return ""
        name = model_name or str(self.settings.get("voice.stt_model"))
        with self._lock:
            model = self._load(name)
            if model is None:
                return ""
            try:
                segments, _info = model.transcribe(
                    _as_float(samples),
                    language=LANGUAGE,
                    beam_size=beam_size,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    vad_filter=False,
                )
                return " ".join(segment.text.strip() for segment in segments).strip()
            except Exception as exc:
                self._reasons[name] = exc.__class__.__name__
                return ""


def _as_float(samples: list[int]):  # noqa: ANN202
    try:
        import numpy as np  # type: ignore
    except Exception:
        return [value / 32768.0 for value in samples]
    return np.array(samples, dtype=np.float32) / 32768.0
