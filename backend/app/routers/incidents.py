from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import engine
from .. import serializers as S
from ..auth import current_user
from ..db import get_db
from ..models import Alert, Incident, Reading, User

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


def _load(db: Session, incident_id: int) -> Incident:
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, "Unknown incident")
    return inc


@router.get("")
def list_incidents(status: str | None = Query(None, pattern="^(open|acknowledged|resolved|active)$"),
                   service_id: int | None = None, limit: int = Query(100, ge=1, le=500),
                   _: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Incident).options(selectinload(Incident.alerts).selectinload(Alert.asset))
    if status == "active":
        q = q.where(Incident.status != "resolved")
    elif status:
        q = q.where(Incident.status == status)
    if service_id:
        q = q.where(Incident.service_id == service_id)
    # Active work first: worst severity, then oldest.
    if status in ("active", "open", "acknowledged"):
        q = q.order_by(Incident.severity, Incident.opened_at)
    else:
        q = q.order_by(Incident.opened_at.desc())
    return [S.incident_summary(i) for i in db.scalars(q.limit(limit))]


@router.get("/{incident_id}")
def get_incident(incident_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    return S.incident_detail(db, _load(db, incident_id))


@router.get("/{incident_id}/series")
def incident_series(incident_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """One chart per affected asset: scores and its top metrics' values
    from shortly before its first alert to shortly after its last, with
    each alert's span so the UI can shade it."""
    inc = _load(db, incident_id)
    by_asset: dict[int, list[Alert]] = {}
    for alert in inc.alerts:
        by_asset.setdefault(alert.asset_id, []).append(alert)
    out = []
    for alerts in by_asset.values():
        a = alerts[0].asset
        start = min(x.started_at for x in alerts)
        end = max((x.ended_at or a.last_seen or x.started_at) for x in alerts)
        pad = max((end - start) * 0.25, timedelta(minutes=5) if a.kind == "server" else timedelta(seconds=60))
        rows = db.scalars(select(Reading).where(Reading.asset_id == a.id, Reading.ts >= start - pad,
                                                Reading.ts <= end + pad).order_by(Reading.ts)).all()
        step = max(1, len(rows) // 600)  # keep charts light
        rows = rows[::step]
        # Combine contributions over all of this asset's alerts.
        combined = Alert(contrib_sum=[sum(v) for v in zip(*[x.contrib_sum for x in alerts])],
                         n_points=sum(x.n_points for x in alerts))
        top = engine.top_metrics(a, combined, 3)
        idx = [a.metrics.index(t["metric"]) for t in top]
        out.append({
            "asset": a.name, "asset_id": a.id, "threshold": alerts[-1].threshold,
            "spans": [{"start": S.iso(x.started_at), "end": S.iso(x.ended_at), "active": x.is_open} for x in alerts],
            "top_metrics": top,
            "points": [{"ts": S.iso(r.ts), "score": r.score, **{f"m{j}": r.values[i] for j, i in enumerate(idx)}}
                       for r in rows],
        })
    return out


class VersionIn(BaseModel):
    version: int | None = None


class AssignIn(VersionIn):
    user_id: int


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ResolveIn(VersionIn):
    resolution: str = Field(pattern="^(real|false_alarm|planned_work)$")
    root_cause: str = Field("", max_length=4000)


def _act(fn):
    try:
        return fn()
    except engine.Conflict as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/{incident_id}/acknowledge")
def acknowledge(incident_id: int, body: VersionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _load(db, incident_id)
    return S.incident_detail(db, _act(lambda: engine.acknowledge(db, inc, user, body.version)))


@router.post("/{incident_id}/assign")
def assign(incident_id: int, body: AssignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _load(db, incident_id)
    target = db.get(User, body.user_id)
    if target is None:
        raise HTTPException(404, "Unknown user")
    return S.incident_detail(db, _act(lambda: engine.assign(db, inc, target, user, body.version)))


@router.post("/{incident_id}/notes")
def note(incident_id: int, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _load(db, incident_id)
    return S.incident_detail(db, engine.add_note(db, inc, user, body.text.strip()))


@router.post("/{incident_id}/resolve")
def resolve(incident_id: int, body: ResolveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = _load(db, incident_id)
    return S.incident_detail(db, _act(lambda: engine.resolve(db, inc, user, body.resolution,
                                                              body.root_cause.strip(), body.version)))
