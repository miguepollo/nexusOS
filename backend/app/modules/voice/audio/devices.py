from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.core.settings import SettingsStore
from app.modules.voice.audio import capture, playback as playback_module, stt, tts, vad, wake

FRAME = 512


@dataclass
class EngineCallbacks:
    on_partial: Callable[[str], None] = lambda _text: None
    on_levels: Callable[[float], None] = lambda _rms: None
    on_endpoint: Callable[[], None] = lambda: None
    on_wake: Callable[[], None] = lambda: None
    on_error: Callable[[str], None] = lambda _reason: None


class LocalEngine:
    """Real PipeWire/faster-whisper/Piper path. Missing pieces stay unavailable."""

    def __init__(
        self,
        settings: SettingsStore,
        data_dir: Path,
        callbacks: EngineCallbacks | None = None,
    ) -> None:
        self.settings = settings
        self.data_dir = data_dir
        self.callbacks = callbacks or EngineCallbacks()
        self.blocks = capture.BlockQueue()
        self.capture = capture.CaptureStream(self.blocks)
        self.vad, self.vad_status = vad.build_vad(data_dir / "voice" / "models" / "vad" / "silero_vad.onnx")
        self.stt = stt.SpeechToText(settings, data_dir)
        self.tts = tts.TextToSpeech(data_dir, str(settings.get("voice.tts_voice")))
        self.playback = playback_module.Playback()
        self.wake = wake.WakeDetector(
            data_dir,
            threshold=float(settings.get("voice.wake_threshold") or wake.THRESHOLD),
        ).load()
        self.partial_schedule = stt.PartialScheduler()
        self.open_count = 0
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._speaking = threading.Event()
        self._speech_done = threading.Event()
        self._speech_done.set()
        self._mode = "ptt"
        self._buffer: list[int] = []
        self._vad_buffer: list[int] = []
        self._vad_offset = 0
        self._final_text = ""
        self._partial_text = ""
        self._speech_samples = 0
        self._silence_started: float | None = None
        self._last_speech_at = 0.0
        self._endpoint_sent = False
        self._wake_sent = False
        self._wake_pending: list[int] = []
        self._wake_history: list[int] = []
        self._last_partial_samples = 0

    def status(self) -> dict:
        sink = ""
        output = ""
        try:
            if self.playback._sd is not None:
                device = self.playback._sd.query_devices(kind="output")
                output = str(device.get("name") or "")
        except Exception:
            output = ""
        return {
            "capture": {
                "available": self.capture.available,
                "reason": self.capture.reason,
                "input": self.capture.device_name(),
                "open_count": self.open_count,
            },
            "stt": self.stt.status(),
            "tts": self.tts.status(),
            "vad": self.vad_status,
            "wake": self.wake.status(),
            "playback": {
                "available": self.playback.available,
                "reason": self.playback.reason,
                "output": output,
            },
            "sink": sink,
        }

    def open_capture(self, mode: str = "ptt") -> None:
        with self._lock:
            if self._worker is not None:
                return
            self._mode = mode
            self._buffer = []
            self._vad_buffer = []
            self._vad_offset = 0
            self._final_text = ""
            self._partial_text = ""
            self._speech_samples = 0
            self._last_partial_samples = 0
            self._silence_started = None
            self._last_speech_at = 0.0
            self._endpoint_sent = False
            self._wake_sent = False
            self._wake_pending = []
            self._wake_history = []
            self.partial_schedule.reset()
            self.blocks.clear()
            self._stop.clear()
            if not self.capture.open():
                raise RuntimeError(self.capture.reason or "The capture device could not be opened.")
            self.open_count += 1
            self._worker = threading.Thread(target=self._run, name="voice-capture", daemon=True)
            self._worker.start()

    def close_capture(self) -> None:
        self._stop.set()
        self.capture.close()
        worker = self._worker
        if worker is not None:
            worker.join(timeout=1.0)
        self._worker = None

    def final_transcript(self) -> str:
        self.close_capture()
        with self._lock:
            samples = list(self._buffer)
        if not samples:
            return self._partial_text
        text = self.stt.transcribe(samples, beam_size=stt.FINAL_BEAM_SIZE)
        self._final_text = text or self._partial_text
        return self._final_text

    def latest_partial(self) -> str:
        return self._partial_text

    def speak(self, text: str) -> bool:
        voice = str(self.settings.get("voice.tts_voice"))
        if self.tts.voice != voice:
            self.tts = tts.TextToSpeech(self.data_dir, voice)
        if not text or not self.tts.status()["available"]:
            return False
        self.tts.reset()
        self.playback.reset()
        self._speaking.set()
        self._speech_done.clear()
        thread = threading.Thread(target=self._speak, args=(text,), name="voice-playback", daemon=True)
        thread.start()
        return True

    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def _speak(self, text: str) -> None:
        try:
            for chunk in tts.split_sentences(text):
                samples = self.tts.synthesize(chunk)
                if not samples or self.tts._stop.is_set():
                    return
                self.playback.play(samples, tts.SAMPLE_RATE)
        finally:
            self._speaking.clear()
            self._speech_done.set()

    def stop_playback(self) -> None:
        self.tts.stop()
        self.playback.stop()

    def shutdown(self) -> None:
        self.stop_playback()
        self.close_capture()

    def _run(self) -> None:
        endpoint_s = int(self.settings.get("voice.endpoint_silence_ms")) / 1000.0
        while not self._stop.is_set():
            block = self.blocks.get(timeout=0.1)
            if block is None:
                continue
            samples = capture.resample_to_16k(block, self.capture.rate)
            if not samples:
                continue
            self.callbacks.on_levels(capture.rms(block, unit=True))
            with self._lock:
                self._buffer.extend(samples)
            speech = self._speech_frames(samples)
            now = time.monotonic()
            if speech:
                self._speech_samples += len(samples)
                self._last_speech_at = now
                self._silence_started = None
            elif self._last_speech_at:
                if self._silence_started is None:
                    self._silence_started = now
                silence = now - self._silence_started
                if (
                    self._mode == "wake"
                    and not self._endpoint_sent
                    and self._speech_samples >= 16000 * 0.24
                    and silence >= endpoint_s
                ):
                    self._endpoint_sent = True
                    self.callbacks.on_endpoint()
            if self._mode == "wake" and not self._wake_sent and self.wake.available:
                self._wake_pending.extend(samples)
                self._wake_pending, frames = wake.take_frames(self._wake_pending)
                for frame in frames:
                    self._wake_history, window = wake.push_window(self._wake_history, frame)
                    if window is None:
                        continue
                    score = self.wake.score(window)
                    if self.wake.positive(score, now):
                        self._wake_sent = True
                        self.callbacks.on_wake()
                        break
            speech_seconds = self._speech_samples / 16000.0
            if speech and self.partial_schedule.should_run(speech_seconds, now):
                with self._lock:
                    snapshot = list(self._buffer)
                if len(snapshot) - self._last_partial_samples < 16000 * 0.48:
                    continue
                self._last_partial_samples = len(snapshot)
                try:
                    text = self.stt.transcribe(
                        snapshot,
                        beam_size=stt.PARTIAL_BEAM_SIZE,
                        model_name=self._partial_model_name(),
                    )
                except Exception as exc:
                    self.callbacks.on_error(exc.__class__.__name__)
                    continue
                if text:
                    self._partial_text = text
                    self.callbacks.on_partial(text)

    def _speech_frames(self, samples: list[int]) -> bool:
        self._vad_buffer.extend(samples)
        speech = False
        offset = self._vad_offset
        end = len(self._vad_buffer)
        while end - offset >= FRAME:
            frame = self._vad_buffer[offset : offset + FRAME]
            offset += FRAME
            if self.vad.score(frame) >= vad.SPEECH_THRESHOLD:
                speech = True
        if offset > 4096:
            del self._vad_buffer[:offset]
            offset = 0
        self._vad_offset = offset
        return speech

    def _partial_model_name(self) -> str:
        if str(self.settings.get("voice.model_profile")) == "quality":
            return "small"
        return str(self.settings.get("voice.stt_model"))
