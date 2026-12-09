# AI-Powered Gym Management & Retention App — Development Plan

## 1. Product goal

Build a subscription-based platform that helps independent gyms manage members, record attendance, identify members at risk of lapsing, and improve retention through timely, actionable follow-up.

The first release should validate the core operational workflow for one gym: set up the gym, add members and memberships, check members in by QR code, see attendance and renewal risks, and contact members with reminders.

Sections 1–15 describe the original owner/staff MVP. The member-facing portal and its additional authorization model are a planned follow-on described in section 16; they are not implemented yet.

## 2. Initial assumptions

- The product is a multi-tenant web app: each gym has a separate account and its data is isolated.
- Gym staff use the React web app on a phone, tablet, or desktop. In the original MVP, members present their personal QR code to staff; the follow-on member portal lets a member scan a QR code posted at the gym.
- A member may have multiple historical memberships, but only one current membership at a time. Membership plans support a duration, price, and active period.
- “AI-powered” in the MVP means transparent, explainable risk and follow-up recommendations based on attendance and renewal dates—not an opaque model or automated decisions.
- Renewal reminders are sent through one provider/channel selected during implementation. In-app/email reminders can be used first; SMS or messaging integrations can follow based on gym needs and regional requirements.
- Payments, billing collection, access-control hardware, and native mobile apps are not required for the first release.

## 3. MVP scope

### Included

1. **Gym account and staff access**
   - Gym onboarding and profile.
   - Secure sign-in and role-based access for owners and staff.
   - Tenant-scoped data access.

2. **Member and membership management**
   - Create, edit, search, and view members.
   - Record contact details, membership plan, start/end dates, and status.
   - View a member’s check-in history and renewal status.
   - Import members by CSV if feasible after the core flow is stable.

3. **QR check-ins**
   - Generate a unique QR credential for each member.
   - Provide a staff-facing scanner/check-in screen.
   - Validate that the member belongs to the gym and has an eligible membership.
   - Record successful check-ins with timestamp and gym.
   - Show a clear result for accepted, expired, inactive, or duplicate/recent scans.
   - Allow staff to search and check in a member manually if scanning is unavailable.

4. **Attendance and retention dashboard**
   - Show active members, check-ins over a selected period, upcoming renewals, and inactive/at-risk members.
   - Define inactivity using a configurable threshold (start with a sensible default such as 14 days without a check-in).
   - Show the evidence behind every risk indicator: last visit, days since visit, and membership end date.
   - Let staff open a member record and record follow-up activity.

5. **Renewal reminders**
   - Configure reminder offsets before membership expiry.
   - Generate reminders for upcoming expirations and show delivery/status in the member timeline.
   - Support preview and manual send in the first version; automate scheduled sending once delivery rules and provider behavior are verified.
   - Avoid duplicate reminders for the same member, membership, and reminder window.

6. **Retention recommendations**
   - Start with deterministic, explainable rules (for example: no visit for N days, declining attendance, or membership expiring soon).
   - Prioritize an actionable follow-up queue rather than presenting a generic “AI score.”
   - Capture whether staff acted on a recommendation and the outcome, enabling later evaluation.

### Out of scope for MVP

- Payment processing, invoicing, refunds, and accounting.
- Door/access-control hardware integration.
- Member-facing mobile applications or self-service portals.
- Complex class scheduling, trainer payroll, inventory, and point-of-sale features.
- Predictive machine-learning models before sufficient, permissioned data exists.
- Automated messages without opt-in, delivery safeguards, and an operational review path.

## 4. Proposed architecture

### Frontend — React

- Responsive owner/staff dashboard and member-management screens.
- QR scanning experience using a browser camera where available, with manual lookup fallback.
- API client with centralized authentication handling, request validation, and error states.
- Dashboard visualizations should be backed by explicit API aggregates, not calculations over an unbounded client-side member list.

### Backend — FastAPI

- Versioned REST API (for example, `/api/v1`).
- JWT bearer access tokens with short expiry, plus rotating, revocable refresh sessions; see the authentication contract below.
- Authentication and authorization dependencies applied consistently to protected routes.
- Service layer for member, membership, check-in, reminder, and retention logic.
- Background worker/scheduler for reminder generation and delivery; keep scheduled work idempotent.
- Structured logs and health/readiness endpoints.

### Database — PostgreSQL

- Relational schema with tenant ownership on all gym-scoped records.
- Database migrations managed by a migration tool selected during setup.
- Enforce tenant and uniqueness constraints in the database where practical.
- Store timestamps consistently in UTC and convert for display using the gym’s configured time zone.

### External integrations

- Email/SMS provider behind a small notification interface so the provider can be changed without rewriting product logic.
- QR values should be opaque, revocable credentials; do not encode personal member data in the QR code.

## 5. Initial data model

- **Gym**: name, contact details, time zone, configuration.
- **User**: login identity, role, status.
- **GymUser**: user-to-gym membership and role; supports staff access.
- **Member**: gym, name, contact details, status, created/updated timestamps.
- **MembershipPlan**: gym, name, duration, price, active flag.
- **Membership**: member, plan, start/end dates, status.
- **MemberCredential**: member, hashed/opaque QR token reference, issued/revoked timestamps.
- **CheckIn**: gym, member, timestamp, source, staff/user where applicable, result.
- **ReminderRule**: gym, event/offset, channel, enabled state.
- **Reminder**: member, membership, scheduled/sent status, provider reference, timestamps, failure details.
- **FollowUp**: member, recommendation/reason, assigned staff, status, outcome, timestamps.

The detailed PostgreSQL schema, lifecycle rules, and indexes are specified in section 12. Membership renewals create a new membership record; historical periods are never overwritten.

## 6. Key API areas

