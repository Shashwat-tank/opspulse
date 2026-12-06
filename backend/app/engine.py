"""The live pipeline: readings in, scores out, alerts grouped into incidents.

ingest() is the hot path. For each reading it validates the values, updates
the asset's in-memory stream state (detector window and smoothed score),
stores the reading, and opens or closes alerts. A new alert either joins an
active incident for the same service or opens a new one, which pages the
primary on-call engineer.

Scoring state lives in memory per asset, behind one lock, and is rebuilt
from the latest stored readings after a restart.
"""
from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, defer

from . import telemetry
from .config import settings
from .ml.detector import FEEDBACK_CAP, FEEDBACK_STEP, WINDOW, Detector, DetectorParams, StreamState
from .models import Alert, Asset, Incident, IncidentEvent, OnCallShift, Reading, User, utcnow

log = logging.getLogger("opspulse.engine")

GROUP_WINDOW = timedelta(minutes=30)  # alerts this close in one service share an incident
KEEP_READINGS = 3000                  # per asset; older readings are pruned
FLUSH_EVERY = 10                      # open-alert stats are written every N points
_lock = threading.RLock()


@dataclass
class _Live:
    detector: Detector
    stream: StreamState
    above: int = 0
    below: int = 0
    run_start: datetime | None = None
    alert_id: int | None = None
    contrib_run: list = field(default_factory=list)
    last_ts: datetime | None = None
    # Open-alert stats are kept here and written to the database in batches
    # (every FLUSH_EVERY points and on close) rather than on every reading.
    peak: float = 0.0
    csum: np.ndarray | None = None
    n_points: int = 0
    incident_id: int | None = None
    band: int = 0
    pending: int = 0


_live: dict[int, _Live] = {}


def reset_state() -> None:
    with _lock:
        _live.clear()


# -- calibration -------------------------------------------------------
def calibrate(db: Session, asset: Asset, baseline: np.ndarray, params: DetectorParams) -> Asset:
    """Fit the asset's detector on readings from normal operation."""
    if baseline.ndim != 2 or baseline.shape[1] != len(asset.metrics):
        raise ValueError(f"Baseline must have {len(asset.metrics)} columns")
    if len(baseline) < 50:
        raise ValueError("Baseline needs at least 50 readings")
    if not np.isfinite(baseline).all():
        raise ValueError("Baseline contains missing or infinite values")
    det = Detector(list(asset.metrics), params).fit(baseline)
    with _lock:
        asset.detector = det.to_dict()
        asset.base_threshold = asset.threshold = det.threshold
        asset.baseline_points = int(len(baseline))
        asset.calibrated_at = utcnow()
        asset.status = "ok"
        _close_open_alert(db, asset, utcnow())
        _live.pop(asset.id, None)
        db.commit()
    return asset


def _live_for(db: Session, asset: Asset) -> _Live | None:
    st = _live.get(asset.id)
    if st is None:
        if asset.detector is None:
            return None
        det = Detector.from_dict(asset.detector)
        stream = StreamState(det, last_ema=asset.last_score)
        recent = db.scalars(select(Reading).where(Reading.asset_id == asset.id)
                            .order_by(Reading.ts.desc()).limit(WINDOW)).all()
        for r in reversed(recent):  # warm the window without changing the score
            stream.buf.append(det._z(np.array(r.values, float)[None, :])[0])
        st = _Live(det, stream)
        open_alert = db.scalar(select(Alert).where(Alert.asset_id == asset.id, Alert.is_open))
        if open_alert:
            _load_alert(st, open_alert)
        _live[asset.id] = st
    st.detector.threshold = asset.threshold
    return st


# -- ingestion ---------------------------------------------------------
def validate(asset: Asset, values: dict) -> list[float]:
    missing = [m for m in asset.metrics if m not in values]
    if missing:
        raise ValueError(f"missing metrics: {', '.join(missing[:5])}")
    out = []
    for m in asset.metrics:
        v = values[m]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{m} is not a finite number")
        out.append(float(v))
    return out


