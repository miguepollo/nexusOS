from __future__ import annotations

import math
from pathlib import Path

FRAME_SAMPLES = 1280  # 80 ms at 16 kHz
WINDOW_SAMPLES = 8000  # 500 ms at 16 kHz, enough for one "nexus"
THRESHOLD = 0.6
N_FFT = 512
MEL_HOP = 160
N_MELS = 40
SAMPLE_RATE = 16_000


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * math.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: float) -> float:
    return 700.0 * (10 ** (mel / 2595.0) - 1.0)


def _mel_bank():
    import numpy as np

    bins = N_FFT // 2 + 1
    low = _hz_to_mel(80.0)
    high = _hz_to_mel(SAMPLE_RATE / 2)
    points = np.linspace(low, high, N_MELS + 2)
    hz = np.vectorize(_mel_to_hz)(points)
    fft_bins = np.floor((N_FFT + 1) * hz / SAMPLE_RATE).astype(int)
    bank = np.zeros((N_MELS, bins), dtype=np.float32)
    for mel in range(N_MELS):
        left, center, right = fft_bins[mel : mel + 3]
        for freq in range(left, center):
            if center > left:
                bank[mel, freq] = (freq - left) / (center - left)
        for freq in range(center, right):
            if right > center:
                bank[mel, freq] = (right - freq) / (right - center)
    return bank


_MEL_BANK = None


def feature_vector(frame: list[int]):
    """Log-mel vector for one wake window. Shared by training and the runtime."""
    import numpy as np

    global _MEL_BANK
    if len(frame) != WINDOW_SAMPLES:
        raise ValueError("wake frame must be one full window")
    if _MEL_BANK is None:
        _MEL_BANK = _mel_bank()
    samples = np.asarray(frame, dtype=np.float32) / 32768.0
    window = np.hanning(N_FFT).astype(np.float32)
    frames = 1 + (len(samples) - N_FFT) // MEL_HOP
    spec = np.empty((frames, N_FFT // 2 + 1), dtype=np.float32)
    for index in range(frames):
        start = index * MEL_HOP
        chunk = samples[start : start + N_FFT] * window
        spec[index] = np.abs(np.fft.rfft(chunk)) ** 2
    mel = spec @ _MEL_BANK.T
    return np.log(mel + 1e-5).astype(np.float32).reshape(-1)


def feature_size() -> int:
    frames = 1 + (WINDOW_SAMPLES - N_FFT) // MEL_HOP
    return N_MELS * frames


def wake_model_path(data_dir: Path) -> Path:
    return data_dir / "voice" / "models" / "wake" / "nexus.onnx"


def take_frames(pending: list[int], frame_samples: int = FRAME_SAMPLES) -> tuple[list[int], list[list[int]]]:
    """Cut whole 80 ms frames off the front of a sample queue."""
    if frame_samples <= 0:
        raise ValueError("frame_samples must be positive")
    count = len(pending) // frame_samples
    frames = [pending[index * frame_samples : (index + 1) * frame_samples] for index in range(count)]
    return pending[count * frame_samples :], frames


def push_window(
    history: list[int],
    frame: list[int],
    window_samples: int = WINDOW_SAMPLES,
) -> tuple[list[int], list[int] | None]:
    """Append one frame and return the latest half-second once it is full."""
    history.extend(frame)
    if len(history) > window_samples:
        del history[: len(history) - window_samples]
    if len(history) < window_samples:
        return history, None
    return history, list(history)


class WakeDetector:
    """Load a user-trained NEXUS model. Never downloads anything."""

    def __init__(self, data_dir: Path, threshold: float = THRESHOLD) -> None:
        self.path = wake_model_path(data_dir)
        self.threshold = threshold
        self.available = False
        self.reason = "Wake model is not installed."
        self._session = None
        self._streak = 0
        self._last_positive = 0.0

    def present(self) -> bool:
        return self.path.is_file()

    def load(self) -> "WakeDetector":
        if not self.path.is_file():
            return self
        try:
            import numpy as np  # type: ignore
            import onnxruntime  # type: ignore

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = 1
            self._session = onnxruntime.InferenceSession(
                str(self.path),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            self._numpy = np
            self.available = True
            self.reason = ""
        except Exception as exc:
            self.reason = exc.__class__.__name__
        return self

    def score(self, frame: list[int]) -> float:
        if not self.available or self._session is None:
            return 0.0
        try:
            if len(frame) != WINDOW_SAMPLES:
                return 0.0
            array = feature_vector(frame).reshape(1, -1)
            feed = {self._session.get_inputs()[0].name: array}
            outputs = self._session.run(None, feed)
            return float(outputs[0].reshape(-1)[0])
        except Exception:
            return 0.0

    def positive(self, score: float, now: float) -> bool:
        # One score is enough: the frame already covers the whole word.
        if score < self.threshold:
            return False
        if now - self._last_positive < 1.5:
            return False
        self._last_positive = now
        return True

    def status(self) -> dict:
        return {
            "present": self.present(),
            "available": self.available,
            "reason": self.reason if not self.available else "",
            "path": str(self.path),
        }