- Authentication: sign-in, sign-out/refresh, current user.
- Gyms and staff: gym profile, staff listing/invitations, role changes.
- Members: list/search, create, update, member detail and timeline.
- Plans and memberships: plan management, membership creation/renewal, status changes.
- Check-ins: QR validation/check-in, manual check-in, member attendance history.
- Dashboard: summary metrics, attendance series, renewal queue, inactive-member queue.
- Reminders: rules, preview, send, delivery status.
- Retention: risk queue, recommendation detail, follow-up actions and outcomes.

Every gym-scoped route must verify the authenticated user’s current access to the requested gym; a gym ID, role, or permission supplied by a client or copied from a stale token is never authorization by itself. The detailed request/response contract is in section 14.

## 7. Delivery phases

### Phase 0 — Product decisions and foundations

- Confirm target gym profile, staff workflow, initial reminder channel, and deployment region.
- Define inactivity and renewal reminder defaults.
- Establish repository structure, local development setup, environment configuration, migrations, and CI checks.
- Write acceptance criteria for the MVP flows.

**Exit criteria:** requirements and data-retention/privacy expectations are clear; frontend and backend can run locally against PostgreSQL.

### Phase 1 — Accounts, tenancy, and member records

- Implement gym onboarding, authentication, staff roles, and tenant isolation.
- Implement member search/create/update and membership plans/periods.
- Add database migrations and focused API/UI tests.

**Exit criteria:** a gym owner can securely sign in and manage members and memberships without access to another gym’s data.

### Phase 2 — QR check-in and attendance

- Issue and revoke member QR credentials.
- Build camera scanning and manual lookup flows.
- Validate membership status on check-in and persist attendance.
- Show member check-in history and basic attendance summaries.

**Exit criteria:** staff can reliably record valid check-ins and understand rejected scans; duplicate/recent scans are handled safely.

### Phase 3 — Dashboard and retention workflow

- Add dashboard aggregates, renewal queue, and configurable inactivity rules.
- Add explainable retention reasons and a staff follow-up queue.
- Record follow-up actions and outcomes.

**Exit criteria:** staff can identify who needs attention, understand why, and track the follow-up.

### Phase 4 — Renewal reminders

- Add reminder rules, message templates, previews, and delivery tracking.
- Add a scheduler/worker with idempotency, retries, and failure visibility.
- Add consent/preferences and unsubscribe handling appropriate to the chosen channel and region.

**Exit criteria:** reminders are not duplicated silently; staff can inspect delivery state and resolve failures.

### Phase 5 — Pilot, hardening, and launch

- Pilot with a small number of gyms and gather usability and operational feedback.
- Review access controls, privacy, backups, logs, rate limits, and error reporting.
- Tune thresholds and dashboard definitions using observed usage.
- Add subscription plans and subscription billing only after product-market validation, unless required for the pilot.

**Exit criteria:** core workflows are reliable in real gym operations, support and recovery procedures are documented, and key product metrics are measurable.

## 8. Quality, security, and operational requirements

- Enforce tenant isolation in backend queries and authorization checks; test cross-tenant access denial.
- Hash passwords with a current password-hashing algorithm; store secrets only in environment/secret-management systems.
- Use HTTPS in deployment, secure session/token handling, input validation, and rate limits on authentication and QR endpoints.
- Keep QR credentials random, non-guessable, revocable, and free of personal data.
- Minimize personal data, define retention/deletion procedures, and obtain consent for communication channels.
- Use database transactions for check-ins and membership changes where multiple records must stay consistent.
- Make background jobs observable, retryable, and idempotent; do not report failed delivery as successful.
- Back up PostgreSQL and test restoration before launch.
- Add accessible labels, keyboard fallbacks, clear loading/error/empty states, and mobile-friendly layouts.

## 9. Testing and acceptance strategy

- **Backend unit tests:** membership eligibility, inactivity calculation, reminder scheduling, duplicate prevention, tenant authorization.
- **API integration tests:** authentication, member lifecycle, QR check-in outcomes, dashboard aggregates, reminder status.
- **Frontend tests:** member management, dashboard states, scanner/manual fallback, error handling.
- **End-to-end tests:** owner setup → add member → check in → observe attendance → identify renewal/inactivity risk → record follow-up.
- **Operational checks:** migration on a clean database, health checks, scheduled-job behavior, backup/restore procedure.

Important edge cases include expired memberships, revoked QR credentials, a member with multiple historical memberships, repeated scans, time-zone boundaries, missing contact details, failed message delivery, and staff access being revoked.

## 10. Success metrics

- Check-in recording success rate and median time to check in.
- Percentage of active members with current membership and usable contact information.
- Number of at-risk members followed up within the chosen service window.
- Renewal rate and member reactivation rate, compared with a baseline.
- Reminder delivery/failure rates and duplicate-send incidents.
- Weekly active gym staff and retention-dashboard usage.

Metrics should be defined before a pilot and interpreted with gym size and seasonality in mind.

## 11. Decisions to confirm before implementation

1. Which gym segment and country/region should the pilot target?
2. Should the first reminder channel be email, SMS, or a messaging platform?
3. What inactivity window and renewal reminder offsets should be defaults?
4. Should members receive only staff-managed QR codes, or also a self-service way to access them?
5. Which authentication approach and hosting provider fit the intended launch?
6. Is CSV import required for the pilot, or can initial members be entered manually?

These decisions can be finalized during Phase 0; the plan intentionally avoids locking in vendors or building beyond the requested planning stage.

---

## 12. PostgreSQL schema (MVP)

Use PostgreSQL UUID primary keys, `timestamptz` for instants, and `date` for membership calendar dates. The API accepts and returns timestamps in ISO 8601 UTC. Store the gym's IANA time-zone name (for example, `Asia/Kolkata`) and use it when calculating local business dates. Use Alembic migrations; do not rely on ORM-created tables in production.

