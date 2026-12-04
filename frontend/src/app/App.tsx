import { lazy, memo, Suspense, useCallback, useEffect, useMemo, useRef, useState, type LazyExoticComponent, type ReactElement } from "react";
import { NAV, type IconName } from "./nav";
import { ConfirmContext, HealthContext, RouteContext, useNavigate, type HostHealth } from "./context";
import { Icon } from "../components/ui";
import { phrase, useI18n } from "../i18n";
import { api, errorMessage } from "../services/api";

const loadDashboard = () => import("../modules/DashboardPage");
const loadHardware = () => import("../modules/HardwarePage");
const loadSystem = () => import("../modules/SystemPage");
const loadNetwork = () => import("../modules/NetworkPage");
const loadSecurity = () => import("../modules/SecurityPage");
const loadAi = () => import("../modules/AiPage");
const loadVoice = () => import("../modules/VoicePage");
const loadGame = () => import("../modules/GamePage");
const loadResearch = () => import("../modules/ResearchPage");
const loadMedia = () => import("../modules/MediaPage");
const loadSettings = () => import("../modules/SettingsPage");

const DashboardPage = lazy(loadDashboard);
const HardwarePage = lazy(loadHardware);
const SystemPage = lazy(loadSystem);
const NetworkPage = lazy(loadNetwork);
const SecurityPage = lazy(loadSecurity);
const AiPage = lazy(loadAi);
const VoicePage = lazy(loadVoice);
const GamePage = lazy(loadGame);
const ResearchPage = lazy(loadResearch);
const MediaPage = lazy(loadMedia);
const SettingsPage = lazy(loadSettings);

const PRELOAD: Record<string, () => Promise<unknown>> = {
  "/": loadDashboard,
  "/hardware": loadHardware,
  "/system": loadSystem,
  "/network": loadNetwork,
  "/security": loadSecurity,
  "/ai": loadAi,
  "/voice": loadVoice,
  "/game": loadGame,
  "/research": loadResearch,
  "/media": loadMedia,
  "/settings": loadSettings,
};

const PAGES: Record<string, LazyExoticComponent<() => ReactElement>> = {
  "/": DashboardPage,
  "/hardware": HardwarePage,
  "/system": SystemPage,
  "/network": NetworkPage,
  "/security": SecurityPage,
  "/ai": AiPage,
  "/voice": VoicePage,
  "/game": GamePage,
  "/research": ResearchPage,
  "/media": MediaPage,
  "/settings": SettingsPage,
};

const PageOutlet = memo(function PageOutlet({ path }: { path: string }) {
  const { t } = useI18n();
  const Page = PAGES[path] ?? MissingPage;
  return (
    <Suspense fallback={<p className="muted">{t("shell.loading")}</p>}>
      <Page />
    </Suspense>
  );
});

interface Note {
  id: string;
  level: string;
  title: string;
  body: string;
  link: string | null;
  read: boolean;
}

interface SearchHit {
  type: string;
  id: string;
  title: string;
  path: string;
}

