import { useEffect, useState } from "react";
import { Badge, ErrorBanner, Field, PageHeader } from "../components/ui";
import { phrase, useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

interface Item {
  id: string;
  kind: string;
  title: string;
  status: string;
  planned_on: string | null;
  tags: string[];
  script: string;
}

interface Compare {
  metrics: Record<string, { missing_count: number; sum_of_recorded: number | null; points: { date: string; value: number | null }[] }>;
}

const STATUSES = ["backlog", "scripting", "ready", "recording", "editing", "published"];

export default function MediaPage() {
  const { t } = useI18n();
  const [items, setItems] = useState<Item[]>([]);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("idea");
  const [status, setStatus] = useState("backlog");
  const [planned, setPlanned] = useState("");
  const [month, setMonth] = useState(new Date().toISOString().slice(0, 7));
  const [calendar, setCalendar] = useState<Item[]>([]);
  const [csvText, setCsvText] = useState("video_id,metric_date,views,likes,comments,watch_minutes\n");
  const [videoId, setVideoId] = useState("");
  const [compare, setCompare] = useState<Compare | null>(null);
  const [error, setError] = useState("");

  const load = () => {
    api<{ items: Item[] }>("/api/v1/media/items").then((body) => setItems(body.items)).catch((reason: unknown) => setError(errorMessage(reason)));
    api<{ items: Item[] }>(`/api/v1/media/calendar?month=${month}`).then((body) => setCalendar(body.items)).catch(() => undefined);
  };

  useEffect(load, [month]);

  return (
    <section>
      <PageHeader
        title={t("nav.media")}
        lede={t("media.lede")}
      />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault();
          void api("/api/v1/media/items", {
            method: "POST",
            body: JSON.stringify({ title, kind, status, planned_on: planned || null, tags: [], script: "", notes: "" }),
          }).then(() => {
            setTitle("");
            load();
          }).catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <div className="form-row">
          <Field label={t("media.titleField")}><input value={title} onChange={(event) => setTitle(event.target.value)} /></Field>
          <Field label={t("media.kind")}>
            <select value={kind} onChange={(event) => setKind(event.target.value)}>
              <option value="idea">{t("media.kind.idea")}</option>
              <option value="video">{t("media.kind.video")}</option>
            </select>
          </Field>
          <Field label={t("media.where")}>
            <select value={status} onChange={(event) => setStatus(event.target.value)}>
              {STATUSES.map((item) => <option key={item} value={item}>{phrase(t, `media.status.${item}`, item)}</option>)}
            </select>
          </Field>
          <Field label={t("media.planned")}><input type="date" value={planned} onChange={(event) => setPlanned(event.target.value)} /></Field>
        </div>
        <button className="btn primary" type="submit">{t("media.save")}</button>
      </form>
      <div className="grid" style={{ marginTop: 14 }}>
        <article className="card">
          <h2>{t("media.backlog")}</h2>
          <p className="muted">{t("media.backlogHint")}</p>
          {items.length === 0 ? <p className="muted">{t("media.empty")}</p> : items.map((item) => (
            <p key={item.id}><Badge>{phrase(t, `media.kindLabel.${item.kind}`, item.kind)}</Badge> <Badge>{phrase(t, `media.status.${item.status}`, item.status)}</Badge> {item.title}</p>
          ))}
        </article>
        <article className="card">
          <h2>{t("media.calendar")}</h2>
          <p className="muted">{t("media.calendarHint")}</p>
          <Field label={t("media.month")}><input value={month} onChange={(event) => setMonth(event.target.value)} placeholder="2026-11" /></Field>
          {calendar.length === 0 ? <p className="muted">{t("media.calendarEmpty")}</p> : calendar.map((item) => (
            <p key={item.id}>{item.planned_on}: {item.title}</p>
          ))}
        </article>
      </div>
      <form
        className="card"
        style={{ marginTop: 14 }}
        onSubmit={(event) => {
          event.preventDefault();
          void api("/api/v1/media/metrics/import", { method: "POST", body: JSON.stringify({ filename: "manual.csv", csv_text: csvText }) })
            .then(() => setError(""))
            .catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <h2>{t("media.metrics")}</h2>
        <p className="muted">{t("media.metricsHint")}</p>
        <textarea value={csvText} onChange={(event) => setCsvText(event.target.value)} />
        <button className="btn" type="submit">{t("media.import")}</button>
      </form>
      <form
        className="card"
        style={{ marginTop: 14 }}
        onSubmit={(event) => {
          event.preventDefault();
          void api<Compare>(`/api/v1/media/metrics/compare?video_id=${encodeURIComponent(videoId)}`)
            .then(setCompare)
            .catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <h2>{t("media.lookup")}</h2>
        <p className="muted">{t("media.lookupHint")}</p>
        <Field label={t("media.videoId")}><input value={videoId} onChange={(event) => setVideoId(event.target.value)} /></Field>
        <button className="btn" type="submit">{t("media.showTotals")}</button>
        {compare ? (
          <div className="grid">
            {Object.entries(compare.metrics).map(([name, series]) => (
              <div key={name}>
                <strong>{phrase(t, `media.metric.${name}`, name)}</strong>
                <p className="muted">{t("media.totals", { total: series.sum_of_recorded ?? t("media.noneYet"), missing: series.missing_count })}</p>
              </div>
            ))}
          </div>
        ) : null}
      </form>
    </section>
  );
}
