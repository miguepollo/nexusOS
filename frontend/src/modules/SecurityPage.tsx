import { useEffect, useId, useState } from "react";
import { Badge, ErrorBanner, Field, PageHeader } from "../components/ui";
import { phrase, useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

const LATEST_CVE_BATCH = 10;

interface Cve {
  id: string;
  published: string | null;
  updated: string | null;
  description: string;
  severity: string | null;
  score: number | null;
  source_url: string;
  reference_url: string | null;
  provider: string;
}

interface SearchBody {
  available: boolean;
  cached: boolean;
  error: string;
  provider: string;
  results: Cve[];
}

let latestCvesRequest: Promise<SearchBody> | null = null;

function fetchLatestCves(): Promise<SearchBody> {
  if (latestCvesRequest) return latestCvesRequest;
  const request = api<SearchBody>("/api/v1/security/cves/recent").finally(() => {
    if (latestCvesRequest === request) latestCvesRequest = null;
  });
  latestCvesRequest = request;
  return request;
}

function CveRow({ item, onSave }: { item: Cve; onSave: (id: string) => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const tone = item.severity === "CRITICAL" || item.severity === "HIGH" ? "CRITICAL" : "ok";
  const severity = item.severity ? phrase(t, `security.level.${item.severity}`, item.severity) : t("security.unscored");
  return (
    <div>
      <div className="spread">
        <div className="action-row">
          <Badge status={tone}>{severity}</Badge>
          {item.score != null ? <span className="mono">{item.score}</span> : null}
          <strong>{item.id}</strong>
        </div>
        <button
          className="btn small"
          type="button"
          aria-expanded={open}
          aria-controls={open ? detailsId : undefined}
          onClick={() => setOpen((current) => !current)}
        >
          {open ? t("security.collapse") : t("security.expand")}
        </button>
      </div>
      {open ? (
        <div id={detailsId}>
          <p>{item.description}</p>
          <p className="muted">{t("security.published", { published: item.published || t("common.unknown"), updated: item.updated || t("common.unknown") })}</p>
          <p>
            <a href={item.source_url} target="_blank" rel="noreferrer">{t("security.nvdRecord")}</a>
            {item.reference_url ? <> · <a href={item.reference_url} target="_blank" rel="noreferrer">{t("security.reference")}</a></> : null}
          </p>
          <button className="btn small" type="button" onClick={() => onSave(item.id)}>
            {t("security.save")}
          </button>
        </div>
      ) : null}
    </div>
  );
}

function CveList({ items, onSave }: { items: Cve[]; onSave: (id: string) => void }) {
  return (
    <div className="stack">
      {items.map((item) => (
        <CveRow key={item.id} item={item} onSave={onSave} />
      ))}
    </div>
  );
}

export default function SecurityPage() {
  const { t } = useI18n();
  const [keyword, setKeyword] = useState("");
  const [cveId, setCveId] = useState("");
  const [severity, setSeverity] = useState("");
  const [result, setResult] = useState<SearchBody | null>(null);
  const [latest, setLatest] = useState<SearchBody | null>(null);
  const [watch, setWatch] = useState<{ cve_id: string; note: string }[]>([]);
  const [error, setError] = useState("");
  const [visibleCount, setVisibleCount] = useState(LATEST_CVE_BATCH);

  const loadWatch = () => {
    api<{ items: { cve_id: string; note: string }[] }>("/api/v1/security/watchlist")
      .then((body) => setWatch(body.items))
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  useEffect(loadWatch, []);

  useEffect(() => {
    let active = true;
    fetchLatestCves()
      .then((body) => {
        if (active) setLatest(body);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setLatest({
          available: false,
          cached: false,
          error: errorMessage(reason),
          provider: "NVD",
          results: [],
        });
      });
    return () => {
      active = false;
    };
  }, []);

  const saveToWatchlist = (cveIdToSave: string) => {
    void api("/api/v1/security/watchlist", {
      method: "POST",
      body: JSON.stringify({ cve_id: cveIdToSave, note: "" }),
    })
      .then(loadWatch)
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  return (
    <section>
      <PageHeader
        title={t("nav.security")}
        lede={t("security.lede")}
      />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault();
          const params = new URLSearchParams();
          if (keyword.trim()) params.set("keyword", keyword.trim());
          if (cveId.trim()) params.set("cve_id", cveId.trim());
          if (severity) params.set("severity", severity);
          void api<SearchBody>(`/api/v1/security/cves?${params.toString()}`)
            .then(setResult)
            .catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <div className="form-row">
          <Field label={t("security.keyword")}><input value={keyword} onChange={(event) => setKeyword(event.target.value)} /></Field>
          <Field label={t("security.cveId")}><input value={cveId} onChange={(event) => setCveId(event.target.value)} placeholder="CVE-2024-12345" /></Field>
          <Field label={t("security.severity")}>
            <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
              <option value="">{t("security.any")}</option>
              {["LOW", "MEDIUM", "HIGH", "CRITICAL"].map((item) => <option key={item} value={item}>{phrase(t, `security.level.${item}`, item)}</option>)}
            </select>
          </Field>
        </div>
        <button className="btn primary" type="submit">{t("security.search")}</button>
      </form>
      {result ? (
        <article className="card" style={{ marginTop: 14 }}>
          <h2>{result.provider}{result.cached ? t("security.cached") : ""}</h2>
          {!result.available ? <p className="muted">{result.error}</p> : null}
          {result.results.length === 0 && result.available ? <p className="muted">{t("security.noMatches")}</p> : null}
          <CveList items={result.results} onSave={saveToWatchlist} />
        </article>
      ) : null}
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("security.latest")}{latest?.cached ? t("security.cached") : ""}</h2>
        {latest === null ? <p className="muted">{t("security.loadingLatest")}</p> : null}
        {latest && !latest.available ? <p className="muted">{latest.error}</p> : null}
        {latest && latest.available && latest.results.length === 0 ? (
          <p className="muted">{t("security.nonePublished")}</p>
        ) : null}
        {latest && latest.available && latest.results.length > 0 ? (
          <p className="muted">{t("security.newestCount", { count: latest.results.length })}</p>
        ) : null}
        {latest && latest.results.length > 0 ? (
          <div className="stack">
            <CveList items={latest.results.slice(0, visibleCount)} onSave={saveToWatchlist} />
            {visibleCount < latest.results.length ? (
              <button
                className="btn"
                type="button"
                onClick={() => setVisibleCount((count) => count + LATEST_CVE_BATCH)}
              >
                {t("security.loadMore")}
              </button>
            ) : null}
          </div>
        ) : null}
      </article>
      <article className="card" style={{ marginTop: 14 }}>
        <h2>{t("security.watchlist")}</h2>
        {watch.length === 0 ? <p className="muted">{t("security.emptyWatch")}</p> : watch.map((item) => (
          <div className="spread" key={item.cve_id}>
            <span className="mono">{item.cve_id} {item.note}</span>
            <button
              className="btn small"
              type="button"
              onClick={() => {
                void api(`/api/v1/security/watchlist/${item.cve_id}`, { method: "DELETE" })
                  .then(loadWatch)
                  .catch((reason: unknown) => setError(errorMessage(reason)));
              }}
            >
              {t("security.remove")}
            </button>
          </div>
        ))}
      </article>
    </section>
  );
}
