# Development log

## 2026-11-04

### Phase 0 — Environment

The repository contained only `NEXUS_OS_PLANNING.md`.

- OS: Omarchy 4.5.0rc3, kernel 7.2.14-1-omarchy, x86_64
- Python 3.14.9 at `/usr/bin/python3`
- Node 26.13.0 and npm 11.20.0 via mise
- Present on the machine: git, `ip`, `ss`, `systemctl`, `sensors`, `nvidia-smi`, Ollama 0.40.11
- Not present: Java
- At audit time Ollama was not accepting connections and `nvidia-smi` failed inside the sandbox. Outside the sandbox later, Ollama was reachable and the NVIDIA tool reported a GeForce RTX 4060 Laptop GPU
- No application code or package manifest existed, so nothing was reused

Assumptions: one local user, loopback by default, SQLite in `data/`, no system packages installed by NEXUS.

### Phases 1–10

The app was built as a FastAPI and React pair. Dependencies were limited to FastAPI, Uvicorn, WebSockets, React, and the Vite/TypeScript toolchain, plus pytest and httpx for tests. The reasons are in `DEPENDENCIES.md`.

Implemented behavior:

- Health, module registry, settings, notifications, confirmations, audit, and local search
- Hardware from `/proc` and `/sys`, with NVIDIA only when `nvidia-smi` succeeds
- Read-only system overview, processes, user/system service lists, user journal, and four fixed diagnostics
- Network interfaces plus allowlisted private TCP checks
- NVD search with cache and a local watchlist
- Ollama model list, task history, cancellation, and read-only tools
- Minecraft profile lifecycle tested with a fake `java` executable
- Research Markdown export and media CSV import that preserves empty cells

### Checks that were actually run

Backend, from `backend/` with the project virtualenv:

```text
31 passed
```

The suite includes health, restart persistence, agent write rejection, auth token, WebSocket reconnect, hardware samples, the uname diagnostic, public-IP rejection, NVD cache and provider failure, Ollama absence, task cancellation, a fake server start/console/stop/backup, research export, and CSV nulls.

Frontend:

```text
npx tsc --noEmit
npx vite build
```

Both completed without errors. The production JS entry was about 235 KB (about 74 KB gzip), with module pages split out.

A health request to the running API returned in about 16 ms. After startup the Uvicorn process was about 65 MB RSS. That is one observation, not a sustained idle benchmark.

### Browser pass

Against Vite at `http://127.0.0.1:5173` with the API on port 8787:

- Overview showed live CPU, 8.7 GB of 30.6 GB memory, a charging battery at 97%, grouped disks, and honest module states (Ollama reachable, Java missing)
- Hardware showed the RTX 4060, hwmon temperatures, and per-interface rates. A -273.2 C ACPI reading was removed because it is not a usable temperature
- System showed Omarchy, processes, user services, and `uname -a` from the allowlist. systemd `\x2d` escapes are decoded
- Network showed `wlo1` and gateway `192.168.1.1`. `8.8.8.8` was rejected. A loopback check reported connection refused
- AI listed local Ollama models and the read-only clock tool returned the current UTC time. No model job was started
- Game, media, settings, and the command palette opened. Search found a temporary research project, which was then deleted
- At a narrow viewport the sidebar sat off-canvas. The emulator would not apply the open offset even with an inline style, so the open animation was not visually confirmed there

The verification allowlist and the temporary research project were removed afterward.

### Known limits

- Java is not installed, so a real Minecraft server was not started
- Service start/stop and a terminal panel are not implemented
- NVD depends on the network and its rate limit
- Remote bind has no user accounts. Leave it off unless the host is trusted and a token is set
- Several btrfs subvolumes share one device. The UI shows that device once and counts the other mount points

## NEXUS VOICE implementation (2026-11-05)

The optional voice module and the `/voice` page were implemented inside the existing FastAPI process and React shell. The planner is `qwen3:4b` through the existing Ollama URL, the default STT is faster-whisper `small` on CPU, push-to-talk is the default activation, and every desktop action stays behind the allowlisted tool registry and the committed-plan gate.

Automated verification from the repository root:

```text
./scripts/test.sh
96 passed
```

That includes the voice contract, security, tool, planner, Ollama, audio, conversation, and API tests. The security suite proves that a speculative partial spawns neither `modrinth-app` nor `powerprofilesctl`, that `shell=True` is absent, that `planner.py` has no execution import, and that a level-2 window close raises until the existing confirmation routes approve the plan. `npm run typecheck` and `npm run build` both completed.

Model installation and optional Python extras were then completed with `scripts/voice-models.sh --yes` and `scripts/setup.sh --voice`:

- Ollama: `qwen3:4b` (2.5 GB) and `qwen2.5:3b` (1.9 GB)
- Silero VAD v6.2 ONNX
- faster-whisper small snapshot (`model.bin` 483,546,902 bytes)
- Piper `es_ES-davefx-medium` ONNX and config
- Python extras: onnxruntime, ctranslate2, faster-whisper, sounddevice, numpy, piper-tts

The real `qwen3:4b` conformance call returned `apps.launch` with `app_id=modrinth-app` and `power.set_profile` with `profile_id=performance`, so the JSON-schema gate passed. A second integration smoke test used the real planner with a fake capture engine: the final transcript `¿Cuánta RAM estoy utilizando?` produced a ready `hardware.memory` plan, and the executor called the recorder only after the plan reached `COMPLETED`. That test deliberately replaced the tool runner with a recorder, so it did not spawn a desktop process.

Piper 1.8 bundles its own espeak bridge, so the missing system `espeak-ng` binary does not block synthesis on this machine. The downloaded `es_ES-davefx-medium` voice loaded and produced 60,160 float samples at 22,050 Hz for a test sentence. The Silero v6.2 ONNX loaded on CPU and scored 75 speech frames at or above 0.5 for that same synthesized sentence once the required 64-sample context window was included. faster-whisper small on CPU, int8, beam 5 transcribed it in 1.18 seconds as `abre el moderín tipo en el ordenador de rendimiento.`; that is an actual observation, not a latency target and not a word-error claim.

Real microphone capture and a real desktop tool spawn were not exercised. The integration smoke test used a fake capture engine and a recorder in place of the tool runner, so no microphone was opened and no application was launched. `scripts/voice-bench.sh` remains the manual benchmark entry point and refuses to run while Ollama is down or voice is disabled.