def ingest(db: Session, readings: list[dict]) -> dict:
    """readings: [{"asset": name, "ts": datetime | None, "values": {metric: number}}]"""
    accepted, rejected = 0, []
    with _lock, telemetry.INGEST_SECONDS.time():
        names = {r["asset"] for r in readings}
        # The detector JSON is large; it is only needed to rebuild live state.
        assets = {a.name: a for a in db.scalars(select(Asset).options(defer(Asset.detector), defer(Asset.metric_labels))
                                                .where(Asset.name.in_(names)))}
        for i, r in enumerate(readings):
            asset = assets.get(r["asset"])
            if asset is None:
                rejected.append({"index": i, "error": f"unknown asset {r['asset']!r}"})
                continue
            try:
                values = validate(asset, r["values"])
            except ValueError as e:
                rejected.append({"index": i, "error": f"{asset.name}: {e}"})
                continue
            ts = r.get("ts") or utcnow()
            _process(db, asset, ts, values)
            accepted += 1
        db.commit()
    telemetry.READINGS.labels("accepted").inc(accepted)
    telemetry.READINGS.labels("rejected").inc(len(rejected))
    return {"accepted": accepted, "rejected": rejected}


def _process(db: Session, asset: Asset, ts: datetime, values: list[float]) -> None:
    st = _live_for(db, asset)
    asset.last_seen = ts
    if st is None:  # not calibrated yet: store raw readings only
        db.add(Reading(asset_id=asset.id, ts=ts, values=values, score=0.0, above=False))
        return
    score, contrib = st.stream.update(np.array(values, float))
    st.last_ts = ts
    above = score > asset.threshold
    asset.last_score = score
    db.add(Reading(asset_id=asset.id, ts=ts, values=values, score=round(score, 5), above=above))
    p = st.detector.params

    if above:
        if st.above == 0:
            st.run_start, st.contrib_run = ts, []
        st.above += 1
        st.below = 0
        st.contrib_run.append(contrib)
        if st.alert_id is None and st.above >= p.min_len:
            _open_alert(db, asset, st, score)
        elif st.alert_id is not None:
            _extend_alert(db, st, score, contrib, asset.threshold)
    else:
        st.above = 0
        if st.alert_id is not None:
            st.below += 1
            _extend_alert(db, st, score, contrib, asset.threshold)
            if st.below >= p.gap:
                if st.pending:
                    _flush_alert(db, st)
                _close_open_alert(db, asset, ts)
                st.alert_id, st.below = None, 0
    asset.status = "anomalous" if st.alert_id is not None else "ok"


def _open_alert(db: Session, asset: Asset, st: _Live, score: float) -> None:
    c = np.sum(st.contrib_run, axis=0)
    alert = Alert(asset_id=asset.id, started_at=st.run_start, threshold=asset.threshold,
                  peak_score=score, contrib_sum=c.tolist(), n_points=len(st.contrib_run), is_open=True)
    db.add(alert)
    db.flush()
    telemetry.ALERTS.inc()
    _attach_to_incident(db, asset, alert, now=st.last_ts)
    _load_alert(st, alert)


def _band(ratio: float) -> int:
    return 2 if ratio >= 20 else 1 if ratio >= 3 else 0


def _load_alert(st: _Live, alert: Alert) -> None:
    st.alert_id, st.peak, st.n_points = alert.id, alert.peak_score, alert.n_points
    st.csum = np.array(alert.contrib_sum, float)
    st.incident_id = alert.incident_id
    st.band = _band(alert.peak_score / alert.threshold if alert.threshold > 0 else 1)
    st.pending = 0


def _flush_alert(db: Session, st: _Live) -> Alert | None:
    alert = db.get(Alert, st.alert_id)
    if alert is None:
        st.alert_id = None
        return None
    alert.peak_score, alert.n_points = st.peak, st.n_points
    alert.contrib_sum = st.csum.tolist()
    st.pending = 0
    return alert


def _extend_alert(db: Session, st: _Live, score: float, contrib: np.ndarray, threshold: float) -> None:
    st.peak = max(st.peak, score)
    st.csum = st.csum + contrib
    st.n_points += 1
    st.pending += 1
    band = _band(st.peak / threshold if threshold > 0 else 1)
    if band > st.band or st.pending >= FLUSH_EVERY:
        alert = _flush_alert(db, st)
        if alert is not None and band > st.band and st.incident_id:
            inc = db.get(Incident, st.incident_id)
            if inc and inc.status != "resolved":
                db.flush()
                _raise_severity(db, inc, st.last_ts)
        st.band = max(st.band, band)


