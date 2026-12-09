# Formwell — Gym Management & Retention

Formwell is a multi-tenant gym operations MVP built with React, FastAPI, and PostgreSQL. It brings member records, membership plans, QR/manual check-ins, attendance reporting, and explainable retention signals into one staff workspace.

## What works in the MVP

- Gym owner signup and sign-in with 10-minute RS256 JWT access tokens and rotating, revocable refresh sessions.
- Gym-scoped member and membership-plan management, with optional initial membership assignment and history-preserving renewals.
- One-time QR credential issuance, camera/manual check-in, and duplicate-safe attendance recording.
- Attendance dashboard, renewal/inactivity signals, and staff follow-up creation.
- Renewal reminder rules, delivery queue, and an opt-in SMTP email worker.
- Owner invitations for member portal accounts, personal attendance and fee views, and authenticated self check-in from printed gym QR codes.
- Owner fee-ledger updates/payment recording with history, plus gym check-in QR creation, printing, and revocation.
- Responsive React workspace with member search and attendance chart.

Retention indicators are deterministic prompts based on visits and membership dates; they are not churn predictions. Configure SMTP values in `.env` to send opted-in email reminders and member portal invitations. SMS, online payment processing, and gym access hardware are not included. Printed QR codes are static and cannot prove that a member is physically at the gym.

## Run the development stack

Requirements: Docker Compose, OpenSSL, and a modern browser.

1. Copy the environment template and set a unique local database password:

   ```sh
   cp .env.example .env
   ```

2. Create a local RSA signing key pair. These files are ignored by Git and mounted read-only into the API container:

   ```sh
   mkdir -p .local/jwt
   openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out .local/jwt/private.pem
   openssl pkey -in .local/jwt/private.pem -pubout -out .local/jwt/public.pem
   chmod 600 .local/jwt/private.pem
   ```

3. Optionally add SMTP settings to `.env`. Without a working SMTP transport, due email reminders are recorded as failed rather than marked as sent. In local development, member invitations return a one-time link in the owner UI; outside development, SMTP is required to send invitations.

4. Start the app:

   ```sh
   LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)" docker compose up --build
   ```

   The UID/GID settings let the API container read the mode-`600` private key that you own, while keeping the key private to your local account. The API applies Alembic migrations before starting. A separate worker processes email reminders. The web app is available at [http://localhost:5173](http://localhost:5173), and FastAPI's interactive API documentation is at [http://localhost:8000/docs](http://localhost:8000/docs).

Use the signup screen to create the first gym owner and gym. Create a membership plan, then add a member and optionally assign that plan. Member QR credentials are shown only once when issued.

Owners can invite members from the member list. Members accept the invitation, then use the member portal to see their own membership, fees, and attendance. Create and print gym QR codes from the owner navigation; a logged-in member scans the posted code and confirms the gym before check-in.

For running the backend outside Compose, key configuration, migrations, tests, and additional environment variables, see [backend/README.md](./backend/README.md). Frontend scripts and configuration are in [web/package.json](./web/package.json).

## Project layout

```text
backend/       FastAPI API, SQLAlchemy models, migrations, and tests
web/           React + TypeScript frontend
compose.yaml   Local PostgreSQL, API, reminder worker, and web development stack
GYM_MANAGEMENT_APP_PLAN.md
               Product scope, schema, API, JWT, and acceptance criteria
```

## Security notes

- Never use the local development key pair or the placeholder `.env.example` database password in production.
- Keep JWT private keys and production secrets in a managed secret store. Rotate signing keys using a controlled deployment process.
- The frontend keeps access tokens in memory; refresh tokens are secure, HttpOnly cookies and are rotated by the API.
- HTTPS is required in production. Configure exact frontend origins, CSRF protection, secure cookie flags, backup retention, and communication consent before a real-gym pilot.
