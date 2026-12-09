import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Index, Integer, LargeBinary, String, Text, Uuid,
    UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base

JsonType = JSON().with_variant(JSONB, "postgresql")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    email_normalized: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class Gym(Base):
    __tablename__ = "gyms"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class GymUser(Base):
    __tablename__ = "gym_users"
    __table_args__ = (CheckConstraint("role IN ('owner','staff')"), CheckConstraint("status IN ('active','suspended','removed')"))
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active", server_default=text("'active'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class StaffInvitation(Base):
    __tablename__ = "staff_invitations"
    __table_args__ = (
        ForeignKeyConstraint(["gym_id", "invited_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        CheckConstraint("role IN ('owner','staff')"),
        Index("staff_invitations_pending_idx", "gym_id", "email_normalized", "expires_at", postgresql_where=text("accepted_at IS NULL"), sqlite_where=text("accepted_at IS NULL")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), nullable=False)
    email_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    invited_by_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class Member(Base):
    __tablename__ = "members"
    __table_args__ = (
        UniqueConstraint("gym_id", "id"),
        Index("members_gym_name_idx", "gym_id", "last_name", "first_name", "id"),
        Index("members_gym_email_unique", "gym_id", "email_normalized", unique=True, postgresql_where=text("email_normalized IS NOT NULL AND status <> 'archived'"), sqlite_where=text("email_normalized IS NOT NULL AND status <> 'archived'")),
        CheckConstraint("status IN ('active','inactive','archived')"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), nullable=False)
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    last_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(Text)
    email_normalized: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active", server_default=text("'active'"))
    email_opted_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    email_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sms_opted_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    sms_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class GymMemberAccount(Base):
    __tablename__ = "gym_member_accounts"
    __table_args__ = (
        UniqueConstraint("gym_id", "member_id"),
        UniqueConstraint("gym_id", "user_id"),
        ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="CASCADE"),
        CheckConstraint("status IN ('active','suspended','removed')"),
        Index("gym_member_accounts_user_idx", "user_id", "status"),
    )
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), primary_key=True)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active", server_default=text("'active'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class MemberAccountInvitation(Base):
    __tablename__ = "member_account_invitations"
    __table_args__ = (
        ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["gym_id", "invited_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        Index("member_account_invitations_pending_idx", "gym_id", "member_id", "expires_at", postgresql_where=text("accepted_at IS NULL"), sqlite_where=text("accepted_at IS NULL")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    email_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    invited_by_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class GymCheckInCode(Base):
    __tablename__ = "gym_checkin_codes"
    __table_args__ = (
        ForeignKeyConstraint(["gym_id", "created_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        Index("gym_checkin_codes_active_idx", "gym_id", "created_at", postgresql_where=text("revoked_at IS NULL"), sqlite_where=text("revoked_at IS NULL")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False, default="Main entrance")
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MembershipPlan(Base):
    __tablename__ = "membership_plans"
    __table_args__ = (UniqueConstraint("gym_id", "id"), UniqueConstraint("gym_id", "name"), CheckConstraint("duration_days > 0"), CheckConstraint("price_minor >= 0"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("gym_id", "id"),
        ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "plan_id"], ["membership_plans.gym_id", "membership_plans.id"], ondelete="RESTRICT"),
        CheckConstraint("ends_on > starts_on"),
        CheckConstraint("status IN ('scheduled','active','expired','cancelled')"),
        Index("memberships_member_history_idx", "gym_id", "member_id", text("starts_on DESC")),
        Index("memberships_expiry_idx", "gym_id", "ends_on", "member_id", postgresql_where=text("status IN ('scheduled','active')"), sqlite_where=text("status IN ('scheduled','active')")),
        Index("memberships_one_active_per_member", "gym_id", "member_id", unique=True, postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class MemberCredential(Base):
    __tablename__ = "member_credentials"
    __table_args__ = (ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="CASCADE"), Index("member_credentials_member_idx", "gym_id", "member_id", postgresql_where=text("revoked_at IS NULL"), sqlite_where=text("revoked_at IS NULL")))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CheckIn(Base):
    __tablename__ = "check_ins"
    __table_args__ = (
        UniqueConstraint("gym_id", "request_id"),
        ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "recorded_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "recorded_by_member_user_id"], ["gym_member_accounts.gym_id", "gym_member_accounts.user_id"], ondelete="RESTRICT"),
        CheckConstraint("source IN ('qr','manual')"),
        CheckConstraint(
            "(recorded_by_user_id IS NOT NULL AND recorded_by_member_user_id IS NULL) OR "
            "(recorded_by_user_id IS NULL AND recorded_by_member_user_id IS NOT NULL)",
            name="ck_check_ins_one_actor",
        ),
        Index("check_ins_member_history_idx", "gym_id", "member_id", text("checked_in_at DESC")),
        Index("check_ins_gym_time_idx", "gym_id", text("checked_in_at DESC")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    source: Mapped[str] = mapped_column(String(6), nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    recorded_by_member_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class MemberFee(Base):
    __tablename__ = "member_fees"
    __table_args__ = (
        UniqueConstraint("gym_id", "id"),
        UniqueConstraint("gym_id", "membership_id"),
        ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "membership_id"], ["memberships.gym_id", "memberships.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "created_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "updated_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        CheckConstraint("amount_minor >= 0"),
        CheckConstraint("status IN ('due','paid','void','untracked')"),
        Index("member_fees_member_due_idx", "gym_id", "member_id", "due_on"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="due", server_default=text("'due'"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class MemberFeeAudit(Base):
    __tablename__ = "member_fee_audits"
    __table_args__ = (
        ForeignKeyConstraint(["gym_id", "fee_id"], ["member_fees.gym_id", "member_fees.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "actor_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        Index("member_fee_audits_history_idx", "gym_id", "fee_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    fee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    before_values: Mapped[dict | None] = mapped_column(JsonType)
    after_values: Mapped[dict] = mapped_column(JsonType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class MemberFeePayment(Base):
    __tablename__ = "member_fee_payments"
    __table_args__ = (
        UniqueConstraint("gym_id", "fee_id"),
        ForeignKeyConstraint(["gym_id", "fee_id"], ["member_fees.gym_id", "member_fees.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "recorded_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        CheckConstraint("amount_minor >= 0"),
        CheckConstraint("payment_method IN ('cash','card','bank_transfer','other')"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    fee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(16), nullable=False)
    reference: Mapped[str | None] = mapped_column(Text)
    recorded_by_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)


class ReminderRule(Base):
    __tablename__ = "reminder_rules"
    __table_args__ = (UniqueConstraint("gym_id", "id"), UniqueConstraint("gym_id", "days_before_expiry", "channel"), CheckConstraint("days_before_expiry >= 0"), CheckConstraint("channel IN ('email','sms')"))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gyms.id", ondelete="CASCADE"), nullable=False)
    days_before_expiry: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(5), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        UniqueConstraint("membership_id", "reminder_rule_id"),
        ForeignKeyConstraint(["gym_id", "membership_id"], ["memberships.gym_id", "memberships.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "reminder_rule_id"], ["reminder_rules.gym_id", "reminder_rules.id"], ondelete="RESTRICT"),
        CheckConstraint("status IN ('pending','sending','sent','failed','cancelled')"),
        CheckConstraint("attempt_count >= 0"),
        Index("reminders_due_idx", "scheduled_for", "id", postgresql_where=text("status = 'pending'"), sqlite_where=text("status = 'pending'")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    reminder_rule_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel: Mapped[str] = mapped_column(String(5), nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", server_default=text("'pending'"))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class FollowUp(Base):
    __tablename__ = "follow_ups"
    __table_args__ = (
        ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "assigned_to_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["gym_id", "created_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        CheckConstraint("reason_code IN ('inactive','renewal_due','attendance_declining','manual')"),
        CheckConstraint("status IN ('open','completed','dismissed')"),
        Index("follow_ups_open_idx", "gym_id", "status", "due_at", text("created_at DESC")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gym_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    reason_code: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_snapshot: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict, server_default=text("'{}'"))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open", server_default=text("'open'"))
    outcome: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, server_default=func.now(), nullable=False)


class RefreshSession(Base):
    __tablename__ = "refresh_sessions"
    __table_args__ = (CheckConstraint("expires_at > created_at"), Index("refresh_sessions_family_idx", "family_id"), Index("refresh_sessions_user_active_idx", "user_id", "expires_at", postgresql_where=text("revoked_at IS NULL"), sqlite_where=text("revoked_at IS NULL")))
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("refresh_sessions.id"))
    user_agent: Mapped[str | None] = mapped_column(Text)
