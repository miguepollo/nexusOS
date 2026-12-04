# Dependencies

Voice dependencies are optional. `scripts/setup.sh` does not install them unless the operator passes `--voice`. The application starts without them. Missing imports become `unavailable` status, not a crash.

## Python extras

Create `backend/requirements-voice.txt`. Do not add these to `backend/requirements.txt`. When `--voice` is implemented, `setup.sh` installs this file with the existing venv pip and writes a separate stamp. Exact pins are chosen at install time from wheels that support CPython 3.14 on manylinux x86_64. The audit did not run pip.

| Package | Minimum known to publish cp314 or to be pure Python | Role |
| --- | --- | --- |
| `onnxruntime` | 1.24.1 has cp314 manylinux wheels. 1.31.1 was listed with `cp314` manylinux x86_64 wheels in a package index at audit time. | Silero and Piper ONNX |
| `ctranslate2` | 4.6.1 added cp314 wheels, per the whisperX 3.14 port notes. Later 4.8.x releases exist. | faster-whisper |
| `faster-whisper` | Current release that depends on a 3.14-capable ctranslate2 | STT |
| `sounddevice` | 0.5.6, Python `>=3.7`. The wheel bundles PortAudio. | Capture and playback |
| `numpy` | A version compatible with the three packages above | Audio arrays |
| `piper-tts` | Whatever current release imports on 3.14 | TTS |

`openwakeword` is not a required dependency. The wake path loads `nexus.onnx` with ONNX Runtime directly so the package cannot download the English pretrained models. Do not depend on `webrtcvad`.

`httpx` stays a test dependency. Ollama stays on urllib.

## Models the user downloads

Script `scripts/voice-models.sh --yes`. Refuses without `--yes`. Does not run on app start.

| Piece | Identifier | Source | Size |
| --- | --- | --- | --- |
| Planner | `qwen3:4b` | `ollama pull qwen3:4b` | 2.5 GB, Q4_K_M, from the Ollama library page |
| Fallback | `qwen2.5:3b` | `ollama pull qwen2.5:3b` | 1.9 GB, Q4_K_M |
| Lightweight planner | `qwen3:1.7b` | `ollama pull qwen3:1.7b` | 1.4 GB, Q4_K_M. Optional. |
| Quality planner | `qwen2.5:7b` | `ollama pull qwen2.5:7b` | 4.7 GB, Q4_K_M. Optional. |
| VAD | `silero_vad.onnx` at tag `v6.2` | `https://github.com/snakers4/silero-vad/raw/v6.2/src/silero_vad/data/silero_vad.onnx` | Not measured for v6. v5 was documented near 2.2 MB. |
| STT default | `Systran/faster-whisper-small` | Hugging Face snapshot of `config.json`, `model.bin`, `tokenizer.json`, `vocabulary.txt`, `preprocessor_config.json` | Repo storage 483,546,902 bytes on 2026-11-05 |
| STT lightweight | `Systran/faster-whisper-base` | same layout | Size not fetched. Print it at download. |
| STT quality | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | same layout | Size not fetched. Print it at download. |
| TTS | `es_ES-davefx-medium.onnx` and `.onnx.json` | `https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/` | 63.2 MB and 4.82 kB listed upstream |
| TTS alternate | `es_ES-sharvard-medium` | same tree under `sharvard/medium` | 76.7 MB onnx listed upstream |
| Wake | `data/voice/models/wake/nexus.onnx` | Not downloaded. User-trained. | None |

Files land in `data/voice/models/`. `data/` is already untracked runtime state.

## System packages NEXUS will not install

| Package | Why it is needed | If it is missing |
| --- | --- | --- |
| `espeak-ng` | Piper phonemes. VERIFIED absent. | TTS `unavailable`. Text still shows in the UI. |
| `ollama` | Planner. VERIFIED client 0.40.11 is installed. Server was not running. | Planner `unavailable`. |
| `powerprofilesctl`, `wpctl`, `brightnessctl`, `hyprctl`, `xdg-open` | Tools. Present on this Omarchy machine. | That tool is `unavailable`. |
| NVIDIA driver | GPU planner. VERIFIED driver 615.78.08 when queried outside the sandbox. | Ollama may fall back to CPU on its own. Voice still sets `num_gpu` 0 only after an out-of-memory error. |

The user may install `espeak-ng` with their own package manager. OpenCode does not put `nala`, `apt`, or `pacman` in `setup.sh`.

## Frontend

No new npm dependencies. The waveform is a canvas.

## Explicitly not added

Redis, Celery, Kafka, PostgreSQL, SQLAlchemy, a second web framework, Playwright, a wake-word cloud SDK, Picovoice, or an HTTP client for STT.
