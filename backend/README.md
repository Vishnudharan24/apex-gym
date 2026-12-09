# Apex Gym API

FastAPI backend for the gym MVP. PostgreSQL is the production database; SQLAlchemy 2 models and Alembic migrations define its schema. The app does not create tables at startup.

## Local setup

Requirements: Python 3.11+ and PostgreSQL. From the repository root:

```sh
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
```

Configure the database, RSA keys, and exact browser origin in the process environment:

```sh
export DATABASE_URL='postgresql+psycopg://apex_gym:change-me@localhost:5432/apex_gym'
mkdir -p ../.local/jwt
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out ../.local/jwt/private.pem
openssl pkey -in ../.local/jwt/private.pem -pubout -out ../.local/jwt/public.pem
export JWT_PRIVATE_KEY_PATH="$PWD/../.local/jwt/private.pem"
export JWT_PUBLIC_KEY_PATH="$PWD/../.local/jwt/public.pem"
export JWT_KID=initial
export JWT_ISSUER=apex-gym-api
export JWT_AUDIENCE=apex-gym-web
export APP_ENV=development
export PUBLIC_APP_URL='https://localhost:5173'
export CORS_ORIGINS='https://localhost:5173'
export CSRF_TRUSTED_ORIGINS='https://localhost:5173'
```

Keep `.local/jwt` out of source control and provide keys through a secret manager or read-only secret mount in production. There is no built-in signing secret or development key fallback: token issuance fails with `503` until an RSA private key is configured. Key paths can also use `JWT_PRIVATE_KEY`/`JWT_PUBLIC_KEY` PEM values; the older `JWT_PRIVATE_KEY_FILE`/`JWT_PUBLIC_KEY_FILE` path names are accepted as aliases for `JWT_PRIVATE_KEY_PATH`/`JWT_PUBLIC_KEY_PATH`. If a public key is not configured, verification derives it from the configured private key. For key rotation, set `JWT_KID` to the active key id and `JWT_PUBLIC_KEYS` to a JSON object mapping accepted key ids to PEM public-key strings. Keep old public keys in that map until their access tokens expire.

The browser refresh cookie is `__Host-refresh` (`Secure`, `HttpOnly`, `SameSite=Lax`, path `/`); the readable `__Host-csrf` cookie is paired with the `X-CSRF-Token` header. Refresh and logout require both the matching CSRF value and an exact `Origin` listed in `CSRF_TRUSTED_ORIGINS`. Credentialed CORS uses the explicit `CORS_ORIGINS` allow-list; neither setting supports wildcard credentials. Both accept the legacy `ALLOWED_ORIGINS` variable as a fallback. Serve the browser over HTTPS so browsers accept the `__Host-` cookies. `COOKIE_SECURE` defaults to `true`; disabling it is intended only for non-browser tests.

## Migrations and running

Run migrations from `backend/` after setting `DATABASE_URL`:

```sh
alembic upgrade head
uvicorn app.main:app --reload
```

OpenAPI docs are at `/docs`; liveness and database readiness are `/health/live` and `/health/ready`.

The Dockerfile is designed for a repository-root build context, as commonly used by a root Compose file:

```sh
docker build -f backend/Dockerfile -t apex-gym-api .
```

It runs as an unprivileged user and starts `uvicorn app.main:app` on port 8000. Supply `DATABASE_URL`, `JWT_PRIVATE_KEY_PATH`, `JWT_PUBLIC_KEY_PATH`, `JWT_ISSUER`, `JWT_AUDIENCE`, `APP_ENV`, `CORS_ORIGINS`, and `CSRF_TRUSTED_ORIGINS` through Compose. A typical Compose volume mounts the ignored repository-root `.local/jwt` directory read-only at `/run/jwt`, with key path variables set to `/run/jwt/private.pem` and `/run/jwt/public.pem`. Migrations remain an explicit `alembic upgrade head` step from the image's `/app` working directory.

Run a separate worker process alongside the API to deliver due reminders:

```sh
python -m app.reminder_worker --interval 30
```

