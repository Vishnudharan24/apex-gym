import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import parseaddr

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import models


@dataclass(frozen=True)
class SMTPConfig:
    host: str
    port: int
    sender: str
    username: str | None
    password: str | None
    use_tls: bool
    use_ssl: bool


def smtp_config() -> SMTPConfig | None:
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    if not host or not sender:
        return None
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
        if not 1 <= port <= 65535:
            return None
    except ValueError:
        return None
    username = os.getenv("SMTP_USERNAME") or None
    password = os.getenv("SMTP_PASSWORD") or None
    if (username is None) != (password is None):
        return None
    sender_addr = parseaddr(sender)[1]
    if not sender_addr or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", sender_addr):
        return None
    return SMTPConfig(
        host=host,
        port=port,
        sender=sender,
        username=username,
        password=password,
        use_tls=os.getenv("SMTP_USE_TLS", "true").lower() not in {"0", "false", "no"},
        use_ssl=os.getenv("SMTP_USE_SSL", "false").lower() in {"1", "true", "yes"},
    )


def send_email(config: SMTPConfig, recipient: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = config.sender
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    if config.use_ssl:
        with smtplib.SMTP_SSL(config.host, config.port, timeout=15, context=ssl.create_default_context()) as client:
            if config.username:
                client.login(config.username, config.password)
            client.send_message(message)
        return
    with smtplib.SMTP(config.host, config.port, timeout=15) as client:
        if config.use_tls:
            client.starttls(context=ssl.create_default_context())
        if config.username:
            client.login(config.username, config.password)
        client.send_message(message)


def _failure(row: models.Reminder, reason: str, now: datetime) -> None:
    row.status = "failed"
    row.attempt_count += 1
    row.last_error = reason
    row.updated_at = now


def process_due_reminders(db: Session, *, now: datetime | None = None, limit: int = 25) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    counts = {"sent": 0, "failed": 0, "cancelled": 0}

    stale_before = now - timedelta(minutes=15)
    db.execute(update(models.Reminder).where(
        models.Reminder.status == "sending",
        models.Reminder.updated_at < stale_before,
    ).values(
        status="failed",
        last_error="Delivery worker stopped during send; safe to retry.",
        updated_at=now,
    ))
    db.commit()
    config = smtp_config()

    for _ in range(limit):
        row = db.scalar(
            select(models.Reminder)
            .where(
                models.Reminder.status == "pending",
                models.Reminder.scheduled_for <= now,
            )
            .order_by(models.Reminder.scheduled_for, models.Reminder.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not row:
            break
        if row.channel != "email":
            _failure(row, f"{row.channel.upper()} reminder delivery is not implemented.", now)
            db.commit()
            counts["failed"] += 1
            continue
        if not config:
            _failure(row, "SMTP transport is not configured or is incomplete.", now)
            db.commit()
            counts["failed"] += 1
            continue

        data = db.execute(
            select(models.Member, models.Membership, models.Gym)
            .join(models.Membership, (models.Membership.gym_id == models.Member.gym_id) & (models.Membership.member_id == models.Member.id))
            .join(models.Gym, models.Gym.id == models.Member.gym_id)
            .where(
                models.Membership.gym_id == row.gym_id,
                models.Membership.id == row.membership_id,
                models.Member.gym_id == row.gym_id,
            )
        ).first()
        if not data:
            row.status = "cancelled"
            row.last_error = "Membership or member is unavailable."
            row.updated_at = now
            db.commit()
            counts["cancelled"] += 1
            continue

        member, membership, gym = data
        address = parseaddr(member.email or "")[1]
        if member.status != "active":
            cancel_reason = "Member is not active."
        elif not member.email_opted_in or not member.email_consent_at:
            cancel_reason = "Member has not provided email consent."
        elif not address or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
            cancel_reason = "Member has no valid email destination."
        elif membership.status == "cancelled":
            cancel_reason = "Membership is cancelled."
        else:
            cancel_reason = None
        if cancel_reason:
            row.status = "cancelled"
            row.last_error = cancel_reason
            row.updated_at = now
            db.commit()
            counts["cancelled"] += 1
            continue

        row.status = "sending"
        row.attempt_count += 1
        row.last_error = None
        row.updated_at = now
        db.commit()
        subject = f"Membership renewal reminder - {gym.name}"
        body = (
            f"Hello {member.first_name},\n\n"
            f"Your membership at {gym.name} is scheduled to end on "
            f"{membership.ends_on.isoformat()}. Please contact the gym to discuss renewal.\n"
        )
        try:
            send_email(config, address, subject, body)
        except (OSError, smtplib.SMTPException, ValueError):
            row.status = "failed"
            row.last_error = "SMTP delivery failed. Check the configured mail transport."
            row.updated_at = datetime.now(timezone.utc)
            db.commit()
            counts["failed"] += 1
        else:
            row.status = "sent"
            row.sent_at = datetime.now(timezone.utc)
            row.updated_at = row.sent_at
            row.last_error = None
            db.commit()
            counts["sent"] += 1
    return counts
