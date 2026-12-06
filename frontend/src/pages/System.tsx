import { api } from "../api";
import { usePoll } from "../session";
import { Stat } from "../components/ui";

const ms = (v: number | null) => (v == null ? "n/a" : `${v.toFixed(1)} ms`);

export default function SystemPage() {
  const { data: s, error } = usePoll(api.system, 6000);
  if (error) return <div className="error">{error}</div>;
  if (!s) return <p className="muted">Loading...</p>;
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Platform health</h1>
          <p>OpsPulse monitors itself too. These numbers come from the same Prometheus metrics exposed at <span className="mono">/metrics</span> since the server started.</p>
        </div>
      </div>
      <div className="grid g4">
        <Stat label="Readings accepted" value={s.readings_accepted.toLocaleString()} sub={`${s.readings_rejected.toLocaleString()} rejected by validation`} />
        <Stat label="Ingest batch latency" value={ms(s.ingest_batch_ms_p50)} sub={`p95 ${ms(s.ingest_batch_ms_p95)}: validate, score, store, alert`} />
        <Stat label="API latency" value={ms(s.api_ms_p50)} sub={`p95 ${ms(s.api_ms_p95)} across all routes`} />
        <Stat label="Stored readings" value={s.stored_readings.toLocaleString()} sub="Older readings are pruned per asset" />
      </div>
      <div className="grid g2">
        <Stat label="Alerts opened" value={s.alerts_opened.toLocaleString()} />
        <Stat label="Incidents opened" value={s.incidents_opened.toLocaleString()} sub="Alerts grouped by service within 30 minutes" />
      </div>
    </div>
  );
}
