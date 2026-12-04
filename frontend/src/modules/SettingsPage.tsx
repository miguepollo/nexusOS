import { useEffect, useState } from "react";
import { ErrorBanner, Field, PageHeader } from "../components/ui";
import { useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

interface Settings {
  "hardware.poll_interval_seconds": number;
  "hardware.temp_warning_c": number;
  "ai.ollama_base_url": string;
  "ai.max_concurrent_tasks": number;
  "game.max_running": number;
  "security.nvd_api_key": { configured: boolean };
}

export default function SettingsPage() {
  const { t, language, setLanguage } = useI18n();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = () => {
    api<{ settings: Settings }>("/api/v1/settings")
      .then((body) => setSettings(body.settings))
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  useEffect(load, []);

  const save = (key: string, value: unknown) => {
    void api(`/api/v1/settings/${key}`, { method: "PUT", body: JSON.stringify({ value }) })
      .then(() => {
        setMessage(t("settings.saved", { key }));
        load();
      })
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  const chooseLanguage = (next: string) => {
    if (next === "en" || next === "es") setLanguage(next);
  };

  return (
    <section>
      <PageHeader title={t("nav.settings")} lede={t("settings.lede")} />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      {message ? <p className="muted">{message}</p> : null}
      <div className="grid">
        <article className="card">
          <h2>{t("settings.language")}</h2>
          <p className="muted">{t("settings.languageHint")}</p>
          <div className="top-actions" role="group" aria-label={t("settings.language")}>
            <button type="button" className={language === "en" ? "btn primary" : "btn"} aria-pressed={language === "en"} onClick={() => chooseLanguage("en")}>English</button>
            <button type="button" className={language === "es" ? "btn primary" : "btn"} aria-pressed={language === "es"} onClick={() => chooseLanguage("es")}>Español</button>
          </div>
        </article>
        {!settings ? <p className="muted">{t("settings.loading")}</p> : null}
        {settings ? (
        <>
        <article className="card">
          <h2>{t("settings.hardware")}</h2>
          <Field label={t("settings.interval")}>
            <input
              type="number"
              defaultValue={settings["hardware.poll_interval_seconds"]}
              min={2}
              max={30}
              onBlur={(event) => save("hardware.poll_interval_seconds", Number(event.target.value))}
            />
          </Field>
          <Field label={t("settings.temp")}>
            <input
              type="number"
              defaultValue={settings["hardware.temp_warning_c"]}
              onBlur={(event) => save("hardware.temp_warning_c", Number(event.target.value))}
            />
          </Field>
        </article>
        <article className="card">
          <h2>{t("settings.ai")}</h2>
          <Field label={t("settings.ollama")}>
            <input
              defaultValue={settings["ai.ollama_base_url"]}
              onBlur={(event) => save("ai.ollama_base_url", event.target.value.trim())}
            />
          </Field>
          <Field label={t("settings.concurrent")}>
            <input
              type="number"
              min={1}
              max={2}
              defaultValue={settings["ai.max_concurrent_tasks"]}
              onBlur={(event) => save("ai.max_concurrent_tasks", Number(event.target.value))}
            />
          </Field>
        </article>
        <article className="card">
          <h2>{t("settings.security")}</h2>
          <p className="muted">{settings["security.nvd_api_key"].configured ? t("settings.nvdStored") : t("settings.nvdMissing")}</p>
          <Field label={t("settings.newKey")}>
            <input type="password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} />
          </Field>
          <div className="top-actions">
            <button className="btn" type="button" onClick={() => { save("security.nvd_api_key", apiKey); setApiKey(""); }}>{t("settings.saveKey")}</button>
            <button className="btn" type="button" onClick={() => save("security.nvd_api_key", "")}>{t("settings.clearKey")}</button>
          </div>
        </article>
        <article className="card">
          <h2>{t("settings.game")}</h2>
          <Field label={t("settings.maxServers")}>
            <input
              type="number"
              min={1}
              max={2}
              defaultValue={settings["game.max_running"]}
              onBlur={(event) => save("game.max_running", Number(event.target.value))}
            />
          </Field>
        </article>
        </>
        ) : null}
      </div>
    </section>
  );
}
