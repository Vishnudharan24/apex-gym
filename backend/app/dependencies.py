import uuid

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models
from .database import get_db
from .security import decode_access_token


def current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> models.User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_access_token(authorization[7:])
        if claims.get("token_use") != "access":
            raise ValueError("Wrong token use")
        user_id = uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise HTTPException(401, "Invalid access token", headers={"WWW-Authenticate": "Bearer"}) from exc
    user = db.get(models.User, user_id)
    if not user or not user.is_active or user.token_version != claims.get("token_version"):
        raise HTTPException(401, "Invalid access token", headers={"WWW-Authenticate": "Bearer"})
    return user


def gym_access(db: Session, user: models.User, gym_id: uuid.UUID, roles: set[str] | None = None) -> models.GymUser:
    membership = db.scalar(
        select(models.GymUser).where(
            models.GymUser.gym_id == gym_id,
            models.GymUser.user_id == user.id,
            models.GymUser.status == "active",
        )
    )
    if not membership:
        raise HTTPException(404, "Gym not found")
    if roles and membership.role not in roles:
        raise HTTPException(403, "Insufficient permission")
    return membership


def member_access(db: Session, user: models.User, gym_id: uuid.UUID) -> tuple[models.GymMemberAccount, models.Member]:
    account = db.scalar(
        select(models.GymMemberAccount).where(
            models.GymMemberAccount.gym_id == gym_id,
            models.GymMemberAccount.user_id == user.id,
            models.GymMemberAccount.status == "active",
        )
    )
    if not account:
        raise HTTPException(404, "Member account not found")
    member = db.scalar(
        select(models.Member).where(
            models.Member.gym_id == gym_id,
            models.Member.id == account.member_id,
            models.Member.status != "archived",
        )
    )
    if not member:
        raise HTTPException(404, "Member account not found")
    return account, member


def get_gym(db: Session, gym_id: uuid.UUID) -> models.Gym:
    gym = db.get(models.Gym, gym_id)
    if not gym:
        raise HTTPException(404, "Gym not found")
    return gym
