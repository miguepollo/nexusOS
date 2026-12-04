# Implementation plan

OpenCode implements the phases in order. A later phase does not start until the previous phase's acceptance checks pass, except where a task is marked parallel inside the same phase.

Do not pull models, install system packages, or start Ollama as part of a phase gate. Tests use fakes. The benchmark is manual and last.

## Phase 0 — Contracts

Objective: types, JSON schema, and pure functions with no audio and no Ollama.

Create:

- `backend/app/modules/voice/__init__.py`
- `backend/app/modules/voice/contracts.py`
- `backend/app/modules/voice/snapshots.py`
- `backend/tests/test_voice_contracts.py`

Modify: none.

Dependencies: existing pytest.

Interfaces: `VoicePlan`, `PlanState`, `normalize`, snapshot stability, model JSON schema object.

Tasks: V-01, V-02.

Tests: normalization, filler suffix, wake-word strip, stable snapshot, schema rejects extra fields.

Acceptance: `pytest backend/tests/test_voice_contracts.py` passes. No import of `executor` or `sounddevice`.

Risks: none.

Done when: the schema in code matches `SPECULATIVE_PROCESSING.md`.

## Phase 1 — Tool registry without side effects

Objective: catalog, argument models, and adapters that can run against fakes.

Create:

- `backend/app/modules/voice/tools/registry.py`
- `backend/app/modules/voice/tools/runner.py`
- `backend/app/modules/voice/tools/apps.py`
- `backend/app/modules/voice/tools/windows.py`
- `backend/app/modules/voice/tools/power.py`
- `backend/app/modules/voice/tools/audio_out.py`
- `backend/app/modules/voice/tools/display.py`
- `backend/app/modules/voice/tools/hardware.py`
- `backend/app/modules/voice/tools/files.py`
- `backend/app/modules/voice/tools/minecraft.py`
- `backend/app/modules/voice/tools/nexus_tools.py`
- `backend/tests/test_voice_tools.py`
- `backend/tests/test_voice_security.py`

Modify: none in this phase. Adapters take collaborator objects so they do not need `AppContext` yet.

Dependencies: Phase 0.

Interfaces: `Registry.get`, `lint_action`, `ALLOW_BINARIES`.

Tasks: V-10 through V-16. V-11, V-12, and V-13 can be three agents after V-10 lands. V-10 owns `registry.py` and `runner.py`.

Tests: desktop exec parsing, address regex, forbidden hyprctl strings, path escape, missing binary, power id not in the list, Modrinth launch without a saved command.

Acceptance: security tests pass and no test invokes a real `hyprctl` or `powerprofilesctl`. Inject a fake `run_argv`.

Done when: every tool id in `TOOL_REGISTRY.md` is registered with the documented level and timeout.

## Phase 2 — Speculative engine

Objective: scheduler, lint, reconcile, commit gate. Fake planner function.

Create:

- `backend/app/modules/voice/planner.py`
- `backend/app/modules/voice/reconcile.py`
- `backend/app/modules/voice/executor.py`
- `backend/tests/test_voice_planner.py`

Modify: none.

Dependencies: Phase 0 and Phase 1.

Interfaces: `on_stable_snapshot`, `commit_utterance`, `Executor.run`.

Tasks: V-20, V-21, V-22. One agent. These files share the plan store.

Tests: no execution from `SPECULATIVE`; identical final text does not call the planner again; a shortened final text does; level-2 ready blocks execution; blocked level-2 does not; generation mismatch drops a late result; emergency stop cancels before the next action.

Acceptance: a test that imports `planner` fails the build if the source contains `executor` or `tools.runner`.

Done when: the worked example in `SPECULATIVE_PROCESSING.md` is a test with a scripted partial sequence.

## Phase 3 — Ollama voice client

Objective: one cancellable non-streaming call with `format`, `think`, and `keep_alive`.

Create: nothing new beyond planner changes.

Modify:

- `backend/app/modules/ai/ollama.py` — add `voice_chat`. Do not change `stream_chat` behavior.
- `backend/tests/test_ai.py` only if an existing test asserts the exact request body of `stream_chat`. Add `backend/tests/test_voice_ollama.py`.

Dependencies: Phase 2 can use a fake. Phase 3 replaces the fake's transport in one test with urllib against a local fake HTTP server in the test, not a real Ollama.

Interfaces: `voice_chat(base_url, model, messages, schema, think, keep_alive, options, timeout, token) -> dict`.

Tasks: V-30. Single owner because `ollama.py` is shared with chat.

Tests: request JSON contains `think: false`, `format` object, `num_ctx` 4096. Cancel closes the response. A chat `stream_chat` test still sees no `format` field.

Done when: voice calls do not insert `ai_tasks`.

## Phase 4 — Audio pipeline behind interfaces

Objective: capture, VAD, STT, TTS classes with fake devices in tests.

Create:

