import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { usePoll } from "../session";
import { SevBadge, StatusBadge, mins, resolutionText, timeAgo } from "../components/ui";

const TABS = [["active", "Active"], ["open", "Unacknowledged"], ["resolved", "Resolved"], ["", "All"]] as const;

export default function IncidentsPage() {
  const [tab, setTab] = useState<string>("active");
  const { data, error } = usePoll(() => api.incidents(tab || undefined), 8000, [tab]);
  const nav = useNavigate();
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Incidents</h1>
          <p>Active incidents are ordered by severity, then age, so the most urgent work is on top.</p>
        </div>
      </div>
      <div className="tabs" role="tablist">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      <div className="card" style={{ padding: 6 }}>
        {data && !data.length && <p className="muted" style={{ padding: 12 }}>No incidents here.</p>}
        {!!data?.length && (
          <table>
            <thead>
              <tr><th>#</th><th>Severity</th><th>Incident</th><th>Status</th><th>Assignee</th>
                <th className="num">Alerts</th><th className="num">To ack</th><th className="num">To resolve</th><th className="num">Opened</th></tr>
            </thead>
            <tbody>
              {data.map((i) => (
                <tr key={i.id} className="click" onClick={() => nav(`/incidents/${i.id}`)}>
                  <td className="mono muted">{i.id}</td>
                  <td><SevBadge sev={i.severity} /></td>
                  <td>
                    <div>{i.title}</div>
                    <div className="tiny muted">{i.service} · {i.assets.join(", ")}</div>
                  </td>
                  <td>
                    <StatusBadge status={i.status} />
                    {i.escalated && i.status !== "resolved" && <span className="badge sev-1" style={{ marginLeft: 6 }}>Escalated</span>}
                    {i.resolution && <div className="tiny muted" style={{ marginTop: 3 }}>{resolutionText(i.resolution)}</div>}
                  </td>
                  <td className="small">{i.assignee?.display_name ?? "Unassigned"}</td>
                  <td className="num">{i.active_alerts > 0 ? <span style={{ color: "var(--sev1)" }}>{i.active_alerts} live</span> : i.alert_count}</td>
                  <td className="num small">{mins(i.minutes_to_ack)}</td>
                  <td className="num small">{mins(i.minutes_to_resolve)}</td>
                  <td className="num small">{timeAgo(i.opened_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
