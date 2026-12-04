# Architecture

## Decision

NEXUS VOICE runs inside the existing FastAPI process. The React application remains the only UI. SQLite remains the only database. Ollama remains the only language-model server. Audio models run in-process through Python libraries loaded from an optional requirements file.

This is a module, not a microservice. Threads inside `VoiceRuntime` are an implementation detail of that module. They do not get their own port, framework, or database.

## Why not a browser microphone

DECISION. Wake word and push-to-talk must work while the Voice page is not focused, and speculative capture must not depend on a tab staying alive. `getUserMedia` is not the capture path. The backend opens the PipeWire source. The browser receives levels, transcripts, and plans over `/ws/v1/voice`. It does not receive raw PCM.

## Why not a second Python service

DECISION. A second interpreter would duplicate settings, audit, and confirmation rules. CPython 3.14 wheels exist for the chosen libraries (`DEPENDENCIES.md`), so a sidecar is not required for packaging. If an import fails, that subsystem reports `unavailable`. The API process still starts.

## Component map

```text
React Voice page
    |  fetch /api/v1/voice/*     websocket /ws/v1/voice
    v
Voice router  ----  VoiceService (facade on AppContext)
                        |
                        +-- VoiceRuntime
                        |     capture thread
                        |     speech thread (VAD, wake, endpoint)
                        |     stt thread
                        |     planner thread
                        |     playback thread
                        |
                        +-- SnapshotBuffer
                        +-- PlanStore (memory + committed rows)
                        +-- CapabilityCache
                        +-- Conversation
                        +-- ToolRegistry
                        +-- Executor          <--- only COMMITTED plans
                        |
                        +-- existing services, called in-process:
                              HardwareService, AiService, GameManager,
                              NotificationService, ConfirmationService,
                              AuditLog, EventBus, ChannelHub, SettingsStore
                        |
                        +-- Ollama HTTP (new voice function, CancelToken)
                        +-- allowlisted subprocess argv (apps, hyprctl, wpctl,
                            powerprofilesctl, brightnessctl, xdg-open)
```

## Module layout

OpenCode creates this tree and does not scatter voice logic into unrelated modules:

```text
backend/app/modules/voice/
  router.py
  service.py
  runtime.py
  contracts.py
  snapshots.py
  planner.py
  reconcile.py
  conversation.py
  executor.py
  cache.py
  audio/devices.py
  audio/capture.py
  audio/playback.py
  audio/vad.py
  audio/wake.py
  audio/stt.py
  audio/tts.py
  tools/registry.py
  tools/runner.py
  tools/apps.py
  tools/windows.py
  tools/power.py
  tools/audio_out.py
  tools/display.py
  tools/hardware.py
  tools/files.py
  tools/minecraft.py
  tools/nexus_tools.py
backend/app/database/migrations/003_voice.sql
backend/requirements-voice.txt
backend/tests/test_voice_*.py
frontend/src/modules/VoicePage.tsx
scripts/voice-models.sh
```

`tools/runner.py` is the only module allowed to spawn tool subprocesses. `planner.py` must not import `executor.py` or `runner.py`. A unit test imports `planner` and fails if those names appear in its module source.

## Lifecycle

In `create_app()`:

1. Construct `VoiceService` with the same collaborators as the other services.
2. Store it on `AppContext`.
3. In the lifespan, after `hub.bind_loop`, call `voice.start()` only when setting `voice.enabled` is true.
4. On shutdown, call `voice.shutdown()` before `ai.shutdown()`, so playback and Ollama streams close first.

`voice.enabled` defaults to false. A process that has not opted in does not open the microphone.

`start()` starts the runtime threads. `shutdown()` sets the runtime generation to stopped, cancels Ollama tokens, closes audio streams, and joins threads for at most 2 seconds.

## Two state machines

Audio session state and plan state are different. Mixing them is a defect.

### Session states

| State | Microphone | What is allowed |
| --- | --- | --- |
| `OFF` | closed | Settings and status reads. |
| `ARMED` | open only in wake mode | Wake-word scores. No STT. |
| `CAPTURING` | open | VAD, partial STT, speculative plans. |
| `FINALIZING` | capture continues, utterance frozen | Final STT, reconcile, commit. |
| `SPEAKING` | open for barge-in | TTS playback. No new execution from the old plan. |
| `CONVERSATION` | depends on activation mode | Follow-up window. See `CONVERSATION.md`. |
| `STOPPED` | closed | Emergency stop. Plans invalidated. |

