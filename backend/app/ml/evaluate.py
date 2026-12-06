"""Metrics for anomaly alerts against labelled anomalies.

Point-wise F1 alone is misleading for operations: one long outage counts as
thousands of points, and a detector that fires once per outage looks bad
even if it caught every one. So we report what an on-call engineer feels:

- event recall: share of labelled anomalies that raised at least one alert
- alert precision: share of alerts that overlap a real anomaly (within a
  small tolerance); the rest are false pages
- detection delay: points from anomaly start to the first alert
- point-wise precision, recall and F1, for comparison with papers
- likely-cause hit rate: for anomalies with labelled causal metrics, the
  share of those metrics found among the alert's top-k contributors,
  where k is the number of labelled metrics (HitRate@100%)

We do not use "point adjustment" (marking a whole anomaly as detected if
any point in it is), which inflates scores; see Kim et al., AAAI 2022.
"""
from __future__ import annotations

import numpy as np

TOLERANCE = 5  # points of slack when matching an alert to an anomaly


def segments(mask: np.ndarray) -> list[tuple[int, int]]:
    d = np.diff(np.r_[0, mask.astype(int), 0])
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def alert_hits(alerts, labels: np.ndarray) -> list[bool]:
    n = len(labels)
    return [bool(labels[max(a - TOLERANCE, 0):min(b + TOLERANCE, n)].any()) for a, b in alerts]


def counts(alerts: list[tuple[int, int]], labels: np.ndarray, open_lag: int = 0) -> dict:
    """Raw counts, so results from many assets can be summed before dividing.
    open_lag: points between an alert's first point and the moment it is
    raised (the debounce), added to detection delay."""
    n = len(labels)
    pred = np.zeros(n, bool)
    for a, b in alerts:
        pred[a:b] = True
    segs = segments(labels)
    detected, delays = 0, []
    for a, b in segs:
        hit = np.where(pred[a:b])[0]
        if len(hit):
            detected += 1
            delays.append(int(hit[0]) + open_lag)
    return {
        "anomalies": len(segs), "detected": detected, "delays": delays,
        "alerts": len(alerts), "true_alerts": int(sum(alert_hits(alerts, labels))),
        "tp": int((pred & labels).sum()), "fp": int((pred & ~labels).sum()), "fn": int((~pred & labels).sum()),
    }


def summarise(c: dict) -> dict:
    p = c["tp"] / max(c["tp"] + c["fp"], 1)
    r = c["tp"] / max(c["tp"] + c["fn"], 1)
    er = c["detected"] / max(c["anomalies"], 1)
    ap = c["true_alerts"] / max(c["alerts"], 1)
    return {
        "anomalies": c["anomalies"], "alerts": c["alerts"],
        "event_recall": round(er, 3),
        "alert_precision": round(ap, 3),
        "event_f1": round(2 * er * ap / max(er + ap, 1e-9), 3),
        "point_precision": round(p, 3), "point_recall": round(r, 3),
        "point_f1": round(2 * p * r / max(p + r, 1e-9), 3),
        "median_delay": float(np.median(c["delays"])) if c["delays"] else None,
    }


def add_counts(total: dict, c: dict) -> dict:
    for k, v in c.items():
        total[k] = total.get(k, [] if isinstance(v, list) else 0) + v
    return total


def cause_hits(alerts, contributions: np.ndarray, causes) -> tuple[int, int]:
    """(metrics found, metrics labelled) over anomalies with cause labels
    that an alert overlapped. Contributions are averaged over the overlap."""
    found = total = 0
    for a, b, dims in causes:
        for s, e in alerts:
            lo, hi = max(a, s), min(b, e)
            if lo < hi:
                share = contributions[lo:hi].mean(axis=0)
                top = set(np.argsort(-share)[: len(dims)].tolist())
                found += len(top & dims)
                total += len(dims)
                break
    return found, total
