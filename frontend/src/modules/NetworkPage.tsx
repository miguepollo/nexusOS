import { useEffect, useState } from "react";
import { ErrorBanner, Field, PageHeader } from "../components/ui";
import { useConfirmed } from "../app/context";
import { useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

interface InterfaceBody {
  available: boolean;
  reason: string;
  gateway: { gateway?: string | null; device?: string | null } | null;
  interfaces: { name: string; mac: string | null; operstate: string | null; addresses: { address: string; prefixlen: number }[] }[];
}

interface Device {
  id: string;
  address: string;
  label: string;
  ports: number[];
  last_seen: string;
}

interface Target {
  host: string;
  port: number;
  label: string;
}

export default function NetworkPage() {
  const { t } = useI18n();
  const confirmed = useConfirmed();
  const [data, setData] = useState<InterfaceBody | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [cidrs, setCidrs] = useState("");
  const [targets, setTargets] = useState<Target[]>([]);
  const [host, setHost] = useState("");
  const [port, setPort] = useState("443");
  const [label, setLabel] = useState("");
  const [address, setAddress] = useState("");
  const [diagPort, setDiagPort] = useState("80");
  const [cidr, setCidr] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = () => {
    api<InterfaceBody>("/api/v1/network/interfaces").then(setData).catch((reason: unknown) => setError(errorMessage(reason)));
    api<{ devices: Device[] }>("/api/v1/network/devices").then((body) => setDevices(body.devices)).catch(() => undefined);
    api<{ settings: { "network.allowed_cidrs": string[]; "network.targets": Target[] } }>("/api/v1/settings")
      .then((body) => {
        setCidrs(body.settings["network.allowed_cidrs"].join("\n"));
        setTargets(body.settings["network.targets"]);
      })
      .catch(() => undefined);
  };

  useEffect(load, []);

  return (
    <section>
      <PageHeader title={t("nav.network")} lede={t("network.lede")} />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      {message ? <p className="muted">{message}</p> : null}
      <article className="card">
        <h2>{t("network.interfaces")}</h2>
        {data && !data.available ? <p className="muted">{data.reason}</p> : null}
        <p className="muted">{t("network.gateway", { gateway: data?.gateway?.gateway || t("network.notReported"), via: data?.gateway?.device ? t("network.viaSuffix", { device: data.gateway.device }) : "" })}</p>
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("network.name")}</th><th>{t("network.state")}</th><th>{t("network.addresses")}</th></tr></thead>
            <tbody>
              {(data?.interfaces || []).map((item) => (
                <tr key={item.name}>
                  <td>{item.name}</td>
                  <td>{item.operstate || t("common.unknown")}</td>
                  <td>{item.addresses.map((addr) => `${addr.address}/${addr.prefixlen}`).join(", ") || t("network.none")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
      <div className="grid" style={{ marginTop: 14 }}>
        <form
          className="card"
          onSubmit={(event) => {
            event.preventDefault();
            const value = cidrs.split("\n").map((item) => item.trim()).filter(Boolean);
            void api("/api/v1/settings/network.allowed_cidrs", { method: "PUT", body: JSON.stringify({ value }) })
              .then(() => {
                setError("");
                setMessage(t("network.allowlistSaved"));
              })
              .catch((reason: unknown) => setError(errorMessage(reason)));
          }}
        >
          <h2>{t("network.allowlist")}</h2>
          <Field label={t("network.cidrLines")}>
            <textarea value={cidrs} onChange={(event) => setCidrs(event.target.value)} placeholder="192.168.1.0/24" />
          </Field>
          <button className="btn primary" type="submit">{t("network.saveAllowlist")}</button>
        </form>
        <form
          className="card"
          onSubmit={(event) => {
            event.preventDefault();
            const next = [...targets, { host, port: Number(port), label }];
            void api("/api/v1/settings/network.targets", { method: "PUT", body: JSON.stringify({ value: next }) })
              .then(() => {
                setTargets(next);
                setHost("");
                setLabel("");
              })
              .catch((reason: unknown) => setError(errorMessage(reason)));
          }}
        >
          <h2>{t("network.targets")}</h2>
          <div className="form-row">
            <Field label={t("network.host")}><input value={host} onChange={(event) => setHost(event.target.value)} /></Field>
            <Field label={t("network.port")}><input value={port} onChange={(event) => setPort(event.target.value)} /></Field>
          </div>
          <Field label={t("network.label")}><input value={label} onChange={(event) => setLabel(event.target.value)} /></Field>
          <button className="btn" type="submit">{t("network.addTarget")}</button>
          <button
            className="btn"
            type="button"
            onClick={() => {
              void api<{ targets: (Target & { reachable: boolean; latency_ms: number | null; error: string })[] }>("/api/v1/network/connectivity", { method: "POST" })
                .then((body) => setMessage(body.targets.map((item) => `${item.host}:${item.port} ${item.reachable ? `${item.latency_ms} ms` : item.error}`).join(" · ") || t("network.noTargets")))
                .catch((reason: unknown) => setError(errorMessage(reason)));
            }}
          >
            {t("network.checkTargets")}
          </button>
        </form>
      </div>
      <div className="grid" style={{ marginTop: 14 }}>
        <form
          className="card"
          onSubmit={(event) => {
            event.preventDefault();
            void api<{ reachable: boolean; latency_ms: number | null; error: string }>("/api/v1/network/diagnose", {
              method: "POST",
              body: JSON.stringify({ address, port: Number(diagPort) }),
            })
              .then((body) => {
                setError("");
                setMessage(body.reachable ? t("network.open", { ms: body.latency_ms ?? "" }) : t("network.closed", { error: body.error }));
                load();
              })
              .catch((reason: unknown) => setError(errorMessage(reason)));
          }}
        >
          <h2>{t("network.diagnose")}</h2>
          <Field label={t("network.privateIp")}><input value={address} onChange={(event) => setAddress(event.target.value)} placeholder="192.168.1.20" /></Field>
          <Field label={t("network.tcpPort")}><input value={diagPort} onChange={(event) => setDiagPort(event.target.value)} /></Field>
          <button className="btn primary" type="submit">{t("network.checkAddress")}</button>
        </form>
        <form
          className="card"
          onSubmit={(event) => {
            event.preventDefault();
            void confirmed("network.discover", cidr, `Discover open TCP ports in ${cidr}?`, (confirmationId) =>
              api<{ checked: number; open: { address: string; ports: number[] }[] }>("/api/v1/network/discover", {
                method: "POST",
                body: JSON.stringify({ cidr, ports: [80, 443], confirmation_id: confirmationId }),
              }),
              t("network.confirmDiscover", { cidr }),
            )
              .then((body) => {
                if (!body) return;
                setMessage(t("network.checked", { checked: body.checked, open: body.open.length }));
                load();
              })
              .catch((reason: unknown) => setError(errorMessage(reason)));
          }}
        >
          <h2>{t("network.discovery")}</h2>
          <p className="muted">{t("network.discoveryHint")}</p>
          <Field label={t("network.cidr")}><input value={cidr} onChange={(event) => setCidr(event.target.value)} placeholder="192.168.1.0/24" /></Field>
          <button className="btn" type="submit">{t("network.discover")}</button>
        </form>
      </div>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("network.devices")}</h2>
        {devices.length === 0 ? <p className="muted">{t("network.emptyDevices")}</p> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>{t("network.address")}</th><th>{t("network.ports")}</th><th>{t("network.label")}</th></tr></thead>
              <tbody>
                {devices.map((device) => (
                  <tr key={device.id}>
                    <td className="mono">{device.address}</td>
                    <td>{device.ports.join(", ")}</td>
                    <td>
                      <input
                        defaultValue={device.label}
                        onBlur={(event) => {
                          void api(`/api/v1/network/devices/${device.id}`, {
                            method: "PATCH",
                            body: JSON.stringify({ label: event.target.value }),
                          }).catch((reason: unknown) => setError(errorMessage(reason)));
                        }}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </article>
    </section>
  );
}
