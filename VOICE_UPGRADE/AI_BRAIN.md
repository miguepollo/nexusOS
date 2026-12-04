# AI brain

The voice brain is Ollama, on the URL NEXUS already uses. No second model server. No cloud model. The installed manifest `eriktonon/deepseek-v4.1-flash-1017:9b` is not a voice model and must not be selected by default.

Ollama's server was not running during the audit, and the recommended models were not installed. Every latency figure below is an ESTIMATE or an upstream claim. None of them were measured on this Ryzen 7 7840HS or this RTX 4060 Laptop.

## One model, not two

DECISION. Intent classification and action planning are one JSON document from one generate call. A second model would add a second time-to-first-token and a second resident weight file. Nothing measured on this machine shows that split is faster. The speculative path and the final path use the same model and the same schema.

The optional quality model replaces the resident model. It is not loaded beside it.

## Models compared

Library sizes are the download sizes printed on ollama.com on 2026-11-05. Quantization is the tag's published quantization. Runtime VRAM is larger than the download because of KV cache and compute buffers. Those runtime figures are ESTIMATES, not `nvidia-smi` readings.

| Tag | Params | Quantization | Download | Context advertised | Thinking | Spanish evidence | Role |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `qwen3:4b` | 4.02B | Q4_K_M | 2.5 GB | 256K on the library page | Yes. Must be disabled per request. | Qwen3 readme claims 100+ languages and multilingual instruction following. No Spanish score was published on the Ollama page. | Default planner |
| `qwen2.5:3b` | 3.09B | Q4_K_M | 1.9 GB | 32K | No | Ollama readme lists Spanish among 29+ languages and calls out JSON and structured outputs as a Qwen2.5 strength. 3B is under the Qwen research license, not Apache-2.0. | Fallback if `qwen3:4b` fails the schema test |
| `qwen3:1.7b` | not re-fetched as a param count; tag exists | Q4_K_M | 1.4 GB | 40K on the library index | Yes. Disable it. | Same Qwen3 multilingual claim. Smaller, more likely to drop a tool argument. | Lightweight profile |
| `qwen2.5:7b` | the 7B instruct tag | Q4_K_M | 4.7 GB | 32K | No | Same Qwen2.5 language list. Apache-2.0 for the 7B, per the Ollama readme (3B and 72B are the research-license exceptions). | Quality profile |
| `gemma3:4b` | 3.88B text plus a vision projector | Q4_K_M | 3.4 GB tag size | 128K | No | Multimodal. The vision tower is unused for voice and still costs memory. | Rejected |

`qwen3:8b` is 5.2 GB and is not selected. Together with KV cache it crowds an 8188 MiB GPU once the desktop and a CUDA STT buffer are present.

Structured outputs: DOCUMENTED. `POST /api/chat` accepts `format` as `"json"` or a JSON schema object, `think` as `false` to request no thinking trace, `keep_alive`, and `options.num_ctx` / `options.temperature` / `options.num_predict`. The current NEXUS `stream_chat` sends none of these. Voice adds `stream_voice_chat` in `backend/app/modules/ai/ollama.py`.

Known risk, DOCUMENTED: Ollama pull request 14660 describes a bug where `format` was ignored when `think` was false on thinking-capable models. The installed client is 0.40.11. The server version was not readable because the server was down. The conformance test in `TESTING.md` is the gate. If it fails, the runtime switches to `qwen2.5:3b` for the rest of the process and surfaces `planner_fallback` on `/status`. It does not retry `qwen3:4b` until the process restarts.

## Exact request

Every planner call, speculative or final, uses:

```json
{
  "model": "<voice.planner_model>",
  "stream": false,
  "think": false,
  "keep_alive": "30m",
  "format": "<schema in SPECULATIVE_PROCESSING.md>",
  "options": {
    "temperature": 0,
    "num_ctx": 4096,
    "num_predict": 400
  },
  "messages": [
    {"role": "system", "content": "<fixed system prompt>"},
    {"role": "user", "content": "<snapshot or final transcript plus cache digest>"}
  ]
}
```

