# OpenCode handoff

You are the implementer. The architecture is already decided. Do not replace it with a second service, a browser microphone, a streaming tool-calling loop, or a different model server.

Read `VOICE_UPGRADE/README.md`, then this file, then the contract files it points at. If this file and `SPECULATIVE_PROCESSING.md` disagree, `SPECULATIVE_PROCESSING.md` wins. If this file and `TOOL_REGISTRY.md` disagree, `TOOL_REGISTRY.md` wins. If this file and `AI_BRAIN.md` disagree on a model id, `AI_BRAIN.md` wins.

Planning date: 2026-11-05. Nothing in the voice module exists yet.

## What you are building

An optional voice module inside the current FastAPI process and one page in the current React app.

The user holds a button (push-to-talk) and speaks Spanish. While the button is down you transcribe and ask Ollama for a JSON plan. That plan is `SPECULATIVE` and must not run tools. When the button goes up you finalize the transcript, reconcile, and only then may move to `EXECUTING`.

Wake word "NEXUS" is a later switch. There is no wake model file. Do not download the English openWakeWord models.

## What you must not do

- Do not edit product behavior outside the file list in `IMPLEMENTATION_PLAN.md`.
- Do not add tools to `SAFE_TOOLS` in `backend/app/modules/ai/service.py`. Voice tools are a separate registry. The chat agent stays read-only.
- Do not let `planner.py` import `executor.py` or `tools/runner.py`.
- Do not call tools, `subprocess`, or `ConfirmationService.create` while the plan state is `SPECULATIVE`.
- Do not set `shell=True`. Do not build shell strings.
- Do not pass model text to `hyprctl` except the address regex in `TOOL_REGISTRY.md`.
- Do not call `hl.dsp.exec_cmd`, `exec_raw`, `window.kill`, or `window.signal`.
- Do not use `sudo`, `pkexec`, `doas`, or `su`.
- Do not read `~/.local/share/ModrinthApp/app.db`.
- Do not open the microphone unless `voice.enabled` is true and the user is in push-to-talk or has opted into wake mode.
- Do not persist partial transcripts or speculative plans in SQLite or `ai_tasks`.
- Do not install apt/pacman packages. Do not run `ollama pull` from the app or from `setup.sh`.
- Do not download models while implementing tests. `scripts/voice-models.sh` downloads only with `--yes`, and you do not pass `--yes` unless the user asks.
- Do not start as root. The process already refuses.
- Do not invent a Modrinth profile CLI. `minecraft.launch_profile` stays unavailable until `voice.launcher_commands["modrinth"]` is a saved argv list.
- Do not require Redis, Celery, a second database, or a second frontend.

## Reuse these existing pieces

| Need | Use |
| --- | --- |
| HTTP errors | `ApiError` |
| Settings | `SettingsStore`. Add keys. Do not read a parallel config file. |
| Ollama URL check | `assert_local_http_url` and `AiService.base_url` |
| Cancel an HTTP body | `CancelToken` |
| Chat streaming | leave `stream_chat` alone. Add `voice_chat`. |
| Confirmations | `ConfirmationService` with actor `user` |
| Audit | `AuditLog.record` with actor `voice` |
| Events and UI fan-out | `EventBus` and `ChannelHub` channel `voice` |
| Hardware numbers | `HardwareService.sample` |
| Server start/stop | `GameManager.start` and `stop` with their existing confirmation action names |
| Agent list and tasks | `AiService.list_profiles`, `create_task`, `list_tasks` |
| Notifications | `NotificationService` |
| WebSocket auth | copy `_authorized` in `ws.py` |
| Frontend fetch | `api()` in `frontend/src/services/api.ts` |
| Frontend page shell | `PageHeader`, `Badge`, lazy route map |

Actor header `agent:` is rejected on writes. Do not use it for voice.

## Models and configuration you must hard-code as defaults

Default profile:

| Piece | Identifier |
| --- | --- |
| Planner | `qwen3:4b` |
| Planner request | `think: false`, `temperature: 0`, `num_ctx: 4096`, `num_predict: 400`, `keep_alive: "30m"`, `stream: false`, `format` = schema in `SPECULATIVE_PROCESSING.md` |
| Fallback planner | `qwen2.5:3b` |
| STT | `Systran/faster-whisper-small`, language `es`, device `cpu`, `compute_type` `int8`, partial beam 1, final beam 5 |
| VAD | Silero file from tag `v6.2`, 16 kHz, 512-sample window, or energy fallback |
| TTS | `es_ES-davefx-medium` at 22050 Hz |
| Activation | `ptt` |
| Endpoint silence | 450 ms, used in wake mode only |

Lightweight profile: planner `qwen3:1.7b`, `num_ctx` 2048, STT `Systran/faster-whisper-base`.

Quality profile: planner `qwen2.5:7b` after unloading `qwen3:4b`, partial STT still `small`, final STT `mobiuslabsgmbh/faster-whisper-large-v3-turbo` on CPU. Do not keep both Ollama models loaded. Do not load the 7B tag if the hardware sample shows under 1500 MiB free VRAM.

The machine already has Ollama client 0.40.11 and one unrelated manifest, `eriktonon/deepseek-v4.1-flash-1017:9b`. Do not select it.

Full orchestration, OOM retry, and the conformance sentence are in `AI_BRAIN.md`.

## Interfaces to implement

### Plan states

`SPECULATIVE`, `INVALIDATED`, `COMMITTED`, `AWAITING_CONFIRMATION`, `EXECUTING`, `COMPLETED`, `FAILED`, `CANCELLED`.

