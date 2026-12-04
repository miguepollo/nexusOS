import { useEffect, useState } from "react";
import { Badge, Meter, PageHeader, Sparkline } from "../components/ui";
import { phrase, useI18n, type Translate } from "../i18n";
import { api, errorMessage } from "../services/api";
import { formatBytes, formatPercent } from "../services/format";

interface Metrics {
  cpu: { usage_percent: number | null; cores: number | null; model: string | null };
  memory: { usage_percent: number | null; used_bytes: number | null; total_bytes: number | null };
  disks: { mount: string; mounts?: string[]; usage_percent: number; used_bytes: number; total_bytes: number }[];
  battery: { present: boolean; percent: number | null; status: string | null };
}

function cpuCaption(cpu: Metrics["cpu"], t: Translate): string {
  const cores = t("dashboard.cores", { count: cpu.cores ?? "?" });
  const model = cpu.model?.trim() ?? "";
  return model ? `${cores} · ${model}` : cores;
}

interface ModuleInfo {
  id: string;
  name: string;
  status: string;
  detail: string;
}

interface HealthInfo {
  status: string;
  version: string;
  bind_host: string;
  remote_enabled: boolean;
  time: string;
}

const WIDGETS = ["health", "cpu", "memory", "disks", "battery", "notifications", "modules"];