Push-to-talk never sits in `ARMED` with the microphone open. The microphone opens on `ptt_down` and the session enters `CAPTURING`. `ptt_up` enters `FINALIZING`.

Wake mode sits in `ARMED` with the microphone open. A positive wake moves to `CAPTURING`. Silence endpoint moves to `FINALIZING`.

### Plan states

| State | Who sets it | Execution |
| --- | --- | --- |
| `SPECULATIVE` | Planner, while the utterance is open | Forbidden |
| `INVALIDATED` | A newer snapshot, a cancel, or a failed reconcile | Forbidden |
| `COMMITTED` | Reconcile after speech has ended | Not yet. The executor may take it. |
| `AWAITING_CONFIRMATION` | Commit, when any action is level 2 | Forbidden until the confirmation is consumed |
| `EXECUTING` | Executor, after commit and permission checks | The only state in which tools run |
| `COMPLETED` | Executor | Terminal |
| `FAILED` | Executor or final planner timeout | Terminal |
| `CANCELLED` | Emergency stop, barge-in before execution, or superseded generation | Terminal |

A plan object never goes from `SPECULATIVE` to `EXECUTING`. The only legal predecessor of `EXECUTING` is `COMMITTED`, or `AWAITING_CONFIRMATION` after `ConfirmationService.consume` succeeds.

## Identifiers

| Field | Type | Rule |
| --- | --- | --- |
| `session_id` | UUID string | One per armed or PTT session until standby. |
| `utterance_id` | UUID string | One per user turn. |
| `snapshot_id` | int | Monotonic per utterance, starting at 1. |
| `plan_id` | UUID string | New id when a speculative plan is replaced with a non-prefix revision. |
| `revision` | int | Increments when the action list changes. |
| `generation` | int | Process-wide counter. Incremented on cancel, new utterance, and emergency stop. |

Every planner result carries the `generation` and `utterance_id` it was started with. The runtime drops the result when either value is stale.

## Data that is stored

SQLite migration `003_voice.sql`:

```sql
CREATE TABLE voice_turns (
    id TEXT PRIMARY KEY,
    utterance_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    state TEXT NOT NULL,
    final_transcript TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_voice_turns_created ON voice_turns (created_at DESC);
```

Rows are inserted only when a plan becomes `COMMITTED` or a turn reaches a terminal state. Speculative snapshots are memory-only. The table is capped at 200 rows using the same delete-oldest pattern as `events`.

Audio bytes are not written to SQLite, logs, or the WebSocket.

## Events

Published with `EventBus.publish` and then `hub.publish("voice", ...)`.

| Name | Persist | Payload |
| --- | --- | --- |
| `voice.session.started` | no | `session_id`, `mode` |
| `voice.snapshot.partial` | no | `utterance_id`, `snapshot_id`, `text`, `stable` |
| `voice.plan.updated` | no | plan object in `SPECULATIVE` or `INVALIDATED` |
| `voice.plan.committed` | yes | plan object |
| `voice.plan.awaiting_confirmation` | yes | `plan_id`, `confirmations` (list of `{id, action, target}`), `summary` |
| `voice.action.finished` | yes | `plan_id`, `action_id`, `outcome` |
| `voice.turn.finished` | yes | `utterance_id`, `state` |
| `voice.emergency_stop` | yes | `generation` |

`voice.snapshot.partial` is also sent on the hub even when the bus subscriber is busy. The hub message is the UI source. Do not persist partials.

## API surface

All routes live on `APIRouter(prefix="/api/v1/voice")`.

| Method | Path | Effect |
| --- | --- | --- |
| GET | `/status` | Session state, model readiness, device names, last plan. No side effects. |
| GET | `/tools` | Registry catalog: id, level, platforms, argument schema. |
| POST | `/enable` | Sets `voice.enabled` true and starts the runtime. |
| POST | `/disable` | Stops the runtime and sets `voice.enabled` false. |
| POST | `/stop` | Emergency stop. Does not disable the setting. |
| POST | `/ptt/down` | Opens capture for one utterance. Also accepted as a WebSocket message. |
| POST | `/ptt/up` | Ends the utterance. |
| POST | `/plans/{plan_id}/execute` | Empty body. Only for `AWAITING_CONFIRMATION`, and only after every id in `plan.confirmations` has been consumed through the existing confirmation routes. |
| GET | `/turns` | Last committed turns. Query `limit` 1–50. |