The following is the logical schema contract. Names and SQL types are normative; add conventional `created_at`/`updated_at` timestamps where shown. Apply tenant-aware foreign keys and indexes in migrations as specified.

### 12.1 Identity, gyms, and staff

```sql
CREATE TABLE users (
    id              uuid PRIMARY KEY,
    email           text NOT NULL,
    email_normalized text NOT NULL UNIQUE,
    password_hash   text NOT NULL,
    is_active       boolean NOT NULL DEFAULT true,
    token_version   integer NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE gyms (
    id          uuid PRIMARY KEY,
    name        text NOT NULL,
    timezone    text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE gym_users (
    gym_id      uuid NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    role        text NOT NULL CHECK (role IN ('owner', 'staff')),
    status      text NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'suspended', 'removed')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (gym_id, user_id)
);

CREATE TABLE staff_invitations (
    id                  uuid PRIMARY KEY,
    gym_id              uuid NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
    email_normalized    text NOT NULL,
    role                text NOT NULL CHECK (role IN ('owner', 'staff')),
    token_hash          bytea NOT NULL UNIQUE,
    invited_by_user_id  uuid NOT NULL,
    expires_at          timestamptz NOT NULL,
    accepted_at         timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (gym_id, invited_by_user_id)
        REFERENCES gym_users(gym_id, user_id) ON DELETE RESTRICT
);
CREATE INDEX staff_invitations_pending_idx
    ON staff_invitations (gym_id, email_normalized, expires_at)
    WHERE accepted_at IS NULL;
```

`email_normalized` is the trimmed, case-folded email used for matching and uniqueness; preserve a display form only if the product needs it. Hash passwords using Argon2id. Create the initial gym and its owner membership in one database transaction. An invitation token is random, single-use, stored only as a hash, and expires (24 hours is the initial default).

### 12.2 Members, plans, and membership history

```sql
CREATE TABLE members (
    id                  uuid PRIMARY KEY,
    gym_id              uuid NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
    first_name          text NOT NULL,
    last_name           text NOT NULL,
    email               text,
    email_normalized    text,
    phone               text,
    status              text NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'inactive', 'archived')),
    email_opted_in      boolean NOT NULL DEFAULT false,
    email_consent_at    timestamptz,
    sms_opted_in        boolean NOT NULL DEFAULT false,
    sms_consent_at      timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (gym_id, id)
);
CREATE UNIQUE INDEX members_gym_email_unique
    ON members (gym_id, email_normalized)
    WHERE email_normalized IS NOT NULL AND status <> 'archived';
CREATE INDEX members_gym_name_idx
    ON members (gym_id, last_name, first_name, id);

CREATE TABLE membership_plans (
    id              uuid PRIMARY KEY,
    gym_id          uuid NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
    name            text NOT NULL,
    duration_days   integer NOT NULL CHECK (duration_days > 0),
    price_minor     bigint NOT NULL CHECK (price_minor >= 0),
    currency        char(3) NOT NULL,
    is_active       boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (gym_id, id),
    UNIQUE (gym_id, name)
);

CREATE TABLE memberships (
    id              uuid PRIMARY KEY,
    gym_id          uuid NOT NULL,
    member_id       uuid NOT NULL,
    plan_id         uuid NOT NULL,
    starts_on       date NOT NULL,
    ends_on         date NOT NULL,
    status          text NOT NULL
                    CHECK (status IN ('scheduled', 'active', 'expired', 'cancelled')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (ends_on > starts_on),
    UNIQUE (gym_id, id),
    FOREIGN KEY (gym_id, member_id)
        REFERENCES members(gym_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (gym_id, plan_id)
        REFERENCES membership_plans(gym_id, id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX memberships_one_active_per_member
    ON memberships (gym_id, member_id) WHERE status = 'active';
CREATE INDEX memberships_expiry_idx
    ON memberships (gym_id, ends_on, member_id)
    WHERE status IN ('scheduled', 'active');
CREATE INDEX memberships_member_history_idx
    ON memberships (gym_id, member_id, starts_on DESC);
```

Membership validity uses the half-open date interval `[starts_on, ends_on)`: the start date is included and the end date is not. A check-in is eligible only when the member is active and the gym-local current date falls in that interval. A service/job reconciles membership status to its dates (`scheduled` before start, `active` during the interval, `expired` at/after the end); cancellation is explicit. Dates remain authoritative for eligibility if the reconciliation job is delayed. In a transaction that locks the member row, reject overlapping non-cancelled membership intervals; the partial unique index also prevents two rows from being marked active. Renewal creates a new row and preserves the old row. Price is stored in the plan's smallest currency unit; no payment is collected in the MVP.

### 12.3 QR credentials and attendance

```sql
CREATE TABLE member_credentials (
    id              uuid PRIMARY KEY,
    gym_id          uuid NOT NULL,
    member_id       uuid NOT NULL,
    token_hash      bytea NOT NULL UNIQUE,
    issued_at       timestamptz NOT NULL DEFAULT now(),
    revoked_at      timestamptz,
    FOREIGN KEY (gym_id, member_id)
        REFERENCES members(gym_id, id) ON DELETE CASCADE
);
CREATE INDEX member_credentials_member_idx
    ON member_credentials (gym_id, member_id)
    WHERE revoked_at IS NULL;

CREATE TABLE check_ins (
    id                  uuid PRIMARY KEY,
    gym_id              uuid NOT NULL,
    member_id           uuid NOT NULL,
    checked_in_at       timestamptz NOT NULL DEFAULT now(),
    source              text NOT NULL CHECK (source IN ('qr', 'manual')),
    recorded_by_user_id uuid NOT NULL,
    request_id          uuid NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (gym_id, request_id),
    FOREIGN KEY (gym_id, member_id)
        REFERENCES members(gym_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (gym_id, recorded_by_user_id)
        REFERENCES gym_users(gym_id, user_id) ON DELETE RESTRICT
);
CREATE INDEX check_ins_member_history_idx
    ON check_ins (gym_id, member_id, checked_in_at DESC);
CREATE INDEX check_ins_gym_time_idx
    ON check_ins (gym_id, checked_in_at DESC);
```

