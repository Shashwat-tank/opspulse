"""Shape database rows into API responses."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import engine
from .models import Alert, Asset, Incident, User


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def user(u: User | None) -> dict | None:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role} if u else None


def asset(a: Asset) -> dict:
    return {
        "id": a.id, "name": a.name, "kind": a.kind, "service_id": a.service_id,
        "service": a.service.name if a.service else None,
        "metrics": a.metrics, "metric_labels": a.metric_labels or {},
        "status": a.status, "last_score": a.last_score, "last_seen": iso(a.last_seen),
        "threshold": a.threshold, "base_threshold": a.base_threshold,
        "baseline_points": a.baseline_points, "calibrated_at": iso(a.calibrated_at),
        "method": (a.detector or {}).get("params", {}).get("method"),
        "params": (a.detector or {}).get("params"), "source": a.source,
    }


def alert(a: Alert, with_asset: bool = True) -> dict:
    out = {
        "id": a.id, "asset_id": a.asset_id, "incident_id": a.incident_id,
        "started_at": iso(a.started_at), "ended_at": iso(a.ended_at), "is_open": a.is_open,
        "threshold": a.threshold, "peak_score": a.peak_score,
        "peak_ratio": round(a.peak_score / a.threshold, 2) if a.threshold else None,
        "top_metrics": engine.top_metrics(a.asset, a),
    }
    if with_asset:
        out["asset"] = a.asset.name
        out["asset_kind"] = a.asset.kind
    return out


def _minutes(a: datetime | None, b: datetime | None) -> float | None:
    return round((b - a).total_seconds() / 60, 1) if a and b else None


def incident_summary(i: Incident) -> dict:
    assets = sorted({a.asset.name for a in i.alerts})
    return {
        "id": i.id, "title": i.title, "service": i.service.name, "service_id": i.service_id,
        "status": i.status, "severity": i.severity, "opened_at": iso(i.opened_at),
        "acknowledged_at": iso(i.acknowledged_at), "resolved_at": iso(i.resolved_at),
        "assignee": user(i.assignee), "escalated": i.escalated, "resolution": i.resolution,
        "assets": assets, "alert_count": len(i.alerts), "active_alerts": sum(a.is_open for a in i.alerts),
        "minutes_to_ack": _minutes(i.opened_at, i.acknowledged_at),
        "minutes_to_resolve": _minutes(i.opened_at, i.resolved_at),
        "version": i.version,
    }


def incident_detail(db: Session, i: Incident) -> dict:
    out = incident_summary(i)
    out["root_cause"] = i.root_cause
    out["alerts"] = [alert(a) for a in i.alerts]
    out["events"] = [{"id": e.id, "at": iso(e.at), "kind": e.kind, "message": e.message,
                      "user": e.user.display_name if e.user else None} for e in i.events]
    return out
