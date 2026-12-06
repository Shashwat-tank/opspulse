"""The platform's own monitoring: Prometheus metrics at /metrics.

A monitoring tool should be observable itself: ingest throughput and
latency, rejected readings, alert and incident rates, and API latency per
route. A Prometheus server (or Grafana Agent) can scrape /metrics directly.
"""
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

REGISTRY = CollectorRegistry()

READINGS = Counter("opspulse_readings_total", "Readings received", ["result"], registry=REGISTRY)
INGEST_SECONDS = Histogram("opspulse_ingest_batch_seconds", "Time to score and store one ingest batch",
                           buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5), registry=REGISTRY)
ALERTS = Counter("opspulse_alerts_opened_total", "Alerts opened", registry=REGISTRY)
INCIDENTS = Counter("opspulse_incidents_opened_total", "Incidents opened", registry=REGISTRY)
OPEN_INCIDENTS = Gauge("opspulse_open_incidents", "Incidents not yet resolved", registry=REGISTRY)
HTTP_SECONDS = Histogram("opspulse_http_request_seconds", "API latency", ["method", "route", "status"],
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5), registry=REGISTRY)


def histogram_quantile(h: Histogram, q: float, labels: dict | None = None) -> float | None:
    """Approximate quantile from bucket counts, the way PromQL's
    histogram_quantile does, for the in-app System page."""
    buckets = []
    for metric in h.collect():
        for s in metric.samples:
            if s.name.endswith("_bucket") and all(s.labels.get(k) == v for k, v in (labels or {}).items()):
                buckets.append((float(s.labels["le"]), s.value))
    if not buckets:
        return None
    agg: dict[float, float] = {}
    for le, v in buckets:
        agg[le] = agg.get(le, 0) + v
    items = sorted(agg.items())
    total = items[-1][1]
    if total == 0:
        return None
    target, prev_le, prev_c = q * total, 0.0, 0.0
    for le, c in items:
        if c >= target:
            if le == float("inf"):
                return prev_le
            frac = (target - prev_c) / max(c - prev_c, 1e-9)
            return prev_le + (le - prev_le) * frac
        prev_le, prev_c = le, c
    return prev_le
