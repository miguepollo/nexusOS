#!/usr/bin/env python3
"""Train the local NEXUS wake-word model and install it.

The runtime scores non-overlapping 80 ms frames. This script synthesizes the
phrase list with the installed Piper es_ES voice, trains a small network, and
writes data/voice/models/wake/nexus.onnx only when held-out clips separate
cleanly. It does not download an English wake model.

Torch is required for this offline job and is not a runtime dependency.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.modules.voice.audio.capture import resample_to_16k  # noqa: E402
from app.modules.voice.audio.wake import FRAME_SAMPLES, WINDOW_SAMPLES, feature_size, feature_vector  # noqa: E402

MODEL_PATH = ROOT / "data" / "voice" / "models" / "tts" / "es_ES-davefx-medium.onnx"
CONFIG_PATH = ROOT / "data" / "voice" / "models" / "tts" / "es_ES-davefx-medium.onnx.json"
OUTPUT = ROOT / "data" / "voice" / "models" / "wake" / "nexus.onnx"
PIPER_RATE = 22_050
HOP = FRAME_SAMPLES

WAKE_PHRASES = ("nexus", "néxus", "hey nexus", "oye nexus")
TAIL_PHRASES = {"hey nexus", "oye nexus"}
NEGATIVE_PHRASES = (
    "abre el navegador",
    "cuánta memoria estoy utilizando",
    "pon el ordenador en rendimiento",
    "buenos días",
    "qué hora es",
    "sube el volumen",
    "cierra la ventana",
    "gracias",
    "gracias",
    "buenos días",
    "qué hora es",
    "el ordenador está listo",
    "necesito la lista de archivos",
    "la batería está cargando",
    "hoy hace calor",
    "uno dos tres cuatro",
    "oye",
    "hey",
    "hola",
    "vale",
)


def synthesize(voice, text: str, length_scale: float, noise_scale: float) -> list[float]:
    from piper.config import SynthesisConfig

    samples: list[float] = []
    config = SynthesisConfig(length_scale=length_scale, noise_scale=noise_scale, noise_w_scale=0.8)
    for chunk in voice.synthesize(text, syn_config=config):
        audio = getattr(chunk, "audio_float_array", None)
        if audio is None:
            audio = getattr(chunk, "audio_int16_array", None)
            if audio is None:
                continue
            audio = [float(value) / 32768.0 for value in audio]
        else:
            audio = [float(value) for value in audio]
        samples.extend(audio)
    return samples


def to_16k(samples: list[float]) -> list[int]:
    return resample_to_16k(samples, PIPER_RATE)


def pad_clip(samples: list[int]) -> list[int]:
    if len(samples) >= WINDOW_SAMPLES:
        return samples
    return [0] * (WINDOW_SAMPLES - len(samples)) + samples


def labeled_windows(samples: list[int], positive: bool, tail_only: bool) -> tuple[list[list[int]], list[list[int]]]:
    """Return wake windows and other windows from one clip."""
    audio = pad_clip(samples)
    wake_frames: list[list[int]] = []
    other_frames: list[list[int]] = []
    last_start = len(audio) - WINDOW_SAMPLES
    for start in range(0, last_start + 1, HOP):
        frame = audio[start : start + WINDOW_SAMPLES]
        energy = sum(abs(value) for value in frame) / WINDOW_SAMPLES
        if energy < 250:
            continue
        center = start + WINDOW_SAMPLES / 2
        in_tail = center >= len(audio) * 0.55
        if positive and (not tail_only or in_tail):
            wake_frames.append(frame)
        else:
            other_frames.append(frame)
    return wake_frames, other_frames


def augment(frame: list[int], rng: random.Random) -> list[int]:
    gain = rng.uniform(0.35, 1.0)
    noisy: list[int] = []
    for value in frame:
        noise = rng.gauss(0, rng.uniform(0, 900))
        mixed = int(value * gain + noise)
        noisy.append(max(-32768, min(32767, mixed)))
    return noisy


def load_voice():
    from piper import PiperVoice

    if not MODEL_PATH.is_file() or not CONFIG_PATH.is_file():
        raise SystemExit(f"Piper voice is missing: {MODEL_PATH}")
    return PiperVoice.load(str(MODEL_PATH), config_path=str(CONFIG_PATH))


def build_sets(voice, rng: random.Random) -> tuple[list[list[int]], list[list[int]], list[list[int]], list[list[int]]]:
    train_pos: list[list[int]] = []
    train_neg: list[list[int]] = []
    eval_pos: list[tuple[str, list[int]]] = []
    eval_neg: list[tuple[str, list[int]]] = []
    scales = (0.9, 1.0, 1.15)
    noises = (0.2, 0.667)

    def collect(text: str, positive: bool, tail_only: bool) -> None:
        variants = [(scale, noise) for scale in scales for noise in noises]
        holdout = variants[-1]
        for scale, noise in variants:
            audio = to_16k(synthesize(voice, text, scale, noise))
            wake_frames, other_frames = labeled_windows(audio, positive, tail_only and positive)
            if (scale, noise) == holdout:
                if positive:
                    eval_pos.append((text, audio))
                else:
                    eval_neg.append((text, audio))
            else:
                for frame in wake_frames:
                    train_pos.append(frame)
                    train_pos.append(augment(frame, rng))
                for frame in other_frames:
                    train_neg.append(frame)

    for phrase in WAKE_PHRASES:
        collect(phrase, True, phrase in TAIL_PHRASES)
    for phrase in NEGATIVE_PHRASES:
        collect(phrase, False, False)
    silence = [0] * WINDOW_SAMPLES
    for _ in range(40):
        train_neg.append(augment(silence, rng))
    return train_pos, train_neg, eval_pos, eval_neg


def train(pos: list[list[int]], neg: list[list[int]], rng: random.Random):
    import torch
    from torch import nn

    class WakeNet(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            width = feature_size()
            self.net = nn.Sequential(
                nn.Linear(width, 64),
                nn.ReLU(),
                nn.Linear(64, 1),
                nn.Sigmoid(),
            )

        def forward(self, features: torch.Tensor) -> torch.Tensor:
            return self.net(features)

    def tensor(frames: list[list[int]]) -> torch.Tensor:
        import numpy as np

        values = np.stack([feature_vector(frame) for frame in frames])
        return torch.tensor(values, dtype=torch.float32)

    model = WakeNet()
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_fn = nn.BCELoss()
    positive = tensor(pos)
    negative = tensor(neg)
    epochs = 24
    for epoch in range(epochs):
        order_pos = list(range(len(pos)))
        order_neg = list(range(len(neg)))
        rng.shuffle(order_pos)
        rng.shuffle(order_neg)
        total = 0.0
        steps = 0
        for start in range(0, min(len(order_pos), len(order_neg)), 32):
            batch_pos = positive[order_pos[start : start + 32]]
            batch_neg = negative[order_neg[start : start + 32]]
            batch = torch.cat((batch_pos, batch_neg), dim=0)
            labels = torch.cat(
                (
                    torch.ones(batch_pos.shape[0], 1),
                    torch.zeros(batch_neg.shape[0], 1),
                ),
                dim=0,
            )
            optimizer.zero_grad()
            predicted = model(batch)
            loss = loss_fn(predicted, labels)
            loss.backward()
            optimizer.step()
            total += float(loss.detach())
            steps += 1
        print(f"epoch {epoch + 1}/{epochs} loss {total / max(steps, 1):.4f}")
    return model


def clip_scores(model, audio: list[int], threshold: float) -> tuple[int, list[float]]:
    import torch

    audio = pad_clip(audio)
    scores: list[float] = []
    streak = 0
    best = 0
    with torch.no_grad():
        for start in range(0, len(audio) - WINDOW_SAMPLES + 1, FRAME_SAMPLES):
            frame = audio[start : start + WINDOW_SAMPLES]
            values = torch.tensor(feature_vector(frame).reshape(1, -1), dtype=torch.float32)
            score = float(model(values).reshape(-1)[0])
            scores.append(score)
            streak = streak + 1 if score >= threshold else 0
            best = max(best, streak)
    return best, scores


def accepts(model, clips: list[tuple[str, list[int]]], threshold: float) -> int:
    detected = 0
    for _label, clip in clips:
        _streak, scores = clip_scores(model, clip, threshold)
        if scores and max(scores) >= threshold:
            detected += 1
    return detected


def export(model, path: Path) -> None:
    import torch

    path.parent.mkdir(parents=True, exist_ok=True)
    model.eval()
    torch.onnx.export(
        model,
        torch.zeros(1, feature_size()),
        str(path),
        input_names=["audio"],
        output_names=["score"],
        opset_version=17,
        dynamo=False,
    )


def install_settings(threshold: float) -> None:
    import json
    import sqlite3
    from datetime import datetime, timezone

    database = ROOT / "data" / "nexus.sqlite"
    if not database.is_file():
        print(f"Settings database not found at {database}. Activation was not changed.")
        return
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    connection = sqlite3.connect(database)
    try:
        for key, value in (("voice.activation", "wake"), ("voice.wake_threshold", threshold)):
            connection.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value), stamp),
            )
        connection.commit()
    finally:
        connection.close()
    print(f"Activation set to wake. Threshold {threshold}.")


def main() -> None:
    try:
        import torch
    except ImportError as exc:
        raise SystemExit("Install torch to train the wake model. It is not needed to run NEXUS.") from exc

    rng = random.Random(17)
    torch.manual_seed(17)
    voice = load_voice()
    print("Synthesizing Piper clips.")
    train_pos, train_neg, eval_pos, eval_neg = build_sets(voice, rng)
    print(f"Training windows: {len(train_pos)} wake, {len(train_neg)} other.")
    print(f"Held-out clips: {len(eval_pos)} wake, {len(eval_neg)} other.")
    if len(train_pos) < 8 or len(eval_pos) < 1:
        raise SystemExit("Not enough wake-word audio was synthesized.")
    model = train(train_pos, train_neg, rng)

    chosen = None
    for threshold in (0.95, 0.93, 0.91, 0.9, 0.88, 0.85, 0.8, 0.75):
        hits = accepts(model, eval_pos, threshold)
        misses = accepts(model, eval_neg, threshold)
        print(f"threshold {threshold:.2f}: wake clips detected {hits}/{len(eval_pos)}, false alarms {misses}/{len(eval_neg)}")
        if hits == len(eval_pos) and misses == 0:
            chosen = threshold
            break
    if chosen is None:
        print("Held-out scores at 0.85:")
        for label, clip in eval_pos + eval_neg:
            best, scores = clip_scores(model, clip, 0.85)
            peak = max(scores) if scores else 0.0
            print(f"  {label!r} streak {best} peak {peak:.3f}")
        raise SystemExit("The trained model did not separate the held-out clips. Nothing was installed.")

    export(model, OUTPUT)
    print(f"Wrote {OUTPUT} ({OUTPUT.stat().st_size} bytes).")
    install_settings(chosen)


if __name__ == "__main__":
    main()
