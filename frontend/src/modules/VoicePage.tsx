import { forwardRef, memo, useEffect, useImperativeHandle, useRef, useState, type RefObject } from "react";
import { useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";
import "../styles/voice-hud.css";

interface PlanAction {
  action_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  lint: string;
  reason: string;
  level: number;
}

interface PlanResult {
  action_id: string;
  tool: string;
  ok: boolean;
  code: string;
  message: string;
  payload: Record<string, unknown>;
}

interface PlanConfirmation {
  id: string;
  action: string;
  target: string;
}

interface VoicePlan {
  plan_id: string;
  revision: number;
  state: string;
  mode: string;
  transcript: string;
  say: string;
  clarification: string | null;
  actions: PlanAction[];
  confirmations: PlanConfirmation[];
  results: PlanResult[];
  error: string | null;
}

interface CaptureStatus {
  available: boolean;
  reason: string;
  input: string;
  open_count: number;
}

interface SttStatus {
  available: boolean;
  reason: string;
  model?: string;
}

interface TtsStatus {
  available: boolean;
  reason: string;
  voice?: string;
}

interface WakeStatus {
  present: boolean;
  available: boolean;
  reason: string;
}

interface Latency {
  last_partial_ms: number | null;
  last_planner_ms: number | null;
  last_endpoint_to_action_ms: number | null;
}

interface VoiceStatus {
  enabled: boolean;
  status: string;
  state: string;
  mode: string;
  reason: string;
  degraded_reason: string;
  model_profile: string;
  planner_model: string;
  planner_fallback_model: string;
  stt_model: string;
  stt_device: string;
  tts_voice: string;
  model_ready: boolean;
  planner: { available: boolean; model: string; reason: string; models: string[] };
  stt: SttStatus;
  tts: TtsStatus;
  vad: { available?: boolean; kind?: string; reason?: string };
  wake: WakeStatus;
  capture: CaptureStatus;
  devices: { input: string; output: string; sink: string };
  partial: string;
  stable: string;
  final: string;
  last_plan: VoicePlan | null;
  latency: Latency;
  generation: number;
  dropped_overlap: boolean;
  deferred: string | null;
}

interface HardwareMetrics {
  cpu: { usage_percent: number | null };
  memory: { usage_percent: number | null };
  gpu: {
    available: boolean;
    reason: string;
    utilization_percent: number | null;
    memory_used_mb: number | null;
    memory_total_mb: number | null;
  };
}

interface ActionMessage {
  type: "action";
  plan_id: string;
  action_id: string;
  tool: string;
  outcome: string;
  code: string;
  message: string;
}

type ServerMessage =
  | { type: "state"; status: Partial<VoiceStatus> }
  | { type: "levels"; rms: number }
  | { type: "partial"; text: string; stable: boolean }
  | { type: "plan"; plan: VoicePlan }
  | ActionMessage;

const PLANNER_MODELS = ["qwen3:4b", "qwen2.5:3b", "qwen3:1.7b", "qwen2.5:7b"];
const VOICES = ["es_ES-davefx-medium", "es_ES-sharvard-medium"];

function planTone(state: string): string {
  if (state === "FAILED" || state === "CANCELLED") return "bad";
  if (state === "SPECULATIVE" || state === "INVALIDATED" || state === "AWAITING_CONFIRMATION") return "warn";
  return "ok";
}

function labeled(t: (key: string) => string, key: string, fallback: string): string {
  const label = t(key);
  return label === key ? fallback : label;
}

function millis(value: number | null | undefined): string {
  return value == null ? "—" : `${value} ms`;
}

function percent(value: number | null | undefined): string {
  return value == null ? "—" : `${Math.round(value)}%`;
}

const REACTOR_BARS = 48;
const REACTOR_ANGLES = Array.from({ length: REACTOR_BARS }, (_, index) => {
  const angle = (index / REACTOR_BARS) * Math.PI * 2 - Math.PI / 2;
  return [Math.cos(angle), Math.sin(angle)] as const;
});

interface ReactorHandle {
  push: (rms: number) => void;
}

const ReactorMark = memo(forwardRef<ReactorHandle, { live: boolean; levelTarget: RefObject<HTMLElement | null> }>(
  function ReactorMark({ live, levelTarget }, ref) {
    const [levels, setLevels] = useState<number[]>([]);
    const frame = useRef(0);
    const pending = useRef<number | null>(null);
    useImperativeHandle(ref, () => ({
      push(rms: number) {
        pending.current = Math.max(0, Math.min(1, rms));
        if (frame.current !== 0) return;
        frame.current = requestAnimationFrame(() => {
          frame.current = 0;
          const value = pending.current;
          if (value == null) return;
          levelTarget.current?.style.setProperty("--level", value.toFixed(4));
          setLevels((current) => {
            const start = current.length >= REACTOR_BARS ? current.length - REACTOR_BARS + 1 : 0;
            const next = current.slice(start);
            next.push(value);
            return next;
          });
        });
      },
    }), [levelTarget]);
    useEffect(() => () => {
      if (frame.current !== 0) cancelAnimationFrame(frame.current);
    }, []);
    const samples = Array.from({ length: REACTOR_BARS }, (_, index) => {
      const value = levels[levels.length - REACTOR_BARS + index];
      return value == null ? 0 : value;
    });
    return (
      <svg className="reactor-svg" viewBox="0 0 200 200" aria-hidden="true">
        <circle className="orbit orbit-outer" cx="100" cy="100" r="96" />
        <circle className="orbit orbit-slow" cx="100" cy="100" r="86" />
        <circle className="orbit orbit-fast" cx="100" cy="100" r="72" />
        <circle className="orbit orbit-inner" cx="100" cy="100" r="46" />
        {samples.map((value, index) => {
          const [cos, sin] = REACTOR_ANGLES[index];
          const inner = 50;
          const outer = inner + (live ? 6 + value * 16 : 5);
          return (
            <line
              key={index}
              className="reactor-bar"
              x1={100 + cos * inner}
              y1={100 + sin * inner}
              x2={100 + cos * outer}
              y2={100 + sin * outer}
            />
          );
        })}
        <circle className="reactor-core" cx="100" cy="100" r={live ? 16 : 11} />
        <circle className="reactor-dot" cx="100" cy="100" r="3.5" />
      </svg>
    );
  },
));

export default function VoicePage() {
  const { t } = useI18n();
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [plan, setPlan] = useState<VoicePlan | null>(null);
  const [partial, setPartial] = useState("");
  const [stable, setStable] = useState("");
  const [error, setError] = useState("");
  const [held, setHeld] = useState(false);
  const [approved, setApproved] = useState<string[]>([]);
  const [actions, setActions] = useState<ActionMessage[]>([]);
  const [metrics, setMetrics] = useState<HardwareMetrics | null>(null);
  const [profile, setProfile] = useState("default");
  const [sttModel, setSttModel] = useState("small");
  const [plannerModel, setPlannerModel] = useState("qwen3:4b");
  const [ttsVoice, setTtsVoice] = useState("es_ES-davefx-medium");
  const [initialized, setInitialized] = useState(false);
  const socketRef = useRef<WebSocket | null>(null);
  const pointerRelease = useRef<(() => void) | null>(null);
  const reactorRef = useRef<ReactorHandle>(null);
  const hudRef = useRef<HTMLElement>(null);

  const applyStatus = (next: Partial<VoiceStatus>) => {
    setStatus((current) => {
      if (!current || (typeof next.enabled === "boolean" && next.planner && next.wake)) return next as VoiceStatus;
      return {
        ...current,
        ...next,
        devices: next.devices ? { ...current.devices, ...next.devices } : current.devices,
        latency: next.latency ? { ...current.latency, ...next.latency } : current.latency,
        planner: next.planner ?? current.planner,
        wake: next.wake ?? current.wake,
        tts: next.tts ?? current.tts,
        stt: next.stt ?? current.stt,
      };
    });
    if (typeof next.partial === "string") setPartial(next.partial);
    if (typeof next.stable === "string") setStable(next.stable);
    if ("last_plan" in next) setPlan(next.last_plan ?? null);
    setError("");
  };

  const loadStatus = () => {
    api<VoiceStatus>("/api/v1/voice/status")
      .then(applyStatus)
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  useEffect(loadStatus, []);

  useEffect(() => {
    if (!status?.model_profile || initialized) return;
    setProfile(status.model_profile);
    setSttModel(status.stt_model);
    setPlannerModel(status.planner_model);
    setTtsVoice(status.tts_voice);
    setInitialized(true);
  }, [status, initialized]);

  useEffect(() => {
    const planId = plan?.plan_id;
    setApproved([]);
    if (planId) setActions([]);
  }, [plan?.plan_id]);

  useEffect(() => {
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${protocol}://${window.location.host}/ws/v1/voice`);
    socketRef.current = socket;
    socket.onmessage = (event) => {
      const message = JSON.parse(event.data as string) as ServerMessage;
      switch (message.type) {
        case "state":
          applyStatus(message.status);
          return;
        case "levels":
          reactorRef.current?.push(message.rms);
          return;
        case "partial":
          setPartial(message.text);
          if (message.stable) setStable(message.text);
          return;
        case "plan":
          setPlan(message.plan);
          return;
        case "action":
          setActions((current) => [...current.slice(-7), message]);
          return;
        default: {
          const exhaustive: never = message;
          return exhaustive;
        }
      }
    };
    return () => {
      socket.close();
      socketRef.current = null;
    };
  }, []);

  useEffect(() => {
    let stopped = false;
    const load = () => {
      if (stopped || document.hidden) return;
      api<HardwareMetrics>("/api/v1/hardware/metrics")
        .then((body) => {
          if (!stopped) setMetrics(body);
        })
        .catch(() => undefined);
    };
    const onVisible = () => {
      if (!document.hidden) load();
    };
    load();
    const timer = window.setInterval(load, 4000);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  const detachTalk = () => {
    const release = pointerRelease.current;
    if (!release) return;
    pointerRelease.current = null;
    window.removeEventListener("pointerup", release);
    window.removeEventListener("pointercancel", release);
  };

  useEffect(() => () => detachTalk(), []);

  const start = () => {
    if (held || !status?.enabled) return;
    const release = () => {
      detachTalk();
      setHeld(false);
      api<VoiceStatus>("/api/v1/voice/ptt/up", { method: "POST" })
        .then(applyStatus)
        .catch((reason: unknown) => setError(errorMessage(reason)));
    };
    pointerRelease.current = release;
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    setHeld(true);
    setError("");
    api<VoiceStatus>("/api/v1/voice/ptt/down", { method: "POST" })
      .then(applyStatus)
      .catch((reason: unknown) => {
        detachTalk();
        setHeld(false);
        setError(errorMessage(reason));
      });
  };

  const stop = () => {
    detachTalk();
    setHeld(false);
    api<VoiceStatus>("/api/v1/voice/stop", { method: "POST" })
      .then(applyStatus)
      .catch((reason: unknown) => setError(errorMessage(reason)));
    socketRef.current?.send(JSON.stringify({ type: "stop" }));
  };

  const enable = () => {
    api<VoiceStatus>("/api/v1/voice/enable", { method: "POST" })
      .then(applyStatus)
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  const disable = () => {
    api<VoiceStatus>("/api/v1/voice/disable", { method: "POST" })
      .then(applyStatus)
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  const approve = (confirmation: PlanConfirmation) => {
    if (!plan) return;
    api(`/api/v1/confirmations/${confirmation.id}/approve`, { method: "POST" })
      .then(() => {
        const next = Array.from(new Set([...approved, confirmation.id]));
        setApproved(next);
        if (plan.confirmations.length > 0 && next.length >= plan.confirmations.length) {
          return api<{ plan: VoicePlan }>(`/api/v1/voice/plans/${plan.plan_id}/execute`, { method: "POST" })
            .then((body) => {
              setPlan(body.plan);
              loadStatus();
            });
        }
        return undefined;
      })
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  const saveSettings = () => {
    api("/api/v1/settings/voice.model_profile", { method: "PUT", body: JSON.stringify({ value: profile }) })
      .then(() => api("/api/v1/settings/voice.stt_model", { method: "PUT", body: JSON.stringify({ value: sttModel }) }))
      .then(() => api("/api/v1/settings/voice.planner_model", { method: "PUT", body: JSON.stringify({ value: plannerModel }) }))
      .then(() => api("/api/v1/settings/voice.tts_voice", { method: "PUT", body: JSON.stringify({ value: ttsVoice }) }))
      .then(() => loadStatus())
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  const finalText = plan?.transcript || status?.final || "";
  const heard = held ? (partial || stable || finalText) : (finalText || stable || partial);
  const live = held || status?.state === "CAPTURING" || status?.state === "SPEAKING";
  const hudClass = ["hud", status?.enabled ? "is-armed" : "is-off", live ? "is-live" : ""].filter(Boolean).join(" ");
  const session = !status
    ? t("shell.connecting")
    : !status.enabled
      ? t("voice.state.OFF")
      : status.state === "OFF"
        ? t("voice.state.ARMED")
        : labeled(t, `voice.state.${status.state}`, status.state);
  const gpuDetail = metrics?.gpu.available
    ? `${metrics.gpu.memory_used_mb ?? "—"}/${metrics.gpu.memory_total_mb ?? "—"} MB`
    : metrics?.gpu.reason || t("common.unavailable");
  const results = [
    ...(plan?.results ?? []).map((result) => ({
      key: result.action_id,
      text: `${result.tool} · ${result.code} · ${result.message}`,
    })),
    ...actions.map((action) => ({
      key: `${action.plan_id}-${action.action_id}`,
      text: `${action.tool} · ${action.code} · ${action.message}`,
    })),
  ];

  return (
    <section className={hudClass} ref={hudRef}>
      <header className="hud-bar">
        <div>
          <p className="hud-kicker">NEXUS</p>
          <h1>{session}</h1>
        </div>
        <div className="hud-bar-actions">
          <button className="btn" type="button" onClick={enable} disabled={status?.enabled}>{t("voice.enable")}</button>
          <button className="btn" type="button" onClick={disable} disabled={!status?.enabled}>{t("voice.disable")}</button>
          <button className="btn danger" type="button" onClick={stop}>{t("voice.stop")}</button>
        </div>
      </header>
      {error ? <p className="hud-alert" role="alert">{error}</p> : null}

      <div className="hud-stage">
        <aside className="hud-panel hud-rail-left" aria-label={t("voice.resources")}>
          <div className="hud-gauge">
            <div className="hud-gauge-top"><span>CPU</span><strong>{percent(metrics?.cpu.usage_percent)}</strong></div>
            <div className="hud-meter"><span style={{ width: `${Math.max(0, Math.min(100, metrics?.cpu.usage_percent ?? 0))}%` }} /></div>
          </div>
          <div className="hud-gauge">
            <div className="hud-gauge-top"><span>RAM</span><strong>{percent(metrics?.memory.usage_percent)}</strong></div>
            <div className="hud-meter"><span style={{ width: `${Math.max(0, Math.min(100, metrics?.memory.usage_percent ?? 0))}%` }} /></div>
          </div>
          <div className="hud-gauge">
            <div className="hud-gauge-top"><span>GPU</span><strong>{metrics?.gpu.available ? percent(metrics.gpu.utilization_percent) : "—"}</strong></div>
            <div className="hud-meter"><span style={{ width: `${metrics?.gpu.available ? Math.max(0, Math.min(100, metrics.gpu.utilization_percent ?? 0)) : 0}%` }} /></div>
            <small>{gpuDetail}</small>
          </div>
        </aside>

        <div className="hud-core">
          <button
            className="reactor"
            type="button"
            aria-pressed={held}
            aria-label={held ? t("voice.holding") : t("voice.hold")}
            disabled={!status?.enabled}
            onPointerDown={(event) => {
              event.preventDefault();
              start();
            }}
            onKeyDown={(event) => {
              if (event.code === "Space" && !event.repeat) {
                event.preventDefault();
                start();
              }
            }}
            onKeyUp={(event) => {
              if (event.code !== "Space") return;
              event.preventDefault();
              const release = pointerRelease.current;
              if (release) {
                release();
                return;
              }
              setHeld(false);
              api<VoiceStatus>("/api/v1/voice/ptt/up", { method: "POST" })
                .then(applyStatus)
                .catch((reason: unknown) => setError(errorMessage(reason)));
            }}
          >
            <ReactorMark ref={reactorRef} live={live} levelTarget={hudRef} />
            <span className="reactor-caption">{held ? t("voice.holding") : t("voice.hold")}</span>
          </button>
          {status && !status.enabled ? <p className="hud-note">{t("voice.armFirst")}</p> : null}

          <p className="hud-center-label">{t("voice.heard")}</p>
          <p className="hud-heard">{heard || t("voice.empty")}</p>
          <p className="hud-center-label">{t("voice.reply")}</p>
          <p className="hud-reply">{plan?.say || plan?.clarification || t("voice.noPlan")}</p>
          {plan ? <span className={`hud-chip ${planTone(plan.state)}`}>{labeled(t, `voice.plan.${plan.state}`, plan.state)}</span> : null}
          {plan && plan.actions.length > 0 ? (
            <>
              <p className="hud-center-label">{t("voice.willDo")}</p>
              <ul className="hud-actions">
                {plan.actions.map((action) => (
                  <li key={action.action_id}>
                    <strong>{action.tool}</strong>
                    {" · "}
                    {action.lint === "ready" ? t("voice.prepared") : action.lint}
                    {action.reason ? ` · ${action.reason}` : ""}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          {plan?.error ? <p className="hud-note warn">{plan.error}</p> : null}

          {plan && plan.confirmations.length > 0 && plan.state === "AWAITING_CONFIRMATION" ? (
            <div className="hud-confirm">
              <p className="hud-kicker">{t("voice.confirm")}</p>
              <p>{plan.say}</p>
              {plan.confirmations.map((confirmation) => (
                <div key={confirmation.id} className="hud-confirm-row">
                  <span>{confirmation.action}</span>
                  <button
                    className="btn"
                    type="button"
                    disabled={approved.includes(confirmation.id)}
                    onClick={() => approve(confirmation)}
                  >
                    {approved.includes(confirmation.id) ? t("voice.approved") : t("voice.approve")}
                  </button>
                </div>
              ))}
            </div>
          ) : null}
        </div>

        <aside className="hud-panel hud-rail-right" aria-label={t("voice.status")}>
          <div className="hud-readout"><span>{t("voice.device")}</span><strong>{status?.devices?.input || t("voice.noDevice")}</strong></div>
          <div className="hud-readout"><span>{t("voice.sink")}</span><strong>{status?.devices?.sink || t("common.unavailable")}</strong></div>
          <div className="hud-readout"><span>{t("voice.planner")}</span><strong>{status?.planner_model || "—"}</strong></div>
          <div className="hud-readout"><span>{t("voice.stt")}</span><strong>{status?.stt_model || "—"}</strong></div>
          <div className="hud-readout"><span>{t("voice.tts")}</span><strong>{status?.tts_voice || "—"}</strong></div>
          <div className="hud-readout">
            <span>{t("voice.wake")}</span>
            <strong>{status?.wake?.available ? t("voice.wakePhrase") : (status?.wake?.reason || t("voice.wakeMissing"))}</strong>
          </div>
          <div className="hud-readout">
            <span>{t("voice.latency")}</span>
            <strong>
              {millis(status?.latency?.last_partial_ms)} · {millis(status?.latency?.last_planner_ms)} · {millis(status?.latency?.last_endpoint_to_action_ms)}
            </strong>
          </div>
          {status?.enabled && status.planner && !status.planner.available ? <p className="hud-note warn">{t("voice.plannerDown")} {status.planner.reason}</p> : null}
          {status?.enabled && status.tts && !status.tts.available ? <p className="hud-note warn">{t("voice.ttsDown")} {status.tts.reason}</p> : null}
          {status?.enabled && status.reason ? <p className="hud-note">{status.reason}</p> : null}
          {status?.enabled && status.degraded_reason && status.degraded_reason !== status.reason ? <p className="hud-note warn">{status.degraded_reason}</p> : null}
        </aside>
      </div>

      <section className="hud-log" aria-label={t("voice.log")}>
        <p className="hud-kicker">{t("voice.log")}</p>
        {results.length === 0 ? <p className="hud-note">{t("voice.noResults")}</p> : null}
        <ul className="stack">
          {results.map((result) => <li key={result.key}>{result.text}</li>)}
        </ul>
      </section>

      <details className="hud-drawer">
        <summary>{t("voice.selectors")}</summary>
        <div className="hud-drawer-body">
        <div className="form-row">
          <label className="field">
            <span>{t("voice.profile")}</span>
            <select
              value={profile}
              onChange={(event) => {
                const next = event.target.value;
                setProfile(next);
                if (next === "lightweight") {
                  setPlannerModel("qwen3:1.7b");
                  setSttModel("base");
                } else if (next === "quality") {
                  setPlannerModel("qwen2.5:7b");
                  setSttModel("large-v3-turbo");
                } else {
                  setPlannerModel("qwen3:4b");
                  setSttModel("small");
                }
              }}
            >
              <option value="lightweight">lightweight</option>
              <option value="default">default</option>
              <option value="quality">quality</option>
            </select>
          </label>
          <label className="field">
            <span>{t("voice.stt")}</span>
            <select value={sttModel} onChange={(event) => setSttModel(event.target.value)}>
              <option value="base">base</option>
              <option value="small">small</option>
              <option value="large-v3-turbo">large-v3-turbo</option>
            </select>
          </label>
          <label className="field">
            <span>{t("voice.planner")}</span>
            <select value={plannerModel} onChange={(event) => setPlannerModel(event.target.value)}>
              {PLANNER_MODELS.map((model) => <option key={model} value={model}>{model}</option>)}
            </select>
          </label>
          <label className="field">
            <span>{t("voice.tts")}</span>
            <select value={ttsVoice} onChange={(event) => setTtsVoice(event.target.value)}>
              {VOICES.map((voice) => <option key={voice} value={voice}>{voice}</option>)}
            </select>
          </label>
        </div>
        <button className="btn primary" type="button" onClick={saveSettings}>{t("voice.save")}</button>
        </div>
      </details>
    </section>
  );
}
