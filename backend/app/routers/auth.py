from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import serializers as S
from ..auth import current_user, issue_token, verify_password
from ..db import get_db
from ..models import User

router = APIRouter(prefix="/api", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong username or password")
    return {"token": issue_token(db, user), "user": S.user(user)}


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return S.user(user)


@router.get("/users")
def users(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return [S.user(u) for u in db.scalars(select(User).order_by(User.display_name))]
