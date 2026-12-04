from __future__ import annotations

import math
from pathlib import Path

FRAME_SAMPLES = 512
SPEECH_THRESHOLD = 0.5
ENERGY_THRESHOLD = 0.012


class EnergyVad:
    available = True
    reason = ""
    kind = "energy"

    def score(self, frame: list[int]) -> float:
        if not frame:
            return 0.0
        total = sum(float(sample) ** 2 for sample in frame)
        return min(1.0, math.sqrt(total / len(frame)) / 32768.0 / ENERGY_THRESHOLD)


class SileroVad:
    kind = "silero"

    def __init__(self, path: Path) -> None:
        self.path = path
        self.available = False
        self.reason = "Silero VAD is not installed."
        self._session = None
        self._state = None

    def load(self) -> "SileroVad":
        if not self.path.is_file():
            return self
        try:
            import numpy as np  # type: ignore
            import onnxruntime  # type: ignore

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = 1
            session = onnxruntime.InferenceSession(
                str(self.path),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            inputs = session.get_inputs()
            if not inputs:
                self.reason = "Silero VAD has no inputs."
                return self
            self._numpy = np
            self._session = session
            self._state = np.zeros((2, 1, 128), dtype=np.float32)
            self._context = np.zeros((1, 64), dtype=np.float32)
            self.available = True
            self.reason = ""
        except Exception as exc:
            self.reason = exc.__class__.__name__
        return self

    def score(self, frame: list[int]) -> float:
        if not self.available or self._session is None:
            return 0.0
        try:
            values = list(frame[:FRAME_SAMPLES])
            if len(values) < FRAME_SAMPLES:
                values.extend([0] * (FRAME_SAMPLES - len(values)))
            array = self._numpy.array([values], dtype=self._numpy.float32) / 32768.0
            input_name = self._session.get_inputs()[0].name
            inputs = {input_name: self._numpy.concatenate((self._context, array), axis=1)}
            for spec in self._session.get_inputs()[1:]:
                if spec.name == "state":
                    inputs[spec.name] = self._state
                elif spec.name == "sr":
                    inputs[spec.name] = self._numpy.array(16_000, dtype=self._numpy.int64)
            outputs = self._session.run(None, inputs)
            if len(outputs) > 1:
                self._state = outputs[1]
            self._context = array[..., -64:]
            value = outputs[0]
            return float(value.reshape(-1)[0])
        except Exception:
            return 0.0


def build_vad(model_path: Path) -> tuple[object, dict]:
    if model_path.is_file():
        silero = SileroVad(model_path).load()
        if silero.available:
            return silero, {"kind": "silero", "available": True, "reason": ""}
        return EnergyVad(), {"kind": "energy", "available": True, "reason": silero.reason}
    return EnergyVad(), {"kind": "energy", "available": True, "reason": "Silero VAD model is not installed."}