WebSocket `/ws/v1/voice`:

- Server messages: `{type: "state", ...}`, `{type: "levels", rms: number}`, `{type: "partial", ...}`, `{type: "plan", plan: {...}}`, `{type: "action", ...}`.
- Client messages: `{type: "ptt_down"}`, `{type: "ptt_up"}`, `{type: "stop"}`.
- Levels are sent at most 15 times per second. They are a single RMS float in the range 0–1, not samples.

Existing write middleware still applies. The browser sends `X-Nexus-Actor: user`.

## Settings

Add these keys to `DEFAULTS` and `validate_setting`. No other voice configuration is read from the environment except the existing Ollama URL.

| Key | Default | Validation |
| --- | --- | --- |
| `voice.enabled` | `false` | bool |
| `voice.activation` | `"ptt"` | `ptt` or `wake` |
| `voice.model_profile` | `"default"` | `lightweight`, `default`, or `quality` |
| `voice.planner_model` | `"qwen3:4b"` | model name, 1–120 chars, no spaces |
| `voice.planner_fallback_model` | `"qwen2.5:3b"` | same |
| `voice.stt_model` | `"small"` | `base`, `small`, or `large-v3-turbo` |
| `voice.stt_device` | `"cpu"` | `cpu` or `cuda` |
| `voice.tts_voice` | `"es_ES-davefx-medium"` | one of the voices in `AI_BRAIN.md` |
| `voice.endpoint_silence_ms` | `450` | int 240–700 |
| `voice.conversation_timeout_seconds` | `12` | int 5–60 |
| `voice.wake_threshold` | `0.6` | number 0.2–0.95 |
| `voice.num_ctx` | `4096` | int 1024, 2048, or 4096 only |
| `voice.allowed_directories` | `[]` | list of at most 16 objects `{id, path}`. `id` matches `^[a-z0-9-]{1,32}$`. `path` is absolute, exists, and resolves inside the user home |
| `voice.launcher_commands` | `{}` | object of at most 8 entries; each value is a list of strings, no shell metacharacters |

Changing `voice.planner_model` does not pull the model. The next planner call reports `model_missing` if Ollama does not have it.

## Capability cache

`CapabilityCache.refresh()` runs when voice is enabled, then every 30 seconds, on a background thread. It never clicks, focuses, or changes volume. It records:

- Desktop applications from `*.desktop` files. See `TOOL_REGISTRY.md`.
- `powerprofilesctl list` parsed into profile ids.
- Directory names directly under `~/.local/share/ModrinthApp/profiles` when that directory exists.
- `wpctl status` default sink and source names.
- Whether `hyprctl`, `brightnessctl`, `powerprofilesctl`, and `wpctl` are on `PATH`.
- The latest `HardwareService.sample()` if it is younger than 2 seconds; otherwise it does not call `sample()` on the speculative path.

The cache is plain data. The planner may read it. The executor re-checks the specific tool preconditions at commit time. A cache hit is not permission to run.

## Ollama isolation from chat tasks

`AiService._active` stays the chat-task counter. Voice does not increment it and does not cancel a running chat task.

If `_active > 0` when a speculative plan would start, the planner records `deferred: "ai_task_running"` and does not open a second Ollama request. At speech end, the runtime waits up to 400 ms. If the chat task is still running, the final plan request still waits, up to the planner timeout of 2.5 seconds, because a committed answer is more important than staying silent. Speculative calls are the ones that yield.

Ollama's own parallel slot is not configured by NEXUS. Voice keeps at most one HTTP chat request in flight for itself.

## Frontend integration point

One nav entry, one lazy page, one icon case, one block of i18n pairs. No new CSS framework. Details are in `FRONTEND.md`.

## Health

Registry health for `voice`:

- `unavailable` when `voice.enabled` is false. Detail: `Voice is off.`
- `degraded` when enabled and STT or the planner model is not loadable. Detail names which piece.
- `ok` when enabled, the capture device opened at least once this process, and the planner model is listed by `GET /api/tags`.

Health must return in under 500 ms. It uses the last probe. It does not open a new transcription.