export default function DashboardPage() {
  const { t } = useI18n();
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [history, setHistory] = useState<number[]>([]);
  const [modules, setModules] = useState<ModuleInfo[]>([]);
  const [notes, setNotes] = useState<{ id: string; title: string; level: string }[]>([]);
  const [widgets, setWidgets] = useState<string[]>(WIDGETS);
  const [error, setError] = useState("");
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [healthDown, setHealthDown] = useState(false);

  useEffect(() => {
    let stop = false;
    const loadMetrics = () => {
      api<Metrics>("/api/v1/hardware/metrics")
        .then((body) => {
          if (stop) return;
          setMetrics(body);
          if (body.cpu.usage_percent != null) {
            setHistory((current) => [...current, body.cpu.usage_percent as number].slice(-30));
          }
        })
        .catch((reason: unknown) => {
          if (!stop) setError(errorMessage(reason));
        });
      api<HealthInfo>("/health")
        .then((body) => {
          if (stop) return;
          setHealth(body);
          setHealthDown(false);
        })
        .catch(() => {
          if (stop) return;
          setHealth(null);
          setHealthDown(true);
        });
    };
    api<{ modules: ModuleInfo[] }>("/api/v1/modules").then((body) => setModules(body.modules)).catch(() => undefined);
    api<{ notifications: { id: string; title: string; level: string }[] }>("/api/v1/notifications?limit=5")
      .then((body) => setNotes(body.notifications))
      .catch(() => undefined);
    api<{ settings: { "dashboard.widgets": string[] } }>("/api/v1/settings")
      .then((body) => setWidgets(body.settings["dashboard.widgets"]))
      .catch(() => undefined);
    loadMetrics();
    const timer = window.setInterval(loadMetrics, 4000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, []);

  const toggle = async (id: string) => {
    const next = widgets.includes(id) ? widgets.filter((item) => item !== id) : [...widgets, id];
    if (next.length === 0) return;
    await api("/api/v1/settings/dashboard.widgets", { method: "PUT", body: JSON.stringify({ value: next }) });
    setWidgets(next);
  };

  const okModules = modules.filter((item) => item.status === "ok").length;

  return (
    <section>
      <PageHeader title={t("nav.overview")} lede={t("dashboard.lede")} />
      {error ? <p className="error-banner">{error}</p> : null}
      <div className="top-actions" style={{ marginBottom: 14 }}>
        {WIDGETS.map((id) => (
          <button key={id} className={widgets.includes(id) ? "btn small primary" : "btn small"} onClick={() => void toggle(id)}>
            {phrase(t, `dashboard.widget.${id}`, id)}
          </button>
        ))}
      </div>
      <div className="grid">
        {widgets.includes("health") ? (
          <article className="card">
            <h2>{t("dashboard.health")}</h2>
            {health ? (
              <>
                <p>
                  <Badge status={health.status === "ok" ? "reachable" : health.status}>
                    {health.status === "ok" ? t("dashboard.reachable") : phrase(t, `status.${health.status}`, health.status)}
                  </Badge>
                </p>
                <div className="stat-value">v{health.version}</div>
                <p className="muted">{t("dashboard.statusLine", { status: phrase(t, `status.${health.status}`, health.status) })}</p>
                <p className="muted">{t("dashboard.bindHost", { host: health.bind_host })}</p>
                <p className="muted">{t("dashboard.remote", { state: health.remote_enabled ? t("dashboard.enabled") : t("dashboard.disabled") })}</p>
                <p className="muted">{t("dashboard.time", { time: health.time })}</p>
              </>
            ) : healthDown ? (
              <>
                <p><Badge status="unavailable">{t("dashboard.notReachable")}</Badge></p>
                <p className="muted">{t("dashboard.backendDown")}</p>
              </>
            ) : (
              <p className="muted">{t("dashboard.waiting")}</p>
            )}
          </article>
        ) : null}
        {widgets.includes("cpu") ? (
          <article className="card">
            <h2>{t("dashboard.cpu")}</h2>
            <div className="stat-value">{formatPercent(metrics?.cpu.usage_percent)}</div>
            <Meter value={metrics?.cpu.usage_percent} />
            <p className="muted">{metrics ? cpuCaption(metrics.cpu, t) : t("dashboard.waiting")}</p>
            <Sparkline values={history} />
          </article>
        ) : null}
        {widgets.includes("memory") ? (
          <article className="card">
            <h2>{t("dashboard.memory")}</h2>
            <div className="stat-value">{formatPercent(metrics?.memory.usage_percent)}</div>
            <Meter value={metrics?.memory.usage_percent} />
            <p className="muted">{metrics ? t("dashboard.memoryOf", { used: formatBytes(metrics.memory.used_bytes), total: formatBytes(metrics.memory.total_bytes) }) : t("dashboard.waiting")}</p>
          </article>
        ) : null}
        {widgets.includes("battery") ? (
          <article className="card">
            <h2>{t("dashboard.battery")}</h2>
            {metrics?.battery.present ? (
              <>
                <div className="stat-value">{formatPercent(metrics.battery.percent)}</div>
                <p className="muted">{metrics.battery.status || t("dashboard.statusUnavailable")}</p>
              </>
            ) : (
              <p className="muted">{t("dashboard.noBattery")}</p>
            )}
          </article>
        ) : null}
        {widgets.includes("notifications") ? (
          <article className="card">
            <h2>{t("dashboard.alerts")}</h2>
            {notes.length === 0 ? <p className="muted">{t("dashboard.noAlerts")}</p> : notes.map((note) => <p key={note.id}><Badge status={note.level}>{phrase(t, `status.${note.level}`, note.level)}</Badge> {note.title}</p>)}
          </article>
        ) : null}
      </div>
      {widgets.includes("disks") ? (
        <article className="card" style={{ marginTop: 14 }}>
          <h2>{t("dashboard.disks")}</h2>
          {!metrics || metrics.disks.length === 0 ? <p className="muted">{t("dashboard.noDisks")}</p> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>{t("dashboard.mount")}</th><th>{t("dashboard.used")}</th><th></th></tr></thead>
                <tbody>
                  {metrics.disks.map((disk) => (
                    <tr key={disk.mount}>
                      <td className="mono">{disk.mount}{disk.mounts && disk.mounts.length > 1 ? ` ${t("dashboard.extraMounts", { count: disk.mounts.length - 1 })}` : ""}</td>
                      <td>{formatBytes(disk.used_bytes)} / {formatBytes(disk.total_bytes)}</td>
                      <td><Meter value={disk.usage_percent} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </article>
      ) : null}
      {widgets.includes("modules") ? (
        <article className="card" style={{ marginTop: 14 }}>
          <h2>{t("dashboard.modules")} <span className="muted">{t("dashboard.modulesOk", { ok: okModules, total: modules.length })}</span></h2>
          <div className="grid">
            {modules.map((item) => (
              <div key={item.id}>
                <Badge status={item.status}>{phrase(t, `status.${item.status}`, item.status)}</Badge>
                <strong> {item.name}</strong>
                <p className="muted">{item.detail}</p>
              </div>
            ))}
          </div>
        </article>
      ) : null}
    </section>
  );
}