Generate QR credentials from at least 256 bits of cryptographically secure randomness. Return the raw credential only once at issuance; put only that opaque value in the QR code and store only its SHA-256 hash in `token_hash`. The credential is a bearer secret: never log it, include personal information in it, or accept it without an authenticated staff user. A member can have multiple historical credentials, but only non-revoked credentials are accepted.

`request_id` is a client-generated UUID used for idempotent check-in submissions. Insert accepted check-ins only. In a transaction, lock the member row, validate gym membership/status/credential/date eligibility, check for a prior accepted check-in within the previous 60 seconds, and insert once. Repeating the same `request_id` returns the original result. A different request inside the 60-second window returns a duplicate outcome and does not create another row.

### 12.4 Reminders, follow-ups, and refresh sessions

```sql
CREATE TABLE reminder_rules (
    id                  uuid PRIMARY KEY,
    gym_id              uuid NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
    days_before_expiry  integer NOT NULL CHECK (days_before_expiry >= 0),
    channel             text NOT NULL CHECK (channel IN ('email', 'sms')),
    is_enabled          boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (gym_id, id),
    UNIQUE (gym_id, days_before_expiry, channel)
);

CREATE TABLE reminders (
    id                  uuid PRIMARY KEY,
    gym_id              uuid NOT NULL,
    membership_id       uuid NOT NULL,
    reminder_rule_id    uuid NOT NULL,
    channel             text NOT NULL CHECK (channel IN ('email', 'sms')),
    scheduled_for       timestamptz NOT NULL,
    status              text NOT NULL
                        CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')),
    attempt_count       integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    provider_message_id text,
    last_error          text,
    sent_at             timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (membership_id, reminder_rule_id),
    FOREIGN KEY (gym_id, membership_id)
        REFERENCES memberships(gym_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (gym_id, reminder_rule_id)
        REFERENCES reminder_rules(gym_id, id) ON DELETE RESTRICT
);
CREATE INDEX reminders_due_idx ON reminders (scheduled_for, id)
    WHERE status = 'pending';

CREATE TABLE follow_ups (
    id                  uuid PRIMARY KEY,
    gym_id              uuid NOT NULL,
    member_id           uuid NOT NULL,
    assigned_to_user_id uuid,
    reason_code         text NOT NULL
                        CHECK (reason_code IN ('inactive', 'renewal_due', 'attendance_declining', 'manual')),
    reason_snapshot     jsonb NOT NULL DEFAULT '{}'::jsonb,
    status              text NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'completed', 'dismissed')),
    outcome             text,
    due_at              timestamptz,
    completed_at        timestamptz,
    created_by_user_id  uuid NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (gym_id, member_id)
        REFERENCES members(gym_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (gym_id, assigned_to_user_id)
        REFERENCES gym_users(gym_id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY (gym_id, created_by_user_id)
        REFERENCES gym_users(gym_id, user_id) ON DELETE RESTRICT
);
CREATE INDEX follow_ups_open_idx
    ON follow_ups (gym_id, status, due_at, created_at DESC);

CREATE TABLE refresh_sessions (
    id                  uuid PRIMARY KEY,
    user_id             uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    family_id           uuid NOT NULL,
    token_hash          bytea NOT NULL UNIQUE,
    created_at          timestamptz NOT NULL DEFAULT now(),
    expires_at          timestamptz NOT NULL,
    revoked_at          timestamptz,
    replaced_by_id      uuid REFERENCES refresh_sessions(id),
    user_agent          text,
    CHECK (expires_at > created_at)
);
CREATE INDEX refresh_sessions_family_idx ON refresh_sessions (family_id);
CREATE INDEX refresh_sessions_user_active_idx
    ON refresh_sessions (user_id, expires_at)
    WHERE revoked_at IS NULL;
```

Reminder generation and sending are separate jobs. Create a reminder idempotently for each membership/rule pair, send only when consent and a valid destination exist, and persist provider failures for staff visibility. Retries must not create duplicate sends; use an outbox/provider idempotency key if the provider supports it. Retention queue signals are explainable rules, not ML predictions; `reason_snapshot` records the values shown to staff at creation time.

All gym-scoped reads and writes must include the authenticated gym scope in the SQL predicate. Composite foreign keys above prevent accidentally linking a member, plan, or staff user from another gym. Do not cascade-delete business records such as memberships or check-ins; archive members and preserve audit history.

## 13. Authentication and authorization contract

### 13.1 Browser and API token model

