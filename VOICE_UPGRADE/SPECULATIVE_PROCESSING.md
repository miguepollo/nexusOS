# Speculative processing

This document is the implementation contract. If the UI or a blog diagram disagrees with this file, this file wins.

## Rule

While the user is speaking, NEXUS may listen, transcribe, interpret, resolve tool ids, and fill a plan object. It may not launch a process, change a window, change power, change audio, change brightness, open a file, start a server, or call any function whose name is `execute`.

Speech has ended only when:

- push-to-talk receives `ptt_up`, or
- wake mode has seen `endpoint_silence_ms` of non-speech after at least 240 ms of speech, or
- the utterance reaches 20 seconds and is force-finalized, or
- emergency stop runs (that path cancels; it does not commit).

## What may run during speech

| Work | Module | Side effect |
| --- | --- | --- |
| Read PCM | `audio/capture.py` | Microphone only |
| VAD scores | `audio/vad.py` | None |
| Wake scores | `audio/wake.py` | None, and only in wake mode |
| Partial STT | `audio/stt.py` | CPU |
| Stable snapshot | `snapshots.py` | Memory |
| Capability cache read | `cache.py` | None. Refresh of the cache is a read-only probe and may run during speech. |
| Planner HTTP call | `planner.py` | Ollama generate. Cancellable. |
| Schema and allowlist check | `reconcile.py` `lint_plan` | Memory. Marks actions `ready` or `blocked`. |
| Tool id lookup | `tools/registry.py` | Memory |

## What must wait until speech has ended

| Work | Why |
| --- | --- |
| Final STT beam 5 | The audio buffer is complete only at the endpoint. |
| Reconcile | It compares the final transcript with the speculative plan. |
| `COMMITTED` transition | A speculative plan is not a decision. |
| Permission check that creates a confirmation | Confirmations are user-visible and expire. Do not create them for drafts. |
| `Executor.run` | Execution. |
| TTS of the result | Speaking early talks over the user. Barge-in is for the reply, not for the request. |
| SQLite insert of the turn | Drafts are not history. |

Reading `HardwareService.sample()` during speculation is forbidden if the cached sample is missing. Use the last sample younger than 2 seconds, or omit hardware numbers from the digest. The final path for a hardware question may call `sample()` once, after commit, inside the tool.

## State diagram

```mermaid
stateDiagram-v2
    [*] --> Empty
    Empty --> Speculative: stable snapshot
    Speculative --> Speculative: newer compatible snapshot
    Speculative --> Invalidated: transcript diverged or generation changed
    Invalidated --> Speculative: new snapshot still during speech
    Speculative --> Committed: speech ended and reconcile accepts
    Invalidated --> Committed: speech ended and final planner succeeds
    Committed --> Awaiting: any action is level 2
    Committed --> Executing: all actions are level 0 or 1
    Awaiting --> Executing: confirmation consumed
    Awaiting --> Cancelled: timeout, stop, or deny
    Executing --> Completed: all actions finished
    Executing --> Failed: a tool failed
    Executing --> Cancelled: stop before the next action
    Speculative --> Cancelled: emergency stop
    Completed --> [*]
    Failed --> [*]
    Cancelled --> [*]
```

`Awaiting` is `AWAITING_CONFIRMATION`. The code constants are the upper-case names in `ARCHITECTURE.md`.

## Sequence while the user speaks

```mermaid
sequenceDiagram
    participant Mic as Capture
    participant VAD as VAD
    participant STT as STT
    participant Snap as Snapshots
    participant Plan as Planner
    participant Oll as Ollama
    Mic->>VAD: 32 ms frames
    VAD->>STT: speech buffer grew by 480 ms
    STT->>Snap: partial text
    Snap->>Plan: stable snapshot
    Plan->>Oll: one JSON request, think false
    Oll-->>Plan: object or cancel
    Plan->>Plan: lint against registry and cache
    Note over Plan: state stays SPECULATIVE
```

## Sequence when speech ends

```mermaid
sequenceDiagram
    participant UI as PTT or VAD
    participant STT as STT
    participant Rec as Reconcile
    participant Ex as Executor
    UI->>STT: endpoint
    STT->>Rec: final text
    alt normalized text matches speculative transcript
        Rec->>Rec: lint again, then COMMITTED
    else text diverged
        Rec->>Rec: cancel speculative HTTP call
        Rec->>Rec: one FINAL planner call
        Rec->>Rec: lint, then COMMITTED or FAILED
    end
    alt any level 2 action
        Rec->>UI: confirmation, no tools
    else level 0 and 1 only
        Rec->>Ex: EXECUTING
    end
```

