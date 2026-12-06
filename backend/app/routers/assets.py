import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import engine
from .. import serializers as S
from ..auth import admin_user, current_user
from ..db import get_db
from ..models import Alert, Asset, Reading, Service, User
from ..settings_store import default_params

router = APIRouter(prefix="/api", tags=["assets"], dependencies=[Depends(current_user)])


@router.get("/services")
def services(db: Session = Depends(get_db)):
    out = []
    for s in db.scalars(select(Service).options(selectinload(Service.assets)).order_by(Service.name)):
        out.append({"id": s.id, "name": s.name, "description": s.description,
                    "assets": [S.asset(a) for a in s.assets]})
    return out


class ServiceIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = ""


@router.post("/services", status_code=201)
def create_service(body: ServiceIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.scalar(select(Service).where(Service.name == body.name)):
        raise HTTPException(409, "A service with this name exists")
    s = Service(name=body.name, description=body.description)
    db.add(s)
    db.commit()
    return {"id": s.id, "name": s.name, "description": s.description, "assets": []}


class AssetIn(BaseModel):
    name: str = Field(min_length=2, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    kind: str = Field(pattern="^(server|pump)$")
    service_id: int
    metrics: list[str] = Field(min_length=1, max_length=200)
    metric_labels: dict[str, str] = {}


@router.post("/assets", status_code=201)
def create_asset(body: AssetIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.get(Service, body.service_id) is None:
        raise HTTPException(404, "Unknown service")
    if db.scalar(select(Asset).where(Asset.name == body.name)):
        raise HTTPException(409, "An asset with this name exists")
    if len(set(body.metrics)) != len(body.metrics):
        raise HTTPException(422, "Metric names must be unique")
    a = Asset(name=body.name, kind=body.kind, service_id=body.service_id, metrics=body.metrics,
              metric_labels=body.metric_labels, status="learning")
    db.add(a)
    db.commit()
    return S.asset(a)


@router.get("/assets")
def assets(db: Session = Depends(get_db)):
    return [S.asset(a) for a in db.scalars(select(Asset).order_by(Asset.name))]


def _get(db: Session, asset_id: int) -> Asset:
    a = db.get(Asset, asset_id)
    if a is None:
        raise HTTPException(404, "Unknown asset")
    return a


@router.get("/assets/{asset_id}")
def asset(asset_id: int, db: Session = Depends(get_db)):
    a = _get(db, asset_id)
    alerts = db.scalars(select(Alert).where(Alert.asset_id == a.id).order_by(Alert.started_at.desc()).limit(20)).all()
    return {**S.asset(a), "alerts": [S.alert(x, with_asset=False) for x in alerts]}


@router.get("/assets/{asset_id}/readings")
def readings(asset_id: int, limit: int = Query(300, ge=10, le=3000), db: Session = Depends(get_db)):
    a = _get(db, asset_id)
    rows = db.scalars(select(Reading).where(Reading.asset_id == a.id).order_by(Reading.id.desc()).limit(limit)).all()
    rows.reverse()
    return {"metrics": a.metrics, "threshold": a.threshold,
            "points": [{"ts": S.iso(r.ts), "score": r.score, "above": r.above, "values": r.values} for r in rows]}


class RecalibrateIn(BaseModel):
    points: int = Field(500, ge=50, le=3000)


@router.post("/assets/{asset_id}/recalibrate")
def recalibrate(asset_id: int, body: RecalibrateIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Refit the detector on the asset's most recent readings, e.g. after
    maintenance changes what normal looks like."""
    a = _get(db, asset_id)
    rows = db.scalars(select(Reading).where(Reading.asset_id == a.id).order_by(Reading.id.desc()).limit(body.points)).all()
    if len(rows) < 50:
        raise HTTPException(422, "Need at least 50 stored readings to recalibrate")
    try:
        engine.calibrate(db, a, np.array([r.values for r in reversed(rows)], float), default_params(a.kind))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return S.asset(a)


@router.post("/assets/{asset_id}/reset-threshold")
def reset_threshold(asset_id: int, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    return S.asset(engine.reset_threshold(db, _get(db, asset_id)))
