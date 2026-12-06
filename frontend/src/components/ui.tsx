import type { ReactNode } from "react";
import type { IncidentStatus, Resolution } from "../api";

export const parseTs = (iso: string) => new Date(iso.endsWith("Z") ? iso : iso + "Z");

export function timeAgo(iso: string | null) {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - parseTs(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export const clock = (iso: string) => parseTs(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
export const shortClock = (iso: string) => parseTs(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
export const dateTime = (iso: string) => parseTs(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
export const pct = (v: number | null | undefined, d = 0) => (v == null ? "n/a" : `${(v * 100).toFixed(d)}%`);
export const mins = (v: number | null | undefined) => (v == null ? "n/a" : v < 60 ? `${v.toFixed(1)} min` : `${(v / 60).toFixed(1)} h`);

export function SevBadge({ sev }: { sev: number }) {
  return <span className={`badge sev-${sev}`}>SEV{sev}</span>;
}

const STATUS_TEXT: Record<IncidentStatus, string> = { open: "Open", acknowledged: "Acknowledged", resolved: "Resolved" };
export function StatusBadge({ status }: { status: IncidentStatus }) {
  return <span className={`badge st-${status}`}>{STATUS_TEXT[status]}</span>;
}

const RES_TEXT: Record<Resolution, string> = { real: "Real issue", false_alarm: "False alarm", planned_work: "Planned work" };
export const resolutionText = (r: Resolution | null) => (r ? RES_TEXT[r] : "");

export function AssetStatus({ status }: { status: string }) {
  const text = status === "ok" ? "Normal" : status === "anomalous" ? "Anomalous" : "Learning";
  return <span className={`badge st-${status}`}><span className="dot" style={{ background: "currentColor" }} />{text}</span>;
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className="card stat">
      <span className="label">{label}</span>
      <span className="value" style={tone ? { color: tone } : undefined}>{value}</span>
      {sub && <span className="sub">{sub}</span>}
    </div>
  );
}

/** Score relative to the alert threshold: green below 70%, amber to 100%, red above. */
export function ratioColour(r: number | null) {
  if (r == null) return "var(--muted)";
  return r >= 1 ? "var(--sev1)" : r >= 0.7 ? "var(--sev2)" : "var(--ok)";
}

export function RatioBar({ ratio }: { ratio: number | null }) {
  const w = ratio == null ? 0 : Math.min(1, ratio / 1.5) * 100;
  return <div className="bar" title={ratio == null ? "" : `${ratio.toFixed(2)}x threshold`}><i style={{ width: `${w}%`, background: ratioColour(ratio) }} /></div>;
}

export function Logo() {
  return (
    <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="7" fill="#132036" />
      <path d="M4 17h6l3-8 5 15 3-7h7" fill="none" stroke="#34d399" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ChartTip({ active, payload, label, fmt }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string; fmt?: (l: string) => string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tip">
      <div className="muted">{fmt && label ? fmt(label) : label}</div>
      {payload.map((p) => (
        <div key={p.name} style={{ color: p.color }}>{p.name}: <span className="mono">{typeof p.value === "number" ? +p.value.toFixed(3) : p.value}</span></div>
      ))}
    </div>
  );
}