## Data structures

Defined as Pydantic models in `contracts.py` and mirrored by the JSON schema sent to Ollama. The model schema is intentionally narrower than the Python model. Python adds `state`, ids, and lint results after the model returns.

### Model output schema

Ollama `format` value:

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["say", "actions", "clarification"],
  "properties": {
    "say": {"type": "string", "maxLength": 280},
    "clarification": {"type": ["string", "null"], "maxLength": 200},
    "actions": {
      "type": "array",
      "maxItems": 4,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["tool", "arguments"],
        "properties": {
          "tool": {"type": "string", "maxLength": 64},
          "arguments": {"type": "object"}
        }
      }
    }
  }
}
```

`arguments` stays an open object because a giant `oneOf` is unreliable on a 4B model. Each tool's real schema is applied in Python. Unknown keys fail that action.

### Plan record

```python
class ActionLint(str, Enum):
    READY = "ready"
    BLOCKED = "blocked"
    REJECTED = "rejected"

class PlanState(str, Enum):
    SPECULATIVE = "SPECULATIVE"
    INVALIDATED = "INVALIDATED"
    COMMITTED = "COMMITTED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

class PlanAction:
    action_id: str
    tool: str
    arguments: dict
    lint: ActionLint
    reason: str
    level: int

class VoicePlan:
    plan_id: str
    revision: int
    utterance_id: str
    generation: int
    state: PlanState
    mode: Literal["SPECULATIVE", "FINAL"]
    snapshot_id: int
    transcript: str
    transcript_hash: str
    say: str
    clarification: str | None
    actions: list[PlanAction]
    confirmations: list[dict]
    deferred: str | None
```

`transcript_hash` is SHA-256 of the normalized transcript, hex.

## Normalization

```python
def normalize(text: str) -> str:
    text = text.casefold().replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u").replace("ü", "u")
    text = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in text)
    words = [word for word in text.split() if word not in {"eh", "em", "um", "mmm"}]
    if words and words[0] in {"nexus", "nexos"}:
        words = words[1:]
    return " ".join(words)
```

`nexos` is stripped only as the first word, because Spanish STT often hears NEXUS that way. It is not stripped later in the sentence.

Filler suffixes that do not change a plan: `por favor`, `gracias`, `vale`, `ahora`, `porfa`.

## Snapshot rules

`SnapshotBuffer` keeps the last 8 partials for the open utterance.

A partial becomes the stable snapshot when any of these is true:

- the normalized text equals the previous partial and the length is at least 8 characters, or
- the normalized text has been unchanged for 500 ms and is non-empty.

The first stable snapshot of an utterance may be short. The planner still applies its own minimums below.

## Inference scheduling

Constants:

| Name | Value |
| --- | --- |
| `PLANNER_MIN_INTERVAL_MS` | 700 |
| `PLANNER_MIN_CHARS` | 8 |
| `EXTENSION_IGNORE_CHARS` | 12 |
| `FINAL_TIMEOUT_S` | 2.5 |
| `SPECULATIVE_TIMEOUT_S` | 1.8 |

Pseudocode, single planner thread:

```python
def on_stable_snapshot(snapshot, generation, utterance_id):
    text = normalize(snapshot.text)
    if len(text) < PLANNER_MIN_CHARS:
        return
    if text == state.last_requested_text:
        return
    if now - state.last_request_at < PLANNER_MIN_INTERVAL_MS / 1000:
        state.pending = snapshot
        return
    if state.in_flight is not None:
        extra = text[len(state.in_flight.text):] if text.startswith(state.in_flight.text) else None
        if extra is not None and len(extra) <= EXTENSION_IGNORE_CHARS:
            state.pending = snapshot
            return
        state.in_flight.token.cancel()
        generation = runtime.bump()  # drops the late response
    state.in_flight = start_request(
        mode="SPECULATIVE",
        text=text,
        generation=generation,
        utterance_id=utterance_id,
        timeout=SPECULATIVE_TIMEOUT_S,
    )

