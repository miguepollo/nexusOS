import { useEffect, useState } from "react";
import { Badge, ErrorBanner, Field, PageHeader } from "../components/ui";
import { useConfirmed } from "../app/context";
import { phrase, useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

interface Provider {
  id: string;
  available: boolean;
  base_url: string;
  reason: string;
}

interface Model {
  name: string;
  size: number | null;
}

interface Profile {
  id: string;
  name: string;
  model: string;
  instructions: string;
  allowed_tools: string[];
}

interface Task {
  id: string;
  model: string;
  status: string;
  prompt: string;
  response: string;
  error: string | null;
}

function encodeModelPath(name: string): string {
  return name.split("/").map((segment) => encodeURIComponent(segment)).join("/");
}

function TrashIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M3 4.5h10" />
      <path d="M6.2 4.5V3.2c0-.4.3-.7.7-.7h2.2c.4 0 .7.3.7.7v1.3" />
      <path d="M4.2 4.5l.7 8c.05.5.5.9 1 .9h4.2c.5 0 .95-.4 1-.9l.7-8" />
    </svg>
  );
}

function modelSuggestions(models: Model[], query: string): string[] {
  const needle = query.trim().toLowerCase();
  const names: string[] = [];
  for (const item of models) {
    const name = typeof item.name === "string" ? item.name.trim() : "";
    if (!name) continue;
    if (needle && !name.toLowerCase().includes(needle)) continue;
    names.push(name);
  }
  return names;
}

