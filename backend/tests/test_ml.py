import numpy as np
import pytest

from app.ml import backtest
from app.ml.detector import (Detector, DetectorParams, StreamState, find_alerts, window_features)
from app.ml.evaluate import cause_hits, counts, summarise

from .conftest import DATA_DIR, HAS_DATA, METRICS, synthetic


def fitted(**kw):
    kw.setdefault("multiplier", 1.5)
    return Detector(METRICS, DetectorParams(**kw)).fit(synthetic(1500))


def test_window_features_match_naive_rolling():
    z = np.random.default_rng(1).standard_normal((40, 3))
    F = window_features(z, window=10)
    for i in (0, 1, 5, 25, 39):
        w = z[max(0, i - 9): i + 1]
        std = w.std(axis=0, ddof=1) if len(w) > 1 else np.zeros(3)
        assert np.allclose(F[i], np.concatenate([z[i], w.mean(axis=0), std]))


def test_streaming_scores_equal_batch_scores():
    """Production scores readings one at a time; evaluation scores whole
    series. Both must give identical numbers."""
    det = fitted()
    X = synthetic(300, seed=3, anomaly=slice(150, 200))
    batch, contrib = det.score_series(X)
    st = StreamState(det)
    live = [st.update(row) for row in X]
    assert np.allclose(batch, [s for s, _ in live])
    assert np.allclose(contrib, [c for _, c in live])


def test_detects_broken_correlation_and_names_the_metric():
    det = fitted()
    X = synthetic(400, seed=5, anomaly=slice(200, 260))
    scores, contrib = det.score_series(X)
    alerts = find_alerts(scores, det.threshold, 3, 10)
    assert alerts, "expected an alert"
    assert any(a <= 215 and b >= 230 for a, b in alerts)
    assert not any(b < 190 for a, b in alerts), "no alerts on normal data before the anomaly"
    share = contrib[200:260].mean(axis=0)
    assert METRICS[int(np.argmax(share))] == "throughput"


def test_alert_debounce_and_gap():
    s = np.array([0, 5, 5, 0, 5, 5, 5, 5, 0, 0, 5, 0, 0, 0, 0], float)
    # A run needs 3 points to open; it closes after 3 quiet points.
    assert find_alerts(s, 1.0, min_len=3, gap=3) == [(4, 11)]
    assert find_alerts(s, 1.0, min_len=2, gap=1) == [(1, 3), (4, 8)]


def test_feedback_raises_threshold_and_cuts_alerts():
    s = np.tile(np.r_[np.zeros(20), np.full(5, 2.0)], 10)
    plain = find_alerts(s, 1.0, 2, 3)
    with_fb = find_alerts(s, 1.0, 2, 3, is_false=lambda a, b: True)
    assert len(plain) == 10
    assert len(with_fb) < len(plain)  # threshold climbs above 2.0 after a few false alarms


def test_counts_and_summary():
    labels = np.zeros(100, bool)
    labels[10:20] = True
    labels[50:60] = True
    alerts = [(12, 25), (80, 90)]
    c = counts(alerts, labels, open_lag=2)
    assert (c["anomalies"], c["detected"], c["alerts"], c["true_alerts"]) == (2, 1, 2, 1)
    assert c["delays"] == [4]  # starts 2 points in, plus the 2-point debounce
    s = summarise(c)
    assert s["event_recall"] == 0.5 and s["alert_precision"] == 0.5


def test_cause_hit_rate():
    contrib = np.zeros((50, 4))
    contrib[:, 1] = 0.7
    contrib[:, 3] = 0.2
    contrib[:, 0] = 0.1
    found, total = cause_hits([(10, 30)], contrib, [(12, 20, {1, 2})])
    assert (found, total) == (1, 2)


def test_detector_roundtrip():
    det = fitted()
    X = synthetic(200, seed=9)
    again = Detector.from_dict(det.to_dict())
    assert np.allclose(det.score_series(X)[0], again.score_series(X)[0])


def test_zmax_method_scores_largest_deviation():
    det = fitted(method="zmax", std_floor=1e-6)
    X = synthetic(200, seed=2)
    X[100:120, 3] += 0.5  # the noise metric jumps far out of its band
    scores, contrib = det.score_series(X)
    assert scores[110] > det.threshold
    assert int(np.argmax(contrib[110])) == 3


def test_backtest_identical_configs_show_no_difference():
    rows = [{"anomalies": 3, "detected": d, "alerts": a, "true_alerts": t, "days": 1.0}
            for d, a, t in [(2, 5, 2), (3, 4, 3), (1, 6, 1), (2, 2, 2)]]
    cmp = backtest.compare(rows, rows)
    assert all(v["diff"] == 0 and not v["significant"] for v in cmp.values())
    assert backtest.verdict(cmp).startswith("No significant difference")


def test_backtest_rejects_bad_config():
    with pytest.raises(ValueError):
        backtest.clean_config({"multiplier": 0}, "server", DetectorParams())
    with pytest.raises(ValueError):
        backtest.clean_config({"bogus": 1}, "server", DetectorParams())


@pytest.mark.skipif(not HAS_DATA, reason="datasets not downloaded")
def test_detector_beats_chance_on_a_real_pump_run():
    from app.ml.datasets import load_skab
    from app.settings_store import default_params
    s = load_skab(DATA_DIR, "valve2/0")
    p = default_params("pump")
    det = Detector(s.metrics, p).fit(s.baseline)
    scores, _ = det.score_series(s.stream)
    c = counts(find_alerts(scores, det.threshold, p.min_len, p.gap), s.labels)
    assert c["detected"] >= 1 and c["true_alerts"] >= 1
