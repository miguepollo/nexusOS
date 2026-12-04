import { useEffect, useState } from "react";
import { Meter, PageHeader, Sparkline } from "../components/ui";
import { useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";
import { formatBytes, formatPercent, formatRate } from "../services/format";

interface Sample {
  sampled_at: string;
  cpu: { usage_percent: number | null; cores: number | null };
  memory: { usage_percent: number | null; used_bytes: number | null; total_bytes: number | null };
  disks: { mount: string; fstype: string; usage_percent: number; used_bytes: number; total_bytes: number }[];
  network: { name: string; rx_bps: number | null; tx_bps: number | null }[];
  battery: { present: boolean; name: string | null; percent: number | null; status: string | null };
  temperatures: { label: string; celsius: number; source: string }[];
  gpu: {
    available: boolean;
    reason: string;
    name: string | null;
    utilization_percent: number | null;
    memory_used_mb: number | null;
    memory_total_mb: number | null;
    temperature_c: number | null;
  };
}

function formatMegabytes(megabytes: number): string {
  return formatBytes(megabytes * 1024 * 1024);
}

export default function HardwarePage() {
  const { t } = useI18n();
  const [sample, setSample] = useState<Sample | null>(null);
  const [history, setHistory] = useState<number[]>([]);
  const [error, setError] = useState("");
  const [live, setLive] = useState(false);

  useEffect(() => {
    api<{ samples: { cpu_percent: number | null }[] }>("/api/v1/hardware/history?limit=40")
      .then((body) => setHistory(body.samples.flatMap((item) => (item.cpu_percent == null ? [] : [item.cpu_percent]))))
      .catch((reason: unknown) => setError(errorMessage(reason)));
    let socket: WebSocket | null = null;
    let stopped = false;
    const connect = () => {
      if (stopped || document.hidden || socket) return;
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      const next = new WebSocket(`${protocol}://${window.location.host}/ws/v1/hardware`);
      socket = next;
      next.onopen = () => setLive(true);
      next.onclose = () => {
        if (socket !== next) return;
        socket = null;
        setLive(false);
      };
      next.onmessage = (event) => {
        const message = JSON.parse(event.data as string) as { type: string; sample?: Sample };
        if (message.type === "metrics" && message.sample) {
          setSample(message.sample);
          if (message.sample.cpu.usage_percent != null) {
            setHistory((current) => [...current, message.sample?.cpu.usage_percent as number].slice(-40));
          }
        }
      };
    };
    const onVisible = () => {
      if (document.hidden) {
        const current = socket;
        socket = null;
        current?.close();
        setLive(false);
        return;
      }
      connect();
    };
    connect();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      document.removeEventListener("visibilitychange", onVisible);
      socket?.close();
    };
  }, []);

  return (
    <section>
      <PageHeader title={t("nav.hardware")} lede={live ? t("hardware.live") : t("hardware.connecting")} />
      {error ? <p className="error-banner">{error}</p> : null}
      <div className="grid">
        <article className="card">
          <h2>{t("hardware.cpu")}</h2>
          <div className="stat-value">{formatPercent(sample?.cpu.usage_percent)}</div>
          <Meter value={sample?.cpu.usage_percent} />
          <Sparkline values={history} />
        </article>
        <article className="card">
          <h2>{t("hardware.memory")}</h2>
          <div className="stat-value">{formatPercent(sample?.memory.usage_percent)}</div>
          <p className="muted">{formatBytes(sample?.memory.used_bytes)} / {formatBytes(sample?.memory.total_bytes)}</p>
        </article>
        <article className="card">
          <h2>{t("hardware.battery")}</h2>
          {sample?.battery.present ? <p>{sample.battery.name}: {formatPercent(sample.battery.percent)} · {sample.battery.status || t("common.unknown")}</p> : <p className="muted">{t("hardware.noBattery")}</p>}
        </article>
        <article className="card">
          <h2>{t("hardware.gpu")}</h2>
          {sample?.gpu.available ? (
            <div className="stack">
              {sample.gpu.name ? <div className="muted">{sample.gpu.name}</div> : null}
              <div>
                <div className="stat-value">{formatPercent(sample.gpu.utilization_percent)}</div>
                <Meter value={sample.gpu.utilization_percent} />
              </div>
              {sample.gpu.temperature_c != null ? <div className="muted">{sample.gpu.temperature_c} C</div> : null}
              {sample.gpu.memory_used_mb != null && sample.gpu.memory_total_mb != null ? (
                <div className="muted">{formatMegabytes(sample.gpu.memory_used_mb)} / {formatMegabytes(sample.gpu.memory_total_mb)}</div>
              ) : null}
            </div>
          ) : (
            <p className="muted">{sample?.gpu.reason || t("hardware.gpuUnavailable")}</p>
          )}
        </article>
      </div>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("hardware.temperatures")}</h2>
        {!sample || sample.temperatures.length === 0 ? <p className="muted">{t("hardware.noTemps")}</p> : (
          <ul>{sample.temperatures.map((item) => <li key={`${item.source}-${item.label}`}>{item.label}: {item.celsius}C</li>)}</ul>
        )}
      </article>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("hardware.network")}</h2>
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("hardware.interface")}</th><th>{t("hardware.receive")}</th><th>{t("hardware.send")}</th></tr></thead>
            <tbody>
              {(sample?.network || []).map((item) => (
                <tr key={item.name}><td>{item.name}</td><td>{formatRate(item.rx_bps)}</td><td>{formatRate(item.tx_bps)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
    </section>
  );
}
