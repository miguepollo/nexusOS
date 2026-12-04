# Repository audit

Audit date: 2026-11-05. Scope: `/home/migue/dev/nexusOS` plus read-only inspection of the machine that holds the checkout. Nothing was installed and no model was downloaded.

Labels: VERIFIED, DOCUMENTED, ASSUMPTION. An assumption is something the code implies but this pass did not execute.

## Verdict

NEXUS OS is one local modular monolith. Voice must be a new module inside that monolith. The current AI module is a read-only Ollama chat task runner. It is the integration point for model I/O and cancellation, not the place to execute desktop actions.

## Process and deployment

VERIFIED from `ARCHITECTURE.md`, `README.md`, `scripts/dev.sh`, `scripts/serve.sh`, and `backend/app/main.py`:

- Development runs Uvicorn on `127.0.0.1:8787` and Vite on `127.0.0.1:5173`.
- Vite proxies `/api`, `/health`, and `/ws` to the backend (`frontend/vite.config.ts`).
- `scripts/serve.sh` builds `frontend/dist` and Uvicorn serves that directory plus the API.
- `create_app()` refuses to start when `os.geteuid() == 0`.
- Non-loopback bind is refused unless `NEXUS_ALLOW_REMOTE=1` (`backend/app/core/config.py`).
- Optional auth is a shared bearer token in `NEXUS_AUTH_TOKEN`, also accepted as cookie `nexus_token`. There is no user account system.

## Backend

VERIFIED.

| Piece | Location | Behavior voice must reuse |
| --- | --- | --- |
| Framework | FastAPI 0.162.0, Uvicorn 0.54.0, Pydantic via FastAPI | New routes under `/api/v1/voice`. Same error JSON shape from `ApiError`. |
| App state | `AppContext` in `backend/app/context.py` | Add a `voice` field. Construct it in `create_app()`. |
| Modules | `backend/app/registry.py` | Add a `voice` health spec. Do not invent a plugin loader. |
| Database | stdlib `sqlite3`, WAL, one connection, one lock, `backend/app/core/db.py` | New migration `003_voice.sql`. Do not add SQLAlchemy or a second database. |
| Migrations | `backend/app/database/migrations/001_core.sql`, `002_domain.sql` | Ordered by filename. Applied once into `schema_migrations`. |
| Settings | `SettingsStore` in `backend/app/core/settings.py` | Unknown keys raise `unknown_setting`. Every voice setting needs a default and a validator. |
| Events | `EventBus` in `backend/app/core/events.py` | `persist=True` inserts into `events` and caps the table at 1000 rows. High-frequency voice frames must use `persist=False`. |
| Live fan-out | `ChannelHub` in `backend/app/core/hub.py` | Bounded queues. A slow client drops the oldest message. New channel name: `voice`. |
| WebSockets | `backend/app/ws.py` | Existing sockets: `/ws/v1/hardware`, `/ws/v1/notifications`, `/ws/v1/agents`, `/ws/v1/game/servers/{id}/console`. Add `/ws/v1/voice`. Auth is the cookie token only. |
| HTTP client | `urllib` in `backend/app/core/http.py` | Ollama stays on urllib. `CancelToken` closes the response body. |
| Logging | `backend/app/core/logging.py` | Logger name `nexus`, rotating file `logs/nexus.log`. |
| Clock | `backend/app/core/clock.py` | UTC ISO timestamps. |

Existing tables that voice reads and does not replace: `settings`, `notifications`, `audit_log`, `events`, `confirmations`, `ai_profiles`, `ai_tasks`, `game_servers`, `hardware_samples`.

## HTTP middleware that affects voice

VERIFIED in `guard()` inside `backend/app/main.py`:

- Any actor header starting with `agent:` receives HTTP 403 on `POST`, `PUT`, `PATCH`, and `DELETE`.
- `ConfirmationService` also rejects actors that start with `agent:` (`backend/app/core/records.py`).

DECISION: the voice runtime does not call the API as `agent:voice`. In-process service calls that must satisfy the existing confirmation actor check use actor `user`. Voice-specific audit rows use actor `voice` and put `utterance_id` in `details`. See `SECURITY.md`.

## Frontend

VERIFIED.