`Executor.run` accepts only `COMMITTED`. The route that finishes a confirmation consumes every confirmation id, sets `COMMITTED`, then calls `run`.

### Session states

`OFF`, `ARMED`, `CAPTURING`, `FINALIZING`, `SPEAKING`, `CONVERSATION`, `STOPPED`.

PTT: `OFF` or `CONVERSATION` to `CAPTURING` on down, to `FINALIZING` on up.

### HTTP

```text
GET  /api/v1/voice/status
GET  /api/v1/voice/tools
POST /api/v1/voice/enable
POST /api/v1/voice/disable
POST /api/v1/voice/stop
POST /api/v1/voice/ptt/down
POST /api/v1/voice/ptt/up
POST /api/v1/voice/plans/{plan_id}/execute
GET  /api/v1/voice/turns
WS   /ws/v1/voice
```

### Settings keys

`voice.enabled`, `voice.activation`, `voice.model_profile`, `voice.planner_model`, `voice.planner_fallback_model`, `voice.stt_model`, `voice.stt_device`, `voice.tts_voice`, `voice.endpoint_silence_ms`, `voice.conversation_timeout_seconds`, `voice.wake_threshold`, `voice.num_ctx`, `voice.allowed_directories`, `voice.launcher_commands`.

Defaults and validators are in `ARCHITECTURE.md`. `voice.allowed_directories` is a list of `{id, path}`.

### Migration

`backend/app/database/migrations/003_voice.sql` creates `voice_turns` as specified in `ARCHITECTURE.md`. Insert rows only after commit or terminal failure.

### Tool ids

Register exactly the ids in `TOOL_REGISTRY.md`. Levels, timeouts, and argv templates are there. Do not add a shell tool.

Level-2 confirmations:

- `game.server_start` / `game.server_stop` use existing actions `game.server.start` and `game.server.stop`.
- Other level-2 tools share one new action, `voice.plan.confirm`, which you add to `SENSITIVE_ACTIONS`.

## Order of work

Follow `TASK_BREAKDOWN.md`. Short form:

```text
V-01 V-02
V-10 then V-11 V-12 V-13 V-14 V-15 V-16 in parallel
V-20 V-21 V-22
V-30 in parallel with tools, same ollama.py owner
V-40 V-41 V-42 in parallel with the planner
V-50
V-60 integrator only
V-70
V-80 manual
V-90 benchmark script
```

One agent owns `main.py`, `context.py`, `registry.py`, `settings.py`, `records.py`, and `ws.py`. Other agents do not touch them.

## Tests you run

From the repo:

```bash
./scripts/test.sh
```

That must pass before and after integration on a machine with no microphone and no voice wheels.

Targeted:

```bash
.venv/bin/pytest backend/tests/test_voice_contracts.py backend/tests/test_voice_security.py backend/tests/test_voice_tools.py backend/tests/test_voice_planner.py backend/tests/test_voice_ollama.py backend/tests/test_voice_audio.py backend/tests/test_voice_conversation.py backend/tests/test_voice_api.py
```

The security test must prove a speculative partial does not spawn `modrinth-app` or `powerprofilesctl`. The worked example is in `TESTING.md`.

Frontend:

```bash
cd frontend && npm run typecheck
```

Then exercise `/voice` in the browser as `FRONTEND.md` describes.

Do not mark latency targets as passed. They are not measured. Run `scripts/voice-bench.sh` only after the user has installed models, and store output under `logs/`.

## How you know you are finished

All of these are true:

1. `./scripts/test.sh` passes.
2. With voice disabled, the process does not open a capture device. Cover this with a test that the fake device's open count stays 0.
3. A speculative plan cannot call `Executor.run`.
4. The Modrinth plus performance example spawns those two commands only after commit, and does not spawn a PvP profile.
5. A level-2 window close waits for the existing confirmation routes.
6. `voice.plan.confirm` is in `SENSITIVE_ACTIONS`. `SAFE_TOOLS` is unchanged.
7. The Voice page is a route in the existing shell, with English and Spanish strings.
8. Missing STT, TTS, or Ollama leaves the API up and the status `degraded` or `unavailable`.
9. `scripts/voice-models.sh` without `--yes` exits non-zero and does not contact the network. Check with a dry `--print` if you add that flag.
10. You did not commit model binaries or `data/`.

## Local facts that will save you a wrong turn

- Hyprland is 0.57.1. Old `hyprctl dispatch focuswindow` is not the API. Use the Lua templates in `TOOL_REGISTRY.md`. They were not executed during planning. If hyprctl does not return `ok`, fail the tool.
- `hyprctl clients -j` works and includes `address`, `class`, `title`, `pid`, `fullscreen`.
- Power profile ids on this machine: `performance`, `balanced`, `power-saver`.
- Modrinth desktop id: `modrinth-app`. Profile directory name that exists: `Fabric 1.21.11`. There is no `PvP` profile.
- Brightness device `amdgpu_bl2` is readable. The sysfs file is root-owned mode 644. A failed set is `unavailable`.
- Default sink may be Bluetooth. Do not change it in code.
- GPU: RTX 4060 Laptop, 8188 MiB. Keep Whisper on CPU.
- `espeak-ng` is not installed. TTS will be unavailable until the user installs it.
- Python is 3.14.9. Voice wheels are optional precisely because of that.

## First commit suggestion

The user asked for planning only from the architect. When they ask you to implement, start with V-01 through V-22 and the tests. Land the state machine before you open the microphone.
