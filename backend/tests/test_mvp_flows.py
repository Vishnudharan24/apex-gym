from datetime import date, datetime, timedelta, timezone
import uuid

import jwt
from sqlalchemy import select

from app.models import MemberAccountInvitation, Reminder, User


def register(client, email="owner@example.com"):
    response = client.post("/api/v1/auth/register", json={
        "gym_name": "Northside Fitness",
        "timezone": "Asia/Kolkata",
        "owner_name": "Asha Rao",
        "email": email,
        "password": "a-very-strong-password",
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return body, {"Authorization": f"Bearer {body['access_token']}"}


def test_registration_tenant_isolation_and_atomic_initial_membership(client):
    owner, headers = register(client)
    claims = jwt.decode(owner["access_token"], options={"verify_signature": False, "verify_exp": False})
    assert claims["token_use"] == "access"
    assert claims["iss"] == "apex-gym-api"
    assert claims["aud"] == "apex-gym-web"
    assert claims["exp"] - claims["iat"] == 600
    outsider, outsider_headers = register(client, "other@example.com")
    gym_id = owner["gym"]["id"]
    other_gym_id = outsider["gym"]["id"]

    plan_response = client.post(f"/api/v1/gyms/{gym_id}/plans", headers=headers, json={
        "name": "Monthly", "duration_days": 30, "price_minor": 4500, "currency": "INR",
    })
    assert plan_response.status_code == 201, plan_response.text
    plan = plan_response.json()
    assert plan["gym_id"] == gym_id
    assert plan["duration_days"] == 30
    assert plan["price_minor"] == 4500

    start = date.today().isoformat()
    response = client.post(f"/api/v1/gyms/{gym_id}/members", headers=headers, json={
        "first_name": "Mina",
        "last_name": "Patel",
        "email": "mina@example.com",
        "initial_membership": {"plan_id": plan["id"], "starts_on": start},
    })
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["member"]["email"] == "mina@example.com"
    assert result["membership"]["member_id"] == result["member"]["id"]
    assert result["current_ends_on"] == (date.fromisoformat(start) + timedelta(days=30)).isoformat()

    forbidden = client.get(f"/api/v1/gyms/{gym_id}/members", headers=outsider_headers)
    assert forbidden.status_code == 404
    cross_tenant_plan = client.post(
        f"/api/v1/gyms/{other_gym_id}/members/{result['member']['id']}/memberships",
        headers=outsider_headers,
        json={"plan_id": plan["id"], "starts_on": start},
    )
    assert cross_tenant_plan.status_code == 404


def test_membership_overlap_qr_dedupe_and_revocation(client):
    owner, headers = register(client)
    gym_id = owner["gym"]["id"]
    plan = client.post(f"/api/v1/gyms/{gym_id}/plans", headers=headers, json={
        "name": "Monthly", "duration_days": 30, "price_minor": 4500, "currency": "INR",
    }).json()
    member_result = client.post(f"/api/v1/gyms/{gym_id}/members", headers=headers, json={
        "first_name": "Mina", "last_name": "Patel",
        "initial_membership": {"plan_id": plan["id"], "starts_on": date.today().isoformat()},
    })
    assert member_result.status_code == 201
    member_id = member_result.json()["member"]["id"]

    overlap = client.post(f"/api/v1/gyms/{gym_id}/members/{member_id}/memberships", headers=headers, json={
        "plan_id": plan["id"], "starts_on": date.today().isoformat(),
    })
    assert overlap.status_code == 409
    assert overlap.json()["code"] == "membership_overlap"

    issued = client.post(f"/api/v1/gyms/{gym_id}/members/{member_id}/credentials", headers=headers)
    assert issued.status_code == 201
    credential = issued.json()["credential"]
    request_id = str(uuid.uuid4())
    check = client.post(f"/api/v1/gyms/{gym_id}/check-ins/qr", headers=headers, json={
        "credential": credential, "request_id": request_id,
    })
    assert check.status_code == 201
    assert check.json()["outcome"] == "accepted"
    repeated = client.post(f"/api/v1/gyms/{gym_id}/check-ins/qr", headers=headers, json={
        "credential": credential, "request_id": request_id,
    })
    assert repeated.status_code == 200
    assert repeated.json()["id"] == check.json()["id"]
    within_dedupe_window = client.post(f"/api/v1/gyms/{gym_id}/check-ins/qr", headers=headers, json={
        "credential": credential, "request_id": str(uuid.uuid4()),
    })
    assert within_dedupe_window.status_code == 200
    assert within_dedupe_window.json()["id"] == check.json()["id"]
    assert within_dedupe_window.json()["outcome"] == "duplicate"
    assert "credential" not in check.json()

    revoke = client.delete(f"/api/v1/gyms/{gym_id}/credentials/{issued.json()['id']}", headers=headers)
    assert revoke.status_code == 204
    rejected = client.post(f"/api/v1/gyms/{gym_id}/check-ins/qr", headers=headers, json={
        "credential": credential, "request_id": str(uuid.uuid4()),
    })
    assert rejected.status_code == 404
    history = client.get(f"/api/v1/gyms/{gym_id}/members/{member_id}/check-ins", headers=headers)
    assert history.json()["total"] == 1
    member = client.get(f"/api/v1/gyms/{gym_id}/members?limit=10", headers=headers).json()["items"][0]
    assert member["last_check_in_at"] is not None
    assert member["membership_ends_on"] is not None
    dashboard = client.get(f"/api/v1/gyms/{gym_id}/dashboard", headers=headers).json()
    assert dashboard["recent_check_ins"][0]["member_name"] == "Mina Patel"
    assert dashboard["recent_check_ins"][0]["source"] == "qr"


def test_refresh_rotation_reuse_revokes_family_and_csrf_origin(client):
    registration, headers = register(client)
    old_refresh = client.cookies.get("__Host-refresh")
    csrf = client.cookies.get("__Host-csrf")
    assert old_refresh and csrf
    denied_origin = client.post("/api/v1/auth/refresh", headers={"Origin": "https://evil.example", "X-CSRF-Token": csrf})
    assert denied_origin.status_code == 403

    rotated = client.post("/api/v1/auth/refresh", headers={
        "Origin": "http://localhost:5173", "X-CSRF-Token": csrf,
    })
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["access_token"] != registration["access_token"]
    new_refresh = client.cookies.get("__Host-refresh")
    new_csrf = client.cookies.get("__Host-csrf")
    assert new_refresh and new_refresh != old_refresh

    reuse = client.post("/api/v1/auth/refresh", cookies={
        "__Host-refresh": old_refresh, "__Host-csrf": new_csrf,
    }, headers={"Origin": "http://localhost:5173", "X-CSRF-Token": new_csrf})
    assert reuse.status_code == 401
    after_reuse = client.post("/api/v1/auth/refresh", cookies={
        "__Host-refresh": new_refresh, "__Host-csrf": new_csrf,
    }, headers={"Origin": "http://localhost:5173", "X-CSRF-Token": new_csrf})
    assert after_reuse.status_code == 401


def test_logout_revokes_refresh_and_logout_all_invalidates_access(client):
    registration, headers = register(client)
    refresh_token = client.cookies.get("__Host-refresh")
    csrf = client.cookies.get("__Host-csrf")
    logout = client.post("/api/v1/auth/logout", headers={
        "Origin": "http://localhost:5173", "X-CSRF-Token": csrf,
    })
    assert logout.status_code == 204
    assert "__Host-refresh" not in client.cookies
    replay = client.post("/api/v1/auth/refresh", cookies={
        "__Host-refresh": refresh_token, "__Host-csrf": csrf,
    }, headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf})
    assert replay.status_code == 401

    all_sessions = client.post("/api/v1/auth/logout-all", headers=headers)
    assert all_sessions.status_code == 204
    gym_id = registration["gym"]["id"]
    assert client.get(f"/api/v1/gyms/{gym_id}", headers=headers).status_code == 401


def test_refresh_without_cookie_is_unauthorized_before_csrf(client):
    no_refresh = client.post("/api/v1/auth/refresh")
    assert no_refresh.status_code == 401
    with_refresh_without_csrf = client.post(
        "/api/v1/auth/refresh",
        cookies={"__Host-refresh": "opaque-refresh-value"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert with_refresh_without_csrf.status_code == 403


def test_staff_invitation_suspension_and_reminder_queue(client):
    owner, owner_headers = register(client)
    gym_id = owner["gym"]["id"]
    invitation = client.post(f"/api/v1/gyms/{gym_id}/staff/invitations", headers=owner_headers, json={
        "email": "staff@example.com", "role": "staff",
    })
    assert invitation.status_code == 202
    accepted = client.post("/api/v1/auth/invitations/accept", json={
        "token": invitation.json()["token"],
        "email": "staff@example.com",
        "password": "another-strong-password",
        "display_name": "Staff User",
    })
    assert accepted.status_code == 200
    staff_headers = {"Authorization": f"Bearer {accepted.json()['access_token']}"}

    plan = client.post(f"/api/v1/gyms/{gym_id}/plans", headers=owner_headers, json={
        "name": "Annual", "duration_days": 365, "price_minor": 45000, "currency": "INR",
    }).json()
    start = date.today().isoformat()
    member = client.post(f"/api/v1/gyms/{gym_id}/members", headers=staff_headers, json={
        "first_name": "Dev", "last_name": "Member",
        "initial_membership": {"plan_id": plan["id"], "starts_on": start},
    })
    assert member.status_code == 201
    unsupported_sms = client.put(f"/api/v1/gyms/{gym_id}/reminder-rules", headers=owner_headers, json={
        "rules": [{"days_before_expiry": 0, "channel": "sms"}],
    })
    assert unsupported_sms.status_code == 400
    rules = {"rules": [{"days_before_expiry": 7, "channel": "email"}]}
    first = client.put(f"/api/v1/gyms/{gym_id}/reminder-rules", headers=owner_headers, json=rules)
    second = client.put(f"/api/v1/gyms/{gym_id}/reminder-rules", headers=owner_headers, json=rules)
    assert first.status_code == second.status_code == 200
    queued = client.get(f"/api/v1/gyms/{gym_id}/reminders", headers=staff_headers)
    assert queued.json()["total"] == 1
    assert {item["status"] for item in queued.json()["items"]} == {"pending"}

    dashboard = client.get(f"/api/v1/gyms/{gym_id}/dashboard", headers=staff_headers)
    assert dashboard.status_code == 200
    assert {"active_members", "at_risk_members", "check_ins", "upcoming_renewals", "risk_counts", "recent_check_ins"} <= dashboard.json().keys()
    assert dashboard.json()["active_members"] == 1
    assert dashboard.json()["at_risk_members"] == 1
    assert dashboard.json()["next_expiry"]["ends_on"] is not None

    with client.app.state.test_session_factory() as db:
        legacy_sms = db.scalar(select(Reminder).where(Reminder.gym_id == uuid.UUID(gym_id)))
        legacy_sms.channel = "sms"
        legacy_sms.scheduled_for = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        from app.reminders import process_due_reminders

        delivery = process_due_reminders(db)
    assert delivery == {"sent": 0, "failed": 1, "cancelled": 0}
    failed_sms = client.get(f"/api/v1/gyms/{gym_id}/reminders?status=failed", headers=owner_headers).json()
    assert "SMS" in failed_sms["items"][0]["last_error"]

    suspended = client.post(f"/api/v1/gyms/{gym_id}/staff/{accepted.json()['user']['id']}/suspend", headers=owner_headers)
    assert suspended.status_code == 200
    assert client.get(f"/api/v1/gyms/{gym_id}", headers=staff_headers).status_code == 404


def test_due_email_reminder_requires_consent_and_configured_smtp(client, monkeypatch):
    owner, headers = register(client)
    gym_id = owner["gym"]["id"]
    plan = client.post(f"/api/v1/gyms/{gym_id}/plans", headers=headers, json={
        "name": "Monthly", "duration_days": 30, "price_minor": 4500, "currency": "INR",
    }).json()
    start = date.today().isoformat()
    created = client.post(f"/api/v1/gyms/{gym_id}/members", headers=headers, json={
        "first_name": "Mina", "last_name": "Patel", "email": "mina@example.com",
        "email_opted_in": True,
        "initial_membership": {"plan_id": plan["id"], "starts_on": start},
    })
    assert created.status_code == 201
    rules = client.put(f"/api/v1/gyms/{gym_id}/reminder-rules", headers=headers, json={
        "rules": [{"days_before_expiry": 30, "channel": "email"}],
    })
    assert rules.status_code == 200

    for setting in ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM"):
        monkeypatch.delenv(setting, raising=False)
    from app.reminders import process_due_reminders

    due_at = datetime.now(timezone.utc) + timedelta(days=2)
    with client.app.state.test_session_factory() as db:
        no_transport = process_due_reminders(db, now=due_at)
    assert no_transport == {"sent": 0, "failed": 1, "cancelled": 0}
    failed = client.get(f"/api/v1/gyms/{gym_id}/reminders?status=failed", headers=headers).json()
    assert failed["total"] == 1
    assert "SMTP" in failed["items"][0]["last_error"]

    sent_to = []
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_FROM", "gym@example.test")
    monkeypatch.setenv("SMTP_USE_TLS", "false")
    monkeypatch.setattr("app.reminders.send_email", lambda config, recipient, subject, body: sent_to.append(recipient))
    retried = client.post(f"/api/v1/gyms/{gym_id}/reminders/{failed['items'][0]['id']}/retry", headers=headers)
    assert retried.json()["status"] == "pending"
    with client.app.state.test_session_factory() as db:
        delivered = process_due_reminders(db, now=due_at)
    assert delivered == {"sent": 1, "failed": 0, "cancelled": 0}
    assert sent_to == ["mina@example.com"]
    sent = client.get(f"/api/v1/gyms/{gym_id}/reminders?status=sent", headers=headers).json()
    assert sent["total"] == 1
    assert sent["items"][0]["sent_at"] is not None

    no_consent = client.post(f"/api/v1/gyms/{gym_id}/members", headers=headers, json={
        "first_name": "No", "last_name": "Consent", "email": "no-consent@example.com",
        "initial_membership": {"plan_id": plan["id"], "starts_on": start},
    })
    assert no_consent.status_code == 201
    with client.app.state.test_session_factory() as db:
        withheld = process_due_reminders(db, now=due_at)
    assert withheld == {"sent": 0, "failed": 0, "cancelled": 1}
    cancelled = client.get(f"/api/v1/gyms/{gym_id}/reminders?status=cancelled", headers=headers).json()
    assert cancelled["total"] == 1
    assert "consent" in cancelled["items"][0]["last_error"]


def test_registration_fails_closed_without_signing_key(client, monkeypatch):
    for setting in ("JWT_PRIVATE_KEY", "JWT_PRIVATE_KEY_PATH", "JWT_PRIVATE_KEY_FILE", "JWT_PUBLIC_KEY", "JWT_PUBLIC_KEY_PATH", "JWT_PUBLIC_KEY_FILE"):
        monkeypatch.delenv(setting, raising=False)
    response = client.post("/api/v1/auth/register", json={
        "gym_name": "No Key Gym",
        "timezone": "UTC",
        "owner_name": "Owner",
        "email": "no-key@example.com",
        "password": "a-very-strong-password",
    })
    assert response.status_code == 503
    with client.app.state.test_session_factory() as db:
        assert db.scalar(select(User.id)) is None


def test_member_invitation_checkin_private_records_and_fee_payment(client):
    owner, owner_headers = register(client)
    gym_id = owner["gym"]["id"]
    plan = client.post(f"/api/v1/gyms/{gym_id}/plans", headers=owner_headers, json={
        "name": "Monthly", "duration_days": 30, "price_minor": 4500, "currency": "INR",
    }).json()
    created = client.post(f"/api/v1/gyms/{gym_id}/members", headers=owner_headers, json={
        "first_name": "Mina",
        "last_name": "Patel",
        "email": "mina@example.com",
        "initial_membership": {"plan_id": plan["id"], "starts_on": date.today().isoformat()},
    })
    assert created.status_code == 201, created.text
    member_id = created.json()["member"]["id"]

    invitation = client.post(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/account-invitations",
        headers=owner_headers,
    )
    assert invitation.status_code == 202, invitation.text
    assert "token" in invitation.json()
    accepted = client.post("/api/v1/auth/member-invitations/accept", json={
        "token": invitation.json()["token"],
        "email": "mina@example.com",
        "password": "a-very-strong-member-password",
    })
    assert accepted.status_code == 200, accepted.text
    member_headers = {"Authorization": f"Bearer {accepted.json()['access_token']}"}
    member_me = client.get("/api/v1/member/me", headers=member_headers)
    assert member_me.status_code == 200, member_me.text
    assert member_me.json()["accounts"][0]["member_id"] == member_id
    assert member_me.json()["accounts"][0]["fees_due"] == [{"currency": "INR", "amount_minor": 4500}]

    code = client.post(f"/api/v1/gyms/{gym_id}/check-in-codes", headers=owner_headers, json={"label": "Front desk"})
    assert code.status_code == 201, code.text
    preview = client.get(f"/api/v1/member/check-in-codes/{code.json()['id']}", headers=member_headers)
    assert preview.status_code == 200
    assert preview.json()["gym_name"] == "Northside Fitness"
    request_id = str(uuid.uuid4())
    checkin = client.post("/api/v1/member/check-ins/qr", headers=member_headers, json={
        "checkin_code_id": code.json()["id"],
        "request_id": request_id,
    })
    assert checkin.status_code == 201, checkin.text
    assert checkin.json()["member_id"] == member_id
    repeat = client.post("/api/v1/member/check-ins/qr", headers=member_headers, json={
        "checkin_code_id": code.json()["id"],
        "request_id": request_id,
    })
    assert repeat.status_code == 200
    assert repeat.json()["id"] == checkin.json()["id"]
    attendance = client.get(f"/api/v1/member/me/attendance?gym_id={gym_id}", headers=member_headers)
    assert attendance.status_code == 200
    assert attendance.json()["total"] == 1
    member_history = client.get(f"/api/v1/member/me/memberships?gym_id={gym_id}", headers=member_headers)
    assert member_history.status_code == 200
    assert member_history.json()["items"][0]["plan_name"] == "Monthly"

    revoked_code = client.delete(
        f"/api/v1/gyms/{gym_id}/check-in-codes/{code.json()['id']}",
        headers=owner_headers,
    )
    assert revoked_code.status_code == 204
    assert client.get(
        f"/api/v1/member/check-in-codes/{code.json()['id']}",
        headers=member_headers,
    ).status_code == 404

    fees = client.get(f"/api/v1/member/me/fees?gym_id={gym_id}", headers=member_headers)
    assert fees.status_code == 200
    fee = fees.json()["items"][0]
    assert fee["status"] == "due"
    edited_fee = client.patch(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/fees/{fee['id']}",
        headers=owner_headers,
        json={"amount_minor": 5000},
    )
    assert edited_fee.status_code == 200
    assert edited_fee.json()["amount_minor"] == 5000
    payment = client.post(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/fees/{fee['id']}/payments",
        headers=owner_headers,
        json={"payment_method": "cash"},
    )
    assert payment.status_code == 201, payment.text
    updated_fees = client.get(f"/api/v1/member/me/fees?gym_id={gym_id}", headers=member_headers).json()
    assert updated_fees["items"][0]["status"] == "paid"
    assert updated_fees["items"][0]["amount_minor"] == 5000
    assert updated_fees["items"][0]["payment"]["payment_method"] == "cash"
    history = client.get(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/fees/{fee['id']}/history",
        headers=owner_headers,
    )
    assert history.status_code == 200
    assert [item["action"] for item in history.json()["items"]] == ["payment_recorded", "updated", "created"]
    assert client.get(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/fees/{fee['id']}/history",
        headers=member_headers,
    ).status_code == 404

    other_owner, _ = register(client, "other-gym-owner@example.com")
    assert client.get(
        f"/api/v1/member/me/attendance?gym_id={other_owner['gym']['id']}",
        headers=member_headers,
    ).status_code == 404

    assert client.get(f"/api/v1/gyms/{gym_id}/dashboard", headers=member_headers).status_code == 404
    replay = client.post("/api/v1/auth/member-invitations/accept", json={
        "token": invitation.json()["token"],
        "email": "mina@example.com",
        "password": "a-very-strong-member-password",
    })
    assert replay.status_code == 400

    assert client.delete(f"/api/v1/gyms/{gym_id}/members/{member_id}/account", headers=owner_headers).status_code == 204
    assert client.get("/api/v1/member/me", headers=member_headers).status_code == 404
    reinvite = client.post(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/account-invitations",
        headers=owner_headers,
    )
    assert reinvite.status_code == 202
    relinked = client.post("/api/v1/auth/member-invitations/accept", json={
        "token": reinvite.json()["token"],
        "email": "mina@example.com",
        "password": "a-very-strong-member-password",
    })
    assert relinked.status_code == 200, relinked.text
    assert client.get("/api/v1/member/me", headers={
        "Authorization": f"Bearer {relinked.json()['access_token']}",
    }).status_code == 200


def test_member_invitation_expiry_and_checkin_requires_current_membership(client):
    owner, owner_headers = register(client)
    gym_id = owner["gym"]["id"]
    member = client.post(f"/api/v1/gyms/{gym_id}/members", headers=owner_headers, json={
        "first_name": "No", "last_name": "Membership", "email": "no-membership@example.com",
    })
    assert member.status_code == 201
    member_id = member.json()["member"]["id"]
    invitation = client.post(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/account-invitations",
        headers=owner_headers,
    )
    assert invitation.status_code == 202
    with client.app.state.test_session_factory() as db:
        row = db.scalar(select(MemberAccountInvitation).where(MemberAccountInvitation.id == uuid.UUID(invitation.json()["invitation_id"])))
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    expired = client.post("/api/v1/auth/member-invitations/accept", json={
        "token": invitation.json()["token"],
        "email": "no-membership@example.com",
        "password": "a-very-strong-member-password",
    })
    assert expired.status_code == 400
    renewed_invitation = client.post(
        f"/api/v1/gyms/{gym_id}/members/{member_id}/account-invitations",
        headers=owner_headers,
    )
    assert renewed_invitation.status_code == 202
    accepted = client.post("/api/v1/auth/member-invitations/accept", json={
        "token": renewed_invitation.json()["token"],
        "email": "no-membership@example.com",
        "password": "a-very-strong-member-password",
    })
    assert accepted.status_code == 200
    member_headers = {"Authorization": f"Bearer {accepted.json()['access_token']}"}
    code = client.post(f"/api/v1/gyms/{gym_id}/check-in-codes", headers=owner_headers, json={})
    assert code.status_code == 201
    preview = client.get(
        f"/api/v1/member/check-in-codes/{code.json()['id']}",
        headers=member_headers,
    )
    assert preview.status_code == 409
