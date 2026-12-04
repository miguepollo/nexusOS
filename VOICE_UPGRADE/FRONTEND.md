# Frontend

The Voice section is a page in the existing shell. It is not a new application.

## Files

| File | Change |
| --- | --- |
| `frontend/src/app/nav.ts` | Add `{ href: "/voice", id: "voice", label: "Voice", icon: "mic" }` after the AI entry. |
| `frontend/src/components/ui.tsx` | Add a `mic` branch to the icon `switch` before `default`. The `never` check stays. |
| `frontend/src/app/App.tsx` | Lazy-import `VoicePage` and register `"/voice": VoicePage`. |
| `frontend/src/i18n.ts` | Add `nav.voice` and the `voice.*` pairs below. English first, Spanish second. |
| `frontend/src/modules/VoicePage.tsx` | The page. |
| `frontend/src/styles/global.css` | Only if a canvas or a two-column stack cannot use existing classes. Prefer existing `page-header`, `badge`, and grid classes. Any new class is prefixed `voice-`. |

Do not add a router, a chart library, or a component kit.

## Page layout

Use `PageHeader` with title from `t("nav.voice")` and lede from `t("voice.lede")`.

Regions, top to bottom:

1. Status row: session state badge, microphone device, sink name, wake-model present or absent, planner model, STT model, TTS voice.
2. Controls: enable, disable, push-to-talk (hold), emergency stop.
3. Waveform: a `<canvas width="640" height="80">` fed by WebSocket `levels` RMS. Draw a bar that grows from the left edge using the last 64 values. This is a level meter, not a spectrogram.
4. Transcript column: partial, stable, final. Three labeled lines. Empty copy comes from i18n.
5. Plan column: state, each action's tool id, lint, and reason. Speculative plans use badge tone `warn`. Committed and executing use `ok`. Failed uses `bad`.
6. Confirmation: if `plan.confirmations` is non-empty, show the summary and one approve button per entry. Each button uses the existing confirm flow for that confirmation id. When every entry is approved, `POST /api/v1/voice/plans/{id}/execute` with an empty body. The server checks the stored ids; the page does not invent new ones.
7. Last tool results: code and message, English diagnostics, not raw JSON dumps of the whole hardware sample. Memory results may show the formatted Spanish sentence from the server's `say` field.
8. Selectors: model profile (`lightweight`, `default`, `quality`), STT model, planner model (text input limited to the four allowed tags), TTS voice (two options). Saving calls `PUT /api/v1/settings/{key}` the same way Settings already does.
9. Latency: last partial delay, last planner delay, last end-of-speech-to-first-action. The server sends these numbers. The page does not compute them from local clocks except the PTT hold duration.
10. Resources: CPU, RAM, and GPU fields copied from a `GET /api/v1/hardware/metrics` poll every 4 seconds while the page is mounted. Reuse the hardware types already used by the dashboard. Do not open a second interpretation of `nvidia-smi`.

Emergency stop is a button with `aria-keyshortcuts` not required. It calls `POST /api/v1/voice/stop` and also sends `{type:"stop"}` on the socket if the socket is open.

Push-to-talk is a button with pointer down and pointer up, plus key `Space` when the button is focused, so holding space does not scroll the page (`preventDefault` only while the voice button is focused). Releasing outside the button still sends `ptt_up`.

## WebSocket

Same pattern as notifications in `App.tsx`:

```text
ws://${location.host}/ws/v1/voice
```

Vite already proxies `/ws`. On unmount, close the socket. On message, switch on `type` with a `never` default in TypeScript.

Do not render speculative plans as if they had run. The action list shows lint `ready` as "prepared" (`voice.prepared`) and never as "done" until `type: "action"` arrives with a terminal outcome.

## i18n keys

Minimum set, each an English/Spanish tuple:

- `nav.voice` — Voice / Voz
- `voice.lede` — Local voice control. Actions run after you finish speaking. / Control por voz local. Las acciones se ejecutan cuando terminas de hablar.
- `voice.enable`, `voice.disable`, `voice.hold`, `voice.stop`
- `voice.partial`, `voice.stable`, `voice.final`
- `voice.speculative`, `voice.committed`, `voice.executing`, `voice.prepared`
- `voice.confirm`, `voice.noDevice`, `voice.plannerDown`, `voice.ttsDown`
- `voice.wakeMissing` — Wake model file is not installed. / No está instalado el modelo de activación.

Spanish UI strings use the same tone as the existing `i18n.ts` file.

## Behavior to verify in the browser

After implementation, with the backend running and voice dependencies installed:

- Open `/voice` from the sidebar.
- Enable, hold push-to-talk, release. The final transcript area changes. A speculative plan must not show an action outcome before release.
- Emergency stop during playback or during a held button returns the badge to a stopped or off state.
- A level-2 plan shows the confirm control and does not show a successful action before confirm.
- Navigate to Hardware and back. The hardware page still opens its own socket. Voice does not leave the microphone open after disable.
- Narrow viewport: the page stacks in one column and the stop button remains visible without horizontal scrolling.

If the browser tools are unavailable, the implementer says so and still runs `tsc --noEmit` plus the API tests.
