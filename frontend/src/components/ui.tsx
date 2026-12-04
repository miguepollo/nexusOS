import type { ReactNode } from "react";
import type { IconName } from "../app/nav";
import { useI18n } from "../i18n";

export function Icon({ name }: { name: IconName }) {
  const common = {
    width: 16,
    height: 16,
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.4,
    "aria-hidden": true,
  } as const;
  switch (name) {
    case "grid":
      return <svg {...common}><path d="M2 2h5v5H2zM9 2h5v5H9zM2 9h5v5H2zM9 9h5v5H9z" /></svg>;
    case "cpu":
      return <svg {...common}><rect x="4" y="4" width="8" height="8" /><path d="M6 1.5v2M10 1.5v2M6 12.5v2M10 12.5v2M1.5 6h2M1.5 10h2M12.5 6h2M12.5 10h2" /></svg>;
    case "terminal":
      return <svg {...common}><rect x="2" y="3" width="12" height="10" /><path d="M4 6l2 2-2 2M8 10h4" /></svg>;
    case "network":
      return <svg {...common}><circle cx="3" cy="8" r="1.4" /><circle cx="13" cy="4" r="1.4" /><circle cx="13" cy="12" r="1.4" /><path d="M4.4 8H8m0 0 3.4-3.2M8 8l3.4 3.2" /></svg>;
    case "shield":
      return <svg {...common}><path d="M8 1.8 13 4v4.2c0 3-2 4.8-5 6-3-1.2-5-3-5-6V4z" /></svg>;
    case "spark":
      return <svg {...common}><path d="M8 1.5 9.2 6.2 14 8 9.2 9.8 8 14.5 6.8 9.8 2 8l4.8-1.8z" /></svg>;
    case "mic":
      return (
        <svg {...common}>
          <rect x="6" y="1.5" width="4" height="8" rx="2" />
          <path d="M3.5 7.5a4.5 4.5 0 0 0 9 0M8 12v2.5M5.5 14.5h5" />
        </svg>
      );
    case "gamepad":
      return (
        <svg {...common}>
          <path d="M2.2 6.2C2.2 5 3.3 4.2 4.8 4.2h6.4c1.5 0 2.6.8 2.6 2v2c0 1-.6 1.8-1.6 2.2v2.2h-2.4v-1.8H6.2v1.8H3.8v-2.2C2.8 10 2.2 9.2 2.2 8.2z" />
          <path d="M4.4 7.6h2M5.4 6.6v2" />
          <circle cx="9.7" cy="6.8" r=".7" fill="currentColor" stroke="none" />
          <circle cx="11.4" cy="8.3" r=".7" fill="currentColor" stroke="none" />
        </svg>
      );
    case "book":
      return <svg {...common}><path d="M3 2.5h4.2A2.8 2.8 0 0 1 10 5.2V13a2.2 2.2 0 0 0-2.2-1.6H3zM13 2.5H8.8A2.8 2.8 0 0 0 6 5.2V13a2.2 2.2 0 0 1 2.2-1.6H13z" /></svg>;
    case "clapper":
      return <svg {...common}><rect x="2" y="5" width="12" height="8" /><path d="M2.5 5 5 2.5M6 5l2.5-2.5M9.5 5 12 2.5" /></svg>;
    case "sliders":
      return <svg {...common}><path d="M2 4h12M2 8h12M2 12h12M5 4v0M10 8v0M7 12v0" /><circle cx="5" cy="4" r="1.3" fill="currentColor" /><circle cx="10" cy="8" r="1.3" fill="currentColor" /><circle cx="7" cy="12" r="1.3" fill="currentColor" /></svg>;
    default: {
      const exhaustive: never = name;
      return exhaustive;
    }
  }
}

export function PageHeader({ title, lede, children }: { title: string; lede?: string; children?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {lede ? <p>{lede}</p> : null}
      </div>
      {children}
    </header>
  );
}

export function Badge({ status, children }: { status?: string; children: ReactNode }) {
  const tone = status === "ok" || status === "completed" || status === "reachable"
    ? "ok"
    : status === "degraded" || status === "WARNING" || status === "running"
      ? "warn"
      : status === "unavailable" || status === "failed" || status === "CRITICAL"
        ? "bad"
        : "";
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function Meter({ value }: { value: number | null | undefined }) {
  const { t } = useI18n();
  if (value == null) return <span className="muted">{t("common.unavailable")}</span>;
  const width = Math.max(0, Math.min(100, value));
  return (
    <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(width)}>
      <span style={{ width: `${width}%` }} />
    </div>
  );
}

export function Sparkline({ values }: { values: number[] }) {
  const { t } = useI18n();
  if (values.length < 2) return <span className="muted">{t("common.collecting")}</span>;
  const max = Math.max(...values, 1);
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 140;
      const y = 34 - (value / max) * 32;
      return `${x},${y}`;
    })
    .join(" ");
  return (
    <svg className="spark" viewBox="0 0 140 36" preserveAspectRatio="none" role="img" aria-label={t("common.recentSamples")}>
      <polyline points={points} />
    </svg>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function ErrorBanner({ children }: { children: ReactNode }) {
  return <div className="error-banner" role="alert">{children}</div>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}