`stream: false` is intentional. A plan is useless until the JSON object is complete, and a half object cannot be validated. The product path does not read time-to-first-token. The benchmark script may send one streaming call with the same `format` solely to copy `eval_count` and the duration fields. That streaming call is not the product path and must not store a partial object as a plan.

`num_ctx` is 4096 in the default profile even though the model card allows far more. A 256K context would allocate a KV cache this GPU does not have spare. Allowed values are 1024, 2048, and 4096.

`num_predict` 400 caps a runaway generation. Four tool calls fit. If the object is truncated, the plan is invalid and the utterance ends with the fixed Spanish failure line. There is no second repair call on the speculative path. The final path may repair once: resend the same prompt with the suffix `The previous answer was not valid JSON. Return only the object.` If that also fails, do not execute.

Do not pass Ollama `tools` for voice. Tool calling APIs let the model invent names and do not match the allowlist validator. The catalog is text in the prompt. The validator is Python.

## Profiles

| Profile | Planner | `think` | `num_ctx` | STT | Wake | TTS |
| --- | --- | --- | --- | --- | --- | --- |
| `lightweight` | `qwen3:1.7b` | false | 2048 | `base`, CPU, int8 | PTT | `es_ES-davefx-medium` |
| `default` | `qwen3:4b` | false | 4096 | `small`, CPU, int8 | PTT | `es_ES-davefx-medium` |
| `quality` | `qwen2.5:7b` | omitted (model has no thinking switch) | 4096 | partials `small` CPU; final `large-v3-turbo` CPU int8 | PTT, or wake if the ONNX file exists | `es_ES-davefx-medium` |

Selecting a profile sets `voice.planner_model`, `voice.stt_model`, and `voice.num_ctx` together. The user can override the planner model afterward. The fallback model stays `qwen2.5:3b` except in the lightweight profile, where the fallback is `qwen2.5:3b` as well if the 1.7B schema test fails. Lightweight does not load the 7B model.

Quality mode unloads the previous model before loading the 7B model:

```json
{"model": "qwen3:4b", "keep_alive": 0, "prompt": ""}
```

Use `POST /api/generate` with an empty prompt and `keep_alive: 0`, which the Ollama generate API documents as an unload. Do this only when switching profiles, not between speculative calls.

## What stays loaded

| Model | When | Device |
| --- | --- | --- |
| Silero VAD ONNX | While voice is enabled | CPU |
| Wake ONNX | Only in wake mode and only if the file exists | CPU |
| faster-whisper `small` or `base` | Loaded on first utterance, kept for the process | CPU |
| faster-whisper `large-v3-turbo` | Quality profile, loaded for the final pass, unloaded after 60 seconds of idle | CPU by default |
| Ollama planner | `keep_alive: 30m` after each call while voice is enabled | NVIDIA GPU, Ollama's choice |
| Piper voice | Loaded on first spoken reply, kept for the process | CPU |

STT and the planner may run at the same time because they do not share a device in the default profile. Two Ollama calls may not. Two STT calls may not. The STT thread is single-slot. A new partial waits or replaces the queued buffer; it does not start a second `transcribe`.

## GPU and RAM budget

VERIFIED capacity: 8188 MiB VRAM, about 30.6 GiB system RAM.

ESTIMATE for the default profile, short prompts under 1K tokens:

| Resident | Memory |
| --- | --- |
| `qwen3:4b` Q4_K_M weights | 2.5 GB file. Runtime on GPU roughly 3.0–3.8 GB. Unmeasured. |
| Whisper small weights | 461 MB download for the repo. CPU RAM. SYSTRAN measured 1477 MB for a full small int8 CPU run on their audio, which is an upper reference, not a budget for a 5-second utterance. |
| Silero + Piper | under 200 MB CPU RAM combined, from published file sizes, plus runtime overhead. |
| System RAM headroom | plenty at 32 GB if Whisper stays on CPU. |