**Default behavior:** the repository's root Compose file starts this worker after the API is ready. Standalone deployments must start it separately. Reminders are queued but will not be sent unless the worker runs and SMTP is configured. Queue state is available from the reminders API; due email rows become visibly failed when the worker runs without SMTP.

The worker uses these optional SMTP settings: `SMTP_HOST`, `SMTP_PORT` (default `587`), `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS` (default `true`, STARTTLS), and `SMTP_USE_SSL` (default `false`). Username and password must either both be configured or both omitted. Keep SMTP credentials in Compose secrets/environment, never in the image. Delivery only occurs for members with `email_opted_in=true`, a recorded consent timestamp, and a valid email address at send time. Without a usable SMTP configuration, due reminders become `failed` with a visible `last_error`; missing consent/destination cancels the reminder. SMTP acceptance is recorded as `sent`; no email is reported sent before that. Failed reminders can be returned to the queue with the owner retry endpoint. SMTP does not provide exactly-once delivery semantics, so a process failure after remote acceptance but before the database commit can result in a duplicate on retry.

## Tests

```sh
pytest
```

Tests use an isolated in-memory SQLite database and generated test-only RSA keys. They cover registration, signed JWT claims, tenant isolation, staff and member invitation flows, member portal revocation/relinking, owner/member authorization, QR issuance/revocation and idempotent check-in, fee edits/payments/audit history, refresh rotation/reuse revocation, and reminder queue idempotency.

## API notes

Routes use the `/api/v1` prefix and snake_case JSON. Validation and API errors use `application/problem+json`. Pagination is `{ "items": [...], "limit": n, "offset": n, "total": n }` where applicable. Gym-scoped routes authenticate the bearer token and re-check active `gym_users` membership and role in the database on every request.

Member invitations and printed gym check-in QR URLs use `PUBLIC_APP_URL` (defaults to `http://localhost:5173`). Configure it to the externally reachable frontend origin in each deployment. Invitation links are returned only in local/test development without SMTP; production requires configured SMTP delivery.

### Member, plan, and membership responses

`POST /gyms/{gym_id}/members` accepts the plan's member fields and optionally:

```json
{
  "first_name": "Mina",
  "last_name": "Patel",
  "initial_membership": {
    "plan_id": "uuid",
    "starts_on": "2026-12-05"
  }
}
```

It creates the member and optional membership in one transaction. Its response is `{ "member": { ... }, "membership": { ... } | null, "current_ends_on": "YYYY-MM-DD" | null }`. `current_ends_on` is the membership's exclusive end date; without an initial membership both membership values are `null`.

Plan responses use the persisted plan fields: `id`, `gym_id`, `name`, `duration_days`, `price_minor`, `currency`, `is_active`, `created_at`, and `updated_at`. Membership responses use `id`, `gym_id`, `member_id`, `plan_id`, `starts_on`, `ends_on`, `status`, `cancel_reason`, `created_at`, and `updated_at` (`cancel_reason` is null until cancellation). Membership periods are half-open (`[starts_on, ends_on)`), and the end date is derived by adding the plan duration. Existing history is not overwritten. Membership cancellation accepts `{"reason":"..."}` and persists that reason.

`POST /gyms/{gym_id}/members/{member_id}/credentials` returns `{ "id", "member_id", "credential", "issued_at" }`. The opaque `credential` is returned once only; only its SHA-256 hash is stored. QR and manual check-ins return `201`/`outcome: "accepted"` for a new check-in and `200`/`outcome: "duplicate"` for a repeated request id or another check-in within 60 seconds.

### Dashboard and retention

`GET /gyms/{gym_id}/dashboard?from=YYYY-MM-DD&to=YYYY-MM-DD` returns:

```json
{
  "from": "2026-12-01",
  "to": "2026-12-05",
  "active_members": 42,
  "at_risk_members": 8,
  "check_ins": {
    "total": 18,
    "series": [
      { "date": "2026-12-05", "count": 18 }
    ]
  },
  "next_expiry": { "member_id": "uuid", "ends_on": "2026-12-20", "status": "active" },
  "recent_check_ins": [
    { "id": "uuid", "member_id": "uuid", "member_name": "Mina Patel", "checked_in_at": "2026-12-05T10:30:00Z", "source": "qr" }
  ],
  "upcoming_renewals": [
    { "member_id": "uuid", "first_name": "Mina", "last_name": "Patel", "ends_on": "2026-12-20" }
  ],
  "risk_counts": { "inactive": 3, "renewal_due": 5 }
}
```

