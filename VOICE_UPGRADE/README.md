# NEXUS VOICE — planning index

Status: planning only. No voice runtime is implemented in this directory.

This directory is the engineering blueprint for NEXUS VOICE. OpenCode implements it. Cursor does not.

Audit date: 2026-11-05. Host used for local checks: Omarchy, Hyprland 0.57.1, Ryzen 7 7840HS, 32 GB RAM, RTX 4060 Laptop GPU (8188 MiB).

## How to read these documents

Read in this order:

1. [OPENCODE_HANDOFF.md](OPENCODE_HANDOFF.md) — what to build, in what order, and what not to touch.
2. [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) — what already exists. Verified facts are separated from assumptions.
3. [ARCHITECTURE.md](ARCHITECTURE.md) — process model, module boundaries, and the three plan states.
4. [SPECULATIVE_PROCESSING.md](SPECULATIVE_PROCESSING.md) — the processing rules OpenCode must implement without redesigning them.
5. [AI_BRAIN.md](AI_BRAIN.md) — exact model identifiers and orchestration.
6. [AUDIO_STACK.md](AUDIO_STACK.md), [TOOL_REGISTRY.md](TOOL_REGISTRY.md), [SECURITY.md](SECURITY.md), [CONVERSATION.md](CONVERSATION.md).
7. [FRONTEND.md](FRONTEND.md), [PERFORMANCE.md](PERFORMANCE.md), [DEPENDENCIES.md](DEPENDENCIES.md).
8. [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [TASK_BREAKDOWN.md](TASK_BREAKDOWN.md), [TESTING.md](TESTING.md), [MVP.md](MVP.md), [RISKS.md](RISKS.md).

If a summary disagrees with a contract, the contract wins. Contract documents are `SPECULATIVE_PROCESSING.md`, `TOOL_REGISTRY.md`, `SECURITY.md`, and `AI_BRAIN.md`.

## Labels

| Label | Meaning |
| --- | --- |
| VERIFIED | Observed in this repository or on this machine on 2026-11-05. |
| DOCUMENTED | Taken from an upstream document or source file. Not measured here. |
| ESTIMATE | Engineering expectation. Not a benchmark result. |
| DECISION | Architectural choice. OpenCode implements it. |

## Product decision in one paragraph

NEXUS VOICE is an optional in-process subsystem of the existing FastAPI application. It captures microphone audio on the local PipeWire graph, transcribes Spanish locally, and builds action plans while the user is still speaking. Those plans stay in the `SPECULATIVE` state and cannot execute. When speech ends, the runtime reconciles the final transcript, moves a valid plan to `COMMITTED`, and only then may enter `EXECUTING`. The React app gains one Voice page. There is no second frontend, database, web framework, or message broker.

## Default technical choices

| Concern | Decision |
| --- | --- |
| Activation for the MVP | Push-to-talk. Wake word is optional and stays off until a local `nexus.onnx` file exists. |
| VAD | Silero VAD v6.2 ONNX, 16 kHz, with an energy fallback. |
| STT | faster-whisper `small` (`Systran/faster-whisper-small`), CPU, `compute_type=int8`. Incremental overlapping windows, not a native streaming decoder. |
| Planner | One Ollama model for intent and planning: `qwen3:4b`, `think: false`. Fallback model: `qwen2.5:3b`. |
| TTS | Piper `es_ES-davefx-medium`. |
| Desktop control | Allowlisted tools. Hyprland 0.57 Lua dispatchers where verified. No model-written shell. |

## What this planning pass did not do

It did not install packages, pull models, start Ollama, change Hyprland, change brightness, change volume, or edit application source. Model latency numbers in these documents are targets or upstream figures, not measurements from this laptop.
