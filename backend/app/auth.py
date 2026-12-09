import os
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import Lock

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, schemas
from .database import get_db
from .dependencies import current_user
from .security import create_access_token, digest, hash_password, new_secret, verify_login_password, verify_password

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
REFRESH_COOKIE = "__Host-refresh"
CSRF_COOKIE = "__Host-csrf"
_rate_lock = Lock()
_attempts: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(request: Request, key: str, limit: int = 12, window: int = 60) -> None:
    now = time.monotonic()
    bucket = f"{request.client.host if request.client else 'unknown'}:{key}"
    with _rate_lock:
        attempts = _attempts[bucket]
        while attempts and attempts[0] <= now - window:
            attempts.popleft()
        if len(attempts) >= limit:
            raise HTTPException(429, "Too many requests")
        attempts.append(now)


def _token_envelope(user: models.User) -> dict:
    return {
        "user": {"id": str(user.id), "email": user.email},
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "expires_in": 600,
    }


def _secure_cookie() -> bool:
    return os.getenv("COOKIE_SECURE", "true").lower() not in {"0", "false", "no"}


def _set_cookies(response: Response, refresh: str, expires_at: datetime | None = None) -> None:
    csrf = new_secret()
    secure = _secure_cookie()
    max_age = max(0, int((_utc(expires_at) - datetime.now(timezone.utc)).total_seconds())) if expires_at else 30 * 86400
    response.set_cookie(REFRESH_COOKIE, refresh, max_age=max_age, httponly=True, secure=secure, samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=secure, samesite="lax", path="/")


def _clear_cookies(response: Response) -> None:
    secure = _secure_cookie()
    response.delete_cookie(REFRESH_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure, httponly=False, samesite="lax")


def _allowed_origins() -> set[str]:
    configured = os.getenv("CSRF_TRUSTED_ORIGINS") or os.getenv("ALLOWED_ORIGINS") or os.getenv("CORS_ORIGINS", "http://localhost:5173")
    return {value.strip().rstrip("/") for value in configured.split(",") if value.strip()}


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def require_cookie_csrf(request: Request, x_csrf_token: str | None, csrf_cookie: str | None) -> None:
    origin = (request.headers.get("origin") or "").rstrip("/")
    if not origin or origin not in _allowed_origins():
        raise HTTPException(403, "Origin is not allowed")
    if not x_csrf_token or not csrf_cookie or not secrets.compare_digest(x_csrf_token, csrf_cookie):
        raise HTTPException(403, "CSRF validation failed")


def _new_refresh_session(db: Session, user_id: uuid.UUID, family_id: uuid.UUID, expires_at: datetime, user_agent: str | None) -> tuple[models.RefreshSession, str]:
    raw = new_secret()
    row = models.RefreshSession(
        user_id=user_id, family_id=family_id, token_hash=digest(raw),
        expires_at=expires_at, user_agent=(user_agent or "")[:512] or None,
    )
    db.add(row)
    return row, raw


def _start_session(db: Session, user: models.User, request: Request) -> tuple[str, datetime]:
    raw = new_secret()
    expires_at = datetime.now(timezone.utc) + timedelta(days=30)
    db.add(models.RefreshSession(
        user_id=user.id, family_id=uuid.uuid4(), token_hash=digest(raw),
        expires_at=expires_at,
        user_agent=(request.headers.get("user-agent") or "")[:512] or None,
    ))
    db.commit()
    return raw, expires_at


