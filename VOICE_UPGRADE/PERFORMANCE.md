# Performance

No figure in this file was measured on the target laptop. The audit did not load Whisper, Piper, Silero, or a Qwen model. Targets are acceptance bars for a later benchmark, not results.

## Hardware the targets refer to

VERIFIED: AMD Ryzen 7 7840HS, 16 threads, 32105744 kB RAM, NVIDIA GeForce RTX 4060 Laptop GPU with 8188 MiB, driver 615.78.08. Default audio sink at audit time was Bluetooth. Benchmarks must use the internal speaker and the internal microphone, and record the sink name. A Bluetooth sink invalidates playback-latency numbers.

## Targets

| Metric | Stretch target from the brief | Acceptance target for v1 | Why they differ |
| --- | --- | --- | --- |
| Wake detection | 100–250 ms | Not in v1. Frame size is 80 ms and the gate is two frames (160 ms) once a model file exists. | No NEXUS model exists. Do not report a latency. |
| First partial | under 500 ms where practical | under 1200 ms from speech start on a quiet room phrase, small model, CPU int8 | The partial waits for 360 ms of speech plus 480 ms cadence plus compute. Sub-500 ms requires compute under ~140 ms, which is unproven. |
| Endpoint | 150–300 ms | 450 ms default silence in wake mode. PTT endpoint is the button release, target under 150 ms to start final STT. | Spanish phrases pause. Cutting at 200 ms will split "abre Modrinth, ejecuta…". |
| Final transcription after endpoint | under 300 ms | under 800 ms for a 4-second utterance on CPU small, beam 5 | Not measured. |
| Speculative plan ready before speech ends | preferably yes for a simple command | at least 50% of the scripted 8-utterance set has a linted speculative plan before endpoint | Depends on Ollama TTFT. |
| End of speech to first tool spawn, plan already linted and text unchanged | 100–300 ms | under 350 ms, excluding tools that are blocked | This path skips Ollama. It is the only path where 100–300 ms is plausible. |
| End of speech to first tool when a new final planner call is required | not stated | under 2.5 s, then fail | The final timeout is 2.5 s. |

## What to measure

Script: `scripts/voice-bench.sh`, manual, not part of pytest. It assumes models are already present and Ollama is running. It does not download them.

For each run, record a JSON line with:

- `stt_partial_ms`: speech start to first partial event
- `stt_final_ms`: endpoint to final transcript event
- `planner_ms`: HTTP duration of each speculative and final call, from NEXUS's clock
- `ollama_total_duration_ns`, `ollama_load_duration_ns`, `ollama_eval_count`: copied from the Ollama response body when present
- `prepared_before_endpoint`: boolean
- `endpoint_to_spawn_ms`: endpoint to the first `subprocess` or in-process tool entry, only if a tool ran
- `cpu_percent` and `rss_kb` of the NEXUS pid from `/proc`
- `vram_used_mb` from the existing `HardwareService` GPU sample

Warm up one utterance and discard it, because the first Ollama call includes weight load (`load_duration`).

Utterance set, read aloud or played from a local WAV recorded on this microphone. Do not use a network TTS service to create the benchmark audio. Piper on this machine is acceptable once it is installed, and the report must say the audio was synthetic.

1. "¿Cuánta RAM estoy utilizando?"
2. "¿Y cuánto me queda libre?"
3. "Abre Modrinth."
4. "Pon el ordenador en rendimiento."
5. "Sube el volumen al cuarenta por ciento."
6. "Abre Modrinth y pon el perfil de energía en rendimiento."
7. "Ejecuta mi perfil PvP." Expected: no process spawn, blocked profile.
8. A 12-second sentence that changes intent halfway, to test invalidation.

Eight utterances, three trials, default profile, internal speaker. Then one trial of the lightweight profile and one of the quality profile. Publish the median, not the best.

## Optimization rules that are already decided

- STT stays on CPU in the default profile so it does not evict the planner from the GPU.
- Planner `num_ctx` stays at 4096.
- `think` stays false.
- Identical normalized text does not call Ollama again.
- A matching final transcript does not call Ollama again.
- Hardware speculative digest uses a sample younger than 2 seconds or omits numbers.
- Whisper `beam_size` is 1 for partials and 5 for the final pass.
- Piper starts playback after the first sentence, not after the full reply.
- Do not add Redis, a queue, or a GPU scheduler process.

If the median `endpoint_to_spawn_ms` for utterances 3 and 4 is above 350 ms while `prepared_before_endpoint` is true, look at the executor lock and the final STT time before changing models. If `prepared_before_endpoint` is false because planner calls exceed 1.8 s, the fallback is `qwen2.5:3b`, not a second speculative model.

## Resource ceilings for a failed benchmark

These are tripwires, not measurements:

- NEXUS RSS growth above 4 GB after the warm-up on the default profile means Whisper or Piper is being loaded more than once. Fix the cache.
- GPU memory above 7000 MiB on the default profile means `num_ctx` is too large or another model is resident. Unload it.
- A speculative path that spawns any allowlisted binary is a test failure, not a performance result.