Quality `qwen2.5:7b` is a 4.7 GB download. Third-party arithmetic often places a short-context runtime near 6 GB. That is an ESTIMATE. If `nvidia-smi`, via the existing hardware sampler, reports `memory.total_mb - memory.used_mb` under 1500 MiB immediately before a quality-model load, do not load it. Stay on `qwen3:4b` and set status reason `Not enough free VRAM for the quality model.`

## When VRAM is insufficient

Ollama errors that contain `memory` or `out of memory`, or HTTP 500 with that text:

1. Unload the voice model (`keep_alive: 0`).
2. Retry the same request once with `num_ctx` 2048.
3. If that fails, switch to `voice.planner_fallback_model` for this utterance only, still with `think: false` when the fallback is a Qwen3 model.
4. If that fails, do not execute. Speak the fixed failure line. Invalidate the speculative plan.

Never set a shell variable or restart Ollama. Never pass `num_gpu` in a way that disables the GPU for the user's other chat tasks permanently. A single request may set `options.num_gpu` to `0` only on the third attempt (the fallback after an OOM). The next utterance tries the GPU again.

## Cancellation

`CancelToken` already closes the urllib response. `stream_voice_chat` and the non-streaming voice call both attach the token to `response.close`. Closing the socket is how NEXUS asks Ollama to stop. There is no separate cancel route in the client NEXUS uses.

Rules:

- At most one voice HTTP call is open.
- A new speculative call cancels the open one when the transcript is not a small extension of the in-flight text. The rule is in `SPECULATIVE_PROCESSING.md`.
- The caller increments `generation` before cancel so a late body cannot be stored.
- Emergency stop cancels the token and increments `generation`.
- Cancelling a speculative call must not cancel `AiService` chat tokens. Separate token objects.

Ollama may continue on the GPU until it observes the disconnect. That is a known limit. Do not start the next request until `response.close` has returned or 200 ms have passed, whichever comes first.

## System prompt

Store the prompt as a Python constant `PLANNER_SYSTEM_PROMPT` in `planner.py`. It is English, because the tool ids are English and the model follows English tool instructions more reliably. The `say` field is required to be Spanish from Spain, informal, one or two short sentences, no markdown.

The prompt states:

- You are the NEXUS planner. You only choose tools from the catalog in the user message.
- You never write shell commands, paths that were not in the catalog, or tool ids that are not listed.
- If the user is still speaking, the user message starts with `MODE: SPECULATIVE`. Prefer actions that remain valid if more words arrive. Leave `actions` empty when the verb has no object yet.
- If the user has stopped, the user message starts with `MODE: FINAL`.
- Return only the JSON object defined by the schema.
- Do not claim an action has already run.

The user message contains the transcript, the conversation slots, and a compact capability digest (app ids, power profile ids, Modrinth profile names, brightness availability). It does not contain raw tool results from other people's notifications beyond the slot summary, and it never contains the contents of `app.db`.

## Download

`scripts/voice-models.sh` refuses to run without `--yes`. It does not run from `setup.sh` or from application startup. Commands:

```bash
ollama pull qwen3:4b
ollama pull qwen2.5:3b
```

Optional, only with `--quality` or `--lightweight`:

```bash
ollama pull qwen2.5:7b
ollama pull qwen3:1.7b
```

Whisper, Silero, and Piper downloads are Hugging Face and GitHub URLs listed in `AUDIO_STACK.md` and `DEPENDENCIES.md`. The script writes files under `data/voice/models/` and prints byte sizes. It does not start a server other than whatever `ollama pull` needs.

## Conformance gate

Before the Voice page reports the planner as ready, run the fixture in `TESTING.md` once per process (or use a cached pass stored in memory, not SQLite). The fixture transcript is:

```text
abre Modrinth y pon el perfil de energía en rendimiento
```

The parsed object must use only `apps.launch` and `power.set_profile`, with `app_id` equal to `modrinth-app` and `profile_id` equal to `performance`. If `qwen3:4b` fails, repeat once on `qwen2.5:3b`. If both fail, planner status is `unavailable` and no desktop tool runs. This test hits the local Ollama and is not part of pytest. Pytest uses a fake planner.
