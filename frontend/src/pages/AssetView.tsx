import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { usePoll, useSession } from "../session";
import { AssetStatus, ChartTip, clock, dateTime, timeAgo } from "../components/ui";

export default function AssetPage() {
  const id = Number(useParams().id);
  const { me } = useSession();
  const { data: a, error, reload } = usePoll(() => api.asset(id), 4000, [id]);
  const { data: r } = usePoll(() => api.readings(id, 400), 3000, [id]);
  const [metric, setMetric] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);

  if (error) return <div className="error">{error}</div>;
  if (!a) return <p className="muted">Loading...</p>;
  const label = (m: string) => a.metric_labels[m] ?? m;
  const points = (r?.points ?? []).map((p) => ({ t: p.ts, score: Math.max(p.score, 1e-4), value: p.values[metric] }));
  const admin = me?.role === "admin";

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setMsg(null);
    try { await fn(); setMsg(done); reload(); } catch (e) { setMsg((e as Error).message); }
  };

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <div className="row small muted"><Link to="/fleet">Fleet</Link> / {a.service}</div>
          <h1 className="mono" style={{ marginTop: 6 }}>{a.name}</h1>
          <div className="row" style={{ marginTop: 8 }}><AssetStatus status={a.status} /><span className="small muted">{a.kind} · {a.metrics.length} metrics · last reading {timeAgo(a.last_seen)}</span></div>
        </div>
      </div>

      <div className="grid g3">
        <div className="stack span2">
          <div className="card">
            <div className="card-head"><h2>Anomaly score</h2><span className="hint">Smoothed reconstruction error; an alert opens after {a.params?.min_len} readings above the threshold</span></div>
            <div style={{ height: 220 }}>
              <ResponsiveContainer>
                <LineChart data={points} margin={{ left: -10, right: 8, top: 6 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="t" tickFormatter={clock} minTickGap={60} tickLine={false} axisLine={false} />
                  <YAxis scale="log" domain={["auto", "auto"]} tickLine={false} axisLine={false} width={56} allowDataOverflow tickFormatter={(v: number) => (v >= 100 ? v.toFixed(0) : +v.toPrecision(2) + "")} />
                  <Tooltip content={<ChartTip fmt={clock} />} />
                  <ReferenceLine y={a.threshold} stroke="#f5a524" strokeDasharray="4 4" />
                  <Line dataKey="score" name="Score" stroke="#e5ecf6" dot={false} strokeWidth={1.5} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="card">
            <div className="card-head">
              <h2>Metric</h2><span className="spacer" />
              <select value={metric} onChange={(e) => setMetric(Number(e.target.value))} aria-label="Metric">
                {a.metrics.map((m, i) => <option key={m} value={i}>{label(m)}</option>)}
              </select>
            </div>
            <div style={{ height: 200 }}>
              <ResponsiveContainer>
                <LineChart data={points} margin={{ left: -10, right: 8, top: 6 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="t" tickFormatter={clock} minTickGap={60} tickLine={false} axisLine={false} />
                  <YAxis domain={["auto", "auto"]} tickLine={false} axisLine={false} width={56} />
                  <Tooltip content={<ChartTip fmt={clock} />} />
                  <Line dataKey="value" name={label(a.metrics[metric])} stroke="#5b9cf5" dot={false} strokeWidth={1.5} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
            {a.kind === "server" && <p className="tiny muted" style={{ margin: "6px 0 0" }}>Server metric names (m01 to m38) were anonymised by the dataset's authors; values are scaled to 0..1.</p>}
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head"><h2>Detector</h2></div>
            <dl className="kv">
              <dt>Method</dt><dd>{a.method === "pca" ? "Multivariate PCA" : "Per-metric band"}</dd>
              <dt>Threshold</dt><dd className="mono">{a.threshold.toPrecision(4)}</dd>
              <dt>Calibrated value</dt><dd className="mono">{a.base_threshold.toPrecision(4)}</dd>
              <dt>Baseline</dt><dd>{a.baseline_points.toLocaleString()} readings</dd>
              <dt>Calibrated</dt><dd>{a.calibrated_at ? dateTime(a.calibrated_at) : "never"}</dd>
              <dt>Smoothing</dt><dd className="mono">EMA α={a.params?.ema_alpha}</dd>
              <dt>Source</dt><dd>{a.source}</dd>
            </dl>
            {admin && (
              <div className="row wrap" style={{ marginTop: 14 }}>
                <button className="btn small" onClick={() => run(() => api.recalibrate(a.id, 500), "Recalibrated on the last 500 readings.")}>Recalibrate from recent data</button>
                {a.threshold > a.base_threshold && <button className="btn small" onClick={() => run(() => api.resetThreshold(a.id), "Threshold reset.")}>Reset threshold</button>}
              </div>
            )}
            {msg && <p className="small muted">{msg}</p>}
          </div>
          <div className="card">
            <div className="card-head"><h2>Recent alerts</h2></div>
            {!a.alerts.length && <p className="muted small">No alerts yet.</p>}
            <div className="stack" style={{ gap: 10 }}>
              {a.alerts.map((al) => (
                <div key={al.id} className="small">
                  <div className="row">
                    <span className={`badge ${al.is_open ? "st-open" : "st-resolved"}`}>{al.is_open ? "Active" : "Cleared"}</span>
                    <span className="muted">{dateTime(al.started_at)}</span><span className="spacer" />
                    {al.incident_id && <Link to={`/incidents/${al.incident_id}`}>Incident #{al.incident_id}</Link>}
                  </div>
                  <div className="tiny muted" style={{ marginTop: 3 }}>Peak {al.peak_ratio}x threshold · {al.top_metrics.slice(0, 2).map((m) => m.label).join(", ")}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
