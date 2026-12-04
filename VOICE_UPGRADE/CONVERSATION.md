# Conversation

Spoken language is Spanish (Spain). The planner prompt asks for `say` in that language. Fixed fallback lines are the constants in `SPECULATIVE_PROCESSING.md`.

## Modes

| Mode | How a turn starts | How it ends |
| --- | --- | --- |
| Push-to-talk | `ptt_down` | `ptt_up`, 20 s cap, or stop |
| Wake | Score gate, then capture | Silence for `voice.endpoint_silence_ms`, 20 s cap, or stop |
| Conversation follow-up | After TTS finishes, for `voice.conversation_timeout_seconds` (default 12) | Same as the active mode |

Push-to-talk is the default. In that mode the microphone is open only while the button is held, including during the follow-up window. The follow-up window keeps context. It does not keep the microphone open.

Wake mode keeps the microphone open in `ARMED` and during the follow-up window. The follow-up does not require the wake word again.

## Context

`Conversation` is an in-memory object. It is not a growing chat log sent in full.

```python
class Conversation:
    session_id: str
    expires_at: float
    turns: list[TurnSummary]  # max 6, each summary max 300 chars
    slots: dict[str, str]
```

`TurnSummary` stores the final transcript, the tool ids that ran, and the `say` text. It does not store tool payloads except the slot values below.

Slots, written only from tool results after execution:

| Slot | Set when | Used for |
| --- | --- | --- |
| `last_subject` | `hardware.memory`, `hardware.cpu`, `hardware.gpu`, `hardware.disks`, `audio.get`, `power.get` | Follow-up ellipsis |
| `last_memory_available_bytes` | `hardware.memory` | "cuánto me queda libre" if the follow-up does not repeat the noun |
| `last_app_id` | `apps.launch` | "ciérrala" maps to a window only if a later list finds a class; otherwise clarification |
| `last_profile_id` | `power.set_profile` or `power.get` | "vuélvelo a equilibrado" |

The planner user message includes at most the slots and the last 3 turn summaries. That is the whole memory. There is no retrieval store.

When `expires_at` passes, slots and turns are cleared and the session returns to `ARMED` or `OFF` depending on activation. TTS playback time does not count. The timer starts when playback ends or, if TTS is unavailable, when the plan reaches a terminal state.

## Follow-up example

1. User: "NEXUS, ¿cuánta RAM estoy utilizando?"
   - Wake word stripped. Tool `hardware.memory`. `say` uses `used_bytes` and `usage_percent` from the tool payload, formatted in Spanish by a Python helper, not by a second model call. Example shape: `Estás usando 8,2 GB, un 27 por ciento.` The helper is `conversation.speak_memory(payload)`.
   - Slot `last_subject=memory`.
2. User, inside the window: "¿Y cuánto me queda libre?"
   - No wake word required in wake mode. In push-to-talk the user holds the button again.
   - The planner sees `last_subject=memory`. The expected tool is `hardware.memory` again (fresh sample, because this is execution, not the speculative cache). `speak_memory` reads `available_bytes` when the transcript contains `libre` or `queda`.
3. User: "Abre Modrinth."
   - Tool `apps.launch`, `app_id=modrinth-app`. This is a new command. Slots stay until the timeout. The launch does not clear `last_subject`.

If the follow-up arrives after the timeout, the planner does not see the slots. "¿Y cuánto me queda libre?" then returns `clarification` asking what to measure.

## Turn detection

| Signal | Effect |
| --- | --- |
| PTT down while `SPEAKING` | Stop playback, start a new utterance, keep slots |
| VAD speech for 200 ms while `SPEAKING` in wake mode | Same barge-in |
| PTT up or silence endpoint | Final STT, then commit |
| Second start before commit finishes | Ignore the new start until the session leaves `FINALIZING` or `EXECUTING`. Set `dropped_overlap` on status. |

Barge-in does not cancel an action that has already started. It cancels TTS and cancels actions that have not started, using the generation counter.

## TTS interruption

`playback.stop()` is called before the new utterance's STT starts. The truncated `say` text remains in the turn summary so the model knows it was cut. The summary prefix is `interrupted:`.

## Return to standby

- PTT, no follow-up window active, turn finished: session `OFF` for the microphone, UI still shows the last turn. The runtime stays alive if `voice.enabled`.
- Wake, window expired: session `ARMED`.
- Disable: session `OFF`, threads stopped, context cleared.
- Emergency stop: context cleared, playback stopped, plan `CANCELLED`, then the previous armed or off state.

## Clarification

If `clarification` is non-null and there is no ready action, speak that string and stay in the conversation window so the user can answer. The answer is a normal utterance with the slots still present. Do not execute a plan that only contains a clarification.

## Spoken numbers

`conversation.format_bytes` and `conversation.format_percent` produce the Spanish phrases. The model `say` field is used for actions. For hardware reads, if the tool ran, the Python formatter replaces `say` so the model cannot invent a RAM figure. The formatter uses the tool payload only.

Percent: Spanish comma is not required. Use a period or the word "por ciento". Pick one and test it: `f"{percent:.0f} por ciento"`.

Bytes: binary units, one decimal, `GB` when at least 1 GiB, otherwise `MB`.
