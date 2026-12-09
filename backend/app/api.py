import os
import smtplib
import uuid
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, schemas
from .database import get_db
from .dependencies import current_user, get_gym, gym_access, member_access
from .auth import rate_limit
from .reminders import send_email, smtp_config
from .security import digest, new_secret

router = APIRouter(prefix="/api/v1", tags=["gym"])
STAFF_ROLES = {"owner", "staff"}
OWNER_ROLE = {"owner"}


def _page(query, db: Session, limit: int, offset: int) -> dict:
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.limit(limit).offset(offset)).all()
    return {"items": items, "limit": limit, "offset": offset, "total": total}


def _get_member(db: Session, gym_id: uuid.UUID, member_id: uuid.UUID, *, lock: bool = False) -> models.Member:
    query = select(models.Member).where(models.Member.gym_id == gym_id, models.Member.id == member_id)
    if lock:
        query = query.with_for_update()
    member = db.scalar(query)
    if not member:
        raise HTTPException(404, "Member not found")
    return member


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _eligible_membership(db: Session, gym_id: uuid.UUID, member_id: uuid.UUID, today: date) -> models.Membership | None:
    return db.scalar(
        select(models.Membership).where(
            models.Membership.gym_id == gym_id,
            models.Membership.member_id == member_id,
            models.Membership.status != "cancelled",
            models.Membership.starts_on <= today,
            models.Membership.ends_on > today,
        ).order_by(models.Membership.starts_on.desc())
    )


def _checkin_result(row: models.CheckIn, outcome: str) -> dict:
    return {
        "id": str(row.id),
        "member_id": str(row.member_id),
        "checked_in_at": _as_utc(row.checked_in_at).isoformat().replace("+00:00", "Z"),
        "source": row.source,
        "outcome": outcome,
    }


def _record_checkin(
    db: Session, gym: models.Gym, user: models.User, member_id: uuid.UUID,
    request_id: uuid.UUID, source: str, credential: str | None = None,
    *, member_actor_user_id: uuid.UUID | None = None,
) -> tuple[dict, int]:
    existing = db.scalar(select(models.CheckIn).where(models.CheckIn.gym_id == gym.id, models.CheckIn.request_id == request_id))
    if existing:
        if existing.member_id != member_id:
            raise HTTPException(409, "Check-in request ID was already used")
        return _checkin_result(existing, "duplicate"), 200
    member = _get_member(db, gym.id, member_id, lock=True)
    if member.status != "active":
        raise HTTPException(409, "Member is not active")
    if credential is not None:
        credential_row = db.scalar(
            select(models.MemberCredential).where(
                models.MemberCredential.gym_id == gym.id,
                models.MemberCredential.member_id == member_id,
                models.MemberCredential.token_hash == digest(credential),
                models.MemberCredential.revoked_at.is_(None),
            )
        )
        if not credential_row:
            raise HTTPException(404, "Credential is invalid or revoked")
    local_today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    if not _eligible_membership(db, gym.id, member.id, local_today):
        raise HTTPException(409, "Member has no eligible membership")
    recent = db.scalar(
        select(models.CheckIn).where(
            models.CheckIn.gym_id == gym.id,
            models.CheckIn.member_id == member.id,
            models.CheckIn.checked_in_at >= datetime.now(timezone.utc) - timedelta(seconds=60),
        ).order_by(models.CheckIn.checked_in_at.desc())
    )
    if recent:
        return _checkin_result(recent, "duplicate"), 200
    row = models.CheckIn(
        gym_id=gym.id, member_id=member.id, source=source,
        recorded_by_user_id=None if member_actor_user_id else user.id,
        recorded_by_member_user_id=member_actor_user_id,
        request_id=request_id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(models.CheckIn).where(models.CheckIn.gym_id == gym.id, models.CheckIn.request_id == request_id))
        if existing:
            return _checkin_result(existing, "duplicate"), 200
        raise HTTPException(409, "Check-in conflicts with another request")
    db.refresh(row)
    return _checkin_result(row, "accepted"), 201


def _create_member_fee(
    db: Session,
    user: models.User,
    membership: models.Membership,
) -> models.MemberFee:
    fee = models.MemberFee(
        id=uuid.uuid4(),
        gym_id=membership.gym_id,
        member_id=membership.member_id,
        membership_id=membership.id,
        amount_minor=membership.price_minor,
        currency=membership.currency,
        due_on=membership.starts_on,
        status="due",
        created_by_user_id=user.id,
        updated_by_user_id=user.id,
    )
    db.add(fee)
    db.add(models.MemberFeeAudit(
        gym_id=membership.gym_id,
        fee_id=fee.id,
        actor_user_id=user.id,
        action="created",
        after_values=_fee_values(fee),
    ))
    return fee


def _fee_values(fee: models.MemberFee) -> dict:
    return {
        "amount_minor": fee.amount_minor,
        "currency": fee.currency,
        "due_on": fee.due_on.isoformat(),
        "status": fee.status,
    }


def _risk_entries(db: Session, gym_id: uuid.UUID, tz_name: str, inactive_days: int, renewal_days: int, today: date) -> list[dict]:
    members = db.scalars(select(models.Member).where(models.Member.gym_id == gym_id, models.Member.status == "active")).all()
    entries = []
    for member in members:
        last = db.scalar(select(func.max(models.CheckIn.checked_in_at)).where(models.CheckIn.gym_id == gym_id, models.CheckIn.member_id == member.id))
        last_local_day = _as_utc(last).astimezone(ZoneInfo(tz_name)).date() if last else None
        days_since = (today - last_local_day).days if last_local_day else None
        membership = db.scalar(
            select(models.Membership).where(
                models.Membership.gym_id == gym_id,
                models.Membership.member_id == member.id,
                models.Membership.status != "cancelled",
                models.Membership.starts_on <= today,
                models.Membership.ends_on > today,
            ).order_by(models.Membership.ends_on.asc())
        )
        member_details = {
            "member_id": str(member.id),
            "first_name": member.first_name,
            "last_name": member.last_name,
            "email": member.email,
        }
        if days_since is None or days_since >= inactive_days:
            entries.append({
                **member_details, "reason_code": "inactive",
                "last_check_in_at": _as_utc(last).isoformat().replace("+00:00", "Z") if last else None,
                "days_since_check_in": days_since,
                "membership_ends_on": membership.ends_on.isoformat() if membership else None,
                "explanation": "No attendance has been recorded." if days_since is None else f"No check-in for {days_since} days.",
            })
        if membership and membership.ends_on <= today + timedelta(days=renewal_days):
            entries.append({
                **member_details, "reason_code": "renewal_due",
                "last_check_in_at": _as_utc(last).isoformat().replace("+00:00", "Z") if last else None,
                "days_since_check_in": days_since,
                "membership_ends_on": membership.ends_on.isoformat(),
                "explanation": f"Membership ends on {membership.ends_on.isoformat()}.",
            })
    return entries


