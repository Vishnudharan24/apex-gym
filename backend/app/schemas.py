import re
import uuid
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    gym_name: str = Field(min_length=1, max_length=160)
    timezone: str = Field(min_length=1, max_length=80)
    owner_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown IANA timezone") from exc
        return value

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Invalid email")
        return value


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class InvitationCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: Literal["staff"] = "staff"

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Invalid email")
        return value


class InvitationAccept(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    display_name: str = Field(default="", max_length=160)


class MemberInvitationAccept(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    display_name: str | None = Field(default=None, max_length=160)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Invalid email")
        return value


class InitialMembership(BaseModel):
    plan_id: uuid.UUID
    starts_on: date


class MemberCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    email_opted_in: bool = False
    sms_opted_in: bool = False
    initial_membership: InitialMembership | None = None


class MemberUpdate(BaseModel):
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    status: Literal["active", "inactive"] | None = None
    email_opted_in: bool | None = None
    sms_opted_in: bool | None = None


class PlanCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    duration_days: int = Field(gt=0, le=3650)
    price_minor: int = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, value: str) -> str:
        value = value.upper()
        if not value.isalpha():
            raise ValueError("Currency must be an ISO currency code")
        return value


class PlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    duration_days: int | None = Field(default=None, gt=0, le=3650)
    price_minor: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_active: bool | None = None


class MembershipCreate(BaseModel):
    plan_id: uuid.UUID
    starts_on: date


class MembershipCancel(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ManualCheckIn(BaseModel):
    member_id: uuid.UUID
    request_id: uuid.UUID


class QRCheckIn(BaseModel):
    credential: str = Field(min_length=32, max_length=256)
    request_id: uuid.UUID


class MemberQRCheckIn(BaseModel):
    checkin_code_id: uuid.UUID
    request_id: uuid.UUID


class GymCheckInCodeCreate(BaseModel):
    label: str = Field(default="Main entrance", min_length=1, max_length=100)


class MemberFeeUpdate(BaseModel):
    amount_minor: int | None = Field(default=None, ge=0)
    due_on: date | None = None
    status: Literal["due", "void"] | None = None


class MemberFeePaymentCreate(BaseModel):
    amount_minor: int | None = Field(default=None, ge=0)
    payment_method: Literal["cash", "card", "bank_transfer", "other"]
    reference: str | None = Field(default=None, max_length=500)


class FollowUpCreate(BaseModel):
    member_id: uuid.UUID
    reason_code: Literal["inactive", "renewal_due", "attendance_declining", "manual"] = "manual"
    reason_snapshot: dict = Field(default_factory=dict)
    assigned_to_user_id: uuid.UUID | None = None
    due_at: datetime | None = None


class FollowUpUpdate(BaseModel):
    status: Literal["open", "completed", "dismissed"] | None = None
    outcome: str | None = Field(default=None, max_length=2000)
    assigned_to_user_id: uuid.UUID | None = None
    due_at: datetime | None = None


class ReminderRuleIn(BaseModel):
    days_before_expiry: int = Field(ge=0, le=365)
    channel: Literal["email"]


class ReminderRulesIn(BaseModel):
    rules: list[ReminderRuleIn] = Field(max_length=50)


class GymUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    timezone: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except ZoneInfoNotFoundError as exc:
                raise ValueError("Unknown IANA timezone") from exc
        return value
