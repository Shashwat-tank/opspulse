import logging
import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import serializers as S
from ..auth import current_user
from ..config import settings
from ..db import SessionLocal, get_db
from ..ml import backtest as bt
from ..models import Backtest, User, utcnow
from ..settings_store import default_params

router = APIRouter(prefix="/api/backtests", tags=["backtests"])
log = logging.getLogger("opspulse.backtests")


def _out(b: Backtest, full: bool = False) -> dict:
    d = {"id": b.id, "name": b.name, "kind": b.kind, "status": b.status, "config_a": b.config_a,
         "config_b": b.config_b, "created_at": S.iso(b.created_at), "finished_at": S.iso(b.finished_at),
         "error": b.error, "verdict": (b.results or {}).get("verdict")}
    if full:
        d["results"] = b.results
    return d


class BacktestIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern="^(server|pump)$")
    config_a: dict = {}
    config_b: dict
    split: str = Field("eval", pattern="^(dev|eval)$")


_one_at_a_time = threading.Lock()  # backtests are memory-heavy; never run two together


def _run(backtest_id: int, split: str, limit: int | None) -> None:
    with _one_at_a_time, SessionLocal() as db:
        b = db.get(Backtest, backtest_id)
        try:
            b.results = bt.run(settings.data_dir, b.kind, b.config_a, b.config_b, default_params(b.kind), split, limit)
            b.status = "done"
        except Exception as e:  # report any failure on the backtest itself
            log.exception("backtest %s failed", backtest_id)
            b.status, b.error = "failed", str(e)
        b.finished_at = utcnow()
        db.commit()


# Tests set this to keep runs small; None means every labelled asset.
ASSET_LIMIT: int | None = None
RUN_INLINE = False


@router.post("", status_code=202)
def create(body: BacktestIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    base = default_params(body.kind)
    for cfg in (body.config_a, body.config_b):
        try:
            bt.clean_config(cfg, body.kind, base)
        except (ValueError, TypeError) as e:
            raise HTTPException(422, str(e))
    if not (settings.data_dir / ("smd" if body.kind == "server" else "skab")).exists():
        raise HTTPException(503, "Labelled datasets are not available on this server")
    b = Backtest(name=body.name, kind=body.kind, config_a=body.config_a, config_b=body.config_b, created_by=user.id)
    db.add(b)
    db.commit()
    if RUN_INLINE:
        _run(b.id, body.split, ASSET_LIMIT)
        db.refresh(b)
    else:
        threading.Thread(target=_run, args=(b.id, body.split, ASSET_LIMIT), daemon=True).start()
    return _out(b)


@router.get("")
def list_backtests(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return [_out(b) for b in db.scalars(select(Backtest).order_by(Backtest.id.desc()).limit(50))]


@router.get("/{backtest_id}")
def get_backtest(backtest_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    b = db.get(Backtest, backtest_id)
    if b is None:
        raise HTTPException(404, "Unknown backtest")
    return _out(b, full=True)