def _enqueue_reminders(db: Session, gym: models.Gym, membership: models.Membership) -> None:
    rules = db.scalars(select(models.ReminderRule).where(models.ReminderRule.gym_id == gym.id, models.ReminderRule.is_enabled.is_(True))).all()
    for rule in rules:
        if db.scalar(select(models.Reminder.id).where(models.Reminder.membership_id == membership.id, models.Reminder.reminder_rule_id == rule.id)):
            continue
        local_send_date = max(membership.starts_on, membership.ends_on - timedelta(days=rule.days_before_expiry))
        local_send = datetime.combine(local_send_date, time(9), ZoneInfo(gym.timezone))
        db.add(models.Reminder(
            gym_id=gym.id, membership_id=membership.id, reminder_rule_id=rule.id,
            channel=rule.channel, scheduled_for=local_send.astimezone(timezone.utc),
            status="pending",
        ))


@router.get("/gyms/{gym_id}")
def read_gym(gym_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    gym = get_gym(db, gym_id)
    return {"id": gym.id, "name": gym.name, "timezone": gym.timezone, "created_at": gym.created_at}


@router.patch("/gyms/{gym_id}")
def update_gym(gym_id: uuid.UUID, payload: schemas.GymUpdate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    gym = get_gym(db, gym_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(gym, key, value)
    db.commit()
    db.refresh(gym)
    return {"id": gym.id, "name": gym.name, "timezone": gym.timezone, "updated_at": gym.updated_at}


@router.get("/gyms/{gym_id}/staff")
def list_staff(gym_id: uuid.UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    total = db.scalar(select(func.count()).select_from(models.GymUser).where(models.GymUser.gym_id == gym_id)) or 0
    rows = db.execute(
        select(models.GymUser, models.User)
        .join(models.User, models.User.id == models.GymUser.user_id)
        .where(models.GymUser.gym_id == gym_id)
        .order_by(models.GymUser.created_at, models.GymUser.user_id)
        .limit(limit).offset(offset)
    ).all()
    return {"items": [{"user_id": m.user_id, "email": u.email, "display_name": u.display_name, "role": m.role, "status": m.status} for m, u in rows], "limit": limit, "offset": offset, "total": total}


@router.post("/gyms/{gym_id}/staff/invitations", status_code=202)
def create_invitation(gym_id: uuid.UUID, payload: schemas.InvitationCreate, request: Request, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    rate_limit(request, "invitation_create", 5)
    if os.getenv("APP_ENV", "production").lower() in {"prod", "production"}:
        raise HTTPException(503, "Invitation email delivery is not configured")
    raw = new_secret()
    invite = models.StaffInvitation(
        gym_id=gym_id, email_normalized=payload.email.strip().casefold(), role=payload.role,
        token_hash=digest(raw), invited_by_user_id=user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db.add(invite)
    db.commit()
    return {"status": "created", "invitation_id": str(invite.id), "token": raw, "expires_at": invite.expires_at}


@router.post("/gyms/{gym_id}/staff/{user_id}/suspend")
def suspend_staff(gym_id: uuid.UUID, user_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    membership = db.scalar(select(models.GymUser).where(models.GymUser.gym_id == gym_id, models.GymUser.user_id == user_id))
    if not membership:
        raise HTTPException(404, "Staff membership not found")
    if membership.user_id == user.id:
        raise HTTPException(409, "Owners cannot suspend themselves")
    if membership.role == "owner":
        owners = db.scalar(select(func.count()).select_from(models.GymUser).where(models.GymUser.gym_id == gym_id, models.GymUser.role == "owner", models.GymUser.status == "active"))
        if owners <= 1:
            raise HTTPException(409, "Cannot suspend the last active owner")
    membership.status = "suspended"
    db.commit()
    return {"user_id": str(user_id), "status": membership.status}


@router.delete("/gyms/{gym_id}/staff/{user_id}", status_code=204)
def remove_staff(gym_id: uuid.UUID, user_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    membership = db.scalar(select(models.GymUser).where(models.GymUser.gym_id == gym_id, models.GymUser.user_id == user_id))
    if not membership:
        raise HTTPException(404, "Staff membership not found")
    if membership.role == "owner":
        owners = db.scalar(select(func.count()).select_from(models.GymUser).where(models.GymUser.gym_id == gym_id, models.GymUser.role == "owner", models.GymUser.status == "active"))
        if owners <= 1:
            raise HTTPException(409, "Cannot remove the last active owner")
    membership.status = "removed"
    db.commit()
    return Response(status_code=204)


@router.get("/gyms/{gym_id}/members")
def list_members(
    gym_id: uuid.UUID, search: str | None = None, status: str | None = None,
    limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, STAFF_ROLES)
    gym = get_gym(db, gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    latest_check_in = (
        select(models.CheckIn.checked_in_at)
        .where(models.CheckIn.gym_id == gym_id, models.CheckIn.member_id == models.Member.id)
        .order_by(models.CheckIn.checked_in_at.desc())
        .limit(1)
        .correlate(models.Member)
        .scalar_subquery()
    )
    membership_ends_on = (
        select(models.Membership.ends_on)
        .where(
            models.Membership.gym_id == gym_id,
            models.Membership.member_id == models.Member.id,
            models.Membership.status.in_(["active", "scheduled"]),
            models.Membership.starts_on <= today,
            models.Membership.ends_on > today,
        )
        .order_by(models.Membership.ends_on)
        .limit(1)
        .correlate(models.Member)
        .scalar_subquery()
    )
    portal_account_status = (
        select(models.GymMemberAccount.status)
        .where(
            models.GymMemberAccount.gym_id == gym_id,
            models.GymMemberAccount.member_id == models.Member.id,
        )
        .limit(1)
        .correlate(models.Member)
        .scalar_subquery()
    )
    filters = [models.Member.gym_id == gym_id]
    if status:
        filters.append(models.Member.status == status)
    if search:
        term = f"%{search.strip()}%"
        filters.append(or_(models.Member.first_name.ilike(term), models.Member.last_name.ilike(term), models.Member.email.ilike(term), models.Member.phone.ilike(term)))
    query = (
        select(models.Member, latest_check_in, membership_ends_on, portal_account_status)
        .where(*filters)
        .order_by(models.Member.last_name, models.Member.first_name, models.Member.id)
    )
    total = db.scalar(select(func.count()).select_from(select(models.Member.id).where(*filters).subquery())) or 0
    rows = db.execute(query.limit(limit).offset(offset)).all()
    items = [
        {
            **{column.name: getattr(member, column.name) for column in models.Member.__table__.columns},
            "last_check_in_at": last_check_in_at,
            "membership_ends_on": ends_on,
            "portal_account_status": portal_status,
        }
        for member, last_check_in_at, ends_on, portal_status in rows
    ]
    return {"items": items, "limit": limit, "offset": offset, "total": total}


@router.post("/gyms/{gym_id}/members", status_code=201)
def create_member(gym_id: uuid.UUID, payload: schemas.MemberCreate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    initial = payload.initial_membership
    plan = None
    gym = None
    membership = None
    if initial:
        plan = db.scalar(select(models.MembershipPlan).where(
            models.MembershipPlan.gym_id == gym_id,
            models.MembershipPlan.id == initial.plan_id,
            models.MembershipPlan.is_active.is_(True),
        ))
        if not plan:
            raise HTTPException(404, "Active plan not found")
        gym = get_gym(db, gym_id)
    email = payload.email.strip() if payload.email else None
    member = models.Member(
        gym_id=gym_id, first_name=payload.first_name.strip(), last_name=payload.last_name.strip(),
        email=email, email_normalized=email.casefold() if email else None, phone=payload.phone,
        email_opted_in=payload.email_opted_in, email_consent_at=datetime.now(timezone.utc) if payload.email_opted_in else None,
        sms_opted_in=payload.sms_opted_in, sms_consent_at=datetime.now(timezone.utc) if payload.sms_opted_in else None,
    )
    db.add(member)
    try:
        if initial and plan and gym:
            db.flush()
            ends_on = initial.starts_on + timedelta(days=plan.duration_days)
            today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
            status = "scheduled" if initial.starts_on > today else ("expired" if ends_on <= today else "active")
            membership = models.Membership(
                gym_id=gym_id, member_id=member.id, plan_id=plan.id,
                starts_on=initial.starts_on, ends_on=ends_on,
                price_minor=plan.price_minor, currency=plan.currency, status=status,
            )
            db.add(membership)
            db.flush()
            _create_member_fee(db, user, membership)
            _enqueue_reminders(db, gym, membership)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A member with this email already exists in this gym") from exc
    db.refresh(member)
    if membership:
        db.refresh(membership)
    return {
        "member": member,
        "membership": membership,
        "current_ends_on": membership.ends_on if membership else None,
    }


def _member_invitation_url(token: str, email: str) -> str:
    origin = _public_app_url()
    return f"{origin}/#member-invite?{urlencode({'token': token, 'email': email})}"


@router.post("/gyms/{gym_id}/members/{member_id}/account-invitations", status_code=202)
def invite_member_account(
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    rate_limit(request, "member_account_invitation", 5)
    member = _get_member(db, gym_id, member_id)
    if member.status == "archived":
        raise HTTPException(409, "Archived members cannot be invited")
    if not member.email_normalized:
        raise HTTPException(409, "Add an email address before inviting this member")
    existing_account = db.scalar(
        select(models.GymMemberAccount).where(
            models.GymMemberAccount.gym_id == gym_id,
            models.GymMemberAccount.member_id == member_id,
        )
    )
    if existing_account and existing_account.status == "active":
        raise HTTPException(409, "This member already has an active portal account")

    _public_app_url()
    now = datetime.now(timezone.utc)
    db.execute(
        update(models.MemberAccountInvitation)
        .where(
            models.MemberAccountInvitation.gym_id == gym_id,
            models.MemberAccountInvitation.member_id == member_id,
            models.MemberAccountInvitation.accepted_at.is_(None),
        )
        .values(expires_at=now)
    )
    raw_token = new_secret()
    invitation = models.MemberAccountInvitation(
        gym_id=gym_id,
        member_id=member_id,
        email_normalized=member.email_normalized,
        token_hash=digest(raw_token),
        invited_by_user_id=user.id,
        expires_at=now + timedelta(hours=24),
    )
    db.add(invitation)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Could not create a member invitation") from exc

    invitation_url = _member_invitation_url(raw_token, member.email)
    config = smtp_config()
    if config:
        try:
            send_email(
                config,
                member.email,
                f"Your {get_gym(db, gym_id).name} member portal invitation",
                f"Use this link within 24 hours to create or connect your member portal account:\n\n{invitation_url}\n",
            )
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            invitation.expires_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(503, "Invitation email could not be sent") from exc
        return {"status": "sent", "invitation_id": str(invitation.id), "expires_at": invitation.expires_at}

    if os.getenv("APP_ENV", "production").lower() not in {"dev", "development", "local", "test"}:
        invitation.expires_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(503, "Member invitation email delivery is not configured")
    return {
        "status": "created",
        "invitation_id": str(invitation.id),
        "token": raw_token,
        "invitation_url": invitation_url,
        "expires_at": invitation.expires_at,
    }


@router.delete("/gyms/{gym_id}/members/{member_id}/account", status_code=204)
def revoke_member_account(
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    account = db.scalar(
        select(models.GymMemberAccount).where(
            models.GymMemberAccount.gym_id == gym_id,
            models.GymMemberAccount.member_id == member_id,
        )
    )
    if not account:
        raise HTTPException(404, "Member account not found")
    account.status = "removed"
    db.execute(
        update(models.MemberAccountInvitation)
        .where(
            models.MemberAccountInvitation.gym_id == gym_id,
            models.MemberAccountInvitation.member_id == member_id,
            models.MemberAccountInvitation.accepted_at.is_(None),
        )
        .values(expires_at=datetime.now(timezone.utc))
    )
    db.commit()
    return Response(status_code=204)


@router.get("/gyms/{gym_id}/members/{member_id}")
def get_member(gym_id: uuid.UUID, member_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    member = _get_member(db, gym_id, member_id)
    gym = get_gym(db, gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    membership = _eligible_membership(db, gym_id, member_id, today) if member.status == "active" else None
    latest = db.scalar(select(models.CheckIn).where(models.CheckIn.gym_id == gym_id, models.CheckIn.member_id == member_id).order_by(models.CheckIn.checked_in_at.desc()))
    return {"member": member, "current_membership": membership, "latest_check_in": latest}


@router.patch("/gyms/{gym_id}/members/{member_id}")
def update_member(gym_id: uuid.UUID, member_id: uuid.UUID, payload: schemas.MemberUpdate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    member = _get_member(db, gym_id, member_id)
    values = payload.model_dump(exclude_unset=True)
    email_changed = False
    phone_changed = False
    if "email" in values:
        email = values["email"].strip() if values["email"] else None
        values["email"] = email
        values["email_normalized"] = email.casefold() if email else None
        email_changed = values["email_normalized"] != member.email_normalized
        if email_changed and "email_opted_in" not in values:
            values["email_opted_in"] = False
            member.email_consent_at = None
        if email_changed:
            db.execute(
                update(models.MemberAccountInvitation)
                .where(
                    models.MemberAccountInvitation.gym_id == gym_id,
                    models.MemberAccountInvitation.member_id == member_id,
                    models.MemberAccountInvitation.accepted_at.is_(None),
                )
                .values(expires_at=datetime.now(timezone.utc))
            )
    if "phone" in values:
        phone_changed = values["phone"] != member.phone
        if phone_changed and "sms_opted_in" not in values:
            values["sms_opted_in"] = False
            member.sms_consent_at = None
    if values.get("email_opted_in") is True and (not member.email_opted_in or email_changed):
        member.email_consent_at = datetime.now(timezone.utc)
    if values.get("sms_opted_in") is True and (not member.sms_opted_in or phone_changed):
        member.sms_consent_at = datetime.now(timezone.utc)
    if values.get("email_opted_in") is False:
        member.email_consent_at = None
    if values.get("sms_opted_in") is False:
        member.sms_consent_at = None
    for key, value in values.items():
        setattr(member, key, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A member with this email already exists in this gym") from exc
    db.refresh(member)
    return member


@router.post("/gyms/{gym_id}/members/{member_id}/archive")
def archive_member(gym_id: uuid.UUID, member_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    member = _get_member(db, gym_id, member_id)
    member.status = "archived"
    db.execute(update(models.MemberCredential).where(
        models.MemberCredential.gym_id == gym_id,
        models.MemberCredential.member_id == member_id,
        models.MemberCredential.revoked_at.is_(None),
    ).values(revoked_at=datetime.now(timezone.utc)))
    db.execute(
        update(models.GymMemberAccount)
        .where(models.GymMemberAccount.gym_id == gym_id, models.GymMemberAccount.member_id == member_id)
        .values(status="removed")
    )
    db.execute(
        update(models.MemberAccountInvitation)
        .where(
            models.MemberAccountInvitation.gym_id == gym_id,
            models.MemberAccountInvitation.member_id == member_id,
            models.MemberAccountInvitation.accepted_at.is_(None),
        )
        .values(expires_at=datetime.now(timezone.utc))
    )
    db.commit()
    return {"id": str(member.id), "status": "archived"}


@router.get("/gyms/{gym_id}/plans")
def list_plans(gym_id: uuid.UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    query = select(models.MembershipPlan).where(models.MembershipPlan.gym_id == gym_id).order_by(models.MembershipPlan.name)
    return _page(query, db, limit, offset)


@router.post("/gyms/{gym_id}/plans", status_code=201)
def create_plan(gym_id: uuid.UUID, payload: schemas.PlanCreate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    plan = models.MembershipPlan(gym_id=gym_id, **payload.model_dump())
    db.add(plan)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A plan with this name already exists") from exc
    db.refresh(plan)
    return plan


@router.patch("/gyms/{gym_id}/plans/{plan_id}")
def update_plan(gym_id: uuid.UUID, plan_id: uuid.UUID, payload: schemas.PlanUpdate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    plan = db.scalar(select(models.MembershipPlan).where(models.MembershipPlan.gym_id == gym_id, models.MembershipPlan.id == plan_id))
    if not plan:
        raise HTTPException(404, "Plan not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(plan, key, value.upper() if key == "currency" and value else value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A plan with this name already exists") from exc
    db.refresh(plan)
    return plan


@router.post("/gyms/{gym_id}/members/{member_id}/memberships", status_code=201)
def create_membership(gym_id: uuid.UUID, member_id: uuid.UUID, payload: schemas.MembershipCreate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    member = _get_member(db, gym_id, member_id, lock=True)
    if member.status != "active":
        raise HTTPException(409, "Membership cannot be added to an inactive member")
    plan = db.scalar(select(models.MembershipPlan).where(models.MembershipPlan.gym_id == gym_id, models.MembershipPlan.id == payload.plan_id, models.MembershipPlan.is_active.is_(True)))
    if not plan:
        raise HTTPException(404, "Active plan not found")
    ends_on = payload.starts_on + timedelta(days=plan.duration_days)
    overlaps = db.scalar(select(models.Membership.id).where(
        models.Membership.gym_id == gym_id,
        models.Membership.member_id == member_id,
        models.Membership.status != "cancelled",
        models.Membership.starts_on < ends_on,
        models.Membership.ends_on > payload.starts_on,
    ).limit(1))
    if overlaps:
        raise HTTPException(409, "Membership periods cannot overlap", headers={"X-Error-Code": "membership_overlap"})
    gym = get_gym(db, gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    status = "scheduled" if payload.starts_on > today else ("expired" if ends_on <= today else "active")
    row = models.Membership(
        gym_id=gym_id, member_id=member_id, plan_id=plan.id,
        starts_on=payload.starts_on, ends_on=ends_on,
        price_minor=plan.price_minor, currency=plan.currency, status=status,
    )
    db.add(row)
    db.flush()
    _create_member_fee(db, user, row)
    _enqueue_reminders(db, gym, row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Membership overlaps an existing period") from exc
    db.refresh(row)
    return row


@router.get("/gyms/{gym_id}/members/{member_id}/memberships")
def list_memberships(gym_id: uuid.UUID, member_id: uuid.UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    _get_member(db, gym_id, member_id)
    query = select(models.Membership).where(models.Membership.gym_id == gym_id, models.Membership.member_id == member_id).order_by(models.Membership.starts_on.desc())
    return _page(query, db, limit, offset)


@router.post("/gyms/{gym_id}/memberships/{membership_id}/cancel")
def cancel_membership(gym_id: uuid.UUID, membership_id: uuid.UUID, payload: schemas.MembershipCancel, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    row = db.scalar(select(models.Membership).where(models.Membership.gym_id == gym_id, models.Membership.id == membership_id))
    if not row:
        raise HTTPException(404, "Membership not found")
    if row.status == "cancelled":
        raise HTTPException(409, "Membership is already cancelled")
    gym = get_gym(db, gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    if row.ends_on <= today:
        raise HTTPException(409, "Expired membership cannot be cancelled")
    row.status = "cancelled"
    row.cancel_reason = payload.reason.strip()
    db.commit()
    return {"id": str(row.id), "status": row.status, "reason": row.cancel_reason}


@router.post("/gyms/{gym_id}/members/{member_id}/credentials", status_code=201)
def issue_credential(gym_id: uuid.UUID, member_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    _get_member(db, gym_id, member_id)
    raw = new_secret()
    credential = models.MemberCredential(gym_id=gym_id, member_id=member_id, token_hash=digest(raw))
    db.add(credential)
    db.commit()
    db.refresh(credential)
    return {"id": str(credential.id), "member_id": str(member_id), "credential": raw, "issued_at": credential.issued_at}


@router.delete("/gyms/{gym_id}/credentials/{credential_id}", status_code=204)
def revoke_credential(gym_id: uuid.UUID, credential_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    credential = db.scalar(select(models.MemberCredential).where(models.MemberCredential.gym_id == gym_id, models.MemberCredential.id == credential_id))
    if not credential:
        raise HTTPException(404, "Credential not found")
    credential.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return Response(status_code=204)


def _checkin_code_response(code: models.GymCheckInCode) -> dict:
    origin = _public_app_url()
    return {
        "id": str(code.id),
        "gym_id": str(code.gym_id),
        "label": code.label,
        "checkin_url": f"{origin}/#gym-checkin={code.id}",
        "created_at": code.created_at,
        "revoked_at": code.revoked_at,
    }


def _public_app_url() -> str:
    configured = os.getenv("PUBLIC_APP_URL")
    if not configured:
        if os.getenv("APP_ENV", "production").lower() not in {"dev", "development", "local", "test"}:
            raise HTTPException(503, "Public application URL is not configured")
        configured = "http://localhost:5173"
    return configured.rstrip("/")


@router.get("/gyms/{gym_id}/check-in-codes")
def list_checkin_codes(gym_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    codes = db.scalars(
        select(models.GymCheckInCode)
        .where(models.GymCheckInCode.gym_id == gym_id)
        .order_by(models.GymCheckInCode.created_at.desc())
    ).all()
    return {"items": [_checkin_code_response(code) for code in codes]}


@router.post("/gyms/{gym_id}/check-in-codes", status_code=201)
def create_checkin_code(
    gym_id: uuid.UUID,
    payload: schemas.GymCheckInCodeCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    rate_limit(request, "checkin_code_create", 10)
    _public_app_url()
    code = models.GymCheckInCode(gym_id=gym_id, label=payload.label.strip(), created_by_user_id=user.id)
    db.add(code)
    db.commit()
    db.refresh(code)
    return _checkin_code_response(code)


@router.delete("/gyms/{gym_id}/check-in-codes/{code_id}", status_code=204)
def revoke_checkin_code(
    gym_id: uuid.UUID,
    code_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    code = db.scalar(
        select(models.GymCheckInCode).where(
            models.GymCheckInCode.gym_id == gym_id,
            models.GymCheckInCode.id == code_id,
        )
    )
    if not code:
        raise HTTPException(404, "Check-in code not found")
    if code.revoked_at is None:
        code.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return Response(status_code=204)


@router.post("/gyms/{gym_id}/check-ins/qr")
def qr_checkin(gym_id: uuid.UUID, payload: schemas.QRCheckIn, request: Request, response: Response, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    rate_limit(request, "qr_checkin", 30)
    gym = get_gym(db, gym_id)
    existing = db.scalar(select(models.CheckIn).where(models.CheckIn.gym_id == gym_id, models.CheckIn.request_id == payload.request_id))
    if existing:
        response.status_code = 200
        return _checkin_result(existing, "duplicate")
    credential = db.scalar(select(models.MemberCredential).where(models.MemberCredential.gym_id == gym_id, models.MemberCredential.token_hash == digest(payload.credential), models.MemberCredential.revoked_at.is_(None)))
    if not credential:
        raise HTTPException(404, "Credential is invalid or revoked")
    result, status_code = _record_checkin(db, gym, user, credential.member_id, payload.request_id, "qr", payload.credential)
    response.status_code = status_code
    return result


@router.post("/gyms/{gym_id}/check-ins/manual")
def manual_checkin(gym_id: uuid.UUID, payload: schemas.ManualCheckIn, response: Response, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    gym = get_gym(db, gym_id)
    result, status_code = _record_checkin(db, gym, user, payload.member_id, payload.request_id, "manual")
    response.status_code = status_code
    return result


@router.get("/gyms/{gym_id}/members/{member_id}/check-ins")
def list_checkins(gym_id: uuid.UUID, member_id: uuid.UUID, from_date: date | None = Query(None, alias="from"), to_date: date | None = Query(None, alias="to"), limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    _get_member(db, gym_id, member_id)
    query = select(models.CheckIn).where(models.CheckIn.gym_id == gym_id, models.CheckIn.member_id == member_id)
    if from_date:
        query = query.where(models.CheckIn.checked_in_at >= datetime.combine(from_date, time.min, timezone.utc))
    if to_date:
        query = query.where(models.CheckIn.checked_in_at < datetime.combine(to_date + timedelta(days=1), time.min, timezone.utc))
    return _page(query.order_by(models.CheckIn.checked_in_at.desc()), db, limit, offset)


def _fee_response(fee: models.MemberFee, payment: models.MemberFeePayment | None = None) -> dict:
    return {
        "id": str(fee.id),
        "membership_id": str(fee.membership_id),
        "amount_minor": fee.amount_minor,
        "currency": fee.currency,
        "due_on": fee.due_on.isoformat(),
        "status": fee.status,
        "created_at": fee.created_at,
        "updated_at": fee.updated_at,
        "payment": {
            "id": str(payment.id),
            "amount_minor": payment.amount_minor,
            "currency": payment.currency,
            "paid_at": _as_utc(payment.paid_at).isoformat().replace("+00:00", "Z"),
            "payment_method": payment.payment_method,
            "reference": payment.reference,
        } if payment else None,
    }


@router.get("/member/me")
def member_me(db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    rows = db.execute(
        select(models.GymMemberAccount, models.Gym, models.Member)
        .join(models.Gym, models.Gym.id == models.GymMemberAccount.gym_id)
        .join(models.Member, and_(
            models.Member.gym_id == models.GymMemberAccount.gym_id,
            models.Member.id == models.GymMemberAccount.member_id,
        ))
        .where(
            models.GymMemberAccount.user_id == user.id,
            models.GymMemberAccount.status == "active",
            models.Member.status != "archived",
        )
        .order_by(models.Gym.name)
    ).all()
    if not rows:
        raise HTTPException(404, "Member account not found")

    accounts = []
    for account, gym, member in rows:
        today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
        membership = _eligible_membership(db, gym.id, member.id, today)
        due_rows = db.execute(
            select(models.MemberFee.currency, func.sum(models.MemberFee.amount_minor))
            .where(
                models.MemberFee.gym_id == gym.id,
                models.MemberFee.member_id == member.id,
                models.MemberFee.status == "due",
            )
            .group_by(models.MemberFee.currency)
        ).all()
        latest_checkin = db.scalar(
            select(models.CheckIn.checked_in_at)
            .where(models.CheckIn.gym_id == gym.id, models.CheckIn.member_id == member.id)
            .order_by(models.CheckIn.checked_in_at.desc())
            .limit(1)
        )
        accounts.append({
            "gym_id": str(gym.id),
            "gym_name": gym.name,
            "timezone": gym.timezone,
            "member_id": str(member.id),
            "first_name": member.first_name,
            "last_name": member.last_name,
            "member_status": member.status,
            "current_membership": {
                "id": str(membership.id),
                "starts_on": membership.starts_on.isoformat(),
                "ends_on": membership.ends_on.isoformat(),
                "status": membership.status,
                "price_minor": membership.price_minor,
                "currency": membership.currency,
            } if membership else None,
            "fees_due": [{"currency": currency, "amount_minor": amount} for currency, amount in due_rows],
            "last_check_in_at": _as_utc(latest_checkin).isoformat().replace("+00:00", "Z") if latest_checkin else None,
        })
    return {"user": {"id": str(user.id), "display_name": user.display_name}, "accounts": accounts}


@router.get("/member/me/attendance")
def member_attendance(
    gym_id: uuid.UUID,
    from_date: date | None = Query(None, alias="from"),
    to_date: date | None = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    _, member = member_access(db, user, gym_id)
    query = select(models.CheckIn).where(
        models.CheckIn.gym_id == gym_id,
        models.CheckIn.member_id == member.id,
    )
    if from_date:
        query = query.where(models.CheckIn.checked_in_at >= datetime.combine(from_date, time.min, timezone.utc))
    if to_date:
        query = query.where(models.CheckIn.checked_in_at < datetime.combine(to_date + timedelta(days=1), time.min, timezone.utc))
    page = _page(query.order_by(models.CheckIn.checked_in_at.desc()), db, limit, offset)
    page["items"] = [{
        "id": str(row.id),
        "checked_in_at": _as_utc(row.checked_in_at).isoformat().replace("+00:00", "Z"),
        "source": row.source,
    } for row in page["items"]]
    return page


@router.get("/member/me/memberships")
def member_memberships(gym_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    _, member = member_access(db, user, gym_id)
    rows = db.execute(
        select(models.Membership, models.MembershipPlan.name)
        .join(models.MembershipPlan, and_(
            models.MembershipPlan.gym_id == models.Membership.gym_id,
            models.MembershipPlan.id == models.Membership.plan_id,
        ))
        .where(
            models.Membership.gym_id == gym_id,
            models.Membership.member_id == member.id,
        )
        .order_by(models.Membership.starts_on.desc())
    ).all()
    return {"items": [{
        "id": str(membership.id),
        "plan_name": plan_name,
        "starts_on": membership.starts_on.isoformat(),
        "ends_on": membership.ends_on.isoformat(),
        "status": membership.status,
        "price_minor": membership.price_minor,
        "currency": membership.currency,
    } for membership, plan_name in rows]}


@router.get("/member/me/fees")
def member_fees(
    gym_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    _, member = member_access(db, user, gym_id)
    query = (
        select(models.MemberFee, models.MemberFeePayment)
        .outerjoin(models.MemberFeePayment, and_(
            models.MemberFeePayment.gym_id == models.MemberFee.gym_id,
            models.MemberFeePayment.fee_id == models.MemberFee.id,
        ))
        .where(models.MemberFee.gym_id == gym_id, models.MemberFee.member_id == member.id)
        .order_by(models.MemberFee.due_on.desc(), models.MemberFee.created_at.desc())
    )
    total = db.scalar(
        select(func.count()).select_from(
            select(models.MemberFee.id)
            .where(models.MemberFee.gym_id == gym_id, models.MemberFee.member_id == member.id)
            .subquery()
        )
    ) or 0
    rows = db.execute(query.limit(limit).offset(offset)).all()
    return {
        "items": [_fee_response(fee, payment) for fee, payment in rows],
        "limit": limit,
        "offset": offset,
        "total": total,
    }


@router.post("/member/check-ins/qr")
def member_qr_checkin(
    payload: schemas.MemberQRCheckIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    rate_limit(request, "member_qr_checkin", 20)
    code = db.scalar(
        select(models.GymCheckInCode).where(
            models.GymCheckInCode.id == payload.checkin_code_id,
            models.GymCheckInCode.revoked_at.is_(None),
        )
    )
    if not code:
        raise HTTPException(404, "Gym check-in code is invalid or revoked")
    _, member = member_access(db, user, code.gym_id)
    if member.status != "active":
        raise HTTPException(409, "Member is not active")
    gym = get_gym(db, code.gym_id)
    result, status_code = _record_checkin(
        db,
        gym,
        user,
        member.id,
        payload.request_id,
        "qr",
        member_actor_user_id=user.id,
    )
    response.status_code = status_code
    return result


@router.get("/member/check-in-codes/{code_id}")
def preview_member_checkin(code_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    code = db.scalar(
        select(models.GymCheckInCode).where(
            models.GymCheckInCode.id == code_id,
            models.GymCheckInCode.revoked_at.is_(None),
        )
    )
    if not code:
        raise HTTPException(404, "Gym check-in code is invalid or revoked")
    _, member = member_access(db, user, code.gym_id)
    if member.status != "active":
        raise HTTPException(409, "Member is not active")
    gym = get_gym(db, code.gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    membership = _eligible_membership(db, gym.id, member.id, today)
    if not membership:
        raise HTTPException(409, "Member has no eligible membership")
    return {
        "gym_id": str(gym.id),
        "gym_name": gym.name,
        "membership_ends_on": membership.ends_on.isoformat(),
    }


@router.get("/gyms/{gym_id}/members/{member_id}/fees")
def owner_member_fees(
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    _get_member(db, gym_id, member_id)
    query = (
        select(models.MemberFee, models.MemberFeePayment)
        .outerjoin(models.MemberFeePayment, and_(
            models.MemberFeePayment.gym_id == models.MemberFee.gym_id,
            models.MemberFeePayment.fee_id == models.MemberFee.id,
        ))
        .where(models.MemberFee.gym_id == gym_id, models.MemberFee.member_id == member_id)
        .order_by(models.MemberFee.due_on.desc(), models.MemberFee.created_at.desc())
    )
    total = db.scalar(
        select(func.count()).select_from(
            select(models.MemberFee.id)
            .where(models.MemberFee.gym_id == gym_id, models.MemberFee.member_id == member_id)
            .subquery()
        )
    ) or 0
    rows = db.execute(query.limit(limit).offset(offset)).all()
    return {
        "items": [_fee_response(fee, payment) for fee, payment in rows],
        "limit": limit,
        "offset": offset,
        "total": total,
    }


@router.patch("/gyms/{gym_id}/members/{member_id}/fees/{fee_id}")
def update_member_fee(
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    fee_id: uuid.UUID,
    payload: schemas.MemberFeeUpdate,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    fee = db.scalar(
        select(models.MemberFee).where(
            models.MemberFee.gym_id == gym_id,
            models.MemberFee.member_id == member_id,
            models.MemberFee.id == fee_id,
        ).with_for_update()
    )
    if not fee:
        raise HTTPException(404, "Fee not found")
    if fee.status == "paid":
        raise HTTPException(409, "Paid fees cannot be changed")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "No fee changes were provided")
    before_values = _fee_values(fee)
    for key, value in changes.items():
        setattr(fee, key, value)
    fee.updated_by_user_id = user.id
    db.add(models.MemberFeeAudit(
        gym_id=gym_id,
        fee_id=fee.id,
        actor_user_id=user.id,
        action="updated",
        before_values=before_values,
        after_values=_fee_values(fee),
    ))
    db.commit()
    db.refresh(fee)
    return _fee_response(fee)


@router.get("/gyms/{gym_id}/members/{member_id}/fees/{fee_id}/history")
def member_fee_history(
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    fee_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    if not db.scalar(select(models.MemberFee.id).where(
        models.MemberFee.gym_id == gym_id,
        models.MemberFee.member_id == member_id,
        models.MemberFee.id == fee_id,
    )):
        raise HTTPException(404, "Fee not found")
    rows = db.scalars(
        select(models.MemberFeeAudit)
        .where(models.MemberFeeAudit.gym_id == gym_id, models.MemberFeeAudit.fee_id == fee_id)
        .order_by(models.MemberFeeAudit.created_at.desc())
    ).all()
    return {"items": [{
        "id": str(row.id),
        "action": row.action,
        "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
        "before": row.before_values,
        "after": row.after_values,
        "created_at": _as_utc(row.created_at).isoformat().replace("+00:00", "Z"),
    } for row in rows]}


@router.post("/gyms/{gym_id}/members/{member_id}/fees/{fee_id}/payments", status_code=201)
def record_member_fee_payment(
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    fee_id: uuid.UUID,
    payload: schemas.MemberFeePaymentCreate,
    db: Session = Depends(get_db),
    user: models.User = Depends(current_user),
):
    gym_access(db, user, gym_id, OWNER_ROLE)
    fee = db.scalar(
        select(models.MemberFee).where(
            models.MemberFee.gym_id == gym_id,
            models.MemberFee.member_id == member_id,
            models.MemberFee.id == fee_id,
        ).with_for_update()
    )
    if not fee:
        raise HTTPException(404, "Fee not found")
    if fee.status in {"paid", "void"}:
        raise HTTPException(409, "This fee cannot accept a payment")
    if fee.status == "untracked" and payload.amount_minor is None:
        raise HTTPException(400, "Confirm the amount for this historical fee")
    amount = payload.amount_minor if payload.amount_minor is not None else fee.amount_minor
    if fee.status != "untracked" and amount != fee.amount_minor:
        raise HTTPException(409, "Payment amount must match the fee; update the fee first")
    payment = models.MemberFeePayment(
        gym_id=gym_id,
        fee_id=fee.id,
        amount_minor=amount,
        currency=fee.currency,
        payment_method=payload.payment_method,
        reference=payload.reference.strip() if payload.reference else None,
        recorded_by_user_id=user.id,
    )
    before_values = _fee_values(fee)
    fee.amount_minor = amount
    fee.status = "paid"
    fee.updated_by_user_id = user.id
    db.add(payment)
    db.add(models.MemberFeeAudit(
        gym_id=gym_id,
        fee_id=fee.id,
        actor_user_id=user.id,
        action="payment_recorded",
        before_values=before_values,
        after_values={
            **_fee_values(fee),
            "payment_method": payload.payment_method,
            "payment_reference": payload.reference.strip() if payload.reference else None,
        },
    ))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A payment has already been recorded for this fee") from exc
    db.refresh(payment)
    return {
        "id": str(payment.id),
        "fee_id": str(payment.fee_id),
        "amount_minor": payment.amount_minor,
        "currency": payment.currency,
        "paid_at": _as_utc(payment.paid_at).isoformat().replace("+00:00", "Z"),
        "payment_method": payment.payment_method,
        "reference": payment.reference,
    }


@router.get("/gyms/{gym_id}/dashboard")
def dashboard(gym_id: uuid.UUID, from_date: date | None = Query(None, alias="from"), to_date: date | None = Query(None, alias="to"), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    gym = get_gym(db, gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    start = from_date or (today - timedelta(days=29))
    end = to_date or today
    if end < start:
        raise HTTPException(400, "to must not be before from")
    active_members = db.scalar(select(func.count(func.distinct(models.Membership.member_id)))
        .join(models.Member, and_(
            models.Member.gym_id == models.Membership.gym_id,
            models.Member.id == models.Membership.member_id,
        ))
        .where(
        models.Membership.gym_id == gym_id, models.Member.status == "active",
        models.Membership.status.in_(["active", "scheduled"]),
        models.Membership.starts_on <= today, models.Membership.ends_on > today,
    )) or 0
    start_dt = datetime.combine(start, time.min, ZoneInfo(gym.timezone)).astimezone(timezone.utc)
    end_dt = datetime.combine(end + timedelta(days=1), time.min, ZoneInfo(gym.timezone)).astimezone(timezone.utc)
    rows = db.scalars(select(models.CheckIn.checked_in_at).where(
        models.CheckIn.gym_id == gym_id, models.CheckIn.checked_in_at >= start_dt, models.CheckIn.checked_in_at < end_dt,
    )).all()
    counts_by_day: dict[date, int] = {}
    for checked_at in rows:
        local_day = _as_utc(checked_at).astimezone(ZoneInfo(gym.timezone)).date()
        counts_by_day[local_day] = counts_by_day.get(local_day, 0) + 1
    series = [{"date": day.isoformat(), "count": counts_by_day[day]} for day in sorted(counts_by_day)]
    checkin_total = sum(item["count"] for item in series)
    recent_check_ins = db.execute(
        select(
            models.CheckIn.id,
            models.CheckIn.member_id,
            models.Member.first_name,
            models.Member.last_name,
            models.CheckIn.checked_in_at,
            models.CheckIn.source,
        )
        .join(models.Member, and_(
            models.Member.gym_id == models.CheckIn.gym_id,
            models.Member.id == models.CheckIn.member_id,
        ))
        .where(models.CheckIn.gym_id == gym_id)
        .order_by(models.CheckIn.checked_in_at.desc(), models.CheckIn.id.desc())
        .limit(5)
    ).all()
    upcoming = db.execute(select(models.Member.id, models.Member.first_name, models.Member.last_name, models.Membership.ends_on)
        .join(models.Membership, and_(models.Membership.gym_id == models.Member.gym_id, models.Membership.member_id == models.Member.id))
        .where(models.Member.gym_id == gym_id, models.Member.status == "active", models.Membership.status != "cancelled", models.Membership.starts_on <= today, models.Membership.ends_on > today, models.Membership.ends_on <= today + timedelta(days=30))
        .order_by(models.Membership.ends_on).limit(20)).all()
    next_expiry = db.execute(
        select(models.Member.id, models.Membership.ends_on)
        .join(models.Membership, and_(models.Membership.gym_id == models.Member.gym_id, models.Membership.member_id == models.Member.id))
        .where(
            models.Member.gym_id == gym_id,
            models.Member.status == "active",
            models.Membership.status != "cancelled",
            models.Membership.starts_on <= today,
            models.Membership.ends_on > today,
        )
        .order_by(models.Membership.ends_on)
        .limit(1)
    ).first()
    risks = _risk_entries(db, gym_id, gym.timezone, 14, 30, today)
    counts = {"inactive": sum(r["reason_code"] == "inactive" for r in risks), "renewal_due": sum(r["reason_code"] == "renewal_due" for r in risks)}
    at_risk_members = len({entry["member_id"] for entry in risks})
    return {
        "from": start.isoformat(), "to": end.isoformat(), "active_members": active_members,
        "at_risk_members": at_risk_members,
        "check_ins": {"total": checkin_total, "series": series},
        "next_expiry": {"member_id": str(next_expiry[0]), "ends_on": next_expiry[1].isoformat(), "status": "active"} if next_expiry else None,
        "upcoming_renewals": [{"member_id": str(mid), "first_name": first, "last_name": last, "ends_on": ends.isoformat()} for mid, first, last, ends in upcoming],
        "risk_counts": counts,
        "recent_check_ins": [{
            "id": str(check_in_id),
            "member_id": str(member_id),
            "member_name": f"{first_name} {last_name}",
            "checked_in_at": _as_utc(checked_in_at).isoformat().replace("+00:00", "Z"),
            "source": source,
        } for check_in_id, member_id, first_name, last_name, checked_in_at, source in recent_check_ins],
    }


@router.get("/gyms/{gym_id}/retention/at-risk")
def at_risk(gym_id: uuid.UUID, inactive_days: int = Query(14, ge=1, le=365), renewal_days: int = Query(30, ge=0, le=365), limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    gym = get_gym(db, gym_id)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(gym.timezone)).date()
    entries = _risk_entries(db, gym_id, gym.timezone, inactive_days, renewal_days, today)
    return {"items": entries[offset:offset + limit], "limit": limit, "offset": offset, "total": len(entries)}


@router.get("/gyms/{gym_id}/members/{member_id}/timeline")
def timeline(gym_id: uuid.UUID, member_id: uuid.UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    _get_member(db, gym_id, member_id)
    events = []
    for row in db.scalars(select(models.Membership).where(models.Membership.gym_id == gym_id, models.Membership.member_id == member_id)):
        events.append({"type": "membership", "at": row.created_at, "id": str(row.id), "status": row.status, "starts_on": row.starts_on, "ends_on": row.ends_on})
    for row in db.scalars(select(models.CheckIn).where(models.CheckIn.gym_id == gym_id, models.CheckIn.member_id == member_id)):
        events.append({"type": "check_in", "at": row.checked_in_at, "id": str(row.id), "source": row.source})
    for row in db.scalars(select(models.FollowUp).where(models.FollowUp.gym_id == gym_id, models.FollowUp.member_id == member_id)):
        events.append({"type": "follow_up", "at": row.created_at, "id": str(row.id), "status": row.status, "reason_code": row.reason_code})
    for row in db.scalars(select(models.Reminder).join(models.Membership, and_(models.Reminder.gym_id == models.Membership.gym_id, models.Reminder.membership_id == models.Membership.id)).where(models.Reminder.gym_id == gym_id, models.Membership.member_id == member_id)):
        events.append({"type": "reminder", "at": row.scheduled_for, "id": str(row.id), "status": row.status, "channel": row.channel})
    events.sort(key=lambda event: event["at"], reverse=True)
    return {"items": events[offset:offset + limit], "limit": limit, "offset": offset, "total": len(events)}


@router.get("/gyms/{gym_id}/follow-ups")
def list_followups(gym_id: uuid.UUID, status: str | None = "open", assigned_to: uuid.UUID | None = None, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    query = select(models.FollowUp).where(models.FollowUp.gym_id == gym_id)
    if status:
        query = query.where(models.FollowUp.status == status)
    if assigned_to:
        query = query.where(models.FollowUp.assigned_to_user_id == assigned_to)
    return _page(query.order_by(models.FollowUp.due_at, models.FollowUp.created_at.desc()), db, limit, offset)


@router.post("/gyms/{gym_id}/follow-ups", status_code=201)
def create_followup(gym_id: uuid.UUID, payload: schemas.FollowUpCreate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    _get_member(db, gym_id, payload.member_id)
    if payload.assigned_to_user_id:
        assignee = db.scalar(select(models.GymUser).where(models.GymUser.gym_id == gym_id, models.GymUser.user_id == payload.assigned_to_user_id, models.GymUser.status == "active"))
        if not assignee:
            raise HTTPException(404, "Assignee not found")
    row = models.FollowUp(gym_id=gym_id, created_by_user_id=user.id, **payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.patch("/gyms/{gym_id}/follow-ups/{follow_up_id}")
def update_followup(gym_id: uuid.UUID, follow_up_id: uuid.UUID, payload: schemas.FollowUpUpdate, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    row = db.scalar(select(models.FollowUp).where(models.FollowUp.gym_id == gym_id, models.FollowUp.id == follow_up_id))
    if not row:
        raise HTTPException(404, "Follow-up not found")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("assigned_to_user_id"):
        assignee = db.scalar(select(models.GymUser).where(models.GymUser.gym_id == gym_id, models.GymUser.user_id == changes["assigned_to_user_id"], models.GymUser.status == "active"))
        if not assignee:
            raise HTTPException(404, "Assignee not found")
    for key, value in changes.items():
        setattr(row, key, value)
    if row.status == "completed":
        row.completed_at = datetime.now(timezone.utc)
    elif "status" in changes:
        row.completed_at = None
    db.commit()
    db.refresh(row)
    return row


@router.get("/gyms/{gym_id}/reminder-rules")
def list_reminder_rules(gym_id: uuid.UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    query = select(models.ReminderRule).where(
        models.ReminderRule.gym_id == gym_id,
        models.ReminderRule.channel == "email",
    ).order_by(models.ReminderRule.days_before_expiry, models.ReminderRule.channel)
    return _page(query, db, limit, offset)


@router.put("/gyms/{gym_id}/reminder-rules")
def replace_reminder_rules(gym_id: uuid.UUID, payload: schemas.ReminderRulesIn, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    keys = [(rule.days_before_expiry, rule.channel) for rule in payload.rules]
    if len(keys) != len(set(keys)):
        raise HTTPException(400, "Reminder rule offsets and channels must be unique")
    current = db.scalars(select(models.ReminderRule).where(models.ReminderRule.gym_id == gym_id)).all()
    requested = set(keys)
    by_key = {(rule.days_before_expiry, rule.channel): rule for rule in current}
    for existing in current:
        enabled = (existing.days_before_expiry, existing.channel) in requested
        existing.is_enabled = enabled
        if not enabled:
            db.execute(update(models.Reminder).where(
                models.Reminder.gym_id == gym_id,
                models.Reminder.reminder_rule_id == existing.id,
                models.Reminder.status == "pending",
            ).values(status="cancelled", updated_at=datetime.now(timezone.utc)))
    for key in requested:
        if key in by_key:
            by_key[key].is_enabled = True
        else:
            row = models.ReminderRule(gym_id=gym_id, days_before_expiry=key[0], channel=key[1], is_enabled=True)
            db.add(row)
            db.flush()
    db.flush()
    gym = get_gym(db, gym_id)
    active_memberships = db.scalars(select(models.Membership).where(models.Membership.gym_id == gym_id, models.Membership.status.in_(["scheduled", "active"]))).all()
    for membership in active_memberships:
        _enqueue_reminders(db, gym, membership)
    db.commit()
    return {"items": db.scalars(select(models.ReminderRule).where(models.ReminderRule.gym_id == gym_id, models.ReminderRule.is_enabled.is_(True)).order_by(models.ReminderRule.days_before_expiry, models.ReminderRule.channel)).all()}


@router.get("/gyms/{gym_id}/reminders")
def list_reminders(gym_id: uuid.UUID, status: str | None = None, from_date: datetime | None = Query(None, alias="from"), to_date: datetime | None = Query(None, alias="to"), limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, STAFF_ROLES)
    query = select(models.Reminder).where(models.Reminder.gym_id == gym_id)
    if status:
        query = query.where(models.Reminder.status == status)
    if from_date:
        query = query.where(models.Reminder.scheduled_for >= from_date)
    if to_date:
        query = query.where(models.Reminder.scheduled_for <= to_date)
    return _page(query.order_by(models.Reminder.scheduled_for).order_by(models.Reminder.created_at.desc()), db, limit, offset)


@router.post("/gyms/{gym_id}/reminders/{reminder_id}/retry")
def retry_reminder(gym_id: uuid.UUID, reminder_id: uuid.UUID, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    gym_access(db, user, gym_id, OWNER_ROLE)
    reminder = db.scalar(select(models.Reminder).where(models.Reminder.gym_id == gym_id, models.Reminder.id == reminder_id))
    if not reminder:
        raise HTTPException(404, "Reminder not found")
    if reminder.status != "failed":
        raise HTTPException(409, "Only failed reminders can be retried")
    reminder.status = "pending"
    reminder.last_error = None
    db.commit()
    return {"id": str(reminder.id), "status": reminder.status}
