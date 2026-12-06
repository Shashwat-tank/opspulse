"""Endpoints for metric collectors (agents, SCADA gateways, scripts).
Authenticated with the shared ingest key, not a user login."""
from datetime import datetime

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import engine
from .. import serializers as S
from ..auth import ingest_key
from ..db import get_db
from ..ml.detector import DetectorParams
from ..models import Asset
from ..settings_store import default_params

router = APIRouter(prefix="/api", tags=["ingest"], dependencies=[Depends(ingest_key)])


class ReadingIn(BaseModel):
    asset: str
    ts: datetime | None = None
    values: dict[str, float | int | None]


class IngestIn(BaseModel):
    readings: list[ReadingIn] = Field(max_length=5000)


@router.post("/ingest")
def ingest(body: IngestIn, db: Session = Depends(get_db)):
    rows = [{"asset": r.asset, "ts": r.ts.replace(tzinfo=None) if r.ts else None, "values": r.values}
            for r in body.readings]
    return engine.ingest(db, rows)


class BaselineIn(BaseModel):
    """Readings from known-normal operation, one row per reading, columns in
    the asset's metric order."""
    rows: list[list[float]] = Field(min_length=50, max_length=100_000)


@router.post("/assets/{name}/baseline")
def upload_baseline(name: str, body: BaselineIn, db: Session = Depends(get_db)):
    asset = db.scalar(select(Asset).where(Asset.name == name))
    if asset is None:
        raise HTTPException(404, "Unknown asset")
    try:
        engine.calibrate(db, asset, np.array(body.rows, float), default_params(asset.kind))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return S.asset(asset)