- Use short-lived **JWT access tokens** as `Authorization: Bearer <access_token>`; access-token lifetime is 10 minutes.
- Sign access JWTs with **RS256** using a private key held in a secret manager. Keep verification keys available to all API instances, include a `kid`, and support key rotation. Do not use a shared hard-coded secret or accept an algorithm selected by the token.
- JWT claims: `iss`, `aud`, `sub` (user UUID), `iat`, `exp`, `jti`, `token_version`, and `token_use: "access"`. Pin issuer, audience, algorithm, and required claims during verification; reject expired, malformed, not-yet-valid, wrong-audience, wrong-issuer, or non-access tokens.
- Do not put passwords, email, member data, refresh tokens, or long-lived gym permissions in the JWT. A gym ID in a request is only a selector; the API must look up current `gym_users` membership and role on every gym-scoped request.
- Store refresh tokens as random opaque values, never as JWTs. Persist only a cryptographic hash, rotate on every successful refresh, and bind each rotation to a session family. Set a fixed 30-day absolute session expiry for the MVP.
- For the React browser app, deliver refresh tokens only in a host-only `Secure`, `HttpOnly`, `SameSite=Lax` cookie (for example, `__Host-refresh`). Do not put tokens in `localStorage` or `sessionStorage`. Keep access tokens in memory and reacquire them after reload through refresh.
- Refresh and logout are cookie-authenticated state-changing requests: require an exact allowed `Origin` and a CSRF token in a custom header matched to a same-site CSRF cookie. Use credentialed CORS only for explicit frontend origins; never combine credentials with wildcard origins. Prefer serving the API behind the same-site application origin.
- Hash refresh and invitation secrets before storage. On detected refresh-token reuse, revoke the entire token family and require sign-in again. Revoke refresh sessions on logout; revoke all sessions by incrementing `users.token_version`. Check user active state and token version during authorization.
- Login errors must not reveal whether an email exists. Rate-limit sign-in, registration, invitation acceptance, refresh, and QR check-in endpoints. Record security events without logging credentials or bearer tokens.

Do not implement the deprecated OAuth 2.0 Resource Owner Password Credentials grant. This first-party app uses a JSON login endpoint and HTTP Bearer access-token scheme; refresh is a separate secure-cookie flow.

### 13.2 Roles and access checks

- `owner`: manage gym profile, staff, plans, members, memberships, reminders, and follow-ups.
- `staff`: manage members and memberships, issue/revoke QR credentials, record check-ins, view dashboard/retention queue, and manage follow-ups. Staff cannot manage gym staff or security settings.
- Public endpoints: register gym/owner, sign in, refresh, accept a valid invitation, and health check.
- Every protected request authenticates the user, confirms `users.is_active`, checks token version, loads the current `gym_users` row for the requested gym, and enforces the route's required role.
- Return `404` for inaccessible gym-scoped resources where that avoids disclosing whether another gym's record exists.
- When staff access is suspended or removed, deny the next request immediately through the database membership check. Removal is a soft status change so historical check-ins remain attributable. Incrementing token version invalidates all of that user's access tokens.

## 14. REST API contract

### 14.1 Conventions

- Base path: `/api/v1`; JSON request/response bodies use `snake_case`.
- IDs are UUIDs. List endpoints accept `limit` (default 50, maximum 100) and `offset` (default 0); responses include `items`, `limit`, `offset`, and `total`.
- Dates use `YYYY-MM-DD`; instants use ISO 8601 UTC, such as `2026-12-05T07:30:00Z`.
- Money uses integer `price_minor` plus ISO 4217 `currency`; never use floating-point amounts.
- Protected routes require `Authorization: Bearer <JWT>`. Do not accept access tokens in query strings or request bodies.
- Return `application/problem+json` errors with `{ "type": "about:blank", "title": "Conflict", "status": 409, "detail": "...", "code": "membership_overlap", "request_id": "..." }`. `detail` must not expose secrets or another tenant's data. Validation errors use `400` with field-level errors; do not leak stack traces.
- Common statuses: `400` invalid input, `401` missing/invalid/expired authentication, `403` authenticated but insufficient permission, `404` absent or inaccessible resource, `409` state conflict or idempotency conflict, `422` semantically invalid request, `429` rate limit, `500` unexpected server failure.
- FastAPI's OpenAPI document is the source of truth for generated interactive docs. Keep request/response models and documented status codes in sync with this contract.

