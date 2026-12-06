"""Tune, evaluate and train everything the platform's models need.

1. Detector settings (threshold quantile and multiplier, smoothing) are
   tuned per asset type on the dev split only: SMD servers machine-1-* and
   SKAB valve1 runs.
2. Those settings are scored once on the eval split: the other 20 servers
   and 18 pump runs, which played no part in any choice.
3. The feedback loop (false alarms raise that asset's threshold) is replayed
   on the eval split with labels standing in for engineers' resolutions.

Writes models/evaluation.json.
Run: python -m app.ml.train   (a few minutes on a laptop)
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from .datasets import dev_eval_split, load
from .detector import Detector, DetectorParams, find_alerts
from .evaluate import TOLERANCE, add_counts, cause_hits, counts, summarise

QUANTILES = (0.99, 0.995, 0.999)
MULTIPLIERS = (1.0, 1.5, 2.0, 3.0)
EMA_ALPHAS = (0.1, 0.3)
METHODS = ("pca", "zmax")
MIN_LENS = {"server": (3, 5, 10), "pump": (5, 10, 20)}


def default_params(kind: str) -> DetectorParams:
    # Pumps are sampled every second, servers every minute: a pump alert
    # needs a few more seconds of evidence and a longer quiet spell to close.
    if kind == "pump":
        return DetectorParams(min_len=5, gap=30, std_floor=1e-6)
    return DetectorParams(min_len=3, gap=10, std_floor=0.05)


def _fitted(series_list, alpha, kind, method):
    out = []
    for s in series_list:
        det = Detector(s.metrics, replace(default_params(kind), ema_alpha=alpha, method=method)).fit(s.baseline)
        scores, contrib = det.score_series(s.stream)
        out.append((s, det, scores, contrib))
    return out


def tune(dev_series, kind: str, log) -> tuple[DetectorParams, list[dict]]:
    results = []
    for method, alpha in [(m, a) for m in METHODS for a in EMA_ALPHAS]:
        fitted = _fitted(dev_series, alpha, kind, method)
        for q in QUANTILES:
            for m in MULTIPLIERS:
                for min_len in MIN_LENS[kind]:
                    total = {}
                    for s, det, scores, _ in fitted:
                        det.set_threshold(q, m)
                        alerts = find_alerts(scores, det.threshold, min_len, det.params.gap)
                        add_counts(total, counts(alerts, s.labels, min_len - 1))
                    summary = summarise(total)
                    results.append({"method": method, "ema_alpha": alpha, "quantile": q, "multiplier": m, "min_len": min_len, **summary})
    # Both views count: catching incidents (event F1) and covering their
    # duration (point F1).
    best = max(results, key=lambda r: r["event_f1"] + r["point_f1"])
    log(f"  {kind}: best dev event-F1 {best['event_f1']} with {best['method']} q={best['quantile']} x{best['multiplier']} "
        f"ema={best['ema_alpha']} min_len={best['min_len']}")
    params = replace(default_params(kind), method=best["method"], ema_alpha=best["ema_alpha"], quantile=best["quantile"],
                     multiplier=best["multiplier"], min_len=best["min_len"])
    return params, results


def static_baseline(dev, ev, log) -> dict:
    """The common alternative: page when any single metric leaves its normal
    band (|z| above k, debounced the same way). k is tuned on dev, per type."""
    out = {}
    for kind in ("server", "pump"):
        p = default_params(kind)
        def alerts_for(series_list, k, min_len):
            total = {}
            for s in series_list:
                if s.kind != kind:
                    continue
                mu, sd = s.baseline.mean(axis=0), np.maximum(s.baseline.std(axis=0), p.std_floor)
                z = np.abs((s.stream - mu) / sd).max(axis=1)
                a = find_alerts(z, k, min_len, p.gap)
                add_counts(total, counts(a, s.labels, min_len - 1))
            return summarise(total)
        grid = [(k, m) for k in (3, 4, 5, 6, 8) for m in MIN_LENS[kind]]
        k, m = max(grid, key=lambda g: alerts_for(dev, *g)["event_f1"])
        out[kind] = {"k_sigma": k, "min_len": m, **alerts_for(ev, k, m)}
        r = out[kind]
        log(f"  static {k}-sigma baseline, eval {kind}: event recall {r['event_recall']}, "
            f"alert precision {r['alert_precision']}, point F1 {r['point_f1']}")
    return out


def run_split(series_list, params_by_kind, feedback: bool = False):
    """Score every series; returns totals per kind, per-asset rows and
    likely-cause hit counts."""
    totals, rows = {}, []
    cause = {"found": 0, "total": 0}
    for s in series_list:
        params = params_by_kind[s.kind]
        det = Detector(s.metrics, replace(params)).fit(s.baseline)
        scores, contrib = det.score_series(s.stream)
        n = len(s.labels)
        is_false = (lambda a, b, y=s.labels: not y[max(a - TOLERANCE, 0):min(b + TOLERANCE, n)].any()) if feedback else None
        alerts = find_alerts(scores, det.threshold, params.min_len, params.gap, is_false)
        c = counts(alerts, s.labels, params.min_len - 1)
        add_counts(totals.setdefault(s.kind, {}), c)
        rows.append({"asset": s.name, "kind": s.kind, **summarise(c)})
        if s.causes:
            f, t = cause_hits(alerts, contrib, s.causes)
            cause["found"] += f
            cause["total"] += t
    return totals, rows, cause


def train(data_dir: Path, out_dir: Path, verbose: bool = True, limit: int | None = None) -> dict:
    t0 = time.time()
    log = print if verbose else (lambda *a, **k: None)
    dev_ids, eval_ids = dev_eval_split(data_dir)
    if limit:  # small runs for tests
        dev_ids = [i for i in dev_ids if i[0] == "smd"][:limit] + [i for i in dev_ids if i[0] == "skab"][:limit]
        eval_ids = [i for i in eval_ids if i[0] == "smd"][:limit] + [i for i in eval_ids if i[0] == "skab"][:limit]
    dev = [load(data_dir, *i) for i in dev_ids]
    ev = [load(data_dir, *i) for i in eval_ids]
    log(f"dev: {len(dev)} series, eval: {len(ev)} series")

    params, tuning = {}, {}
    for kind in ("server", "pump"):
        params[kind], tuning[kind] = tune([s for s in dev if s.kind == kind], kind, log)

    dev_tot, _, _ = run_split(dev, params)
    ev_tot, ev_rows, cause = run_split(ev, params)
    fb_tot, _, _ = run_split(ev, params, feedback=True)
    static = static_baseline(dev, ev, log)
    feedback = {k: summarise(v) for k, v in fb_tot.items()}
    results = {k: summarise(v) for k, v in ev_tot.items()}
    for k, r in results.items():
        log(f"  eval {k}: event recall {r['event_recall']}, alert precision {r['alert_precision']}, "
            f"point F1 {r['point_f1']}, median delay {r['median_delay']}")
    hit_rate = cause["found"] / cause["total"] if cause["total"] else None
    log(f"  likely-cause hit rate (servers): {hit_rate:.3f}" if hit_rate is not None else "  no cause labels")

    for k, r in feedback.items():
        log(f"  eval {k} with feedback: alerts {r['alerts']} (was {results[k]['alerts']}), "
            f"event recall {r['event_recall']}, alert precision {r['alert_precision']}")
    out_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "params": {k: v.to_dict() for k, v in params.items()},
        "tuning": tuning,
        "dev": {k: summarise(v) for k, v in dev_tot.items()},
        "eval": results,
        "eval_assets": ev_rows,
        "cause_hit_rate": round(hit_rate, 3) if hit_rate is not None else None,
        "cause_labels": cause["total"],
        "eval_with_feedback": feedback,
        "static_baseline": static,
        "splits": {"dev": [n for _, n in dev_ids], "eval": [n for _, n in eval_ids]},
        "seconds": round(time.time() - t0, 1),
    }
    (out_dir / "evaluation.json").write_text(json.dumps(meta, indent=2))
    log(f"done in {meta['seconds']}s")
    return meta


def main():
    from ..config import settings

    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=settings.data_dir)
    ap.add_argument("--out", type=Path, default=settings.models_dir)
    args = ap.parse_args()
    train(args.data, args.out)


if __name__ == "__main__":
    main()
