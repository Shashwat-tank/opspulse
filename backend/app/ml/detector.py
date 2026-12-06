"""Multivariate anomaly detector for one monitored asset.

Each asset (a server, a pump, a compressor...) gets its own detector, fitted
on a baseline period of normal operation. The same code scores historical
data in bulk (training, backtests) and live readings one at a time
(production), so evaluation measures exactly what runs in production.

How a reading is scored:
1. Standardise each metric with the baseline mean and standard deviation.
2. Window features: the current value plus the mean and standard deviation of
   the last WINDOW readings, so slow drifts and sudden noise both show up.
3. PCA learns how metrics normally move together. The anomaly score is the
   squared reconstruction error: how far the reading is from anything seen
   in normal operation. Correlated metrics moving apart scores high even when
   each one is within its own normal range.
4. The score is smoothed with an exponential moving average to cut noise.
5. Per-metric shares of the error say which metrics drove the anomaly; they
   become the "likely cause" hints on an incident.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

WINDOW = 10
Z_CLIP = 10.0


@dataclass
class DetectorParams:
    # "pca": multivariate reconstruction error (default).
    # "zmax": the largest single-metric deviation, a classic static band.
    # Backtests pick the method per asset type.
    method: str = "pca"
    quantile: float = 0.999     # baseline score quantile...
    multiplier: float = 1.0     # ...times this is the alert threshold
    ema_alpha: float = 0.3
    variance: float = 0.9       # PCA keeps components explaining this share
    min_len: int = 3            # consecutive points above threshold to open an alert
    gap: int = 10               # consecutive points below threshold to close it
    # Lower bound on a metric's standard deviation, in the metric's units.
    # Stops a metric that was flat during the baseline from flagging every
    # tiny change. 0.05 suits metrics scaled to 0..1.
    std_floor: float = 0.05

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def window_features(z: np.ndarray, window: int = WINDOW) -> np.ndarray:
    """[value, rolling mean, rolling std] for every row (n, 3d). Matches the
    streaming computation in StreamState exactly (sample std, 0 for 1 point)."""
    n, d = z.shape
    cs = np.cumsum(np.vstack([np.zeros(d), z]), axis=0)
    cs2 = np.cumsum(np.vstack([np.zeros(d), z * z]), axis=0)
    idx = np.arange(1, n + 1)
    lo = np.maximum(idx - window, 0)
    k = (idx - lo)[:, None].astype(float)
    s = cs[idx] - cs[lo]
    s2 = cs2[idx] - cs2[lo]
    mean = s / k
    var = np.where(k > 1, (s2 - k * mean * mean) / np.maximum(k - 1, 1), 0.0)
    return np.hstack([z, mean, np.sqrt(np.maximum(var, 0.0))])


def ema(x: np.ndarray, alpha: float, start: float | None = None) -> np.ndarray:
    out = np.empty_like(x, dtype=float)
    m = x[0] if start is None else start
    for i, v in enumerate(x):
        m = alpha * v + (1 - alpha) * m
        out[i] = m
    return out


@dataclass
class Detector:
    metrics: list[str]
    params: DetectorParams = field(default_factory=DetectorParams)
    mu: np.ndarray | None = None
    sd: np.ndarray | None = None
    pca_mean: np.ndarray | None = None
    components: np.ndarray | None = None
    feat_scale: np.ndarray | None = None
    threshold: float = 0.0
    baseline_ema: float = 0.0
    baseline_scores: np.ndarray | None = field(default=None, repr=False)

    def set_threshold(self, quantile: float, multiplier: float) -> None:
        self.params.quantile, self.params.multiplier = quantile, multiplier
        self.threshold = float(np.quantile(self.baseline_scores, quantile) * multiplier)

    # -- fitting -------------------------------------------------------
    def fit(self, baseline: np.ndarray) -> "Detector":
        """baseline: (n, d) readings from normal operation. With 1,000+
        points, the last 20% is held out to set the threshold on data the
        PCA did not see; shorter baselines use all of it for both."""
        from sklearn.decomposition import PCA

        X = np.asarray(baseline, float)
        self.mu = X.mean(axis=0)
        self.sd = np.maximum(X.std(axis=0), self.params.std_floor)
        z = self._z(X)
        F = window_features(z)
        cut = int(len(X) * 0.8) if len(X) >= 1000 else len(X)
        pca = PCA(n_components=self.params.variance, svd_solver="full").fit(F[:cut])
        self.pca_mean, self.components = pca.mean_, pca.components_
        self.feat_scale = F[:cut].std(axis=0) + 0.05
        held = F[cut:] if cut < len(X) else F
        raw = np.concatenate([self._raw_scores(held[i:i + 4096]) for i in range(0, len(held), 4096)])
        s = ema(raw, self.params.ema_alpha)
        self.baseline_scores = s  # kept in memory for threshold tuning, not saved
        self.threshold = float(np.quantile(s, self.params.quantile) * self.params.multiplier)
        self.baseline_ema = float(np.median(s))
        return self

    # -- scoring -------------------------------------------------------
    def _z(self, X: np.ndarray) -> np.ndarray:
        return np.clip((np.asarray(X, float) - self.mu) / self.sd, -Z_CLIP, Z_CLIP)

    def _residual(self, F: np.ndarray) -> np.ndarray:
        c = F - self.pca_mean
        recon = c @ self.components.T @ self.components
        return ((c - recon) / self.feat_scale) ** 2

    def _raw_scores(self, F: np.ndarray) -> np.ndarray:
        if self.params.method == "zmax":
            return np.abs(F[:, : len(self.metrics)]).max(axis=1)
        return self._residual(F).mean(axis=1)

    def contributions(self, F: np.ndarray) -> np.ndarray:
        """(n, d) share of each metric in the error (rows sum to 1)."""
        d = len(self.metrics)
        if self.params.method == "zmax":
            per = F[:, :d] ** 2
        else:
            r = self._residual(F)
            per = r[:, :d] + r[:, d:2 * d] + r[:, 2 * d:]
        return per / np.maximum(per.sum(axis=1, keepdims=True), 1e-12)

    def score_series(self, X: np.ndarray, chunk: int = 4096) -> tuple[np.ndarray, np.ndarray]:
        """Smoothed scores and per-metric contributions for a whole series.
        Works in chunks so memory stays flat on long series (small servers)."""
        F = window_features(self._z(X))
        raw = np.empty(len(F))
        contrib = np.empty((len(F), len(self.metrics)), dtype=np.float32)
        for i in range(0, len(F), chunk):
            part = F[i:i + chunk]
            raw[i:i + chunk] = self._raw_scores(part)
            contrib[i:i + chunk] = self.contributions(part)
        return ema(raw, self.params.ema_alpha, start=self.baseline_ema), contrib

    # -- persistence ---------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "metrics": self.metrics,
            "params": self.params.to_dict(),
            "mu": self.mu.tolist(), "sd": self.sd.tolist(),
            "pca_mean": self.pca_mean.tolist(), "components": self.components.tolist(),
            "feat_scale": self.feat_scale.tolist(),
            "threshold": self.threshold, "baseline_ema": self.baseline_ema,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Detector":
        return cls(
            metrics=list(d["metrics"]), params=DetectorParams(**d["params"]),
            mu=np.array(d["mu"]), sd=np.array(d["sd"]),
            pca_mean=np.array(d["pca_mean"]), components=np.array(d["components"]),
            feat_scale=np.array(d["feat_scale"]),
            threshold=d["threshold"], baseline_ema=d["baseline_ema"],
        )


class StreamState:
    """Per-asset live state: the last WINDOW standardised readings and the
    smoothed score. Rebuilt from recent readings after a restart."""

    def __init__(self, detector: Detector, last_ema: float | None = None):
        self.det = detector
        self.buf: deque[np.ndarray] = deque(maxlen=WINDOW)
        self.ema = detector.baseline_ema if last_ema is None else last_ema

    def update(self, values: np.ndarray) -> tuple[float, np.ndarray]:
        z = self.det._z(values[None, :])[0]
        self.buf.append(z)
        w = np.array(self.buf)
        std = w.std(axis=0, ddof=1) if len(w) > 1 else np.zeros_like(z)
        F = np.concatenate([z, w.mean(axis=0), std])[None, :]
        raw = float(self.det._raw_scores(F)[0])
        a = self.det.params.ema_alpha
        self.ema = a * raw + (1 - a) * self.ema
        return self.ema, self.det.contributions(F)[0]


class AlertTracker:
    """Turns a score stream into alerts (start, end). An alert opens after
    min_len consecutive points above threshold and closes after gap points
    below it. Used both live and in offline evaluation."""

    def __init__(self, threshold: float, min_len: int, gap: int):
        self.threshold, self.min_len, self.gap = threshold, min_len, gap
        self.above = 0
        self.below = 0
        self.open_at: int | None = None
        self.last_above: int | None = None
        self.run_start: int | None = None

    def step(self, i: int, score: float) -> tuple[str | None, int | None]:
        """Returns ('open', start_index), ('close', end_index) or (None, None)."""
        if score > self.threshold:
            if self.above == 0:
                self.run_start = i
            self.above += 1
            self.below = 0
            self.last_above = i
            if self.open_at is None and self.above >= self.min_len:
                self.open_at = self.run_start
                return "open", self.open_at
        else:
            self.above = 0
            if self.open_at is not None:
                self.below += 1
                if self.below >= self.gap:
                    end = self.last_above + 1
                    self.open_at, self.below = None, 0
                    return "close", end
        return None, None


# When an engineer marks an alert as a false alarm, that asset's threshold is
# raised by this factor, up to FEEDBACK_CAP times its fitted value.
FEEDBACK_STEP = 1.2
FEEDBACK_CAP = 3.0


def find_alerts(scores: np.ndarray, threshold: float, min_len: int, gap: int,
                is_false=None) -> list[tuple[int, int]]:
    """Alerts in a score series. With is_false (a function of (start, end)
    that says whether an alert was a false alarm), replays the feedback
    loop: each false alarm raises the threshold for later points."""
    tr = AlertTracker(threshold, min_len, gap)
    out, start = [], None
    for i, s in enumerate(scores):
        ev, idx = tr.step(i, float(s))
        if ev == "open":
            start = idx
        elif ev == "close":
            out.append((start, idx))
            if is_false is not None and is_false(start, idx):
                tr.threshold = min(tr.threshold * FEEDBACK_STEP, threshold * FEEDBACK_CAP)
            start = None
    if start is not None:
        out.append((start, tr.last_above + 1))
    return out
