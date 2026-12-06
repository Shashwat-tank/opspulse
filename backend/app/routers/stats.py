from datetime import timedelta
from statistics import median

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .. import telemetry
from ..auth import current_user
from ..db import get_db
from ..models import Alert, Asset, Incident, Reading, Service, utcnow
from ..settings_store import evaluation

router = APIRouter(prefix="/api/stats", tags=["stats"], dependencies=[Depends(current_user)])


def _hour_buckets(times, now, hours=24):
    start = (now - timedelta(hours=hours - 1)).replace(minute=0, second=0, microsecond=0)
    buckets = {start + timedelta(hours=h): 0 for h in range(hours)}
    for t in times:
        k = t.replace(minute=0, second=0, microsecond=0)
        if k in buckets:
            buckets[k] += 1
    return [{"hour": k.isoformat() + "Z", "count": v} for k, v in buckets.items()]


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    now = utcnow()
    week = now - timedelta(days=7)
    recent = db.scalars(select(Incident).where(Incident.opened_at >= week)).all()
    active = [i for i in db.scalars(select(Incident).where(Incident.status != "resolved"))]
    acks = [(i.acknowledged_at - i.opened_at).total_seconds() / 60 for i in recent if i.acknowledged_at]
    fixes = [(i.resolved_at - i.opened_at).total_seconds() / 60 for i in recent if i.resolved_at]
    resolved = [i for i in recent if i.status == "resolved"]
    false_alarms = sum(i.resolution == "false_alarm" for i in resolved)
    alert_times = db.scalars(select(Alert.started_at).where(Alert.started_at >= now - timedelta(hours=24))).all()
    incident_times = [i.opened_at for i in recent if i.opened_at >= now - timedelta(hours=24)]
    services = []
    for s in db.scalars(select(Service).options(selectinload(Service.assets)).order_by(Service.name)):
        services.append({
            "id": s.id, "name": s.name, "description": s.description,
            "assets": [{"id": a.id, "name": a.name, "status": a.status, "kind": a.kind,
                        "score_ratio": round(a.last_score / a.threshold, 2) if a.last_score is not None and a.threshold else None}
                       for a in s.assets],
            "active_incidents": sum(i.service_id == s.id for i in active),
        })
    per_min = db.scalar(select(func.count()).select_from(Reading).where(Reading.ts >= now - timedelta(seconds=60))) or 0
    return {
        "active_incidents": len(active),
        "by_severity": {str(k): sum(i.severity == k for i in active) for k in (1, 2, 3)},
        "unacknowledged": sum(i.status == "open" for i in active),
        "week": {
            "incidents": len(recent),
            "mtta_minutes": round(median(acks), 1) if acks else None,
            "mttr_minutes": round(median(fixes), 1) if fixes else None,
            "resolved": len(resolved),
            "false_alarm_rate": round(false_alarms / len(resolved), 3) if resolved else None,
        },
        "alerts_per_hour": _hour_buckets(alert_times, now),
        "incidents_per_hour": _hour_buckets(incident_times, now),
        "services": services,
        "readings_last_minute": per_min,
        "assets_anomalous": db.scalar(select(func.count()).select_from(Asset).where(Asset.status == "anomalous")) or 0,
    }


@router.get("/system")
def system(db: Session = Depends(get_db)):
    def total(counter, label):
        for m in counter.collect():
            for s in m.samples:
                if s.name.endswith("_total") and s.labels.get("result", label) == label:
                    return s.value
        return 0.0
    q = lambda h, p: (round(v * 1000, 1) if (v := telemetry.histogram_quantile(h, p)) is not None else None)
    return {
        "readings_accepted": total(telemetry.READINGS, "accepted"),
        "readings_rejected": total(telemetry.READINGS, "rejected"),
        "ingest_batch_ms_p50": q(telemetry.INGEST_SECONDS, 0.5),
        "ingest_batch_ms_p95": q(telemetry.INGEST_SECONDS, 0.95),
        "api_ms_p50": q(telemetry.HTTP_SECONDS, 0.5),
        "api_ms_p95": q(telemetry.HTTP_SECONDS, 0.95),
        "alerts_opened": total(telemetry.ALERTS, ""),
        "incidents_opened": total(telemetry.INCIDENTS, ""),
        "stored_readings": db.scalar(select(func.count()).select_from(Reading)) or 0,
    }


@router.get("/model")
def model():
    ev = evaluation()
    if ev is None:
        raise HTTPException(404, "No evaluation found. Run: python -m app.ml.train")
    return {k: v for k, v in ev.items() if k != "tuning"}