### 14.2 Authentication and onboarding

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /auth/register` | Public, rate-limited | Create first owner and gym atomically. |
| `POST /auth/login` | Public, rate-limited | Verify credentials; return access JWT and set refresh/CSRF cookies. |
| `POST /auth/refresh` | Refresh cookie + CSRF | Rotate refresh token and return a new access JWT. |
| `POST /auth/logout` | Refresh cookie + CSRF | Revoke current refresh family and clear cookies. |
| `POST /auth/logout-all` | Owner/staff bearer | Revoke all user refresh sessions and increment token version. |
| `GET /auth/me` | Bearer | Return current user and current gym memberships/roles. |
| `POST /auth/invitations/accept` | Public, rate-limited | Accept an invitation using its one-time token and create/login the invited user. |

`POST /auth/register`

```json
{
  "gym_name": "Northside Fitness",
  "timezone": "Asia/Kolkata",
  "owner_name": "Asha Rao",
  "email": "owner@example.com",
  "password": "user-supplied password"
}
```

Return `201` with `{ "user": { "id": "uuid", "email": "owner@example.com" }, "gym": { "id": "uuid", "name": "Northside Fitness", "timezone": "Asia/Kolkata" }, "access_token": "...", "token_type": "bearer", "expires_in": 600 }`. Set the refresh and CSRF cookies. Validate password policy and timezone; never return a password hash.

`POST /auth/login` accepts `{ "email": "...", "password": "..." }`. On success, return the same token envelope plus the user; on any credential failure return the same generic `401` response. Refresh returns a new access-token envelope and rotates the cookie; a stale/reused refresh token revokes its family and returns `401`.

### 14.3 Gym and staff

| Method and path | Role | Purpose |
|---|---|---|
| `GET /gyms/{gym_id}` | Owner or staff | Read gym profile. |
| `PATCH /gyms/{gym_id}` | Owner | Update name/timezone. |
| `GET /gyms/{gym_id}/staff` | Owner | List active and suspended staff. |
| `POST /gyms/{gym_id}/staff/invitations` | Owner | Invite an email as `staff` (or owner if explicitly permitted). |
| `POST /gyms/{gym_id}/staff/{user_id}/suspend` | Owner | Suspend a staff membership. |
| `DELETE /gyms/{gym_id}/staff/{user_id}` | Owner | Remove staff membership; prevent removal of the last active owner. |

Invitation create body: `{ "email": "staff@example.com", "role": "staff" }`. Return `202` without disclosing whether that email already has an account. Send the one-time token through the configured email provider; never return it in production responses or logs. Invitation acceptance expires after 24 hours and creates the membership in the invited gym only.

### 14.4 Members, plans, and memberships

| Method and path | Role | Purpose |
|---|---|---|
| `GET /gyms/{gym_id}/members?search=&status=&limit=&offset=` | Owner or staff | Search/list gym members. |
| `POST /gyms/{gym_id}/members` | Owner or staff | Create a member and optional initial membership. |
| `GET /gyms/{gym_id}/members/{member_id}` | Owner or staff | Member details, current membership, and latest attendance. |
| `PATCH /gyms/{gym_id}/members/{member_id}` | Owner or staff | Update profile, status, or contact preferences. |
| `POST /gyms/{gym_id}/members/{member_id}/archive` | Owner | Archive without deleting history. |
| `GET /gyms/{gym_id}/plans` | Owner or staff | List plans. |
| `POST /gyms/{gym_id}/plans` | Owner | Create a plan. |
| `PATCH /gyms/{gym_id}/plans/{plan_id}` | Owner | Update/deactivate plan; do not alter existing membership history. |
| `POST /gyms/{gym_id}/members/{member_id}/memberships` | Owner or staff | Start or schedule a membership period. |
| `GET /gyms/{gym_id}/members/{member_id}/memberships` | Owner or staff | List membership history. |
| `POST /gyms/{gym_id}/memberships/{membership_id}/cancel` | Owner or staff | Cancel an eligible membership with an explicit reason. |

Create-member body:

```json
{
  "first_name": "Mina",
  "last_name": "Patel",
  "email": "mina@example.com",
  "phone": "+15551234567",
  "email_opted_in": false,
  "sms_opted_in": false
}
```

Create-membership body: `{ "plan_id": "uuid", "starts_on": "2026-12-05" }`. The service derives `ends_on` from the plan duration (exclusive), checks plan and member belong to the path gym, and rejects overlapping non-cancelled periods with `409 membership_overlap`. Return `201` with the persisted membership. Renewals always create a new membership record.

### 14.5 QR credentials and check-ins

| Method and path | Role | Purpose |
|---|---|---|
| `POST /gyms/{gym_id}/members/{member_id}/credentials` | Owner or staff | Issue a QR credential; reveal raw value once. |
| `DELETE /gyms/{gym_id}/credentials/{credential_id}` | Owner or staff | Revoke credential. |
| `POST /gyms/{gym_id}/check-ins/qr` | Owner or staff | Validate presented QR secret and record check-in. |
| `POST /gyms/{gym_id}/check-ins/manual` | Owner or staff | Record staff-selected member check-in. |
| `GET /gyms/{gym_id}/members/{member_id}/check-ins?from=&to=&limit=&offset=` | Owner or staff | List attendance history. |

QR body: `{ "credential": "opaque-secret", "request_id": "uuid" }`. Manual body: `{ "member_id": "uuid", "request_id": "uuid" }`. On accepted check-in, return `201` with `{ "id": "uuid", "member_id": "uuid", "checked_in_at": "...Z", "source": "qr", "outcome": "accepted" }`. For a repeated request ID or recent duplicate, return `200` with `outcome: "duplicate"` and the prior check-in; do not insert a second row. Unknown/revoked credential, inactive member, or ineligible membership returns a non-success problem response and never records an accepted attendance row. Never echo the QR secret.

### 14.6 Dashboard, retention, and follow-up

| Method and path | Role | Purpose |
|---|---|---|
| `GET /gyms/{gym_id}/dashboard?from=&to=` | Owner or staff | Return active members, check-in counts/series, upcoming renewals, and risk counts. |
| `GET /gyms/{gym_id}/retention/at-risk?inactive_days=14&renewal_days=30&limit=&offset=` | Owner or staff | List explainable inactivity/renewal risks and evidence. |
| `GET /gyms/{gym_id}/members/{member_id}/timeline?limit=&offset=` | Owner or staff | Return membership, check-in, reminder, and follow-up events. |
| `GET /gyms/{gym_id}/follow-ups?status=open&assigned_to=&limit=&offset=` | Owner or staff | List follow-up work. |
| `POST /gyms/{gym_id}/follow-ups` | Owner or staff | Create a manual or risk-generated follow-up. |
| `PATCH /gyms/{gym_id}/follow-ups/{follow_up_id}` | Owner or staff | Assign, complete, or dismiss; completion can include outcome. |

Risk entries include `member_id`, `reason_code`, `last_check_in_at`, `days_since_check_in`, `membership_ends_on`, and a human-readable explanation. A member with no attendance has `last_check_in_at: null`. Defaults are 14 days inactive and renewal within 30 days; owner settings may adjust them in a later increment. Risk conditions are deterministic and must be described as signals, not certainty of churn.

### 14.7 Reminders and health

| Method and path | Role | Purpose |
|---|---|---|
| `GET /gyms/{gym_id}/reminder-rules` | Owner | List configured reminder offsets/channels. |
| `PUT /gyms/{gym_id}/reminder-rules` | Owner | Replace the gym's reminder rules idempotently. |
| `GET /gyms/{gym_id}/reminders?status=&from=&to=&limit=&offset=` | Owner or staff | Inspect queued and delivered reminders. |
| `POST /gyms/{gym_id}/reminders/{reminder_id}/retry` | Owner | Retry a failed reminder when consent and destination remain valid. |
| `GET /health/live` | Public | Process liveness only. |
| `GET /health/ready` | Public or deployment-restricted | Readiness, including database connectivity. |

Reminder-rule body: `{ "rules": [{ "days_before_expiry": 7, "channel": "email" }] }`. The scheduler creates jobs idempotently; sending is asynchronous. Return delivery state, never claim a message was sent until the provider confirms acceptance. Check member consent and destination at send time, not only when scheduling.

The current MVP implements email delivery only; the API rejects SMS rules and the UI offers only email. SMS or messaging integrations remain a later increment.

## 15. MVP acceptance criteria and delivery order

The release is MVP-ready only when all of the following end-to-end flows work:

1. An owner registers a gym; the gym and owner membership are committed atomically. The owner can sign in, refresh, and sign out. Refresh rotation, expiry, logout, and reuse detection are covered by tests.
2. The owner adds a staff member by invitation. The staff user can access only the invited gym and only permitted routes. A suspended staff member is denied on their next API request.
3. Staff creates a member and plan, creates a membership, and receives a clear conflict for a cross-gym plan or overlapping membership period.
4. Staff issues a QR credential, scans it with a new request ID, and records one accepted check-in. Repeat submissions are idempotent; revoked, invalid, expired, inactive, or wrong-gym credentials cannot create check-ins.
5. Dashboard and retention results reflect persisted check-ins and membership dates in the gym's local timezone and provide evidence for each risk.
6. Reminder rules create one reminder per eligible membership/rule. Consent, provider failures, retry behavior, and delivery status are visible; no failed delivery is presented as success.
7. Automated tests cover database constraints, authentication/authorization, tenant isolation, duplicate check-ins, date boundaries, refresh-token reuse, and reminder idempotency. API docs are served from the FastAPI OpenAPI schema.

Recommended implementation order: schema and migrations → registration/login/refresh and gym authorization → members/plans/memberships → QR/check-ins → dashboard/retention/follow-ups → reminder scheduler/provider → pilot hardening. Do not start with a predictive ML model; collect only consented, necessary data and validate the value of the explainable workflow first.

## 16. Owner/member portal and self check-in

This section describes the implemented member-facing increment for the owner/staff application. It adds member account linking, personal attendance and fee views, and authenticated self check-in without weakening tenant isolation or giving members access to staff tools.

### 16.1 Goal, assumptions, and scope

- Provide a responsive member web experience, usable from a phone browser. Keep native iOS/Android apps out of scope for this increment.
- Treat `owner`, existing `staff`, and `member` as gym-scoped relationships, not global user types. A person may have different roles at different gyms; authorization must resolve the role against the requested gym on every request.
- Use the existing `User` identity and JWT/refresh-session flow. Do not put gym roles, member IDs, or long-lived permissions in the access token.
- An owner creates the member record and sends a single-use account invitation to the member's verified email. The member accepts it to create or connect a login and link it to that one member record. Do not link accounts by matching an unverified email or by accepting a member ID supplied by the browser.
- A member sees only their own profile, current/past membership details, attendance history, and fee ledger. They cannot browse the directory, other members' attendance/fees, owner dashboards, staff tools, or retention/follow-up information.
- For this plan, “fee details” means the membership amount, due/paid status, and owner-recorded payment entries. It does not include online payment collection, refunds, installments, tax invoices, or a payment gateway.
- The member scans a gym-specific QR code printed and displayed at the gym. It identifies the gym/check-in location; it is not an authentication credential and must contain no member data. A static printed code can be photographed and used remotely, so this first version cannot prove physical presence cryptographically. Require member authentication, an active linked account, eligible membership, rate limits, and duplicate suppression. If remote check-ins become a material concern, the next security increment is a time-limited rotating code displayed at the entrance.

### 16.2 Role and permission matrix

| Capability | Owner | Staff (existing) | Member |
|---|---:|---:|---:|
| Manage gym profile, staff, plans, and reminder settings | Yes | No | No |
| Create/update member profiles and memberships | Yes | As currently permitted | No |
| Invite/revoke a member account | Yes | No in the first increment | No |
| Record manual check-in | Yes | Yes | No |
| Scan a posted gym QR to check in | Yes, for own linked member account if applicable | Yes, through the existing staff flow | Yes, for own account only |
| View owner dashboard, retention signals, and follow-ups | Yes | Yes, per current permissions | No |
| View personal attendance and membership history | Yes | For member operations | Yes, own account only |
| Create/adjust a fee or mark it paid | Yes | No in the first increment | No |
| View fee ledger | Yes | As currently permitted | Yes, own account only |

Preserve the current staff authorization behavior. Member endpoints use a distinct member-account dependency and must not pass merely because a request has a valid bearer token or because the caller is a staff user.

### 16.3 Account linking and database changes

Add a gym-scoped `GymMemberAccount` association with `gym_id`, `member_id`, `user_id`, `status`, and timestamps. Enforce one account per member per gym and at most one linked member profile per user per gym with unique constraints; use composite foreign keys to ensure the member belongs to that gym. A user may be linked to member profiles at multiple gyms. Keep the existing `GymUser` relation for owner/staff access.

Add a `MemberAccountInvitation` record with gym/member scope, normalized invited email, hashed one-time token, expiry, acceptance timestamp, and inviter. Store only a hash of the invitation token, use a short expiry, make acceptance single-use, and do not return invitation tokens in production API responses.

Add a `GymCheckInCode` record for posted QR codes, including gym/location, creation and revocation timestamps, and optional label. The QR should contain only an app URL and unguessable public code identifier; it must not be used as a bearer secret. Owners can revoke and replace a damaged or copied code.

Add a `MemberFee` ledger record scoped to gym, member, and membership, containing amount in minor currency units, currency, due date, and status (`due`, `paid`, `void`, or migration-only `untracked`). Store offline payment records separately in `MemberFeePayment`; preserve a `MemberFeeAudit` before/after event for fee creation, edits, and payment recording. New membership fees start as due. Historical fees are backfilled as untracked rather than guessing whether they were paid. Owners can correct a fee, mark it void, or record one full offline payment; members receive read-only access.

Update the check-in actor model so every row can be attributed to exactly one authorized actor: either the current staff user (existing QR/manual flow) or the linked member account (posted-gym-QR flow). Keep the gym/member foreign-key constraints, idempotency key, local-time eligibility check, and 60-second duplicate behavior. Migrate existing `qr` source values without losing history, and distinguish member self-check-in from staff QR check-in in the resulting source/audit data.

### 16.4 Member and owner API additions

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /gyms/{gym_id}/members/{member_id}/account-invitations` | Owner | Invite the member attached to that profile. |
| `POST /auth/member-invitations/accept` | Public, rate-limited | Accept an invitation and create or link the login. |
| `GET /member/me` | Member bearer | Return the caller's linked member profile, gym, and current membership summary. |
| `GET /member/me/memberships?gym_id=` | Member bearer | Return the caller's own membership history for the selected linked gym. |
| `GET /member/me/attendance?gym_id=&from=&to=&limit=&offset=` | Member bearer | Return only the caller's check-in history for the selected linked gym. |
| `GET /member/me/fees?gym_id=&limit=&offset=` | Member bearer | Return only the caller's fee ledger and recorded offline payments for the selected linked gym. |
| `GET /member/check-in-codes/{code_id}` | Member bearer | Validate a posted code and return gym name and eligible membership summary for confirmation. |
| `POST /member/check-ins/qr` | Member bearer | Submit the scanned posted-gym code and a client-generated request ID; derive member identity from the token/account link. |
| `GET /gyms/{gym_id}/check-in-codes` | Owner | List active/revoked posted-gym QR codes. |
| `POST /gyms/{gym_id}/check-in-codes` | Owner | Create a code for printing and posting. |
| `DELETE /gyms/{gym_id}/check-in-codes/{code_id}` | Owner | Revoke a code. |
| `GET /gyms/{gym_id}/members/{member_id}/fees` | Owner | Inspect one member's fee ledger. |
| `PATCH /gyms/{gym_id}/members/{member_id}/fees/{fee_id}` | Owner | Correct the amount/due date or void a fee. |
| `GET /gyms/{gym_id}/members/{member_id}/fees/{fee_id}/history` | Owner | Read the immutable audit history for a fee. |
| `POST /gyms/{gym_id}/members/{member_id}/fees/{fee_id}/payments` | Owner | Record an offline payment and update the fee ledger. |

