from __future__ import annotations

from pathlib import Path

from app.modules.voice.audio import capture, devices, stt, tts, wake


class Settings:
    def __init__(self, values: dict | None = None) -> None:
        self.values = values or {}

    def get(self, key: str):
        return self.values.get(key, {"voice.tts_voice": "es_ES-davefx-medium", "voice.stt_model": "small", "voice.stt_device": "cpu"}.get(key))


def test_resample_48k_to_16k_length() -> None:
    samples = [0.5] * 4800
    resampled = capture.resample_to_16k(samples, 48000)
    assert len(resampled) == 1600
    assert resampled[0] == 16384


def test_rms_uses_unit_interval_for_float_capture() -> None:
    assert capture.rms([0.5, -0.5], unit=True) == 0.5
    assert capture.rms([16384, -16384]) == 0.5
    assert capture.rms([]) == 0.0


def test_capture_queue_drops_the_oldest_block() -> None:
    blocks = capture.BlockQueue(max_blocks=2)
    blocks.put([1.0])
    blocks.put([2.0])
    blocks.put([3.0])
    assert blocks.overruns == 1
    assert blocks.get(timeout=0.01) == [2.0]
    assert blocks.get(timeout=0.01) == [3.0]


def test_partial_schedule_waits_for_speech_and_interval() -> None:
    scheduler = stt.PartialScheduler()
    assert scheduler.should_run(0.3, now=0.0) is False
    assert scheduler.should_run(0.4, now=0.0) is True
    assert scheduler.should_run(0.5, now=0.1) is False
    assert scheduler.should_run(0.9, now=0.6) is True


def test_wake_window_waits_until_it_is_full() -> None:
    history: list[int] = []
    frame = [1] * wake.FRAME_SAMPLES
    history, window = wake.push_window(history, frame)
    assert window is None
    while window is None:
        history, window = wake.push_window(history, frame)
    assert window is not None
    assert len(window) == wake.WINDOW_SAMPLES
    assert len(history) == wake.WINDOW_SAMPLES


def test_wake_frames_keep_the_remainder() -> None:
    pending, frames = wake.take_frames(list(range(wake.FRAME_SAMPLES + 10)))
    assert len(frames) == 1
    assert len(frames[0]) == wake.FRAME_SAMPLES
    assert frames[0][0] == 0
    assert pending == list(range(wake.FRAME_SAMPLES, wake.FRAME_SAMPLES + 10))
    pending, frames = wake.take_frames(pending)
    assert frames == []
    assert len(pending) == 10


def test_missing_wake_file_does_not_load_a_model(tmp_path) -> None:
    detector = wake.WakeDetector(tmp_path).load()
    assert detector.present() is False
    assert detector.available is False
    assert "not installed" in detector.status()["reason"]


def test_missing_piper_marks_tts_unavailable(tmp_path, monkeypatch) -> None:
    (tmp_path / "voice" / "models" / "tts").mkdir(parents=True)
    (tmp_path / "voice" / "models" / "tts" / "es_ES-davefx-medium.onnx").write_bytes(b"not a real model")
    (tmp_path / "voice" / "models" / "tts" / "es_ES-davefx-medium.onnx.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(tts, "_piper_available", lambda: (False, "ModuleNotFoundError"))
    engine = tts.TextToSpeech(tmp_path, "es_ES-davefx-medium")
    status = engine.status()
    assert status["available"] is False
    assert "Piper" in status["reason"]


def test_sentence_split_keeps_delimiters_and_caps_chunks() -> None:
    chunks = tts.split_sentences("Uno. Dos? Tres! Cuatro; Cinco. Seis.")
    assert len(chunks) == 4
    assert chunks[0] == "Uno."
    assert chunks[-1].endswith("Seis.")


def test_ptt_final_uses_the_whole_buffer_without_silence(tmp_path, monkeypatch) -> None:
    engine = devices.LocalEngine(Settings(), tmp_path)
    captured: dict = {}

    def transcribe(samples, beam_size=1):
        captured["samples"] = list(samples)
        captured["beam"] = beam_size
        return "texto final"

    monkeypatch.setattr(engine.capture, "close", lambda: None)
    engine.stt.transcribe = transcribe
    engine._buffer = [1, 2, 3, 4]
    engine._worker = None
    assert engine.final_transcript() == "texto final"
    assert captured["samples"] == [1, 2, 3, 4]
    assert captured["beam"] == stt.FINAL_BEAM_SIZE
