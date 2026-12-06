import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { usePoll } from "../session";
import { AssetStatus, RatioBar, timeAgo } from "../components/ui";

export default function FleetPage() {
  const { data, error } = usePoll(api.services, 4000);
  const nav = useNavigate();
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Fleet</h1>
          <p>Every monitored asset, its detector and how close it is to alerting.</p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {data?.map((s) => (
        <div className="card" key={s.id} style={{ padding: 6 }}>
          <div className="card-head" style={{ padding: "10px 10px 0" }}><h2>{s.name}</h2><span className="hint">{s.description}</span></div>
          <table>
            <thead>
              <tr><th>Asset</th><th>Status</th><th>Detector</th><th style={{ width: 180 }}>Score vs threshold</th>
                <th className="num">Threshold</th><th>Source data</th><th className="num">Last reading</th></tr>
            </thead>
            <tbody>
              {s.assets.map((a) => {
                const ratio = a.last_score != null && a.threshold ? a.last_score / a.threshold : null;
                const tuned = a.threshold > a.base_threshold * 1.001;
                return (
                  <tr key={a.id} className="click" onClick={() => nav(`/fleet/${a.id}`)}>
                    <td className="mono">{a.name}<div className="tiny muted">{a.kind} · {a.metrics.length} metrics</div></td>
                    <td><AssetStatus status={a.status} /></td>
                    <td className="small">{a.method === "pca" ? "Multivariate (PCA)" : a.method === "zmax" ? "Per-metric band" : "Not calibrated"}</td>
                    <td><RatioBar ratio={ratio} /><div className="tiny muted" style={{ marginTop: 3 }}>{ratio == null ? "" : `${ratio.toFixed(2)}x`}</div></td>
                    <td className="num small">{a.threshold.toPrecision(3)}{tuned && <div className="tiny" style={{ color: "var(--sev2)" }}>raised by feedback</div>}</td>
                    <td className="small muted">{a.source}</td>
                    <td className="num small">{timeAgo(a.last_seen)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
