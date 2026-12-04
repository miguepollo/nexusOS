# Audio stack

Language target: Spanish as spoken in Spain. The STT decoder is pinned to language `es`. The TTS voice is an `es_ES` Piper voice. The wake phrase, when a model exists, is the word NEXUS.

No component in the default path sends audio or text to a hosted API.

## Signal path

```text
PipeWire source
  -> sounddevice InputStream, float32, device default, 48 kHz, mono mix
  -> resample to 16 kHz mono int16 for VAD, wake, and STT
  -> 512-sample Silero frames (32 ms at 16 kHz)
  -> utterance ring buffer
  -> faster-whisper on utterance-so-far
  -> planner (text only)

Piper 22.05 kHz int16
  -> playback OutputStream on the default sink
  -> stopped immediately on barge-in or emergency stop
```

Capture and playback are two streams so TTS does not close the microphone. PipeWire full-duplex is the system mixer. NEXUS does not set the default sink or source.

DECISION. Resample with a small in-tree linear resampler from 48 kHz to 16 kHz (average groups of 3 samples). Do not add a second resampling library unless tests show the linear mix breaks Silero. 48 kHz divided by 16 kHz is an integer, so this is valid. If the device refuses 48 kHz, open 16 kHz directly and skip the mix.

## Host audio

VERIFIED. This machine runs PipeWire 1.6.10. `pactl` is the PipeWire Pulse bridge (server string reports PulseAudio on PipeWire). `wpctl` controls volume. `pw-cat` exists and is not used by the runtime; `sounddevice` is the capture API so the process can read float frames without parsing a CLI.

DOCUMENTED. `sounddevice` uses PortAudio. On PipeWire systems PortAudio talks to the Pulse compatibility layer or to the PipeWire ALSA device. The PyPI wheel bundles PortAudio, so a system `libportaudio` package is not a NEXUS install step.

Ubuntu is a target, but this checkout was not run on Ubuntu. The same code path applies when `wpctl` or `pactl` exists. If neither exists, volume tools are `unavailable` and capture still tries the PortAudio default device.

VERIFIED latency risk on this machine: the default sink at audit time was a Bluetooth speaker (Tronsmart Element T6 Mini) while the microphone was the internal Ryzen device. Bluetooth playback can add a large delay before barge-in is heard. The UI shows the sink name. The runtime does not move streams between devices.

## Wake word

### Comparison

| Option | What it is | Fit for "NEXUS" |
| --- | --- | --- |
| openWakeWord pretrained | DOCUMENTED. Apache-2.0. ONNX or TFLite. Pretrained names: `alexa`, `hey mycroft`, `hey jarvis`, `hey rhasspy`, `current weather`, `timers`. English only, per the project README. Frames are multiples of 80 ms. | Does not contain NEXUS. Loading these models would false-trigger on English phrases. Do not call `openwakeword.utils.download_models()`. |
| Custom openWakeWord model | DOCUMENTED. Trained from synthetic speech on a frozen embedding model. The project README says a basic model can be trained from synthetic clips. | The only acceptable always-on detector. |
| Vosk keyword spotting | DOCUMENTED. The Spanish small model can take a grammar. It is still a speech decoder, heavier than a wake model, and would stay resident. | Not the always-on detector. |
| STT as the wake word | Run Whisper forever and look for the word. | Rejected. It spends CPU continuously and misses the point of a small detector. |
| Push-to-talk | Button or WebSocket `ptt_down` / `ptt_up`. | MVP activation. No model. |

### Decision

MVP activation is push-to-talk (`voice.activation = "ptt"`).

Wake mode is implemented but inert until this file exists:

```text
data/voice/models/wake/nexus.onnx
```

The runtime loads that path with ONNX Runtime on CPU. It does not download it. Training is a manual offline job, not a startup task and not an MVP task. The training phrase list, when someone trains it later, is:

- `nexus`
- `néxus`
- `hey nexus`
- `oye nexus`

Synthetic clips should use the Piper `es_ES` voice so the detector hears a Spain-Spanish pronunciation. The English spelling NEXUS is often pronounced in Spanish as two syllables, close to "nék-sus". A model trained only on English TTS will miss that. Threshold tuning happens on this microphone after the file exists.

### False activations

DOCUMENTED, not measured for this word. openWakeWord's own target for its included English models is under 0.5 false accepts per hour and under 5% false rejects, after threshold tuning, on their evaluation sets. That number is not a promise for a future NEXUS model.

Runtime rules when a file is present:

- Score threshold defaults to 0.6, not the upstream 0.5. Short words false-trigger more easily.
- Require two consecutive 80 ms frames at or above the threshold. That is a 160 ms granularity. It sits inside the 100–250 ms engineering window only as a frame-size consequence, not as a measured detection latency.
- After a positive, ignore further positives for 1.5 seconds.
- The wake word is stripped from the transcript before planning. If the utterance contains only the wake word, the session enters `CONVERSATION` and speaks nothing.

If `voice.activation` is `wake` and the ONNX file is missing, status is `degraded` with reason `Wake model is not installed.` Capture for wake does not start. Push-to-talk still works.

## VAD

### Comparison

| Engine | Evidence | Decision |
| --- | --- | --- |
| Silero VAD v6.2 | DOCUMENTED. Release notes for v6.2 (2025-11-06, with a later patch noted in the project wiki) describe quality fixes for unusual and quiet voices. The v5 release set the ONNX contract this line still follows unless the loaded model disagrees: 16 kHz audio, fixed 512-sample window (32 ms). Official v5 ONNX size was stated as about 2 MB. v6 file size was not measured here. The model is language-agnostic across the project's claimed language coverage. | Primary. |
| WebRTC VAD | Classic GMM, 10/20/30 ms frames, very small. Weaker in noise and on soft speech. The Python package's 3.14 wheel was not verified. | Not a dependency. |
| Energy gate | RMS on the 32 ms frame. Zero dependencies. | Fallback when ONNX Runtime cannot be imported. |

### Decision

Use Silero ONNX through `onnxruntime` on CPU, `CPUExecutionProvider`, one thread. Model file:

```text
data/voice/models/vad/silero_vad.onnx
```

Download URL, only when the user runs `scripts/voice-models.sh --yes`:

```text
https://github.com/snakers4/silero-vad/raw/v6.2/src/silero_vad/data/silero_vad.onnx
```

On load, the runtime reads the model inputs. If the model does not accept 512 samples at 16 kHz, voice status becomes `degraded` and the energy fallback is used. Do not guess a different window.

Speech threshold: 0.5. A frame is speech when the score is at least 0.5. Endpoint in wake mode: `voice.endpoint_silence_ms` consecutive silence after at least 240 ms of speech. Default silence is 450 ms. The product ask of 150–300 ms is tighter than Spanish mid-sentence pauses; 450 ms is the default so the runtime does not cut phrases such as "abre Modrinth, ejecuta mi perfil". The setting can be lowered to 240 ms during benchmarks.

Push-to-talk does not use silence as the endpoint. Button release is the endpoint. VAD still marks which samples are speech so STT is not run on a silent buffer.

Hangover: 3 speech frames (96 ms) keep the utterance open across a short gap while the button is held, so partial STT does not reset.

## STT

### Comparison

| Engine | Streaming | Spanish | Cost | Decision |
| --- | --- | --- | --- | --- |
| faster-whisper | Not a native streaming decoder. `WhisperModel.transcribe` runs on a buffer. Incremental use means transcribing a growing utterance. | DOCUMENTED. `Systran/faster-whisper-small` model card lists `es` among its languages. MIT license. | Repo storage reported by the Hugging Face API on 2026-11-05: 483,546,902 bytes. CPU int8 is the default. SYSTRAN's README measured the small model on CPU, int8, beam 5, at 1m42s and 1477 MB RAM for their benchmark audio. That is not this laptop and not a short utterance. | Primary. |
| whisper.cpp | Has example streaming binaries. A second native engine. | Same Whisper weights, different file format. | Not selected. Adding it duplicates the decoder. | Fallback is not implemented in the MVP. If the Python package fails to import, STT is `unavailable`. |
| Vosk `vosk-model-small-es-0.42` | Native partial hypotheses. | DOCUMENTED on the Vosk model page: 39 MB download. Published word error rates: 16.02 (Common Voice test), 16.72 (mTEDx test), 11.21 (MLS). Apache-2.0. | Low RAM. Weaker on names such as Modrinth. | Not in the default path. |
| Vosk `vosk-model-es-0.42` | Native streaming. | 1.4 GB. Published WER 7.50 / 10.05 / 5.84 on those same sets. | Too large for an always-incremental side path next to Whisper. | Rejected. |
| Distil Whisper English models | Faster. | English-only distillations do not meet the Spanish requirement. | Rejected. | |

faster-whisper model ids from `faster_whisper/utils.py` on the master branch at audit time:

| Runtime name | Hugging Face id | Role |
| --- | --- | --- |
| `base` | `Systran/faster-whisper-base` | Lightweight profile |
| `small` | `Systran/faster-whisper-small` | Default |
| `large-v3-turbo` | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | Quality final pass only |

