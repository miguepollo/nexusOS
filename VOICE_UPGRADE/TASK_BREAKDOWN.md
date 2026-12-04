# Task breakdown

Tasks are small enough for one agent. IDs are stable. Do not renumber them.

## Ownership

| Owner | Files | May run in parallel with |
| --- | --- | --- |
| Contracts | `contracts.py`, `snapshots.py`, `test_voice_contracts.py` | nobody, until V-02 is done |
| Tools A | `registry.py`, `runner.py`, `apps.py`, `files.py` | Tools B and Tools C after V-10 |
| Tools B | `windows.py`, `power.py`, `audio_out.py`, `display.py` | Tools A and C |
| Tools C | `hardware.py`, `minecraft.py`, `nexus_tools.py` | Tools A and B |
| Planner | `planner.py`, `reconcile.py`, `executor.py`, planner tests | Audio, after Phase 1 |
| Ollama | `backend/app/modules/ai/ollama.py`, `test_voice_ollama.py` | Audio |
| Audio | `backend/app/modules/voice/audio/*`, `requirements-voice.txt`, `scripts/voice-models.sh`, `scripts/setup.sh` | Planner |
| Runtime | `runtime.py`, `conversation.py`, `cache.py` | nobody else in those files |
| Integrator | `main.py`, `context.py`, `registry.py`, `settings.py`, `records.py`, `ws.py`, `router.py`, `service.py`, migration | nobody |
| Frontend | `VoicePage.tsx`, `nav.ts`, `App.tsx`, `ui.tsx`, `i18n.ts` | Integrator only after the JSON shapes are frozen |

The integrator is the only agent who edits `main.py`, `settings.py`, and `records.py`. Tool agents must not "quickly" add a setting.

## Tasks

### V-01 Normalize and schema

- Objective: `normalize` and the Ollama schema dict.
- Files: `contracts.py`, `test_voice_contracts.py`.
- Depends on: nothing.
- Done when: tests cover `NEXUS`, `néxus`, filler suffixes, and an extra JSON property.

### V-02 Snapshots

- Objective: stability rule from `SPECULATIVE_PROCESSING.md`.
- Files: `snapshots.py`, same test module.
- Depends on: V-01.
- Done when: two identical partials of at least 8 normalized characters become stable, and a changing partial does not.

### V-10 Runner and registry

- Objective: allowlist and argv guard.
- Files: `tools/registry.py`, `tools/runner.py`, `test_voice_security.py`.
- Depends on: V-01.
- Done when: `shell=True` is absent and `sudo` is rejected.

### V-11 Applications and files

- Objective: desktop file parse and directory allowlist.
- Files: `tools/apps.py`, `tools/files.py`, `test_voice_tools.py`.
- Depends on: V-10.
- Done when: `Exec=modrinth-app %u` becomes `["modrinth-app"]` and a symlink escape fails.

### V-12 Windows and power

- Objective: Hyprland argv templates and power profile check.
- Files: `tools/windows.py`, `tools/power.py`.
- Depends on: V-10.
- Done when: an address of `0x12; rm` is rejected and `exec_cmd` cannot be built.

### V-13 Audio output and brightness

- Objective: wpctl and brightnessctl argv.
- Files: `tools/audio_out.py`, `tools/display.py`.
- Depends on: V-10.
- Done when: percent 0 for brightness is rejected and percent 4 is rejected. Volume 0 is allowed.

### V-14 Hardware tools

- Objective: thin wrappers over a fake sample dict.
- Files: `tools/hardware.py`.
- Depends on: V-10.
- Done when: memory output is the sample's memory object, not a reformatted copy that can drift.

### V-15 Minecraft and game servers

- Objective: directory listing and the unavailable launcher.
- Files: `tools/minecraft.py`.
- Depends on: V-10.
- Done when: a profiles directory containing `Fabric 1.21.11` lists that name and does not launch it.

### V-16 NEXUS tools

