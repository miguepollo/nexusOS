import { useEffect, useState } from "react";
import { Badge, ErrorBanner, Field, PageHeader } from "../components/ui";
import { useConfirmed } from "../app/context";
import { useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";
import { formatBytes, formatUptime } from "../services/format";

interface Server {
  id: string;
  name: string;
  working_directory: string;
  jar_filename: string;
  java_executable: string;
  running: boolean;
  console_attached: boolean;
  uptime_seconds: number | null;
  rss_kb: number | null;
  issues: string[];
  jar_present: boolean;
}

export default function GamePage() {
  const { t } = useI18n();
  const confirmed = useConfirmed();
  const [servers, setServers] = useState<Server[]>([]);
  const [selected, setSelected] = useState("");
  const [lines, setLines] = useState<string[]>([]);
  const [command, setCommand] = useState("");
  const [form, setForm] = useState({
    name: "",
    working_directory: "",
    jar_filename: "server.jar",
    java_executable: "java",
  });
  const [error, setError] = useState("");

  const load = () => {
    api<{ servers: Server[] }>("/api/v1/game/servers")
      .then((body) => {
        setServers(body.servers);
        setSelected((current) => current || body.servers[0]?.id || "");
      })
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  useEffect(load, []);

  useEffect(() => {
    if (!selected) return undefined;
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${protocol}://${window.location.host}/ws/v1/game/servers/${selected}/console`);
    socket.onmessage = (event) => {
      const message = JSON.parse(event.data) as { type: string; lines?: { line: string }[]; line?: string };
      if (message.type === "history") setLines((message.lines || []).map((item) => item.line));
      if (message.type === "console" && message.line) setLines((current) => [...current, message.line as string].slice(-200));
    };
    return () => socket.close();
  }, [selected]);

  const current = servers.find((server) => server.id === selected);

  return (
    <section>
      <PageHeader title={t("nav.game")} lede={t("game.lede")} />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault();
          void api("/api/v1/game/servers", { method: "POST", body: JSON.stringify({ ...form, jvm_args: [], server_args: ["nogui"] }) })
            .then(load)
            .catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <h2>{t("game.new")}</h2>
        <div className="form-row">
          <Field label={t("game.name")}><input value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></Field>
          <Field label={t("game.directory")}><input value={form.working_directory} onChange={(event) => setForm({ ...form, working_directory: event.target.value })} placeholder="/path/to/server" /></Field>
          <Field label={t("game.jar")}><input value={form.jar_filename} onChange={(event) => setForm({ ...form, jar_filename: event.target.value })} /></Field>
          <Field label={t("game.java")}><input value={form.java_executable} onChange={(event) => setForm({ ...form, java_executable: event.target.value })} /></Field>
        </div>
        <button className="btn primary" type="submit">{t("game.save")}</button>
      </form>
      <div className="grid" style={{ marginTop: 14 }}>
        {servers.length === 0 ? <p className="muted">{t("game.empty")}</p> : null}
        {servers.map((server) => (
          <article className="card" key={server.id}>
            <div className="spread">
              <h2>{server.name}</h2>
              <Badge status={server.running ? "running" : "ok"}>{server.running ? t("game.running") : t("game.stopped")}</Badge>
            </div>
            <p className="mono">{server.working_directory}</p>
            {server.issues.map((issue) => <p className="muted" key={issue}>{issue}</p>)}
            {server.running ? <p>{t("game.uptime", { uptime: formatUptime(server.uptime_seconds), rss: formatBytes((server.rss_kb || 0) * 1024) })}</p> : null}
            <div className="top-actions">
              <button className="btn small" onClick={() => setSelected(server.id)}>{t("game.console")}</button>
              <button
                className="btn small primary"
                disabled={server.running || server.issues.length > 0}
                onClick={() => {
                  void confirmed("game.server.start", server.id, `Start ${server.name}?`, (confirmationId) =>
                    api(`/api/v1/game/servers/${server.id}/start`, { method: "POST", body: JSON.stringify({ confirmation_id: confirmationId }) }),
                    t("game.startConfirm", { name: server.name }),
                  ).then(load).catch((reason: unknown) => setError(errorMessage(reason)));
                }}
              >
                {t("game.start")}
              </button>
              <button
                className="btn small"
                disabled={!server.running}
                onClick={() => {
                  void confirmed("game.server.stop", server.id, `Stop ${server.name}?`, (confirmationId) =>
                    api(`/api/v1/game/servers/${server.id}/stop`, { method: "POST", body: JSON.stringify({ confirmation_id: confirmationId }) }),
                    t("game.stopConfirm", { name: server.name }),
                  ).then(load).catch((reason: unknown) => setError(errorMessage(reason)));
                }}
              >
                {t("game.stop")}
              </button>
              <button
                className="btn small"
                onClick={() => {
                  void confirmed("game.server.backup", server.id, `Create a backup of ${server.name}?`, (confirmationId) =>
                    api(`/api/v1/game/servers/${server.id}/backup`, { method: "POST", body: JSON.stringify({ confirmation_id: confirmationId }) }),
                    t("game.backupConfirm", { name: server.name }),
                  ).catch((reason: unknown) => setError(errorMessage(reason)));
                }}
              >
                {t("game.backup")}
              </button>
            </div>
          </article>
        ))}
      </div>
      {current ? (
        <article className="card" style={{ marginTop: 14 }}>
          <h2>{t("game.consoleTitle", { name: current.name })}</h2>
          {!current.console_attached ? <p className="muted">{t("game.consoleHint")}</p> : null}
          <pre>{lines.join("\n") || t("game.noOutput")}</pre>
          <form
            className="form-row"
            onSubmit={(event) => {
              event.preventDefault();
              void api(`/api/v1/game/servers/${current.id}/command`, { method: "POST", body: JSON.stringify({ command }) })
                .then(() => setCommand(""))
                .catch((reason: unknown) => setError(errorMessage(reason)));
            }}
          >
            <Field label={t("game.command")}><input value={command} onChange={(event) => setCommand(event.target.value)} /></Field>
            <button className="btn" type="submit">{t("game.send")}</button>
          </form>
        </article>
      ) : null}
    </section>
  );
}
