import { Link, useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { usePoll } from "../session";
import { ChartTip, RatioBar, SevBadge, Stat, StatusBadge, mins, pct, shortClock, timeAgo } from "../components/ui";

export default function OverviewPage() {
  const { data: o, error } = usePoll(api.overview, 8000);
  const { data: active } = usePoll(() => api.incidents("active"), 8000);
  const nav = useNavigate();
  if (error) return <div className="error">{error}</div>;
  if (!o) return <p className="muted">Loading...</p>;
  const hours = o.alerts_per_hour.map((h, i) => ({ hour: h.hour, alerts: h.count, incidents: o.incidents_per_hour[i]?.count ?? 0 }));

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Overview</h1>
          <p><span className="live-dot" /> &nbsp;Live · {o.readings_last_minute.toLocaleString()} readings in the last minute</p>
        </div>
      </div>

      <div className="grid g4">
        <Stat label="Active incidents" value={o.active_incidents}
              tone={o.by_severity["1"] ? "var(--sev1)" : o.active_incidents ? "var(--sev2)" : "var(--ok)"}
              sub={<>{o.by_severity["1"]} SEV1 · {o.by_severity["2"]} SEV2 · {o.by_severity["3"]} SEV3 · {o.unacknowledged} unacknowledged</>} />
        <Stat label="Median time to acknowledge (7d)" value={mins(o.week.mtta_minutes)} sub={`${o.week.incidents} incidents opened`} />
        <Stat label="Median time to resolve (7d)" value={mins(o.week.mttr_minutes)} sub={`${o.week.resolved} resolved`} />
        <Stat label="False alarm rate (7d)" value={pct(o.week.false_alarm_rate)} sub="Share of resolved incidents marked as noise" />
      </div>

      <div className="grid g3">
        <div className="card span2">
          <div className="card-head"><h2>Active incidents</h2><span className="spacer" /><Link to="/incidents" className="small muted">All incidents</Link></div>
          {!active?.length ? <p className="muted">Nothing active. All monitored assets are within their normal range.</p> : (
            <table>
              <thead><tr><th>Severity</th><th>Incident</th><th>Status</th><th>Assignee</th><th className="num">Opened</th></tr></thead>
              <tbody>
                {active.slice(0, 8).map((i) => (
                  <tr key={i.id} className="click" onClick={() => nav(`/incidents/${i.id}`)}>
                    <td><SevBadge sev={i.severity} /></td>
                    <td><div>{i.title}</div><div className="tiny muted">{i.service} · {i.assets.join(", ")}</div></td>
                    <td><StatusBadge status={i.status} />{i.escalated && <span className="badge sev-1" style={{ marginLeft: 6 }}>Escalated</span>}</td>
                    <td className="small">{i.assignee?.display_name ?? "Unassigned"}</td>
                    <td className="num small">{timeAgo(i.opened_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="card">
          <div className="card-head"><h2>Alerts and incidents, last 24 h</h2></div>
          <div style={{ height: 230 }}>
            <ResponsiveContainer>
              <BarChart data={hours} margin={{ left: -24, right: 4, top: 6 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="hour" tickFormatter={shortClock} interval={5} tickLine={false} axisLine={false} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} />
                <Tooltip content={<ChartTip fmt={shortClock} />} cursor={{ fill: "rgba(255,255,255,.04)" }} />
                <Bar dataKey="alerts" name="Alerts" fill="#f5a524" radius={[3, 3, 0, 0]} />
                <Bar dataKey="incidents" name="Incidents" fill="#f2555a" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="tiny muted" style={{ margin: "6px 0 0" }}>Related alerts in one service are grouped into one incident, so people get paged less often than alerts fire.</p>
        </div>
      </div>

      <div>
        <div className="card-head"><h2>Services</h2><span className="hint">{o.assets_anomalous} asset(s) anomalous right now</span></div>
        <div className="svc-grid">
          {o.services.map((s) => (
            <div className="card" key={s.id}>
              <div className="card-head">
                <span className="dot" style={{ background: s.active_incidents ? "var(--sev1)" : "var(--ok)" }} />
                <h2>{s.name}</h2><span className="spacer" />
                <span className="tiny muted">{s.active_incidents ? `${s.active_incidents} active` : "Healthy"}</span>
              </div>
              <div className="tiles">
                {s.assets.map((a) => (
                  <Link key={a.id} to={`/fleet/${a.id}`} className={`tile ${a.status}`} title={a.score_ratio == null ? "" : `Score at ${a.score_ratio}x threshold`}>
                    <span className="nm">{a.name}</span>
                    <RatioBar ratio={a.score_ratio} />
                  </Link>
                ))}
              </div>
              <p className="tiny muted" style={{ margin: "10px 0 0" }}>{s.description}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