@router.post("/register", status_code=201)
def register(payload: schemas.RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    rate_limit(request, "register", 5)
    normalized = payload.email.strip().casefold()
    if db.scalar(select(models.User.id).where(models.User.email_normalized == normalized)):
        raise HTTPException(409, "An account with this email already exists")
    user = models.User(email=payload.email.strip(), email_normalized=normalized, display_name=payload.owner_name.strip(), password_hash=hash_password(payload.password))
    gym = models.Gym(name=payload.gym_name.strip(), timezone=payload.timezone)
    db.add_all([user, gym])
    try:
        db.flush()
        db.add(models.GymUser(gym_id=gym.id, user_id=user.id, role="owner", status="active"))
        result = _token_envelope(user)
        db.commit()
        db.refresh(user)
        db.refresh(gym)
        refresh, expires_at = _start_session(db, user, request)
    except RuntimeError as exc:
        db.rollback()
        raise HTTPException(503, "Authentication signing key is not configured") from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists") from exc
    response.status_code = 201
    _set_cookies(response, refresh, expires_at)
    result["gym"] = {"id": str(gym.id), "name": gym.name, "timezone": gym.timezone}
    return result


@router.post("/login")
def login(payload: schemas.LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    rate_limit(request, "login", 10)
    normalized = payload.email.strip().casefold()
    user = db.scalar(select(models.User).where(models.User.email_normalized == normalized))
    valid_password = verify_login_password(user.password_hash if user else None, payload.password)
    if not user or not user.is_active or not valid_password:
        raise HTTPException(401, "Invalid email or password")
    try:
        result = _token_envelope(user)
    except RuntimeError as exc:
        raise HTTPException(503, "Authentication signing key is not configured") from exc
    refresh, expires_at = _start_session(db, user, request)
    _set_cookies(response, refresh, expires_at)
    return result


@router.post("/refresh")
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
):
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise HTTPException(401, "Refresh session is invalid")
    require_cookie_csrf(request, x_csrf_token, request.cookies.get(CSRF_COOKIE))
    rate_limit(request, "refresh", 20)
    session = db.scalar(select(models.RefreshSession).where(models.RefreshSession.token_hash == digest(raw)).with_for_update())
    if not session:
        raise HTTPException(401, "Refresh session is invalid")
    now = datetime.now(timezone.utc)
    if session.revoked_at is not None:
        db.execute(update(models.RefreshSession).where(models.RefreshSession.family_id == session.family_id).values(revoked_at=now))
        db.commit()
        raise HTTPException(401, "Refresh session reuse detected")
    user = db.get(models.User, session.user_id)
    if not user or not user.is_active or _utc(session.expires_at) <= now:
        db.execute(update(models.RefreshSession).where(models.RefreshSession.family_id == session.family_id).values(revoked_at=now))
        db.commit()
        raise HTTPException(401, "Refresh session is invalid")
    try:
        result = _token_envelope(user)
    except RuntimeError as exc:
        raise HTTPException(503, "Authentication signing key is not configured") from exc
    new_row, replacement = _new_refresh_session(db, user.id, session.family_id, session.expires_at, request.headers.get("user-agent"))
    db.flush()
    session.revoked_at = now
    session.replaced_by_id = new_row.id
    db.commit()
    _set_cookies(response, replacement, session.expires_at)
    return result


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
):
    require_cookie_csrf(request, x_csrf_token, request.cookies.get(CSRF_COOKIE))
    rate_limit(request, "logout", 30)
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        session = db.scalar(select(models.RefreshSession).where(models.RefreshSession.token_hash == digest(raw)))
        if session:
            db.execute(update(models.RefreshSession).where(models.RefreshSession.family_id == session.family_id).values(revoked_at=datetime.now(timezone.utc)))
            db.commit()
    _clear_cookies(response)
    response.status_code = 204
    return None


