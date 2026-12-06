// Typed client for the OpsPulse API.

export interface User { id: number; username: string; display_name: string; role: "admin" | "engineer" }
export interface TopMetric { metric: string; label: string; share: number }
export interface DetectorParams {
  method: "pca" | "zmax"; quantile: number; multiplier: number; ema_alpha: number;
  variance: number; min_len: number; gap: number; std_floor: number;
}
export interface Asset {
  id: number; name: string; kind: "server" | "pump"; service_id: number; service: string | null;
  metrics: string[]; metric_labels: Record<string, string>; status: "learning" | "ok" | "anomalous";
  last_score: number | null; last_seen: string | null; threshold: number; base_threshold: number;
  baseline_points: number; calibrated_at: string | null; method: string | null;
  params: DetectorParams | null; source: string;
}
export interface Alert {
  id: number; asset_id: number; incident_id: number | null; started_at: string; ended_at: string | null;
  is_open: boolean; threshold: number; peak_score: number; peak_ratio: number | null;
  top_metrics: TopMetric[]; asset?: string; asset_kind?: string;
}
export interface AssetDetail extends Asset { alerts: Alert[] }
export interface Service { id: number; name: string; description: string; assets: Asset[] }
export type IncidentStatus = "open" | "acknowledged" | "resolved";
export type Resolution = "real" | "false_alarm" | "planned_work";
export interface IncidentSummary {
  id: number; title: string; service: string; service_id: number; status: IncidentStatus; severity: 1 | 2 | 3;
  opened_at: string; acknowledged_at: string | null; resolved_at: string | null; assignee: User | null;
  escalated: boolean; resolution: Resolution | null; assets: string[]; alert_count: number;
  active_alerts: number; minutes_to_ack: number | null; minutes_to_resolve: number | null; version: number;
}
export interface IncidentEvent { id: number; at: string; kind: string; message: string; user: string | null }
export interface Incident extends IncidentSummary { root_cause: string | null; alerts: Alert[]; events: IncidentEvent[] }
export interface AlertSeries {
  asset: string; asset_id: number; threshold: number;
  spans: { start: string; end: string | null; active: boolean }[];
  top_metrics: TopMetric[]; points: ({ ts: string; score: number } & Record<string, number | string>)[];
}
export interface Readings {
  metrics: string[]; threshold: number;
  points: { ts: string; score: number; above: boolean; values: number[] }[];
}
export interface HourCount { hour: string; count: number }
export interface Overview {
  active_incidents: number; by_severity: Record<"1" | "2" | "3", number>; unacknowledged: number;
  week: { incidents: number; mtta_minutes: number | null; mttr_minutes: number | null; resolved: number; false_alarm_rate: number | null };
  alerts_per_hour: HourCount[]; incidents_per_hour: HourCount[];
  services: { id: number; name: string; description: string; active_incidents: number;
    assets: { id: number; name: string; status: string; kind: string; score_ratio: number | null }[] }[];
  readings_last_minute: number; assets_anomalous: number;
}
export interface SystemStats {
  readings_accepted: number; readings_rejected: number; ingest_batch_ms_p50: number | null;
  ingest_batch_ms_p95: number | null; api_ms_p50: number | null; api_ms_p95: number | null;
  alerts_opened: number; incidents_opened: number; stored_readings: number;
}
export interface Shift { id: number; role: "primary" | "secondary"; user: User; starts_at: string; ends_at: string }
export interface OnCall { primary: User | null; secondary: User | null; shifts: Shift[] }
export interface Summary {
  anomalies: number; alerts: number; event_recall: number; alert_precision: number; event_f1: number;
  point_precision: number; point_recall: number; point_f1: number; median_delay: number | null;
}
export interface ModelReport {
  trained_at: string; params: Record<"server" | "pump", DetectorParams>;
  dev: Record<string, Summary>; eval: Record<string, Summary>;
  eval_with_feedback: Record<string, Summary>;
  static_baseline: Record<string, Summary & { k_sigma: number; min_len: number }>;
  eval_assets: (Summary & { asset: string; kind: string })[];
  cause_hit_rate: number | null; cause_labels: number;
  splits: { dev: string[]; eval: string[] }; seconds: number;
}
export interface Comparison { a: number; b: number; diff: number; ci_low: number; ci_high: number; significant: boolean }
export interface BacktestConfig {
  method?: "pca" | "zmax"; quantile?: number; multiplier?: number; ema_alpha?: number;
  min_len?: number; gap?: number; feedback?: boolean;
}
export interface Backtest {
  id: number; name: string; kind: "server" | "pump"; status: "running" | "done" | "failed";
  config_a: BacktestConfig; config_b: BacktestConfig; created_at: string; finished_at: string | null;
  error: string | null; verdict: string | null;
  results?: {
    split: string; assets_compared: number; verdict: string;
    comparison: Record<"event_recall" | "alert_precision" | "alerts_per_day", Comparison>;
    per_asset: { asset: string; a: { alerts: number; detected: number; anomalies: number }; b: { alerts: number; detected: number; anomalies: number } }[];
    resolved_a: DetectorParams; resolved_b: DetectorParams;
  } | null;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

const TOKEN_KEY = "opspulse.token";
export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 401 && path !== "/api/auth/login") {
    tokenStore.clear();
    window.dispatchEvent(new Event("opspulse:signed-out"));
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const data = await res.json();
      msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch { /* not JSON */ }
    throw new ApiError(res.status, msg);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  login: (username: string, password: string) =>
    request<{ token: string; user: User }>("POST", "/api/auth/login", { username, password }),
  me: () => request<User>("GET", "/api/auth/me"),
  users: () => request<User[]>("GET", "/api/users"),
  health: () => request<{ ok: boolean; demo: boolean; open_incidents: number }>("GET", "/api/health"),
  overview: () => request<Overview>("GET", "/api/stats/overview"),
  system: () => request<SystemStats>("GET", "/api/stats/system"),
  model: () => request<ModelReport>("GET", "/api/stats/model"),
  services: () => request<Service[]>("GET", "/api/services"),
  asset: (id: number) => request<AssetDetail>("GET", `/api/assets/${id}`),
  readings: (id: number, limit = 300) => request<Readings>("GET", `/api/assets/${id}/readings?limit=${limit}`),
  recalibrate: (id: number, points: number) => request<Asset>("POST", `/api/assets/${id}/recalibrate`, { points }),
  resetThreshold: (id: number) => request<Asset>("POST", `/api/assets/${id}/reset-threshold`),
  incidents: (status?: string) => request<IncidentSummary[]>("GET", `/api/incidents${status ? `?status=${status}` : ""}`),
  incident: (id: number) => request<Incident>("GET", `/api/incidents/${id}`),
  incidentSeries: (id: number) => request<AlertSeries[]>("GET", `/api/incidents/${id}/series`),
  acknowledge: (id: number, version: number) => request<Incident>("POST", `/api/incidents/${id}/acknowledge`, { version }),
  assign: (id: number, user_id: number, version: number) => request<Incident>("POST", `/api/incidents/${id}/assign`, { user_id, version }),
  note: (id: number, text: string) => request<Incident>("POST", `/api/incidents/${id}/notes`, { text }),
  resolve: (id: number, resolution: Resolution, root_cause: string, version: number) =>
    request<Incident>("POST", `/api/incidents/${id}/resolve`, { resolution, root_cause, version }),
  oncall: () => request<OnCall>("GET", "/api/oncall"),
  addShift: (s: { user_id: number; role: string; starts_at: string; ends_at: string }) => request<Shift>("POST", "/api/oncall/shifts", s),
  deleteShift: (id: number) => request<void>("DELETE", `/api/oncall/shifts/${id}`),
  backtests: () => request<Backtest[]>("GET", "/api/backtests"),
  backtest: (id: number) => request<Backtest>("GET", `/api/backtests/${id}`),
  createBacktest: (b: { name: string; kind: string; config_a: BacktestConfig; config_b: BacktestConfig }) =>
    request<Backtest>("POST", "/api/backtests", b),
};
