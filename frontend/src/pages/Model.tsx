import { api, type Summary } from "../api";
import { usePoll } from "../session";
import { pct } from "../components/ui";

function Row({ name, s, note }: { name: string; s: Summary; note?: string }) {
  return (
    <tr>
      <td>{name}{note && <div className="tiny muted">{note}</div>}</td>
      <td className="num">{pct(s.event_recall)}</td>
      <td className="num">{pct(s.alert_precision)}</td>
      <td className="num">{s.point_f1.toFixed(2)}</td>
      <td className="num">{s.alerts}</td>
      <td className="num">{s.median_delay ?? "n/a"}</td>
    </tr>
  );
}

export default function ModelPage() {
  const { data: m, error } = usePoll(api.model, 60000);
  if (error) return <div className="error">{error}</div>;
  if (!m) return <p className="muted">Loading...</p>;
  const kinds: ("server" | "pump")[] = ["server", "pump"];
  const unit = { server: "minutes", pump: "seconds" };
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Model report</h1>
          <p>How the detectors perform on data that played no part in tuning them. Settings were chosen on the dev split only.</p>
        </div>
      </div>
      <div className="grid g4">
        <div className="card stat"><span className="label">Server incidents caught</span><span className="value">{pct(m.eval.server.event_recall)}</span><span className="sub">vs {pct(m.static_baseline.server.event_recall)} for a static {m.static_baseline.server.k_sigma}-sigma rule</span></div>
        <div className="card stat"><span className="label">Pump alerts that were real</span><span className="value">{pct(m.eval.pump.alert_precision)}</span><span className="sub">{pct(m.eval.pump.event_recall)} of pump faults caught</span></div>
        <div className="card stat"><span className="label">Likely-cause hit rate</span><span className="value">{pct(m.cause_hit_rate)}</span><span className="sub">of {m.cause_labels} labelled causal server metrics ranked in the top k</span></div>
        <div className="card stat"><span className="label">Server alerts with feedback</span><span className="value">{m.eval_with_feedback.server.alerts}</span><span className="sub">down from {m.eval.server.alerts}; precision {pct(m.eval.server.alert_precision)} to {pct(m.eval_with_feedback.server.alert_precision)}</span></div>
      </div>
      {kinds.map((k) => (
        <div className="card" key={k}>
          <div className="card-head"><h2>{k === "server" ? "Servers: SMD, 20 held-out machines" : "Pumps: SKAB, 18 held-out test-rig runs"}</h2>
            <span className="hint">method {m.params[k].method}, threshold = q{m.params[k].quantile} of baseline x{m.params[k].multiplier}, {m.params[k].min_len} readings to alert</span></div>
          <table>
            <thead><tr><th>Detector</th><th className="num">Event recall</th><th className="num">Alert precision</th><th className="num">Point F1</th><th className="num">Alerts</th><th className="num">Median delay ({unit[k]})</th></tr></thead>
            <tbody>
              <Row name="OpsPulse detector" s={m.eval[k]} note={k === "server" ? "Multivariate PCA on window features" : `Chosen by dev backtest: ${m.params[k].method}`} />
              <Row name="With false-alarm feedback" s={m.eval_with_feedback[k]} note="Each false alarm raises that asset's threshold 20%, max 3x" />
              <Row name={`Static ${m.static_baseline[k].k_sigma}-sigma per metric`} s={m.static_baseline[k]} note="Common baseline: alert when any metric leaves its band" />
            </tbody>
          </table>
        </div>
      ))}
      <div className="card">
        <h2>How to read this</h2>
        <ul className="small" style={{ color: "var(--ink-2)", margin: "10px 0 0", paddingLeft: 18, display: "grid", gap: 6 }}>
          <li><b>Event recall</b>: share of labelled anomalies that raised at least one alert. <b>Alert precision</b>: share of alerts that overlapped a real anomaly; the rest would be false pages.</li>
          <li>Point F1 is reported without "point adjustment", which inflates scores on these benchmarks, so numbers are lower than many papers report.</li>
          <li>Server data is hard: test periods drift away from the training baseline on several machines, which causes most false alarms. That is what recalibration and feedback are for.</li>
          <li>On the 8-sensor pump rig, a simple per-metric 3-sigma rule does about as well as the multivariate model. The platform supports both, and backtests decide per asset type.</li>
        </ul>
      </div>
    </div>
  );
}
