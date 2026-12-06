import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, type BacktestConfig } from "../api";
import { usePoll } from "../session";
import { dateTime } from "../components/ui";

const PRESETS: Record<string, { name: string; kind: "server" | "pump"; b: BacktestConfig }> = {
  feedback: { name: "Does false-alarm feedback help on servers?", kind: "server", b: { feedback: true } },
  zmax: { name: "PCA vs per-metric bands on servers", kind: "server", b: { method: "zmax" } },
  sensitive: { name: "Lower pump threshold by a third", kind: "pump", b: { multiplier: 0.67 } },
};

function ConfigFields({ title, cfg, set }: { title: string; cfg: BacktestConfig; set: (c: BacktestConfig) => void }) {
  const num = (k: keyof BacktestConfig) => (e: React.ChangeEvent<HTMLInputElement>) =>
    set({ ...cfg, [k]: e.target.value === "" ? undefined : Number(e.target.value) });
  return (
    <div className="stack" style={{ gap: 10 }}>
      <h3>{title}</h3>
      <label className="field">Method
        <select value={cfg.method ?? ""} onChange={(e) => set({ ...cfg, method: (e.target.value || undefined) as BacktestConfig["method"] })}>
          <option value="">Current setting</option><option value="pca">Multivariate PCA</option><option value="zmax">Per-metric band</option>
        </select>
      </label>
      <label className="field">Threshold multiplier<input type="number" step="0.05" min="0.1" max="20" placeholder="current" value={cfg.multiplier ?? ""} onChange={num("multiplier")} /></label>
      <label className="field">Baseline quantile<input type="number" step="0.001" min="0.5" max="0.9999" placeholder="current" value={cfg.quantile ?? ""} onChange={num("quantile")} /></label>
      <label className="field">Readings above threshold to alert<input type="number" min="1" max="200" placeholder="current" value={cfg.min_len ?? ""} onChange={num("min_len")} /></label>
      <label className="row small"><input type="checkbox" checked={!!cfg.feedback} onChange={(e) => set({ ...cfg, feedback: e.target.checked })} />Replay false-alarm feedback</label>
    </div>
  );
}

export default function BacktestsPage() {
  const { data, error, reload } = usePoll(api.backtests, 8000);
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"server" | "pump">("server");
  const [a, setA] = useState<BacktestConfig>({});
  const [b, setB] = useState<BacktestConfig>({});
  const [msg, setMsg] = useState<string | null>(null);

  const preset = (k: string) => { const p = PRESETS[k]; setName(p.name); setKind(p.kind); setA({}); setB(p.b); };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setMsg(null);
    try {
      const strip = (c: BacktestConfig) => Object.fromEntries(Object.entries(c).filter(([, v]) => v !== undefined && v !== false));
      const r = await api.createBacktest({ name, kind, config_a: strip(a), config_b: strip(b) });
      reload();
      nav(`/backtests/${r.id}`);
    } catch (err) { setMsg((err as Error).message); }
  };

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Backtests</h1>
          <p>Compare two detector configurations on labelled history before changing production. Results come with 95% confidence intervals.</p>
        </div>
      </div>
      <div className="grid g3">
        <form className="card stack span2" onSubmit={submit}>
          <div className="row wrap">
            <h2>New backtest</h2><span className="spacer" />
            <span className="tiny muted">Presets:</span>
            {Object.keys(PRESETS).map((k) => <button type="button" key={k} className="btn small ghost" onClick={() => preset(k)}>{PRESETS[k].name}</button>)}
          </div>
          <div className="row wrap">
            <label className="field" style={{ flex: 2 }}>Question<input value={name} onChange={(e) => setName(e.target.value)} placeholder="What are you testing?" /></label>
            <label className="field" style={{ flex: 1 }}>Asset type
              <select value={kind} onChange={(e) => setKind(e.target.value as "server" | "pump")}>
                <option value="server">Servers (20 held-out machines)</option><option value="pump">Pumps (18 held-out test-rig runs)</option>
              </select>
            </label>
          </div>
          <div className="grid g2">
            <ConfigFields title="A: control" cfg={a} set={setA} />
            <ConfigFields title="B: candidate" cfg={b} set={setB} />
          </div>
          {msg && <div className="error">{msg}</div>}
          <div><button className="btn primary" disabled={name.trim().length < 2}>Run backtest</button></div>
        </form>
        <div className="card">
          <div className="card-head"><h2>History</h2></div>
          {error && <div className="error">{error}</div>}
          {!data?.length && <p className="muted small">No backtests yet. Try a preset.</p>}
          <div className="stack" style={{ gap: 12 }}>
            {data?.map((bt) => (
              <a key={bt.id} href={`/backtests/${bt.id}`} onClick={(e) => { e.preventDefault(); nav(`/backtests/${bt.id}`); }} style={{ textDecoration: "none" }}>
                <div className="row"><span className={`badge ${bt.status === "done" ? "st-ok" : bt.status === "failed" ? "st-open" : "st-acknowledged"}`}>{bt.status}</span><span className="small">{bt.name}</span></div>
                <div className="tiny muted" style={{ marginTop: 3 }}>{bt.kind} · {dateTime(bt.created_at)}{bt.verdict ? ` · ${bt.verdict}` : ""}</div>
              </a>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
