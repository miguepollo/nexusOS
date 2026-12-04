import { useEffect, useState } from "react";
import { ErrorBanner, Field, PageHeader } from "../components/ui";
import { useConfirmed } from "../app/context";
import { useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

interface Source {
  id: string;
  title: string;
  url: string | null;
  retrieved_at: string | null;
  notes: string;
}

interface Project {
  id: string;
  title: string;
  description: string;
  questions: { id: string; text: string }[];
  sources: Source[];
}

export default function ResearchPage() {
  const { t } = useI18n();
  const confirmed = useConfirmed();
  const [projects, setProjects] = useState<{ id: string; title: string }[]>([]);
  const [current, setCurrent] = useState<Project | null>(null);
  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [sourceTitle, setSourceTitle] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [notes, setNotes] = useState("");
  const [retrieved, setRetrieved] = useState(false);
  const [error, setError] = useState("");

  const refreshList = () => {
    api<{ projects: { id: string; title: string }[] }>("/api/v1/research/projects")
      .then((body) => setProjects(body.projects))
      .catch((reason: unknown) => setError(errorMessage(reason)));
  };

  const openProject = (id: string) => {
    api<Project>(`/api/v1/research/projects/${id}`).then(setCurrent).catch((reason: unknown) => setError(errorMessage(reason)));
  };

  useEffect(() => {
    refreshList();
    const params = new URLSearchParams(window.location.search);
    const project = params.get("project");
    if (project) openProject(project);
  }, []);

  return (
    <section>
      <PageHeader
        title={t("nav.research")}
        lede={t("research.lede")}
      />
      {error ? <ErrorBanner>{error}</ErrorBanner> : null}
      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault();
          void api<{ id: string }>("/api/v1/research/projects", { method: "POST", body: JSON.stringify({ title, description: "" }) })
            .then((body) => {
              setTitle("");
              refreshList();
              openProject(body.id);
            })
            .catch((reason: unknown) => setError(errorMessage(reason)));
        }}
      >
        <Field label={t("research.new")}><input value={title} onChange={(event) => setTitle(event.target.value)} /></Field>
        <button className="btn primary" type="submit">{t("research.create")}</button>
      </form>
      <div className="grid" style={{ marginTop: 14 }}>
        <article className="card">
          <h2>{t("research.projects")}</h2>
          {projects.length === 0 ? <p className="muted">{t("research.empty")}</p> : projects.map((project) => (
            <button key={project.id} className="btn ghost" onClick={() => openProject(project.id)}>{project.title}</button>
          ))}
        </article>
        {current ? (
          <article className="card">
            <div className="spread">
              <h2>{current.title}</h2>
              <button
                className="btn small danger"
                onClick={() => {
                  void confirmed("research.project.delete", current.id, `Delete ${current.title}?`, (confirmationId) =>
                    api(`/api/v1/research/projects/${current.id}`, { method: "DELETE", body: JSON.stringify({ confirmation_id: confirmationId }) }),
                    t("research.deleteConfirm", { title: current.title }),
                  ).then(() => {
                    setCurrent(null);
                    refreshList();
                  }).catch((reason: unknown) => setError(errorMessage(reason)));
                }}
              >
                {t("research.delete")}
              </button>
            </div>
            <h3>{t("research.questions")}</h3>
            <ul>{current.questions.map((item) => <li key={item.id}>{item.text}</li>)}</ul>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void api(`/api/v1/research/projects/${current.id}/questions`, { method: "POST", body: JSON.stringify({ text: question }) })
                  .then(() => {
                    setQuestion("");
                    openProject(current.id);
                  })
                  .catch((reason: unknown) => setError(errorMessage(reason)));
              }}
            >
              <Field label={t("research.question")}><input value={question} onChange={(event) => setQuestion(event.target.value)} /></Field>
              <button className="btn small" type="submit">{t("research.addQuestion")}</button>
            </form>
            <h3>{t("research.sources")}</h3>
            {current.sources.map((source) => (
              <p key={source.id}>
                <strong>{source.title}</strong>
                <br />
                <span className="muted">{source.url || t("research.urlMissing")} · {t("research.retrieved", { when: source.retrieved_at || t("research.notRecorded") })}</span>
                <br />{source.notes}
              </p>
            ))}
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void api(`/api/v1/research/projects/${current.id}/sources`, {
                  method: "POST",
                  body: JSON.stringify({
                    title: sourceTitle,
                    url: sourceUrl || null,
                    notes,
                    mark_retrieved: retrieved,
                  }),
                }).then(() => {
                  setSourceTitle("");
                  setSourceUrl("");
                  setNotes("");
                  setRetrieved(false);
                  openProject(current.id);
                }).catch((reason: unknown) => setError(errorMessage(reason)));
              }}
            >
              <Field label={t("research.sourceTitle")}><input value={sourceTitle} onChange={(event) => setSourceTitle(event.target.value)} /></Field>
              <Field label={t("research.url")}><input value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} placeholder="https://" /></Field>
              <Field label={t("research.notes")}><textarea value={notes} onChange={(event) => setNotes(event.target.value)} /></Field>
              <label className="field"><input type="checkbox" checked={retrieved} onChange={(event) => setRetrieved(event.target.checked)} /> {t("research.retrievedNow")}</label>
              <button className="btn small" type="submit">{t("research.addSource")}</button>
            </form>
            <p><a href={`/api/v1/research/projects/${current.id}/export`}>{t("research.download")}</a></p>
          </article>
        ) : null}
      </div>
    </section>
  );
}