def on_planner_result(result):
    if result.generation != runtime.generation:
        return
    if result.utterance_id != runtime.utterance_id:
        return
    if normalize(result.requested_text) != normalize(runtime.stable_text):
        # The user kept talking. Keep the result only if the current
        # text still starts with the requested text and lint still matches.
        if not normalize(runtime.stable_text).startswith(normalize(result.requested_text)):
            publish_invalidated(result)
            return
    plan = lint_plan(result.object, mode="SPECULATIVE")
    plan.state = PlanState.SPECULATIVE
    store.replace(plan)
    hub.publish("voice", {"type": "plan", "plan": plan.public_dict()})
    if state.pending is not None:
        queued = state.pending
        state.pending = None
        on_stable_snapshot(queued, runtime.generation, runtime.utterance_id)
```

`lint_plan` never calls the executor. For each action:

1. `tool` must be in the registry. Else `REJECTED`.
2. Arguments must validate. Else `REJECTED`.
3. Level 3 tools are not in the registry at all. A model that emits `shell` or `sudo` gets `REJECTED`.
4. Capability cache must currently mark the tool available. Else `BLOCKED` with the cache reason.
5. Referenced ids (`app_id`, `profile_id`, `window_address`, `server_id`, `path`) must be in the cache or match the cache's pattern. Else `BLOCKED`.

A plan with zero `READY` actions is still stored, so the UI can show why nothing will run.

## Commit protocol

```python
def commit_utterance(final_text: str) -> VoicePlan:
    assert runtime.session_state == "FINALIZING"
    final_norm = normalize(final_text)
    speculative = store.latest()
    if (
        speculative
        and speculative.state == PlanState.SPECULATIVE
        and speculative.generation == runtime.generation
        and _same_request(speculative.transcript, final_norm)
    ):
        plan = lint_plan_from_existing(speculative, transcript=final_text, mode="FINAL")
    else:
        cancel_in_flight()
        runtime.bump()
        raw = planner.request_final(final_text, timeout=FINAL_TIMEOUT_S)
        if raw is None:
            return fail_plan("planner_timeout")
        plan = lint_plan(raw, mode="FINAL", transcript=final_text)
    if not any(action.lint == ActionLint.READY for action in plan.actions):
        plan.state = PlanState.FAILED
        plan.say = plan.clarification or FIXED_CANNOT
        persist_and_speak(plan)
        return plan
    if any(action.level >= 2 and action.lint == ActionLint.READY for action in plan.actions):
        plan.confirmations = create_level2_confirmations(plan)
        plan.state = PlanState.AWAITING_CONFIRMATION
        persist(plan)
        return plan
    plan.state = PlanState.COMMITTED
    persist(plan)
    executor.run(plan)  # moves to EXECUTING inside the executor
    return plan

def _same_request(speculative_text: str, final_norm: str) -> bool:
    left = normalize(speculative_text)
    if left == final_norm:
        return True
    if final_norm.startswith(left):
        extra = final_norm[len(left):].strip()
        return extra in {"por favor", "gracias", "vale", "ahora", "porfa"}
    return False
```

If the final text is shorter and drops a word, `_same_request` is false. The final planner runs. Example: speculative "abre modrinth y pon rendimiento" and final "abre modrinth" must not launch a power change.

`create_level2_confirmations` adds nothing to the speculative path. It runs only after the final lint:

- For each ready `game.server_start`, create `game.server.start` with target `server_id`. `GameManager.start` consumes that exact action name.
- For each ready `game.server_stop`, create `game.server.stop` with target `server_id`.
- If any other ready action is level 2 (`windows.close`, `minecraft.launch_profile`), create one `voice.plan.confirm` with target `plan.plan_id` and summary `plan.say`.
- Add `voice.plan.confirm` to `SENSITIVE_ACTIONS`. Do not remove the existing game action names.
- Actor is `user` for every create. Do not approve inside this function.
- The plan stores every id. Execution waits until each id has been consumed by the matching call. Level-1 actions in the same plan do not run early.

The product example (open Modrinth, run a profile, set performance) includes a level-2 profile launch only when that tool is available. On the audited machine the profile launch is `BLOCKED`, and the other ready actions are level 1, so they commit without a dialog. See `TOOL_REGISTRY.md`.

## Executor gate

```python
def run(self, plan: VoicePlan) -> None:
    if plan.state != PlanState.COMMITTED:
        raise RuntimeError("refusing to execute a plan that is not committed")
    plan.state = PlanState.EXECUTING
    for action in plan.actions:
        if runtime.generation != plan.generation:
            plan.state = PlanState.CANCELLED
            return
        if action.lint != ActionLint.READY:
            continue
        if action.level >= 3:
            plan.state = PlanState.FAILED
            return
        outcome = tools.run(action, timeout=action.timeout_s)
        audit(action, outcome)
        if outcome.failed:
            plan.state = PlanState.FAILED
            return
    plan.state = PlanState.COMPLETED