def _close_open_alert(db: Session, asset: Asset, ts: datetime) -> None:
    alert = db.scalar(select(Alert).where(Alert.asset_id == asset.id, Alert.is_open))
    if alert is None:
        return
    alert.is_open, alert.ended_at = False, ts
    if alert.incident_id:
        inc = db.get(Incident, alert.incident_id)
        if inc and inc.status != "resolved":
            _event(db, inc, "alert_cleared", f"{asset.name} is back within its normal range", at=ts)


def top_metrics(asset: Asset, alert: Alert, k: int = 5) -> list[dict]:
    share = np.array(alert.contrib_sum) / max(alert.n_points, 1)
    share = share / max(share.sum(), 1e-12)
    order = np.argsort(-share)[:k]
    labels = asset.metric_labels or {}
    return [{"metric": asset.metrics[i], "label": labels.get(asset.metrics[i], asset.metrics[i]),
             "share": round(float(share[i]), 4)} for i in order]


# -- incidents ---------------------------------------------------------
def _event(db: Session, inc: Incident, kind: str, message: str, user: User | None = None,
           at: datetime | None = None) -> None:
    db.add(IncidentEvent(incident_id=inc.id, kind=kind, message=message, user_id=user.id if user else None,
                         at=at or utcnow()))


def on_call(db: Session, role: str, at: datetime | None = None) -> User | None:
    at = at or utcnow()
    shift = db.scalar(select(OnCallShift).where(OnCallShift.role == role, OnCallShift.starts_at <= at,
                                                OnCallShift.ends_at > at).order_by(OnCallShift.starts_at.desc()))
    return shift.user if shift else None


def _attach_to_incident(db: Session, asset: Asset, alert: Alert, now: datetime | None = None) -> None:
    now = now or utcnow()
    inc = db.scalar(select(Incident).where(Incident.service_id == asset.service_id,
                                           Incident.status != "resolved",
                                           Incident.opened_at >= now - GROUP_WINDOW)
                    .order_by(Incident.opened_at.desc()))
    top = top_metrics(asset, alert, 1)[0]["label"]
    if inc is None:
        inc = Incident(title=f"Anomaly on {asset.name}: {top}", service_id=asset.service_id,
                       severity=3, opened_at=now, status="open")
        db.add(inc)
        db.flush()
        telemetry.INCIDENTS.inc()
        _event(db, inc, "opened", f"Opened from an alert on {asset.name} (most unusual: {top})", at=now)
        primary = on_call(db, "primary", now)
        if primary:
            inc.assignee_id = primary.id
            _event(db, inc, "paged", f"Paged {primary.display_name} (primary on-call)", at=now)
    else:
        _event(db, inc, "alert_joined", f"New alert on {asset.name} joined this incident (most unusual: {top})", at=now)
    alert.incident_id = inc.id
    db.flush()
    _raise_severity(db, inc, now)


def _raise_severity(db: Session, inc: Incident, at: datetime | None = None) -> None:
    """Severity only ever goes up while an incident is active."""
    alerts = db.scalars(select(Alert).where(Alert.incident_id == inc.id)).all()
    n_assets = len({a.asset_id for a in alerts})
    ratio = max((a.peak_score / a.threshold for a in alerts if a.threshold > 0), default=1)
    # SEV1: very far outside normal, or several assets clearly abnormal at once.
    if ratio >= 20 or (n_assets >= 3 and ratio >= 3):
        sev = 1
    elif ratio >= 3 or n_assets >= 2:
        sev = 2
    else:
        sev = 3
    if sev < inc.severity:
        _event(db, inc, "severity", f"Severity raised to SEV{sev} ({n_assets} asset(s), peak {ratio:.1f}x threshold)", at=at)
        inc.severity = sev


class Conflict(Exception):
    pass


def _check_version(inc: Incident, version: int | None) -> None:
    if version is not None and version != inc.version:
        raise Conflict("This incident was changed by someone else. Reload and try again.")
    inc.version += 1