- Objective: call fake AI and notification objects.
- Files: `tools/nexus_tools.py`.
- Depends on: V-10.
- Done when: the agent launch prompt longer than 2000 characters is rejected.

### V-20 Scheduler

- Objective: debounce and cancel rules.
- Files: `planner.py`, `test_voice_planner.py`.
- Depends on: V-02.
- Done when: a 12-character extension does not cancel, and a longer divergence does.

### V-21 Lint and reconcile

- Objective: `lint_plan` and `commit_utterance` with an injected planner callable.
- Files: `reconcile.py`.
- Depends on: V-11 through V-16 and V-20.
- Done when: the worked Modrinth example is a test.

### V-22 Executor

- Objective: state gate and per-action cancel.
- Files: `executor.py`.
- Depends on: V-21.
- Done when: `run` raises on `SPECULATIVE` and a generation change stops the second action.

### V-30 voice_chat

- Objective: Ollama request fields.
- Files: `ollama.py`, `test_voice_ollama.py`.
- Depends on: V-01.
- Done when: existing chat tests still pass.

### V-40 Capture contract

- Objective: queue, resample, overrun drop.
- Files: `audio/capture.py`, `audio/devices.py`, `test_voice_audio.py`.
- Depends on: none beyond the repo.
- Done when: tests run without PortAudio.

### V-41 VAD, wake, STT interfaces

- Objective: Silero loader that degrades, wake file check, STT partial schedule.
- Files: `audio/vad.py`, `audio/wake.py`, `audio/stt.py`.
- Depends on: V-40.
- Done when: PTT final does not wait for silence.

### V-42 TTS

- Objective: sentence split and stop flag.
- Files: `audio/tts.py`, `scripts/voice-models.sh`, `requirements-voice.txt`, `setup.sh` flag.
- Depends on: V-40.
- Done when: the script exits non-zero without `--yes` and downloads nothing. Test the flag with `bash -n` and a dry run that prints the URL list when `--print` is passed. `--print` does not download. `--yes` is the only download switch.

### V-50 Runtime

- Objective: session states, slots, formatter.
- Files: `runtime.py`, `conversation.py`, `cache.py`, `test_voice_conversation.py`.
- Depends on: V-22, V-41, V-42.
- Done when: hardware `say` is replaced by the formatter.

### V-60 Integrate

- Objective: routes, migration, settings, socket, health.
- Files: the integrator set.
- Depends on: V-50 and V-30.
- Done when: the full existing test suite passes and new API tests pass.

### V-70 Voice page

- Objective: UI from `FRONTEND.md`.
- Files: frontend set.
- Depends on: the status JSON from V-60 being frozen. The frontend agent can stub types from `FRONTEND.md` before V-60 merges, but must not invent fields that the router does not send.
- Done when: `npm run typecheck` passes.

### V-80 Manual device pass

- Objective: the checks in Phase 8.
- Files: `service.py` engine selection, `DEVELOPMENT_LOG.md` note.
- Depends on: V-60, V-70, and models the user chose to download.
- Done when: the log lists what was actually heard and which tools spawned.

### V-90 Benchmark script

- Objective: write measurements, not new behavior.
- Files: `scripts/voice-bench.sh`.
- Depends on: V-80.
- Done when: the script refuses to run if `voice.enabled` would be required and Ollama is down, and it never calls `ollama pull`.

## Order

```text
V-01 -> V-02
V-01 -> V-10 -> V-11, V-12, V-13, V-14, V-15, V-16
V-02 + tools -> V-20 -> V-21 -> V-22
V-01 -> V-30
V-40 -> V-41 and V-42
V-22 + V-41 + V-42 -> V-50
V-50 + V-30 -> V-60 -> V-70 -> V-80 -> V-90
```

Parallel groups:

- After V-10: three tool agents.
- After V-01: Ollama agent in parallel with tools.
- After V-40: audio agent in parallel with the planner agent, until V-50.

The integrator does not start until those branches merge.
