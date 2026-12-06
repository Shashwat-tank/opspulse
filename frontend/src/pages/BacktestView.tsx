import { Link, useParams } from "react-router-dom";
import { api, type Comparison } from "../api";
import { usePoll } from "../session";

const LABELS = {
  event_recall: { name: "Incidents caught (event recall)", fmt: (v: number) => `${(v * 100).toFixed(1)}%`, better: 1 },
  alert_precision: { name: "Alerts that were real (precision)", fmt: (v: number) => `${(v * 100).toFixed(1)}%`, better: 1 },
  alerts_per_day: { name: "Alerts per asset per day", fmt: (v: number) => v.toFixed(2), better: -1 },
} as const;

function CiBar({ c, better }: { c: Comparison; better: number }) {
  const span = Math.max(Math.abs(c.ci_low), Math.abs(c.ci_high), Math.abs(c.diff), 1e-9) * 1.15;
  const x = (v: number) => `${50 + (v / span) * 50}%`;
  const good = c.significant && Math.sign(c.diff) === better;
  const colour = !c.significant ? "var(--muted)" : good ? "var(--ok)" : "var(--sev1)";
  return (
    <div className="ci" title={`B - A: ${c.diff} (95% CI ${c.ci_low} to ${c.ci_high})`}>
      <div className="zero" style={{ left: "50%" }} />
      <div className="range" style={{ left: x(c.ci_low), width: `calc(${x(c.ci_high)} - ${x(c.ci_low)})`, background: colour, opacity: 0.55 }} />
      <div className="pt" style={{ left: `calc(${x(c.diff)} - 1px)` }} />
    </div>
  );
}

export default function BacktestPage() {
  const id = Number(useParams().id);
  const { data: bt, error } = usePoll(() => api.backtest(id), 2500, [id]);
  if (error) return <div className="error">{error}</div>;
  if (!bt) return <p className="muted">Loading...</p>;
  const r = bt.results;
  const desc = (c: object) => Object.keys(c).length ? Object.entries(c).map(([k, v]) => `${k}=${v}`).join(", ") : "current production settings";

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <div className="row small muted"><Link to="/backtests">Backtests</Link> / #{bt.id}</div>
          <h1 style={{ marginTop: 6 }}>{bt.name}</h1>
          <p>{bt.kind === "server" ? "Servers" : "Pumps"} · A: {desc(bt.config_a)} · B: {desc(bt.config_b)}</p>
        </div>
      </div>
      {bt.status === "running" && <div className="notice"><span className="live-dot" /> &nbsp;Replaying every held-out asset through both configurations. This takes about 20 seconds.</div>}
      {bt.status === "failed" && <div className="error">{bt.error}</div>}
      {r && (
        <>
          <div className="card" style={{ borderColor: "#2b3f5e" }}>
            <h3>Verdict</h3>
            <p style={{ margin: "6px 0 0", fontSize: 16 }}>{r.verdict}</p>
            <p className="tiny muted" style={{ margin: "6px 0 0" }}>{r.assets_compared} assets from the {r.split} split, each scored under A and B. Intervals are paired bootstrap 95% CIs over assets (2,000 resamples).</p>
          </div>
          <div className="card">
            <table>
              <thead><tr><th>Metric</th><th className="num">A</th><th className="num">B</th><th className="num">B - A</th><th style={{ width: "34%" }}>95% CI of the difference</th><th></th></tr></thead>
              <tbody>
                {(Object.keys(LABELS) as (keyof typeof LABELS)[]).map((k) => {
                  const c = r.comparison[k];
                  const L = LABELS[k];
                  return (
                    <tr key={k}>
                      <td>{L.name}</td>
                      <td className="num">{L.fmt(c.a)}</td>
                      <td className="num">{L.fmt(c.b)}</td>
                      <td className="num">{c.diff > 0 ? "+" : ""}{k === "alerts_per_day" ? c.diff.toFixed(2) : `${(c.diff * 100).toFixed(1)} pts`}</td>
                      <td><CiBar c={c} better={L.better} /><div className="tiny muted mono" style={{ marginTop: 3 }}>[{k === "alerts_per_day" ? c.ci_low.toFixed(2) : (c.ci_low * 100).toFixed(1)}, {k === "alerts_per_day" ? c.ci_high.toFixed(2) : (c.ci_high * 100).toFixed(1)}]</div></td>
                      <td>{c.significant ? <span className="badge st-ok">significant</span> : <span className="badge st-learning">not significant</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="card" style={{ padding: 6 }}>
            <div className="card-head" style={{ padding: "10px 10px 0" }}><h2>Per asset</h2></div>
            <table>
              <thead><tr><th>Asset</th><th className="num">Labelled anomalies</th><th className="num">Caught by A</th><th className="num">Caught by B</th><th className="num">Alerts A</th><th className="num">Alerts B</th></tr></thead>
              <tbody>
                {r.per_asset.map((p) => (
                  <tr key={p.asset}>
                    <td className="mono small">{p.asset}</td>
                    <td className="num">{p.a.anomalies}</td>
                    <td className="num">{p.a.detected}</td>
                    <td className="num" style={{ color: p.b.detected > p.a.detected ? "var(--ok)" : p.b.detected < p.a.detected ? "var(--sev1)" : undefined }}>{p.b.detected}</td>
                    <td className="num">{p.a.alerts}</td>
                    <td className="num" style={{ color: p.b.alerts < p.a.alerts ? "var(--ok)" : p.b.alerts > p.a.alerts ? "var(--sev2)" : undefined }}>{p.b.alerts}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