| Piece | Location |
| --- | --- |
| React 19.3.1, React DOM 19.3.1 | `frontend/package.json` |
| Vite 8.3.5, TypeScript 7.0.2 | same |
| No router package | History API in `frontend/src/app/App.tsx` |
| Routes | `PAGES` map in `App.tsx`. Lazy-loaded module files. |
| Navigation | `NAV` in `frontend/src/app/nav.ts` |
| Icons | Exhaustive `switch` in `frontend/src/components/ui.tsx`. A new icon requires a new case and a `never` default. |
| Copy | `frontend/src/i18n.ts`. Each entry is `[English, Spanish]`. |
| API | `frontend/src/services/api.ts`. Sets `X-Nexus-Actor: user`. |
| Styles | `frontend/src/styles/global.css` only. No component library. |
| Shared UI | `PageHeader`, `Badge`, `Meter`, `Icon` |

There is no chart library and no waveform component. The Voice page adds a small canvas in its own module.

## AI module, and what voice must not overload

VERIFIED in `backend/app/modules/ai/`.

- Ollama base URL comes from setting `ai.ollama_base_url` or `NEXUS_OLLAMA_URL` (default `http://127.0.0.1:11434`). `assert_local_http_url` rejects public hosts.
- `ollama.get_tags` calls `GET /api/tags`.
- `ollama.stream_chat` calls `POST /api/chat` with `stream: true`. It does not send `format`, `think`, `keep_alive`, or `options`.
- `ollama.delete_model` calls `DELETE /api/delete`.
- Tasks live in `ai_tasks`. Default concurrency is 1, maximum 2 (`ai.max_concurrent_tasks`). Timeout default 180 seconds.
- Profiles may enable only `clock.now`, `hardware.summary`, `system.overview`, and `notifications.unread`. `shell_available` is hard-coded `false`.
- `run_tool` calls those four functions in-process. It does not ask the model to choose a shell command.
- Cancellation is `CancelToken` plus a thread. Shutdown joins threads for 1 second.
- Task progress is published on the `agents` WebSocket channel.

DECISION: voice inference does not create `ai_tasks` rows for speculative plans. Those rows are the user-visible chat history. A speculative transcript must not be stored as a chat task. Voice gets its own function in `ollama.py` that adds `format`, `think`, `keep_alive`, and `options`, and reuses `CancelToken`.

## Confirmations and audit

VERIFIED. Sensitive actions today:

`game.server.start`, `game.server.stop`, `game.server.backup`, `game.server.delete`, `network.discover`, `research.project.delete`, `media.item.delete`, `ai.profile.delete`, `ai.model.delete`.

A confirmation is created by a non-agent actor, expires in 120 seconds, must be approved by the same actor, and is consumed once. The UI confirm dialog is `ConfirmContext` in `App.tsx`.

Voice level-2 actions need new entries in `SENSITIVE_ACTIONS`. That is an allowed, explicit edit. Do not weaken the agent rejection.

## Hardware, system, and game services voice can call

VERIFIED.

`HardwareService.sample()` returns `sampled_at`, `cpu` (`usage_percent`, `cores`, `model`, load), `memory` (`total_bytes`, `available_bytes`, `used_bytes`, `usage_percent`), `disks[]` (`device`, `mount`, `mounts`, `fstype`, `total_bytes`, `used_bytes`, `free_bytes`, `usage_percent`), `network`, `battery`, `temperatures`, and `gpu`. GPU data comes from `nvidia-smi` and is an explicit unavailable object when the command fails. Samples are cached for 1 second inside the service.

`system.probe.overview()` returns distro, kernel, architecture, hostname, uptime, CPU count, and Python version. `processes()` reads `/proc`. Diagnostics are a fixed argv table: `uname`, `os-release`, `uptime`, `ip-brief`. They are not a shell tool.

`GameManager` starts a Minecraft **server** jar with `subprocess.Popen` and `shell` left at the default false. Start and stop require confirmation. This is not the Modrinth client.

## Tests and dependencies

VERIFIED.

- Backend tests: pytest 9.2.0, httpx 0.28.1 for `TestClient`. `backend/tests/conftest.py` builds an app in a temporary data directory with an empty auth token.
- `./scripts/test.sh` runs backend tests and the frontend type check.
- Runtime Python requirements are only FastAPI, Uvicorn, and websockets. The lock file is `backend/requirements.lock.txt`.
- Frontend has no test runner. Typecheck is `tsc --noEmit`.
- Python in `.venv` is 3.14.9. Voice wheels must support CPython 3.14. See `DEPENDENCIES.md`.
- README states 31 pytest tests for the current product. Voice adds tests; it does not rewrite the existing ones.

## Local machine facts used by the tool registry

