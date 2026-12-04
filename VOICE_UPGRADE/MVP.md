# MVP

The first shippable slice is push-to-talk Spanish on this machine, with speculative plans and two level-1 tools proven: open Modrinth, and set the power profile. Everything else in the registry can land in the same branch if it stays behind the same gates, but the MVP is not done until the slice below works.

## In the MVP

- `voice.enabled` defaults to false.
- Activation `ptt` only in the default settings. Wake code may exist and must stay idle without `nexus.onnx`.
- Silero if the ONNX file and `onnxruntime` import; otherwise the energy fallback for PTT, because the button is the endpoint.
- faster-whisper `small` on CPU when the files exist. If they do not, the page explains that STT is unavailable.
- Planner `qwen3:4b` with `think: false`, fallback `qwen2.5:3b`, after the user has pulled them.
- Piper `es_ES-davefx-medium` when `espeak-ng` and the ONNX file exist. The MVP still passes without TTS if the transcript and the tool ran.
- Tools required for the demo: `apps.launch`, `apps.list`, `power.get`, `power.set_profile`, `hardware.memory`, `minecraft.profiles`.
- Speculative state visible on `/voice`.
- Emergency stop.
- Tests in `TESTING.md` that do not need hardware.

## Not required to call it an MVP

- A trained wake word.
- `large-v3-turbo`.
- `qwen2.5:7b`.
- Brightness write.
- Window minimize.
- Modrinth profile launch.
- Minecraft server start from voice.
- Ubuntu verification. The code must degrade there; this machine is the proving ground.
- Meeting the stretch latency numbers. Meeting the acceptance column in `PERFORMANCE.md` is the goal of the benchmark, not a merge blocker for the first branch, unless a tool runs before speech ends. That failure is a merge blocker.

## Demo script

1. Enable voice.
2. Hold the button and say: "Abre Modrinth y pon el ordenador en rendimiento."
3. While holding, the page shows a partial and a speculative plan. `powerprofilesctl` is not running yet. Confirm with the process list or the fake in tests.
4. Release. Modrinth starts. The active power profile becomes `performance`.
5. Hold again: "¿Cuánta RAM estoy utilizando?" The spoken or on-screen answer uses `used_bytes` from `HardwareService`.
6. Hold again within 12 seconds: "¿Y cuánto me queda libre?" The answer uses `available_bytes`.
7. Press emergency stop during the reply. Playback stops if TTS is up. No further tool runs.

Restore the previous power profile after the demo.

## Failure that stops the demo

If step 4 runs a tool that was not in the committed plan, or any tool runs before release, the MVP is not acceptable. Fix the state gate before adding tools.