export function App() {
  const { t } = useI18n();
  const [path, setPath] = useState(window.location.pathname);
  const [collapsed, setCollapsed] = useState(localStorage.getItem("nexus.sidebar") === "1");
  const [navOpen, setNavOpen] = useState(false);
  const [health, setHealth] = useState<HostHealth | null>(null);
  const [offline, setOffline] = useState(false);
  const [needsToken, setNeedsToken] = useState(false);
  const [notes, setNotes] = useState<Note[]>([]);
  const [unread, setUnread] = useState(0);
  const [notesOpen, setNotesOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [pending, setPending] = useState<{ summary: string; resolve: (value: boolean) => void } | null>(null);
  const seenNotes = useRef(new Set<string>());

  useEffect(() => {
    const sync = () => setPath(window.location.pathname);
    window.addEventListener("popstate", sync);
    window.addEventListener("nexus:navigate", sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener("nexus:navigate", sync);
    };
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    let stop = false;
    const load = async () => {
      if (document.hidden) return;
      try {
        const next = await api<HostHealth>("/health");
        if (stop) return;
        setHealth(next);
        setOffline(false);
        const body = await api<{ unread: number; notifications: Note[] }>("/api/v1/notifications?limit=12");
        if (stop) return;
        for (const note of body.notifications) seenNotes.current.add(note.id);
        setNotes(body.notifications);
        setUnread(body.unread);
        setNeedsToken(false);
      } catch (error) {
        if (stop) return;
        if (error instanceof Error && "status" in error && (error as { status: number }).status === 401) {
          setNeedsToken(true);
          setOffline(false);
          return;
        }
        setHealth(null);
        setOffline(true);
      }
    };
    const unauthorized = () => setNeedsToken(true);
    const onVisible = () => {
      if (!document.hidden) void load();
    };
    window.addEventListener("nexus:unauthorized", unauthorized);
    document.addEventListener("visibilitychange", onVisible);
    void load();
    const timer = window.setInterval(() => void load(), 15000);
    return () => {
      stop = true;
      window.clearInterval(timer);
      window.removeEventListener("nexus:unauthorized", unauthorized);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [needsToken]);

  useEffect(() => {
    if (needsToken) return undefined;
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${protocol}://${window.location.host}/ws/v1/notifications`);
    socket.onmessage = (event) => {
      let note: Note | null = null;
      try {
        const message = JSON.parse(event.data as string) as { notification?: Note };
        if (message.notification?.id) note = message.notification;
      } catch {
        note = null;
      }
      if (!note || seenNotes.current.has(note.id)) return;
      seenNotes.current.add(note.id);
      const incoming = note;
      setNotes((current) => [incoming, ...current.filter((item) => item.id !== incoming.id)].slice(0, 12));
      if (!incoming.read) setUnread((count) => count + 1);
    };
    return () => socket.close();
  }, [needsToken]);

  const navigate = useCallback((to: string) => {
    window.history.pushState(null, "", to);
    window.dispatchEvent(new Event("nexus:navigate"));
    setNavOpen(false);
    setPaletteOpen(false);
    setNotesOpen(false);
  }, []);

  const confirm = useCallback((summary: string) =>
    new Promise<boolean>((resolve) => {
      setPending({ summary, resolve });
    }), []);

  const healthValue = useMemo(() => ({ health, offline }), [health, offline]);
  const closeNotes = useCallback(() => setNotesOpen(false), []);
  const closePalette = useCallback(() => setPaletteOpen(false), []);
  const markRead = useCallback((note: Note) => {
    if (note.read) return;
    setUnread((count) => Math.max(0, count - 1));
    setNotes((current) => current.map((item) => (item.id === note.id ? { ...item, read: true } : item)));
  }, []);

  const settle = (value: boolean) => {
    pending?.resolve(value);
    setPending(null);
  };

  if (needsToken) return <TokenGate onReady={() => setNeedsToken(false)} />;

  const shellClass = ["shell", collapsed ? "collapsed" : "", navOpen ? "nav-open" : ""].filter(Boolean).join(" ");
  const current = NAV.find((item) => item.href === path);

  return (
    <HealthContext.Provider value={healthValue}>
    <RouteContext.Provider value={navigate}>
      <ConfirmContext.Provider value={confirm}>
        <a className="skip" href="#content">{t("shell.skip")}</a>
        <div className={shellClass}>
          <aside className="sidebar">
            <div className="brand">
              <div className="mark">N</div>
              <div>
                <strong>NEXUS</strong>
                <span>{t("shell.brand")}</span>
              </div>
            </div>
            <nav className="nav" aria-label={t("shell.modules")}>
              {NAV.map((item) => (
                <button
                  key={item.href}
                  className={path === item.href ? "nav-link active" : "nav-link"}
                  aria-current={path === item.href ? "page" : undefined}
                  onClick={() => navigate(item.href)}
                  onMouseEnter={() => void PRELOAD[item.href]?.()}
                  onFocus={() => void PRELOAD[item.href]?.()}
                >
                  <Icon name={item.icon as IconName} />
                  <span>{phrase(t, `nav.${item.id}`, item.label)}</span>
                </button>
              ))}
            </nav>
          </aside>
          <div className="workspace">
            <header className="topbar">
              <div className="top-actions">
                <button className="btn ghost small menu-btn" onClick={() => setNavOpen((open) => !open)}>{t("shell.menu")}</button>
                <button
                  className="btn ghost small collapse-btn"
                  onClick={() => {
                    const next = !collapsed;
                    setCollapsed(next);
                    localStorage.setItem("nexus.sidebar", next ? "1" : "0");
                  }}
                >
                  {collapsed ? t("shell.expand") : t("shell.collapse")}
                </button>
                <h1>{current ? phrase(t, `nav.${current.id}`, current.label) : "NEXUS"}</h1>
              </div>
              <div className="top-actions">
                <button className="btn ghost small" onClick={() => setPaletteOpen(true)}>
                  {t("shell.search")} <span className="kbd">Ctrl+K</span>
                </button>
                <button className="btn ghost small" data-alerts-toggle="" onClick={() => setNotesOpen((open) => !open)} aria-expanded={notesOpen}>
                  {t("shell.alerts")}{unread > 0 ? ` (${unread})` : ""}
                </button>
                <span className={`badge ${offline ? "bad" : "ok"}`}>{offline ? t("shell.backendOffline") : health ? `v${health.version}` : t("shell.connecting")}</span>
              </div>
            </header>
            <main id="content" className={path === "/voice" ? "content content--hud" : "content"}>
              {offline ? <div className="error-banner" role="alert">{t("shell.backendDown")}</div> : null}
              {health?.remote_enabled ? (
                <div className="warning-banner">{t("shell.remoteWarning")}</div>
              ) : null}
              <PageOutlet path={path} />
            </main>
          </div>
        </div>
        {notesOpen ? <Notes notes={notes} onClose={closeNotes} onRead={markRead} /> : null}
        {paletteOpen ? <Palette onClose={closePalette} /> : null}
        {pending ? (
          <div className="dialog-backdrop">
            <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-title">
              <h2 id="confirm-title">{t("shell.confirmTitle")}</h2>
              <p>{pending.summary}</p>
              <div className="top-actions">
                <button className="btn" onClick={() => settle(false)}>{t("shell.cancel")}</button>
                <button className="btn primary" onClick={() => settle(true)} autoFocus>{t("shell.confirm")}</button>
              </div>
            </div>
          </div>
        ) : null}
      </ConfirmContext.Provider>
    </RouteContext.Provider>
    </HealthContext.Provider>
  );
}

function MissingPage() {
  const { t } = useI18n();
  return <p>{t("shell.missing")}</p>;
}

function TokenGate({ onReady }: { onReady: () => void }) {
  const { t } = useI18n();
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  return (
    <main className="content">
      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault();
          if (/[;\s]/.test(token)) {
            setError(t("shell.tokenInvalid"));
            return;
          }
          document.cookie = `nexus_token=${token}; Path=/; SameSite=Strict`;
          onReady();
        }}
      >
        <h1>{t("shell.tokenTitle")}</h1>
        <p className="muted">{t("shell.tokenHelp")}</p>
        <label className="field">
          <span>{t("shell.token")}</span>
          <input type="password" value={token} onChange={(event) => setToken(event.target.value)} autoFocus />
        </label>
        {error ? <div className="error-banner">{error}</div> : null}
        <button className="btn primary" type="submit">{t("shell.continue")}</button>
      </form>
    </main>
  );
}

function Notes({ notes, onClose, onRead }: { notes: Note[]; onClose: () => void; onRead: (note: Note) => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (panelRef.current?.contains(target)) return;
      const element = target instanceof Element ? target : target.parentElement;
      if (element?.closest("[data-alerts-toggle]")) return;
      onClose();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [onClose]);
  return (
    <div className="card notes" ref={panelRef}>
      <div className="spread">
        <h2>{t("shell.notifications")}</h2>
        <button className="btn small" onClick={onClose}>{t("shell.close")}</button>
      </div>
      {notes.length === 0 ? <p className="muted">{t("shell.noNotifications")}</p> : null}
      <div className="note-list">
        {notes.map((note) => (
          <button
            key={note.id}
            onClick={() => {
              onRead(note);
              void api(`/api/v1/notifications/${note.id}/read`, { method: "POST" }).catch(() => undefined);
              if (note.link) navigate(note.link);
              onClose();
            }}
          >
            <strong>{note.title}</strong>
            <div className="muted">{note.body}</div>
          </button>
        ))}
      </div>
    </div>
  );
}

function Palette({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [error, setError] = useState("");
  const [index, setIndex] = useState(0);
  const local = useMemo(
    () => NAV.filter((item) => {
      const needle = query.trim().toLowerCase();
      const label = phrase(t, `nav.${item.id}`, item.label);
      return label.toLowerCase().includes(needle) || item.label.toLowerCase().includes(needle);
    }),
    [query, t],
  );
  useEffect(() => {
    if (query.trim().length < 2) {
      setHits([]);
      return undefined;
    }
    const timer = window.setTimeout(() => {
      api<{ results: SearchHit[] }>(`/api/v1/search?q=${encodeURIComponent(query.trim())}`)
        .then((body) => {
          setHits(body.results);
          setError("");
        })
        .catch((reason: unknown) => setError(errorMessage(reason)));
    }, 200);
    return () => window.clearTimeout(timer);
  }, [query]);
  const choices = [
    ...local.map((item) => ({ label: phrase(t, `nav.${item.id}`, item.label), path: item.href })),
    ...hits.map((hit) => ({ label: `${hit.type}: ${hit.title}`, path: hit.path })),
  ];
  return (
    <div className="palette-backdrop" onClick={onClose}>
      <div className="palette" role="dialog" aria-modal="true" aria-label={t("shell.palette")} onClick={(event) => event.stopPropagation()}>
        <input
          autoFocus
          placeholder={t("shell.palettePlaceholder")}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setIndex(0);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") onClose();
            if (event.key === "ArrowDown") setIndex((value) => Math.min(value + 1, Math.max(choices.length - 1, 0)));
            if (event.key === "ArrowUp") setIndex((value) => Math.max(value - 1, 0));
            if (event.key === "Enter" && choices[index]) navigate(choices[index].path);
          }}
        />
        {error ? <p className="error-banner">{error}</p> : null}
        <div className="stack">
          {choices.length === 0 ? <p className="muted">{t("shell.noMatches")}</p> : null}
          {choices.map((choice, choiceIndex) => (
            <button key={`${choice.path}-${choice.label}`} aria-selected={choiceIndex === index} onClick={() => navigate(choice.path)}>
              {choice.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