VERIFIED on 2026-11-05 unless noted.

| Check | Result |
| --- | --- |
| OS session | Wayland, `XDG_CURRENT_DESKTOP=Hyprland`, Hyprland 0.57.1 |
| CPU | AMD Ryzen 7 7840HS, 16 logical CPUs |
| RAM | `MemTotal` 32105744 kB |
| GPU | `nvidia-smi` outside the sandbox: NVIDIA GeForce RTX 4060 Laptop GPU, 8188 MiB, driver 615.78.08. At probe time memory used was 2 MiB. Inside the sandbox, `nvidia-smi` could not talk to the driver. |
| Ollama client | `/usr/local/bin/ollama`, client version 0.40.11. The server was not running. `ollama list` failed with a connection error. |
| Installed Ollama manifest | One file: `eriktonon/deepseek-v4.1-flash-1017:9b` under `~/.ollama/models/manifests/registry.ollama.ai/`. `qwen3:4b` and `qwen2.5:3b` are not installed. |
| Audio server | PipeWire 1.6.10. `pactl info` reports PulseAudio on PipeWire 1.6.10. `wpctl` and `pw-cat` exist. |
| Default devices at probe time | Sink: Bluetooth Tronsmart Element T6 Mini. Source: Ryzen HD Audio Controller Stereo Microphone. A later `wpctl get-volume` showed sink 0.10 and source 0.76. |
| Power profiles | `powerprofilesctl list`: `performance` (active), `balanced`, `power-saver`. Drivers `amd_pstate` and `platform_profile`. |
| Brightness | `brightnessctl` lists `amdgpu_bl2`. Sysfs `brightness` is mode 644, root:root. The user is in groups `migue`, `ollama`, and `wheel`, not `video`. Read succeeded. Write was not attempted. |
| Window manager tools | `hyprctl` exists. `wmctrl` does not. `hyprctl clients -j` returned windows with `address`, `class`, `title`, `pid`, `fullscreen`, `floating`, `workspace`, `monitor`, `mapped`, `hidden`, `size`, and `visible`. `hyprctl dispatch help` failed because 0.57 expects a Lua dispatcher object. |
| App launch | `gio` and `xdg-open` exist. `/usr/share/applications/modrinth-app.desktop` has `Exec=modrinth-app %u`. `/usr/bin/modrinth-app` exists. `modrinth-app --help` did not print usage; it behaved as a GUI launch and was killed. No headless CLI was verified. |
| Modrinth data | `~/.local/share/ModrinthApp/profiles/Fabric 1.21.11` exists. No directory named PvP was present. `app.db` exists and must not be opened by voice (it may hold account data). |
| Minecraft Java servers | The NEXUS game module is present. No `~/.minecraft` or `~/.prismlauncher` directory was present. |
| Missing speech tools | `piper`, `whisper`, `whisper-cli`, `vosk`, and `espeak-ng` were not on `PATH`. |
| Python speech libraries | `onnxruntime`, `ctranslate2`, `faster_whisper`, `sounddevice`, `openwakeword`, and `piper` are not installed in `.venv`. |

## What does not exist

VERIFIED by search of `backend/app` and `frontend/src`:

- No voice, wake-word, VAD, STT, or TTS module.
- No WebSocket for audio.
- No desktop window, volume, brightness, or power-profile API.
- No Redis, Celery, Kafka, or second database.
- No automatic model download.

## Conventions OpenCode follows

- Python names, comments, and new UI message keys are English. Spanish is data: i18n strings and the spoken `say` field.
- Errors use `ApiError(status, code, message)`.
- Subprocess calls pass an argv list, `check=False`, and a timeout. `shell=True` is not used.
- Missing external tools return `{available: false, reason: ...}` rather than a stack trace to the UI.
- Optional integrations are detected. They are not installed by the application.
- Agents cannot approve confirmations or call write endpoints.

## Assumptions

- ASSUMPTION: `brightnessctl set` will fail for this user without a privileged helper. The tool must treat a non-zero exit as unavailable. This was not executed, because planning must not change brightness.
- ASSUMPTION: PortAudio can open the PipeWire default source through the `sounddevice` wheel. The library was not imported, because it is not installed.
- ASSUMPTION: Ollama 0.40.x honors `think: false` together with a JSON schema for `qwen3:4b`. A conformance test in `TESTING.md` is mandatory before the model is accepted. Upstream has had bugs in this combination; see `AI_BRAIN.md`.
