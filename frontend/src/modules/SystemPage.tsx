import { useEffect, useState } from "react";
import { Badge, ErrorBanner, PageHeader } from "../components/ui";
import { phrase, useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";
import { formatBytes, formatUptime } from "../services/format";

interface Overview {
  host: { distro: string | null; kernel: string; hostname: string; uptime_seconds: number | null; architecture: string; python: string };
  cpu: { usage_percent: number | null; cores: number | null };
  memory: { used_bytes: number | null; total_bytes: number | null };
}

interface ProcessBody {
  available: boolean;
  count: number;
  top: { pid: number; name: string; rss_kb: number }[];
}

interface ServiceBody {
  available: boolean;
  reason: string;
  units: { unit: string; active: string; sub: string; description: string }[];
}

export default function SystemPage() {
  const { t } = useI18n();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [processes, setProcesses] = useState<ProcessBody | null>(null);
  const [services, setServices] = useState<ServiceBody | null>(null);
  const [scope, setScope] = useState("user");
  const [logs, setLogs] = useState<{ available: boolean; reason: string; lines: string[] } | null>(null);
  const [commands, setCommands] = useState<{ id: string; title: string; command: string }[]>([]);
  const [output, setOutput] = useState("");
  const [error, setError] = useState("");

  const loadServices = (nextScope: string) => {
    api<ServiceBody>(`/api/v1/system/services?scope=${nextScope}`)
      .then(setServices)
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  useEffect(() => {
    api<Overview>("/api/v1/system").then(setOverview).catch((reason: unknown) => setError(errorMessage(reason)));
    api<ProcessBody>("/api/v1/system/processes").then(setProcesses).catch((reason: unknown) => setError(errorMessage(reason)));
    api<{ available: boolean; reason: string; lines: string[] }>("/api/v1/system/logs").then(setLogs).catch(() => undefined);
    api<{ commands: { id: string; title: string; command: string }[] }>("/api/v1/system/diagnostics").then((body) => setCommands(body.commands)).catch(() => undefined);
    loadServices("user");
  }, []);

  return (
    <section>
      <PageHeader title={t("nav.system")} lede={t("system.lede")} />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      {overview ? (
        <div className="grid">
          <article className="card"><h2>{t("system.distribution")}</h2><p>{overview.host.distro || t("common.unavailable")}</p><p className="muted">{overview.host.kernel} · {overview.host.architecture}</p></article>
          <article className="card"><h2>{t("system.uptime")}</h2><p>{formatUptime(overview.host.uptime_seconds)}</p></article>
          <article className="card"><h2>{t("system.memory")}</h2><p>{formatBytes(overview.memory.used_bytes)} / {formatBytes(overview.memory.total_bytes)}</p><p className="muted">{t("system.cores", { count: overview.cpu.cores ?? "?" })}</p></article>
        </div>
      ) : null}
      <article className="card" style={{ marginTop: 14 }}>
        <div className="spread"><h2>{t("system.processes")}</h2><span className="muted">{processes ? t("system.visible", { count: processes.count }) : ""}</span></div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("system.pid")}</th><th>{t("system.name")}</th><th>{t("system.rss")}</th></tr></thead>
            <tbody>
              {(processes?.top || []).map((item) => <tr key={item.pid}><td>{item.pid}</td><td>{item.name}</td><td>{formatBytes(item.rss_kb * 1024)}</td></tr>)}
            </tbody>
          </table>
        </div>
      </article>
      <article className="card" style={{ marginTop: 14 }}>
        <div className="spread">
          <h2>{t("system.services")}</h2>
          <select value={scope} onChange={(event) => { setScope(event.target.value); loadServices(event.target.value); }}>
            <option value="user">{t("system.scopeUser")}</option>
            <option value="system">{t("system.scopeSystem")}</option>
          </select>
        </div>
        {services && !services.available ? <p className="muted">{services.reason}</p> : null}
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("system.unit")}</th><th>{t("system.state")}</th><th>{t("system.description")}</th></tr></thead>
            <tbody>
              {(services?.units || []).slice(0, 40).map((unit) => (
                <tr key={unit.unit}><td className="mono">{unit.unit}</td><td><Badge status={unit.active}>{phrase(t, `status.${unit.active}`, unit.active)}</Badge></td><td>{unit.description}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("system.diagnostics")}</h2>
        <div className="top-actions">
          {commands.map((command) => (
            <button
              key={command.id}
              className="btn small"
              onClick={() => {
                void api<{ output: string }>(`/api/v1/system/diagnostics/${command.id}`, { method: "POST" })
                  .then((body) => setOutput(`${command.command}\n${body.output}`))
                  .catch((reason: unknown) => setError(errorMessage(reason)));
              }}
            >
              {command.title}
            </button>
          ))}
        </div>
        {output ? <pre>{output}</pre> : <p className="muted">{t("system.diagnosticsHint")}</p>}
      </article>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("system.journal")}</h2>
        {logs && !logs.available ? <p className="muted">{logs.reason}</p> : <pre>{(logs?.lines || []).slice(-40).join("\n") || t("system.noLines")}</pre>}
      </article>
    </section>
  );
}