`GET /member/me` returns an `accounts` array; the attendance, membership-history, and fee endpoints require a `gym_id` query parameter so a user linked to multiple gyms can choose the right account. The member QR request must not accept a `member_id` or trust a client-supplied role. Resolve the scanned code to its gym, resolve the caller to the single active member account in that gym, then validate member status and membership dates before previewing or recording the check-in. Return the existing accepted/duplicate response shape without revealing other member or account data. Reject revoked codes, unlinked/suspended accounts, inactive or ineligible memberships, and repeated requests according to the same idempotency policy as staff check-ins.

### 16.5 Frontend flows

1. **Owner:** open a member profile, invite the member, see invitation/account-link status, and revoke member portal access without deleting the member or attendance history.
2. **Member:** accept the invitation, sign in, see their current membership and fee status, inspect their attendance history, and open the scanner from a “Check in” action.
3. **Member check-in:** request camera permission only when scanning; allow a member to paste a gym QR URL/code if camera access is unavailable. Show the gym name and membership eligibility before submission, then show accepted, duplicate, or rejected outcome.
4. **Owner fees:** review each charge, correct/void it, record an offline payment with method and optional reference, and inspect audit events. The member portal displays the resulting read-only balance/history.
5. Keep owner and member navigation/layout states distinct. Do not render owner/member switching controls unless the authenticated user actually has both scoped relationships.

