from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import engine
from .. import serializers as S
from ..auth import admin_user, current_user
from ..db import get_db
from ..models import OnCallShift, User, utcnow

router = APIRouter(prefix="/api/oncall", tags=["on-call"])


def _shift(s: OnCallShift) -> dict:
    return {"id": s.id, "role": s.role, "user": S.user(s.user), "starts_at": S.iso(s.starts_at), "ends_at": S.iso(s.ends_at)}


@router.get("")
def schedule(_: User = Depends(current_user), db: Session = Depends(get_db)):
    now = utcnow()
    shifts = db.scalars(select(OnCallShift).where(OnCallShift.ends_at > now).order_by(OnCallShift.starts_at).limit(60)).all()
    return {"primary": S.user(engine.on_call(db, "primary")), "secondary": S.user(engine.on_call(db, "secondary")),
            "shifts": [_shift(s) for s in shifts]}


class ShiftIn(BaseModel):
    user_id: int
    role: str = Field(pattern="^(primary|secondary)$")
    starts_at: datetime
    ends_at: datetime


@router.post("/shifts", status_code=201)
def add_shift(body: ShiftIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    start, end = body.starts_at.replace(tzinfo=None), body.ends_at.replace(tzinfo=None)
    if end <= start:
        raise HTTPException(422, "Shift must end after it starts")
    if db.get(User, body.user_id) is None:
        raise HTTPException(404, "Unknown user")
    overlap = db.scalar(select(OnCallShift).where(OnCallShift.role == body.role, OnCallShift.starts_at < end,
                                                  OnCallShift.ends_at > start))
    if overlap:
        raise HTTPException(409, f"Overlaps an existing {body.role} shift for {overlap.user.display_name}")
    s = OnCallShift(user_id=body.user_id, role=body.role, starts_at=start, ends_at=end)
    db.add(s)
    db.commit()
    return _shift(s)


@router.delete("/shifts/{shift_id}", status_code=204)
def delete_shift(shift_id: int, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(OnCallShift, shift_id)
    if s is None:
        raise HTTPException(404, "Unknown shift")
    db.delete(s)
    db.commit()