function ModelField({
  value,
  models,
  onChange,
}: {
  value: string;
  models: Model[];
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const suggestions = modelSuggestions(models, value);
  const show = open && suggestions.length > 0;
  const { t } = useI18n();
  const highlighted = Math.min(active, Math.max(suggestions.length - 1, 0));

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target;
      if (target instanceof Element && target.closest(".model-field")) return;
      setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  const choose = (name: string) => {
    onChange(name);
    setOpen(false);
  };

  return (
    <div className="field model-field">
      <label htmlFor="ai-model"><span>{t("ai.model")}</span></label>
      <input
        id="ai-model"
        value={value}
        placeholder="llama3.2"
        role="combobox"
        aria-expanded={show}
        aria-controls="model-suggestions"
        aria-autocomplete="list"
        aria-activedescendant={show ? `model-option-${highlighted}` : undefined}
        autoComplete="off"
        onFocus={() => {
          setActive(0);
          setOpen(true);
        }}
        onClick={() => setOpen(true)}
        onBlur={(event) => {
          const next = event.relatedTarget;
          if (next instanceof Element && next.closest(".model-field")) return;
          setOpen(false);
        }}
        onChange={(event) => {
          onChange(event.target.value);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            setOpen(false);
            return;
          }
          if (!show) return;
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setActive((index) => (Math.min(index, suggestions.length - 1) + 1) % suggestions.length);
            return;
          }
          if (event.key === "ArrowUp") {
            event.preventDefault();
            setActive((index) => (Math.min(index, suggestions.length - 1) - 1 + suggestions.length) % suggestions.length);
            return;
          }
          if (event.key === "Enter") {
            const name = suggestions[highlighted];
            if (!name) return;
            event.preventDefault();
            choose(name);
          }
        }}
      />
      {show ? (
        <ul id="model-suggestions" className="model-suggestions" role="listbox">
          {suggestions.map((name, index) => (
            <li key={`${name}:${index}`}>
              <button
                id={`model-option-${index}`}
                type="button"
                role="option"
                aria-selected={index === highlighted}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setActive(index)}
                onClick={() => choose(name)}
              >
                {name}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export default function AiPage() {
  const { t } = useI18n();
  const confirmed = useConfirmed();
  const [provider, setProvider] = useState<Provider | null>(null);
  const [models, setModels] = useState<Model[]>([]);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [model, setModel] = useState("");
  const [prompt, setPrompt] = useState("");
  const [profileId, setProfileId] = useState("");
  const [name, setName] = useState("");
  const [instructions, setInstructions] = useState("");
  const [error, setError] = useState("");
  const [toolNote, setToolNote] = useState("");

  const load = () => {
    api<{ providers: Provider[] }>("/api/v1/ai/providers").then((body) => setProvider(body.providers[0] ?? null)).catch((reason: unknown) => setError(errorMessage(reason)));
    api<{ models: Model[] }>("/api/v1/ai/models").then((body) => setModels(body.models)).catch(() => undefined);
    api<{ profiles: Profile[] }>("/api/v1/ai/profiles")
      .then((body) => {
        setProfiles(body.profiles);
        setProfileId((current) => current || body.profiles[0]?.id || "");
      })
      .catch(() => undefined);
    api<{ tasks: Task[] }>("/api/v1/ai/tasks").then((body) => setTasks(body.tasks)).catch(() => undefined);
  };

  useEffect(load, []);

  return (
    <section>
      <PageHeader title={t("nav.ai")} lede={t("ai.lede")} />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      <article className="card">
        <h2>{t("ai.provider")}</h2>
        {provider ? (
          <p>
            <Badge status={provider.available ? "ok" : "unavailable"}>{provider.available ? t("ai.reachable") : t("ai.unavailable")}</Badge>
            {" "}{provider.base_url}
          </p>
        ) : null}
        {provider && !provider.available ? <p className="muted">{t("ai.providerHint", { reason: provider.reason })}</p> : null}
        {models.length === 0 ? <p className="muted">{t("ai.noModels")}</p> : (
          <ul className="model-list">
            {models.map((item) => (
              <li key={item.name}>
                <span className="mono">{item.name}</span>
                <button
                  className="btn icon"
                  type="button"
                  aria-label={t("ai.deleteModel", { name: item.name })}
                  onClick={() => {
                    void confirmed(
                      "ai.model.delete",
                      item.name,
                      t("ai.deleteModelConfirm", { name: item.name }),
                      (confirmationId) =>
                        api(`/api/v1/ai/models/${encodeModelPath(item.name)}`, {
                          method: "DELETE",
                          body: JSON.stringify({ confirmation_id: confirmationId }),
                        }),
                    )
                      .then((result) => {
                        if (result === null) return;
                        setError("");
                        setModel((current) => (current === item.name ? "" : current));
                        load();
                      })
                      .catch((reason: unknown) => setError(errorMessage(reason)));
                  }}
                >
                  <TrashIcon />
                </button>
              </li>
            ))}
          </ul>
        )}
      </article>
      <form
        className="card"
        style={{ marginTop: 14 }}
        onSubmit={(event) => {
          event.preventDefault();
          void api("/api/v1/ai/tasks", {
            method: "POST",
            body: JSON.stringify({ prompt, model, profile_id: profileId || null }),
          })
            .then(() => {
              setPrompt("");
              window.setTimeout(load, 400);
            })
            .catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <h2>{t("ai.task")}</h2>
        <div className="form-row">
          <ModelField value={model} models={models} onChange={setModel} />
          <Field label={t("ai.profile")}>
            <select value={profileId} onChange={(event) => setProfileId(event.target.value)}>
              {profiles.map((profile) => <option key={profile.id} value={profile.id}>{profile.name}</option>)}
            </select>
          </Field>
        </div>
        <Field label={t("ai.prompt")}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} /></Field>
        <button className="btn primary" type="submit">{t("ai.run")}</button>
        {toolNote ? <p className="muted">{toolNote}</p> : null}
        <div className="action-row">
          <button
            className="btn"
            type="button"
            onClick={() => {
              if (!profileId) return;
              void api<{ result: { utc: string } }>("/api/v1/ai/tools/run", {
                method: "POST",
                body: JSON.stringify({ profile_id: profileId, name: "clock.now" }),
              })
                .then((body) => setToolNote(t("ai.clockResult", { utc: body.result.utc })))
                .catch((reason: unknown) => setError(errorMessage(reason)));
            }}
          >
            {t("ai.clock")}
          </button>
          <span className="muted">{t("ai.clockHint")}</span>
        </div>
      </form>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("ai.tasks")}</h2>
        {tasks.length === 0 ? <p className="muted">{t("ai.noTasks")}</p> : tasks.map((task) => (
          <div key={task.id} style={{ marginBottom: 12 }}>
            <Badge status={task.status}>{phrase(t, `status.${task.status}`, task.status)}</Badge> <span className="mono">{task.model}</span>
            <p>{task.prompt}</p>
            {task.response ? <pre>{task.response}</pre> : null}
            {task.error ? <p className="muted">{task.error}</p> : null}
            {task.status === "running" || task.status === "queued" ? (
              <button className="btn small" onClick={() => void api(`/api/v1/ai/tasks/${task.id}/cancel`, { method: "POST" }).then(load)}>{t("ai.cancel")}</button>
            ) : null}
          </div>
        ))}
      </article>
      <form
        className="card"
        style={{ marginTop: 14 }}
        onSubmit={(event) => {
          event.preventDefault();
          void api("/api/v1/ai/profiles", {
            method: "POST",
            body: JSON.stringify({
              name,
              instructions,
              model: "",
              allowed_tools: ["clock.now", "hardware.summary", "system.overview", "notifications.unread"],
            }),
          }).then(() => {
            setName("");
            setInstructions("");
            load();
          }).catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <h2>{t("ai.profiles")}</h2>
        <ul>{profiles.map((profile) => (
          <li key={profile.id}>
            {profile.name} · {t("ai.tools", { list: profile.allowed_tools.join(", ") || t("ai.toolsNone") })}
            <button
              className="btn small"
              type="button"
              onClick={() => {
                void confirmed(
                  "ai.profile.delete",
                  profile.id,
                  `Delete profile ${profile.name}?`,
                  (confirmationId) =>
                    api(`/api/v1/ai/profiles/${profile.id}`, { method: "DELETE", body: JSON.stringify({ confirmation_id: confirmationId }) }),
                  t("ai.deleteConfirm", { name: profile.name }),
                ).then(() => load()).catch((reason: unknown) => setError(errorMessage(reason)));
              }}
            >
              {t("ai.delete")}
            </button>
          </li>
        ))}</ul>
        <Field label={t("ai.name")}><input value={name} onChange={(event) => setName(event.target.value)} /></Field>
        <Field label={t("ai.instructions")}><textarea value={instructions} onChange={(event) => setInstructions(event.target.value)} /></Field>
        <button className="btn" type="submit">{t("ai.create")}</button>
      </form>
    </section>
  );
}