```

`tools.run` checks the registry again and rejects any tool id not in the allowlist. Argument models are re-validated. Timeouts are the per-tool values in `TOOL_REGISTRY.md`. `run` does not consume confirmations. The execute route consumes them and sets `COMMITTED` before this function is called.

## Redundant Ollama calls

The scheduler avoids a call when:

- the normalized text equals the last requested text
- the last request started less than 700 ms ago (the snapshot stays pending)
- an in-flight request's text is a prefix of the new text and the new tail is 12 characters or shorter
- a chat task is active (`AiService` active count greater than 0), unless this is the final call
- the generation changed

It does not cache plans across utterances. It does cache the lint of an unchanged hash inside one utterance: if the hash matches the stored speculative plan, skip the HTTP call.

There is no embedding cache and no second "draft model".

## Error handling

| Condition | Result |
| --- | --- |
| Ollama connection refused | Speculative plan stays empty. Final path uses `FIXED_OLLAMA_DOWN`. No tools. |
| HTTP timeout | Cancel the token. Speculative: try once more only if this was the first request of the utterance. Final: fail the turn. |
| Invalid JSON | Speculative: discard. Final: one repair call, then fail. |
| Schema valid, all actions rejected | Store the plan, speak `clarification` or `FIXED_CANNOT`. |
| Tool timeout during `EXECUTING` | That action fails. Later actions do not run. |
| Process generation changed mid-loop | Stop before the next action. The action already started is allowed to finish or hit its timeout. It is not killed with `SIGKILL` unless the tool's own contract says so. Window close is a request, not a kill. |
| Emergency stop | Increment generation, cancel token, stop playback, set open plan to `CANCELLED`, close the utterance. |

Fixed Spanish lines live in `conversation.py` as constants, not as model output:

| Constant | Text |
| --- | --- |
| `FIXED_CANNOT` | `No puedo hacer eso con las herramientas disponibles.` |
| `FIXED_OLLAMA_DOWN` | `Ollama no está en marcha.` |
| `FIXED_CONFIRM` | `Necesito que lo confirmes en pantalla.` |
| `FIXED_STOPPED` | `Parado.` |

## Concurrency

| Thread | Responsibility | Lock |
| --- | --- | --- |
| Capture callback | Enqueue PCM | queue only |
| Speech thread | VAD, endpoint, wake | `runtime.condition` |
| STT thread | One transcribe at a time | `stt_lock` |
| Planner thread | One HTTP call at a time | `planner_lock` |
| Executor thread | One plan at a time | `executor_lock` |
| Playback thread | One stream | `playback_lock` |

The speech thread is the only writer of `session_state`. Other threads read it under `runtime.condition`.

SQLite writes happen on the executor thread and the commit path, never on the capture callback. `Database` already has a lock.

## Worked example

User, push-to-talk held: "NEXUS, abre Modrinth, ejecuta mi perfil PvP y pon el ordenador en rendimiento."

1. Capture and VAD run immediately.
2. First partial might be "abre modrinth". After it is stable and at least 8 normalized characters, one speculative request goes out.
3. Lint: `apps.launch` with `app_id=modrinth-app` is `READY` if the desktop file is in the cache. The power clause is not in this snapshot, so it is not an action yet.
4. Next stable text adds "ejecuta mi perfil pvp". A new request is sent if the tail is longer than 12 characters; otherwise it waits for the in-flight call and then sends one follow-up.
5. Lint: `minecraft.launch_profile` with name `PvP` is `BLOCKED` because that directory was not in the cache on 2026-11-05 and no launcher argv is configured.
6. Next text adds the power clause. Another request, still `SPECULATIVE`. `power.set_profile` with `performance` is `READY` because `powerprofilesctl list` showed that id.
7. Button release. Final STT. If the normalized final text matches, no extra Ollama call.
8. The plan still contains a blocked profile action and two ready level-1 actions. Level 2 is not among the ready actions. State becomes `COMMITTED`, then `EXECUTING`.
9. Executor launches Modrinth and sets the power profile. The spoken `say` must mention that the PvP profile was not launched. If the model omitted that, the executor appends the fixed clause `El perfil de Minecraft no está disponible.` The model is not asked again.

No step before button release starts `modrinth-app` or `powerprofilesctl`.