- `backend/app/modules/voice/audio/devices.py`
- `backend/app/modules/voice/audio/capture.py`
- `backend/app/modules/voice/audio/playback.py`
- `backend/app/modules/voice/audio/vad.py`
- `backend/app/modules/voice/audio/wake.py`
- `backend/app/modules/voice/audio/stt.py`
- `backend/app/modules/voice/audio/tts.py`
- `backend/requirements-voice.txt`
- `scripts/voice-models.sh`
- `backend/tests/test_voice_audio.py`

Modify:

- `scripts/setup.sh` — add optional `--voice` that installs `requirements-voice.txt`. Default invocation stays unchanged.

Dependencies: Phase 0. Can proceed in parallel with Phase 2 and 3 until integration.

Tasks: V-40, V-41, V-42. One agent owns `audio/` so device code does not fork.

Tests: resample 48 kHz to 16 kHz length, PTT release triggers final without waiting for silence, missing wake file does not open the wake model, missing espeak path marks TTS unavailable without raising.

Acceptance: pytest does not import `sounddevice` unless the extra is installed. Guard imports. The default test run must pass on a machine without the extra, because CI today does not have it.

Done when: `VoiceEngine` protocol can be satisfied by `FakeEngine` in tests and `LocalEngine` when imports work.

## Phase 5 — Conversation and runtime

Objective: thread orchestration and follow-up slots.

Create:

- `backend/app/modules/voice/conversation.py`
- `backend/app/modules/voice/runtime.py`
- `backend/app/modules/voice/cache.py`
- `backend/tests/test_voice_conversation.py`

Modify: none yet.

Dependencies: Phases 2 and 4.

Tasks: V-50. One agent. Integrates the threads.

Tests: memory follow-up selects `available_bytes` when the text contains `libre`. Formatter output does not use the model's number. Timeout clears slots. Barge-in sets playback stop.

Done when: session states match `ARCHITECTURE.md`.

## Phase 6 — Process integration

Objective: the running app exposes voice and still passes the old tests.

Create:

- `backend/app/modules/voice/router.py`
- `backend/app/modules/voice/service.py`
- `backend/app/database/migrations/003_voice.sql`
- `backend/tests/test_voice_api.py`

Modify, and only these:

- `backend/app/context.py` — add `voice`
- `backend/app/main.py` — construct, start, shutdown
- `backend/app/registry.py` — health spec
- `backend/app/core/settings.py` — keys and validators
- `backend/app/core/records.py` — add `voice.plan.confirm` to `SENSITIVE_ACTIONS`
- `backend/app/ws.py` — `/ws/v1/voice`
- `backend/app/modules/ai/ollama.py` — if Phase 3 is not merged yet, stop and merge it first

Dependencies: Phases 1–5.

Tasks: V-60. One coordinating agent. Do not parallelize these files.

Tests: existing pytest suite plus voice API tests. Disabled by default: `GET /status` reports off and does not open a device. Enable with the fake engine. Agent actor still receives 403 on `POST /api/v1/voice/stop`. Confirmation for `voice.plan.confirm` works through the existing routes.

Done when: `./scripts/test.sh` passes without `--voice` and without models.

## Phase 7 — Frontend

Objective: the Voice page on the existing shell.

Create:

- `frontend/src/modules/VoicePage.tsx`

Modify:

- `frontend/src/app/nav.ts`
- `frontend/src/app/App.tsx`
- `frontend/src/components/ui.tsx`
- `frontend/src/i18n.ts`
- `frontend/src/styles/global.css` only if required

Dependencies: Phase 6 routes, or mocked fetch in the typecheck only. Typecheck does not need the backend.

Tasks: V-70. One frontend agent after the route list is frozen.

Tests: `npm run typecheck`. Browser pass from `FRONTEND.md`.

Done when: the icon switch still has a `never` default and `/voice` renders inside the shell.

## Phase 8 — Real adapters on the developer machine

Objective: wire `LocalEngine` and real argv, still without auto-download.

Modify: `service.py` chooses `LocalEngine` when imports succeed, otherwise the status reason explains the missing module.

Dependencies: Phase 6 and a human who has run `scripts/voice-models.sh --yes` and installed `espeak-ng` if they want TTS.

Tasks: V-80. One agent. No new tools.

Acceptance is manual:

- PTT produces a transcript when the small model is on disk.
- A speculative plan appears before release on a slow sentence, or the status explains that the planner was still running.
- Releasing the button does not spawn a process before the state is `EXECUTING`.
- "Pon el ordenador en rendimiento" changes the profile only after release, and a second get shows `performance`. Restore the previous profile afterward.
- "Ejecuta mi perfil PvP" does not spawn `modrinth-app` unless the utterance also asked to open it.
- Emergency stop during TTS cuts audio.

Done when: those checks are written into `DEVELOPMENT_LOG.md` by the implementer. This planning pass does not edit that log.

## Phase 9 — Benchmark

Objective: run `PERFORMANCE.md` and record medians. Do not change models to chase a number without writing down the measurement.

Create: `scripts/voice-bench.sh`

Dependencies: Phase 8.

Done when: a JSON file under `logs/` (gitignored) contains the medians, or the log says the models were not installed and the benchmark was skipped. Skipping is an acceptable completion of the planning implementation only if the product code is feature-complete. It is not a pass of the latency targets.