@router.post("/logout-all", status_code=204)
def logout_all(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(update(models.RefreshSession).where(models.RefreshSession.user_id == user.id, models.RefreshSession.revoked_at.is_(None)).values(revoked_at=datetime.now(timezone.utc)))
    user.token_version += 1
    db.commit()
    return None


@router.get("/me")
def me(db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gyms = db.execute(
        select(models.GymUser, models.Gym)
        .join(models.Gym, models.Gym.id == models.GymUser.gym_id)
        .where(models.GymUser.user_id == user.id)
    ).all()
    member_accounts = db.execute(
        select(models.GymMemberAccount, models.Gym, models.Member)
        .join(models.Gym, models.Gym.id == models.GymMemberAccount.gym_id)
        .join(models.Member, (models.Member.gym_id == models.GymMemberAccount.gym_id) & (models.Member.id == models.GymMemberAccount.member_id))
        .where(
            models.GymMemberAccount.user_id == user.id,
            models.GymMemberAccount.status == "active",
            models.Member.status != "archived",
        )
    ).all()
    return {
        "user": {"id": str(user.id), "email": user.email, "display_name": user.display_name},
        "gyms": [{"id": str(m.gym_id), "name": gym.name, "timezone": gym.timezone, "role": m.role, "status": m.status} for m, gym in gyms],
        "member_accounts": [{
            "gym_id": str(account.gym_id),
            "gym_name": gym.name,
            "timezone": gym.timezone,
            "member_id": str(member.id),
            "first_name": member.first_name,
            "last_name": member.last_name,
            "status": account.status,
        } for account, gym, member in member_accounts],
    }


@router.post("/invitations/accept")
def accept_invitation(payload: schemas.InvitationAccept, request: Request, response: Response, db: Session = Depends(get_db)):
    rate_limit(request, "invitation_accept", 5)
    normalized = payload.email.strip().casefold()
    invite = db.scalar(
        select(models.StaffInvitation)
        .where(models.StaffInvitation.token_hash == digest(payload.token), models.StaffInvitation.email_normalized == normalized)
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if not invite or invite.accepted_at is not None or _utc(invite.expires_at) <= now:
        raise HTTPException(400, "Invitation is invalid or expired")
    user = db.scalar(select(models.User).where(models.User.email_normalized == normalized).with_for_update())
    if user:
        if not user.is_active or not verify_password(user.password_hash, payload.password):
            raise HTTPException(401, "Invalid email or password")
    else:
        user = models.User(
            email=payload.email.strip(), email_normalized=normalized,
            display_name=payload.display_name.strip(), password_hash=hash_password(payload.password),
        )
        db.add(user)
        db.flush()
    db.add(models.GymUser(gym_id=invite.gym_id, user_id=user.id, role=invite.role, status="active"))
    invite.accepted_at = now
    try:
        result = _token_envelope(user)
        db.commit()
        refresh_token, expires_at = _start_session(db, user, request)
    except RuntimeError as exc:
        db.rollback()
        raise HTTPException(503, "Authentication signing key is not configured") from exc
    except Exception:
        db.rollback()
        raise
    _set_cookies(response, refresh_token, expires_at)
    result["gym"] = {"id": str(invite.gym_id), "name": db.get(models.Gym, invite.gym_id).name}
    return result


@router.post("/member-invitations/accept")
def accept_member_invitation(
    payload: schemas.MemberInvitationAccept,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    rate_limit(request, "member_invitation_accept", 5)
    normalized = payload.email.strip().casefold()
    invitation = db.scalar(
        select(models.MemberAccountInvitation)
        .where(
            models.MemberAccountInvitation.token_hash == digest(payload.token),
            models.MemberAccountInvitation.email_normalized == normalized,
        )
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if not invitation or invitation.accepted_at is not None or _utc(invitation.expires_at) <= now:
        raise HTTPException(400, "Member invitation is invalid or expired")
    member = db.scalar(
        select(models.Member)
        .where(
            models.Member.gym_id == invitation.gym_id,
            models.Member.id == invitation.member_id,
        )
        .with_for_update()
    )
    if not member or member.status == "archived" or member.email_normalized != normalized:
        raise HTTPException(400, "Member invitation is invalid or expired")
    existing_account = db.scalar(
        select(models.GymMemberAccount)
        .where(
            models.GymMemberAccount.gym_id == invitation.gym_id,
            models.GymMemberAccount.member_id == invitation.member_id,
        )
        .with_for_update()
    )
    if existing_account and existing_account.status == "active":
        raise HTTPException(409, "A member account is already linked")

    user = db.scalar(select(models.User).where(models.User.email_normalized == normalized).with_for_update())
    if user:
        if not user.is_active or not verify_password(user.password_hash, payload.password):
            raise HTTPException(401, "Invalid email or password")
    else:
        user = models.User(
            email=payload.email.strip(),
            email_normalized=normalized,
            display_name=(payload.display_name or f"{member.first_name} {member.last_name}").strip(),
            password_hash=hash_password(payload.password),
        )
        db.add(user)
        db.flush()

    if db.scalar(
        select(models.GymMemberAccount.member_id).where(
            models.GymMemberAccount.gym_id == invitation.gym_id,
            models.GymMemberAccount.user_id == user.id,
            models.GymMemberAccount.member_id != invitation.member_id,
        )
    ):
        raise HTTPException(409, "This account is already linked to a member at this gym")

    if existing_account:
        existing_account.user_id = user.id
        existing_account.status = "active"
    else:
        db.add(models.GymMemberAccount(
            gym_id=invitation.gym_id,
            member_id=invitation.member_id,
            user_id=user.id,
            status="active",
        ))
    invitation.accepted_at = now
    try:
        result = _token_envelope(user)
        db.commit()
        refresh_token, expires_at = _start_session(db, user, request)
    except RuntimeError as exc:
        db.rollback()
        raise HTTPException(503, "Authentication signing key is not configured") from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This member account could not be linked") from exc
    _set_cookies(response, refresh_token, expires_at)
    result["member_account"] = {
        "gym_id": str(invitation.gym_id),
        "member_id": str(invitation.member_id),
    }
    return result