### 16.6 Delivery plan and acceptance criteria

1. **Authorization and schema:** add member-account linking, invitation lifecycle, fee ledger, gym QR codes, and the check-in actor migration. Backfill no accounts automatically; existing members remain owner-managed until invited.
2. **Account lifecycle:** implement owner invitations, secure member acceptance/login, access revocation, and scoped `/member/me`. Test token expiry/reuse, duplicate links, and cross-gym linking.
3. **Attendance:** add code issuance/revocation and member QR scan. Test valid, revoked, unknown-gym, inactive-member, expired-membership, duplicate, rate-limited, and cross-tenant cases. Preserve the existing staff QR/manual flow.
4. **Member portal:** add account, attendance, and membership views with loading/empty/error states; confirm a member cannot access owner routes or another member's records by changing IDs.
5. **Fee ledger:** create fee records from membership plans, add owner-only payment recording, and add member-only read access. Verify amount/currency/date history and audit attribution; do not imply that an offline payment was collected by the app.
6. **Pilot readiness:** test phone-sized layouts and camera permission on HTTPS, add audit/security events without logging QR codes or invitation tokens, and document the static-QR remote-use limitation.

The increment is implemented and its focused backend tests cover invitation acceptance/reuse, member-only record access, owner-only fee/code operations, QR preview/revocation/idempotency, and portal revocation. Phone camera behavior still requires browser/device verification over HTTPS; the static-code remote-use limitation remains.