`large-v3-turbo` download size was not fetched. Do not invent it. The download script prints the byte size after the user runs it. Secondary write-ups often cite about 1.6 GB of fp16 weights. That figure is not a measurement from this plan.

### Incremental transcription

This is overlapping-window transcription, not token streaming.

Constants:

| Name | Value |
| --- | --- |
| `PARTIAL_INTERVAL_MS` | 480 |
| `MIN_SPEECH_BEFORE_PARTIAL_MS` | 360 |
| `PARTIAL_BEAM_SIZE` | 1 |
| `FINAL_BEAM_SIZE` | 5 |
| `LANGUAGE` | `es` |
| `CONDITION_ON_PREVIOUS_TEXT` | false |
| `VAD_FILTER` | false (Silero already ran) |
| `TEMPERATURE` | 0 |

The STT thread wakes when the speech buffer has grown by `PARTIAL_INTERVAL_MS` since the last partial, and at least `MIN_SPEECH_BEFORE_PARTIAL_MS` of speech exists. It transcribes the whole utterance prefix, not a detached 30-second window. Utterances are capped at 20 seconds; the runtime then forces finalization.

A partial is `stable` when two consecutive partials have the same normalized text of at least 8 characters, or one partial's normalized text has been unchanged for 500 ms. The rule is defined in `SPECULATIVE_PROCESSING.md`. A shared prefix with a different tail is not stable.

The first partial cannot appear before there is speech audio plus compute. A 360 ms minimum audio gate means a sub-500 ms first partial is possible only when compute is under about 140 ms. That has not been measured. The acceptance target is in `PERFORMANCE.md` and is looser than the stretch goal.

GPU: default `voice.stt_device` is `cpu` so the RTX 4060 stays available for Ollama. `cuda` is allowed only in the quality profile and only for the final pass. Partials stay on CPU even then. If CUDA initialization throws, log the exception class and stay on CPU.

## TTS

### Decision

Piper voice `es_ES-davefx-medium`.

DOCUMENTED from the Hugging Face file listing and model card for `rhasspy/piper-voices`:

| File | Size listed upstream | Notes |
| --- | --- | --- |
| `es/es_ES/davefx/medium/es_ES-davefx-medium.onnx` | 63.2 MB | 1 speaker, 22050 Hz, medium quality, dataset license CC0 |
| `es_ES-davefx-medium.onnx.json` | 4.82 kB | Required config |
| `es/es_ES/sharvard/medium/es_ES-sharvard-medium.onnx` | 76.7 MB | 2 speakers, 22050 Hz. Optional alternate. Dataset is CC-BY. |

Local path:

```text
data/voice/models/tts/es_ES-davefx-medium.onnx
data/voice/models/tts/es_ES-davefx-medium.onnx.json
```

Optional second voice uses the same layout for `es_ES-sharvard-medium`. The runtime speaks speaker id 0 unless the JSON config exposes names; it does not invent a speaker name.

VERIFIED gap: `espeak-ng` is not installed. Piper phonemizes with espeak. Until the user installs `espeak-ng` themselves, TTS status is `unavailable` and the UI still shows the `say` text. NEXUS does not install the package.

Synthesis is by sentence. Split the `say` string on `.`, `?`, `!`, and `;`, keeping delimiters, with a maximum of 4 chunks. Synthesize chunk 1 and start playback before chunk 2 is synthesized. First-audio latency is ESTIMATE: dominated by the first short sentence plus espeak, not measured.

Playback uses an OutputStream. `stop()` closes or aborts the stream within one callback period. Barge-in calls `stop()` before capture of the new utterance continues. There is no fade. Cut the audio.

The spoken string is the plan's `say` field after commit, or a fixed template from `CONVERSATION.md` when the planner is down. The model does not receive a TTS engine handle.

## Device selection

`sounddevice.query_devices()` at enable time. Use the PortAudio default input and default output. Publish the names on `/status`. If opening the input throws, session stays `OFF` and status reason is the exception class name, truncated to 200 characters. Do not retry in a tight loop. The user presses enable again.

Capture block size: 480 frames at 48 kHz (10 ms) so the callback stays short. The callback only appends to a `queue.Queue` of max 50 blocks. If the queue is full, drop the oldest block and increment `capture_overruns`. Do not run VAD in the callback.

## What the audio threads must not do

- They must not call tools.
- They must not call Ollama.
- They must not write SQLite.
- They must not log PCM or transcripts at INFO. Transcripts are DEBUG and only when `NEXUS_LOG_LEVEL=DEBUG`.