def acknowledge(db: Session, inc: Incident, user: User, version: int | None = None,
                at: datetime | None = None) -> Incident:
    if inc.status != "open":
        raise Conflict(f"Incident is already {inc.status}")
    _check_version(inc, version)
    at = at or utcnow()
    inc.status, inc.acknowledged_at = "acknowledged", at
    inc.assignee_id = user.id
    _event(db, inc, "acknowledged", f"Acknowledged by {user.display_name}", user, at)
    db.commit()
    return inc


def assign(db: Session, inc: Incident, assignee: User, by: User, version: int | None = None) -> Incident:
    if inc.status == "resolved":
        raise Conflict("Incident is resolved")
    _check_version(inc, version)
    inc.assignee_id = assignee.id
    _event(db, inc, "assigned", f"{by.display_name} assigned this to {assignee.display_name}", by)
    db.commit()
    return inc


def add_note(db: Session, inc: Incident, user: User, text: str) -> Incident:
    _event(db, inc, "note", text, user)
    db.commit()
    return inc


def resolve(db: Session, inc: Incident, user: User, resolution: str, root_cause: str = "",
            version: int | None = None, at: datetime | None = None) -> Incident:
    if resolution not in ("real", "false_alarm", "planned_work"):
        raise ValueError("resolution must be real, false_alarm or planned_work")
    if inc.status == "resolved":
        raise Conflict("Incident is already resolved")
    _check_version(inc, version)
    now = at or utcnow()
    inc.status, inc.resolved_at, inc.resolution = "resolved", now, resolution
    inc.root_cause = root_cause or None
    if inc.acknowledged_at is None:
        inc.acknowledged_at = now
    label = {"real": "a real issue", "false_alarm": "a false alarm", "planned_work": "planned work"}[resolution]
    _event(db, inc, "resolved", f"Resolved by {user.display_name} as {label}" + (f": {root_cause}" if root_cause else ""), user, now)
    if resolution == "false_alarm":
        # Feedback: make each involved asset's detector less sensitive.
        with _lock:
            for asset_id in sorted({a.asset_id for a in inc.alerts}):
                asset = db.get(Asset, asset_id)
                new = min(asset.threshold * FEEDBACK_STEP, asset.base_threshold * FEEDBACK_CAP)
                if new > asset.threshold:
                    _event(db, inc, "tuned", f"{asset.name} threshold raised {asset.threshold:.3g} -> {new:.3g} "
                                             f"after a false alarm", at=now)
                    asset.threshold = new
    db.commit()
    return inc


def reset_threshold(db: Session, asset: Asset) -> Asset:
    with _lock:
        asset.threshold = asset.base_threshold
        db.commit()
    return asset


def escalate_overdue(db: Session, now: datetime | None = None) -> int:
    """Page the secondary for incidents nobody acknowledged in time."""
    now = now or utcnow()
    cutoff = now - timedelta(seconds=settings.escalation_seconds)
    overdue = db.scalars(select(Incident).where(Incident.status == "open", Incident.escalated.is_(False),
                                                Incident.opened_at <= cutoff)).all()
    for inc in overdue:
        inc.escalated = True
        secondary = on_call(db, "secondary", now)
        mins = settings.escalation_seconds // 60
        if secondary:
            inc.assignee_id = secondary.id
            _event(db, inc, "escalated", f"Not acknowledged within {mins} min; paged {secondary.display_name} (secondary)", at=now)
        else:
            _event(db, inc, "escalated", f"Not acknowledged within {mins} min; no secondary on call", at=now)
    db.commit()
    return len(overdue)


def prune(db: Session) -> int:
    removed = 0
    for asset_id in db.scalars(select(Asset.id)):
        cutoff = db.scalar(select(Reading.id).where(Reading.asset_id == asset_id)
                           .order_by(Reading.id.desc()).offset(KEEP_READINGS).limit(1))
        if cutoff:
            removed += db.execute(delete(Reading).where(Reading.asset_id == asset_id, Reading.id <= cutoff)).rowcount
    db.commit()
    return removed


def open_incident_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Incident).where(Incident.status != "resolved")) or 0