`next_expiry` is null when no active membership is expiring; otherwise it identifies the soonest active membership's member and exclusive end date. `recent_check_ins` contains the gym's latest five check-ins. Member list items also include `last_check_in_at` and `membership_ends_on` for the latest visit and current membership. Reminder queue responses expose each reminder's `status`, `scheduled_for`, `attempt_count`, `last_error`, and `sent_at`.

Dates in the check-in series and renewal calculations use the gym's configured timezone. The series includes dates with check-ins (not zero-filled dates). The at-risk endpoint returns explainable inactivity and renewal signals with member identity (`member_id`, `first_name`, `last_name`, `email`), `reason_code`, `last_check_in_at`, `days_since_check_in`, `membership_ends_on`, and a human-readable `explanation`; these are workflow signals, not churn predictions.

### Member portal, check-in codes, and fees

Owners invite a member with `POST /gyms/{gym_id}/members/{member_id}/account-invitations`. Invitations expire after 24 hours and store only a token hash. In development without SMTP, the response includes a one-time URL for local use; with SMTP the invitation is emailed. Production requires both SMTP and `PUBLIC_APP_URL`. Accept with `POST /auth/member-invitations/accept` using the invitation email and password; existing users must provide their current password. Owners can revoke access with `DELETE /gyms/{gym_id}/members/{member_id}/account`.

`GET /member/me` returns the authenticated user's active member accounts. For a selected gym, `GET /member/me/memberships?gym_id=...`, `/member/me/attendance?gym_id=...`, and `/member/me/fees?gym_id=...` expose only that caller's history. A member can preview a posted QR with `GET /member/check-in-codes/{code_id}`, then record their own visit with `POST /member/check-ins/qr`; the body contains `checkin_code_id` and `request_id`, never a member ID. Owners create/list/revoke printed codes using `/gyms/{gym_id}/check-in-codes`. These printed codes are static public identifiers, not credentials or proof of physical presence.

Each membership creates a fee at the snapshotted plan amount. Existing fees backfilled by migration use `untracked` status until an owner confirms the amount/status. Owners can list and patch fees, record one full offline payment, and inspect append-only audit events at `/gyms/{gym_id}/members/{member_id}/fees/{fee_id}/history`. Payments are manual records only; no payment is collected by the app. Members can only read their own ledger and payment records.

## Implemented scope and current limitations

Implemented: owner/gym registration and login, staff and member invitation acceptance, RS256 access tokens, refresh rotation/reuse revocation, CSRF/origin checks, gym/staff/member authorization, members/plans/memberships, staff QR credentials and attendance, member portal with posted-gym QR self check-in, attendance/membership/fee history, owner fee corrections/payments/audit, dashboard/retention/timeline/follow-ups, reminder-rule replacement, scheduled SMTP email worker and queue visibility, and health endpoints.

API/operations differences from the plan:

- The staff invitation endpoint returns a one-time invitation token only in non-production mode; production staff invitation email delivery is not implemented. Member portal invitations do use configured SMTP. Without SMTP, only local/test development returns a one-time member invitation URL.
- Reminder rules enqueue idempotent `pending` rows and the worker polls and sends due email reminders when SMTP is configured. The API only accepts email rules; legacy pending SMS rows are marked failed with an explicit unsupported-channel error. If the worker is not running or SMTP is unavailable, reminders remain queued or visibly failed; the API does not claim delivery.
- Rate limiting is process-local and in-memory. Production deployments with multiple workers should put a shared rate limiter at the gateway or use a shared store.
- The member-creation response is wrapped as `member`, `membership`, and `current_ends_on` to expose the optional atomic membership result; the plan's standalone member fields remain in the nested `member` object.
