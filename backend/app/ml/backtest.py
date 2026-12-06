"""Backtests: offline A/B comparisons of detector configurations.

Before changing how sensitive alerting is, a team should know what the
change does: how many more incidents it catches, and how many more people
get paged for nothing. A backtest replays labelled history through two
configurations (A = control, B = candidate), runs each asset through both,
and compares them.

Differences are paired by asset (the same asset under A and B) and come
with 95% bootstrap confidence intervals: assets are resampled with
replacement 2,000 times and the metric difference recomputed each time. If
the interval excludes zero, the change is called significant.
"""
from __future__ import annotations

from dataclasses import replace
import gc
from pathlib import Path

import numpy as np

from .datasets import dev_eval_split, load
from .detector import Detector, DetectorParams, find_alerts
from .evaluate import TOLERANCE, counts

N_BOOT = 2000
METRICS = ("event_recall", "alert_precision", "alerts_per_day")
ALLOWED = {"method", "quantile", "multiplier", "ema_alpha", "min_len", "gap", "feedback"}
SAMPLE_SECONDS = {"server": 60, "pump": 1}


def clean_config(cfg: dict, kind: str, base: DetectorParams) -> tuple[DetectorParams, bool]:
    unknown = set(cfg) - ALLOWED
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    p = replace(base, **{k: v for k, v in cfg.items() if k != "feedback"})
    if p.method not in ("pca", "zmax"):
        raise ValueError("method must be pca or zmax")
    if not (0.5 <= p.quantile < 1):
        raise ValueError("quantile must be in [0.5, 1)")
    if not (0.1 <= p.multiplier <= 20):
        raise ValueError("multiplier must be in [0.1, 20]")
    if not (0 < p.ema_alpha <= 1):
        raise ValueError("ema_alpha must be in (0, 1]")
    if not (1 <= p.min_len <= 200 and 1 <= p.gap <= 500):
        raise ValueError("min_len must be 1-200 and gap 1-500")
    return p, bool(cfg.get("feedback", False))


def per_asset(series, params: DetectorParams, feedback: bool) -> dict:
    det = Detector(series.metrics, replace(params)).fit(series.baseline)
    scores, _ = det.score_series(series.stream)
    n = len(series.labels)
    y = series.labels
    is_false = (lambda a, b: not y[max(a - TOLERANCE, 0):min(b + TOLERANCE, n)].any()) if feedback else None
    alerts = find_alerts(scores, det.threshold, params.min_len, params.gap, is_false)
    c = counts(alerts, y, params.min_len - 1)
    c["days"] = n * SAMPLE_SECONDS[series.kind] / 86400
    return c


def _rates(rows: list[dict]) -> dict:
    s = lambda k: sum(r[k] for r in rows)
    return {
        "event_recall": s("detected") / max(s("anomalies"), 1),
        "alert_precision": s("true_alerts") / max(s("alerts"), 1),
        "alerts_per_day": s("alerts") / max(s("days"), 1e-9),  # per asset-day
    }


def compare(rows_a: list[dict], rows_b: list[dict], seed: int = 0) -> dict:
    """Pooled metrics for A and B, and paired bootstrap CIs for B - A."""
    rng = np.random.default_rng(seed)
    a, b = _rates(rows_a), _rates(rows_b)
    n = len(rows_a)
    diffs = {m: [] for m in METRICS}
    for _ in range(N_BOOT):
        idx = rng.integers(0, n, n)
        ra, rb = _rates([rows_a[i] for i in idx]), _rates([rows_b[i] for i in idx])
        for m in METRICS:
            diffs[m].append(rb[m] - ra[m])
    out = {}
    for m in METRICS:
        lo, hi = np.percentile(diffs[m], [2.5, 97.5])
        out[m] = {"a": round(a[m], 4), "b": round(b[m], 4), "diff": round(b[m] - a[m], 4),
                  "ci_low": round(float(lo), 4), "ci_high": round(float(hi), 4),
                  "significant": bool(lo > 0 or hi < 0)}
    return out


def verdict(cmp: dict) -> str:
    r, p, v = cmp["event_recall"], cmp["alert_precision"], cmp["alerts_per_day"]
    parts = []
    if r["significant"]:
        parts.append(f"B {'catches more' if r['diff'] > 0 else 'misses more'} incidents ({r['diff']:+.1%})")
    if p["significant"]:
        parts.append(f"B's alerts are {'more' if p['diff'] > 0 else 'less'} often real ({p['diff']:+.1%})")
    if v["significant"]:
        parts.append(f"B raises {abs(v['diff']):.2f} {'more' if v['diff'] > 0 else 'fewer'} alerts per asset per day")
    return "; ".join(parts) + "." if parts else "No significant difference at 95% confidence."


def run(data_dir: Path, kind: str, cfg_a: dict, cfg_b: dict, base: DetectorParams,
        split: str = "eval", limit: int | None = None) -> dict:
    dev, ev = dev_eval_split(data_dir)
    ids = [i for i in (ev if split == "eval" else dev) if (i[0] == "smd") == (kind == "server")]
    if limit:
        ids = ids[:limit]
    if len(ids) < 2:
        raise ValueError("Not enough labelled assets of this type to backtest")
    pa, fa = clean_config(cfg_a, kind, base)
    pb, fb = clean_config(cfg_b, kind, base)
    rows_a, rows_b, assets = [], [], []
    for i in ids:
        s = load(data_dir, *i)
        ra, rb = per_asset(s, pa, fa), per_asset(s, pb, fb)
        name = s.name
        del s
        gc.collect()  # keep peak memory to one asset at a time
        rows_a.append(ra)
        rows_b.append(rb)
        assets.append({"asset": name,
                       "a": {"alerts": ra["alerts"], "detected": ra["detected"], "anomalies": ra["anomalies"]},
                       "b": {"alerts": rb["alerts"], "detected": rb["detected"], "anomalies": rb["anomalies"]}})
    cmp = compare(rows_a, rows_b)
    return {"split": split, "assets_compared": len(ids), "comparison": cmp, "verdict": verdict(cmp),
            "per_asset": assets, "resolved_a": pa.to_dict(), "resolved_b": pb.to_dict()}
