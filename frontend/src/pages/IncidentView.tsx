import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, type AlertSeries, type Incident, type Resolution, type User } from "../api";
import { usePoll, useSession } from "../session";
import { ChartTip, SevBadge, StatusBadge, clock, dateTime, mins, resolutionText, timeAgo } from "../components/ui";

const LINE_COLOURS = ["#5b9cf5", "#a78bfa", "#34d399"];

function AlertChart({ s }: { s: AlertSeries }) {
  const [view, setView] = useState<"score" | "metrics">("score");
  const data = s.points.map((p) => ({ ...p, t: p.ts, score: Math.max(Number(p.score), 1e-4) }));
  const last = data[data.length - 1]?.t;
  // Shade each alert, snapped to the nearest plotted point (charts are downsampled).
  const snap = (iso: string) => {
    const t = new Date(iso).getTime();
    let best = data[0]?.t;
    for (const p of data) { if (new Date(p.t).getTime() <= t) best = p.t; else break; }
    return best;
  };
  const active = s.spans.some((x) => x.active);
  return (
    <div className="card">
      <div className="card-head">
        <Link to={`/fleet/${s.asset_id}`}><h2 className="mono">{s.asset}</h2></Link>
        <span className="hint">{s.spans.length} alert{s.spans.length > 1 ? "s" : ""}{active ? ", one still active" : ""}</span>
        <span className="spacer" />
        <div className="tabs">
          <button className={view === "score" ? "on" : ""} onClick={() => setView("score")}>Anomaly score</button>
          <button className={view === "metrics" ? "on" : ""} onClick={() => setView("metrics")}>Top metrics</button>
        </div>
      </div>
      <div style={{ height: 220 }}>
        <ResponsiveContainer>
          <LineChart data={data} margin={{ left: -10, right: 8, top: 6 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="t" tickFormatter={clock} minTickGap={60} tickLine={false} axisLine={false} />
            <YAxis tickLine={false} axisLine={false} width={56} scale={view === "score" ? "log" : "auto"} domain={["auto", "auto"]} allowDataOverflow tickFormatter={(v: number) => (v >= 100 ? v.toFixed(0) : +v.toPrecision(2) + "")} />
            <Tooltip content={<ChartTip fmt={clock} />} />
            {data.length > 0 && s.spans.map((x, i) => (
              <ReferenceArea key={i} x1={snap(x.start)} x2={x.end ? snap(x.end) : last} fill="#f2555a" fillOpacity={0.12} ifOverflow="hidden" />
            ))}
            {view === "score" ? (
              <>
                <ReferenceLine y={s.threshold} stroke="#f5a524" strokeDasharray="4 4" label={{ value: "threshold", fill: "#f5a524", fontSize: 11, position: "insideTopLeft" }} />
                <Line dataKey="score" name="Score" stroke="#e5ecf6" dot={false} strokeWidth={1.6} isAnimationActive={false} />
              </>
            ) : s.top_metrics.map((m, i) => (
              <Line key={m.metric} dataKey={`m${i}`} name={m.label} stroke={LINE_COLOURS[i]} dot={false} strokeWidth={1.5} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="contrib" style={{ marginTop: 12 }}>
        <h3>Likely cause: metrics that moved most out of their normal pattern</h3>
        {s.top_metrics.map((m) => (
          <div className="contrib-row" key={m.metric}>
            <span className="mono">{m.label}</span>
            <div className="bar"><i style={{ width: `${Math.round(m.share * 100)}%` }} /></div>
            <span className="mono muted">{Math.round(m.share * 100)}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function IncidentPage() {
  const id = Number(useParams().id);
  const { me } = useSession();
  const { data: inc, error, setData, reload } = usePoll(() => api.incident(id), 8000, [id]);
  const { data: series } = usePoll(() => api.incidentSeries(id), 12000, [id]);
  const [users, setUsers] = useState<User[]>([]);
  const [note, setNote] = useState("");
  const [resolution, setResolution] = useState<Resolution>("real");
  const [rootCause, setRootCause] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.users().then(setUsers).catch(() => {}); }, []);

  const act = async (fn: () => Promise<Incident>) => {
    setBusy(true);
    setActionError(null);
    try { setData(await fn()); } catch (e) { setActionError((e as Error).message); reload(); } finally { setBusy(false); }
  };

  if (error) return <div className="error">{error}</div>;
  if (!inc) return <p className="muted">Loading...</p>;
  const active = inc.status !== "resolved";

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <div className="row small muted"><Link to="/incidents">Incidents</Link> / #{inc.id}</div>
          <h1 style={{ marginTop: 6 }}>{inc.title}</h1>
          <div className="row wrap" style={{ marginTop: 8 }}>
            <SevBadge sev={inc.severity} /><StatusBadge status={inc.status} />
            {inc.escalated && <span className="badge sev-1">Escalated</span>}
            <span className="small muted">{inc.service} · opened {timeAgo(inc.opened_at)} · {inc.alert_count} alert(s) on {inc.assets.length} asset(s)</span>
          </div>
        </div>
      </div>

      <div className="grid g3">
        <div className="stack span2">
          {series?.map((s) => <AlertChart key={s.asset_id} s={s} />)}
          {!series && <p className="muted">Loading charts...</p>}
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head"><h2>Response</h2></div>
            <dl className="kv">
              <dt>Assignee</dt><dd>{inc.assignee?.display_name ?? "Unassigned"}</dd>
              <dt>Opened</dt><dd>{dateTime(inc.opened_at)}</dd>
              <dt>Acknowledged</dt><dd>{inc.acknowledged_at ? `${mins(inc.minutes_to_ack)} after opening` : "Not yet"}</dd>
              <dt>Resolved</dt><dd>{inc.resolved_at ? `${mins(inc.minutes_to_resolve)} after opening` : "Not yet"}</dd>
              {inc.resolution && <><dt>Outcome</dt><dd>{resolutionText(inc.resolution)}</dd></>}
              {inc.root_cause && <><dt>Root cause</dt><dd>{inc.root_cause}</dd></>}
            </dl>
            {actionError && <div className="error" style={{ marginTop: 12 }}>{actionError}</div>}
            {active && (
              <div className="stack" style={{ marginTop: 14 }}>
                <div className="row wrap">
                  {inc.status === "open" && (
                    <button className="btn primary" disabled={busy} onClick={() => act(() => api.acknowledge(inc.id, inc.version))}>Acknowledge</button>
                  )}
                  <select value={inc.assignee?.id ?? ""} disabled={busy}
                          onChange={(e) => act(() => api.assign(inc.id, Number(e.target.value), inc.version))} aria-label="Assign to">
                    <option value="" disabled>Assign to...</option>
                    {users.map((u) => <option key={u.id} value={u.id}>{u.display_name}{u.id === me?.id ? " (me)" : ""}</option>)}
                  </select>
                </div>
                <div className="stack" style={{ gap: 8 }}>
                  <h3>Resolve</h3>
                  <div className="tabs">
                    {(["real", "false_alarm", "planned_work"] as Resolution[]).map((r) => (
                      <button key={r} className={resolution === r ? "on" : ""} onClick={() => setResolution(r)}>{resolutionText(r)}</button>
                    ))}
                  </div>
                  {resolution === "false_alarm" && <p className="tiny muted" style={{ margin: 0 }}>Marking a false alarm makes the detectors on these assets 20% less sensitive (up to 3x their calibrated threshold).</p>}
                  <textarea placeholder="Root cause and what was done (optional)" value={rootCause} onChange={(e) => setRootCause(e.target.value)} />
                  <button className="btn" disabled={busy} onClick={() => act(() => api.resolve(inc.id, resolution, rootCause, inc.version))}>Resolve incident</button>
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-head"><h2>Timeline</h2></div>
            <div className="timeline">
              {inc.events.map((e) => (
                <div key={e.id} className={`tl-item k-${e.kind}`}>
                  <span className="when">{clock(e.at)}</span><span className="pip" />
                  <span className="small">{e.message}</span>
                </div>
              ))}
            </div>
            <form className="row" style={{ marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); if (note.trim()) act(() => api.note(inc.id, note)).then(() => setNote("")); }}>
              <input style={{ flex: 1 }} placeholder="Add a note" value={note} onChange={(e) => setNote(e.target.value)} />
              <button className="btn" disabled={busy || !note.trim()}>Add</button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
