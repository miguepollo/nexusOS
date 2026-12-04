# Testing

Default `./scripts/test.sh` must pass without voice Python extras, without Ollama, without a microphone, and without a GPU. Tests that need those are marked manual.

## Automated

| File | Covers |
| --- | --- |
| `backend/tests/test_voice_contracts.py` | `normalize`, schema, snapshot stability |
| `backend/tests/test_voice_security.py` | argv allowlist, `shell=True` grep, sudo rejection, address regex, desktop-file metacharacters, planner source must not reference `executor` or `tools.runner` |
| `backend/tests/test_voice_tools.py` | each tool id, fake `run_argv`, path escape, Modrinth list, brightness floor |
| `backend/tests/test_voice_planner.py` | debounce, cancel, commit, no speculative execution, worked example |
| `backend/tests/test_voice_ollama.py` | local fake HTTP server, request body, cancel |
| `backend/tests/test_voice_audio.py` | resample, PTT endpoint, missing model files |
| `backend/tests/test_voice_conversation.py` | slots, formatter, timeout |
| `backend/tests/test_voice_api.py` | routes, disabled by default, agent actor 403, confirmation |

Use the existing `client` fixture. Add a fixture that sets `voice.enabled` false. Do not open PortAudio in the fixture.

The planner-source test reads `backend/app/modules/voice/planner.py` as text and fails if it finds `tools.runner` or `executor`.

`shell=True` test walks `backend/app/modules/voice` and fails on that substring.

## Speculative execution test

Script the example utterance as partials:

1. `abre Modrinth`
2. `abre Modrinth ejecuta mi perfil PvP`
3. `abre Modrinth ejecuta mi perfil PvP y pon el ordenador en rendimiento`

Assert the fake argv list is empty after each partial. Then commit a final string equal to the third line. Assert `modrinth-app` was spawned and `powerprofilesctl` was spawned with `performance`, and that no argv contains `PvP` as a launched command.

A second test changes the final text to `abre Modrinth` only. Assert `powerprofilesctl` was not spawned.

## Confirmation test

A plan with `windows.close` stays `AWAITING_CONFIRMATION`. Calling the executor before consume raises. Approving through `/api/v1/confirmations/{id}/approve` as `user`, then `POST /api/v1/voice/plans/{id}/execute`, is the only path that spawns `hyprctl`.

An `agent:voice` header on that POST returns 403 from the existing middleware.

## Manual conformance

Not pytest. With Ollama running and `qwen3:4b` pulled by the user:

Send the fixture transcript in `AI_BRAIN.md` through `voice_chat`. Pass if the tools are only `apps.launch` and `power.set_profile` with the documented arguments. On failure, repeat with `qwen2.5:3b`. Record which model passed in `DEVELOPMENT_LOG.md`.

## Browser

Follow `FRONTEND.md`. The typecheck is mandatory. The browser pass is mandatory after the page exists if a browser tool is available.

## Regression

Run the full backend suite. Pay attention to `test_ai.py`, `test_core.py`, and `test_game.py`, because settings, confirmations, and Ollama were touched.

## Not required for v1

- A test that measures the 350 ms spawn target. That is the benchmark script.
- A test that plays audio on the CI machine.
- A wake-word accuracy test. There is no model.
