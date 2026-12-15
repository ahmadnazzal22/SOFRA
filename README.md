# SOFRA

**A conversation-first food ordering platform** — customers browse real,
multi-branch restaurant catalogs, build carts, and track orders in Arabic
(RTL) or English (LTR) from a single chat interface, while couriers execute
deliveries from a Flutter app with live GPS tracking, and operators run the
catalog, orders, finance, and loyalty programs from a secured admin console.

SOFRA is built around three guarantees:

- **Real data only.** Prices, availability, order states, distances, and
  loyalty balances always come from the backend; the UI never invents them.
- **Fail-closed integrations.** Payments, WhatsApp OTP, push notifications,
  maps, and GPS tracking activate only when explicitly configured with
  credentials; otherwise they stay safely disabled or mocked.
- **Verified delivery.** Every surface is covered by automated tests
  (Playwright browser E2E, pytest API/SQL suites, Flutter widget and
  on-device harness tests) gated by GitHub Actions on every push.

> **License:** proprietary — all rights reserved. No license file is
> included in this repository yet.

---

## Table of Contents

- [Architecture](#architecture)
- [Features](#features)
  - [Customer experience](#1-customer-experience-web)
  - [Intelligent assistant (chatbot)](#2-intelligent-assistant-chatbot)
  - [Courier application](#3-courier-application-flutter)
  - [Restaurant operations](#4-restaurant-operations)
  - [Admin console and finance](#5-admin-console-and-finance)
- [Technology stack](#technology-stack)
- [Quick start (local development)](#quick-start-local-development)
- [Configuration](#configuration)
- [API and BFF](#api-and-bff)
- [Deployment](#deployment)
- [Testing and quality assurance](#testing-and-quality-assurance)
- [Security model](#security-model)
- [Integration readiness](#integration-readiness)
- [Project structure](#project-structure)
- [Contributing](#contributing)

---

## Architecture

```text
┌────────────────────────────┐        ┌─────────────────────────────┐
│ Customer web (Next.js)     │        │ Courier app (Flutter)       │
│ • conversation-first UI    │        │ • offers / pickup / GPS     │
│ • Arabic RTL + English LTR │        │ • delivery + failure flows  │
└─────────────┬──────────────┘        └──────────────┬──────────────┘
              │ HTTPS (same-origin BFF)              │ HTTPS (Bearer)
              ▼                                      ▼
┌─────────────────────────────────────────────────────────────────────┐
│ Next.js BFF routes (/api/console/[...path], /api/session/*)         │
│ • HttpOnly session cookies • origin checks on mutations             │
│ • allowlisted relay • token refresh-on-401 with in-flight dedupe    │
└──────────────────────────────┬──────────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│ FastAPI backend (Python)                                            │
│ • auth + admin MFA (TOTP)   • catalog/orders/loyalty                 │
│ • assistant runtime         • finance ledger + PayTabs webhooks      │
│ • delivery tracking + GPS   • notification outbox                    │
└──────────────────────────────┬──────────────────────────────────────┘
                               ▼
                 PostgreSQL + PostGIS (Alembic migrations)

Optional, fail-closed integrations: PayTabs (payments/IPN),
WAHA WhatsApp gateway (OTP + order notifications), Firebase Cloud
Messaging (push), geocoding providers, commercial map tile providers.
```

Key design decisions:

- **Browser → BFF → backend.** The browser never calls the backend
  directly; Next.js route handlers relay allowlisted paths with the
  HttpOnly session cookie, keeping tokens out of JavaScript reach.
- **Conversation is the storefront.** Search, comparison, cart, checkout,
  order tracking, profile, and loyalty all live in one chat surface
  (`/` and `/chat` render the same app), fully localized in Arabic and
  English.
- **Money is exact.** Amounts use decimal arithmetic end-to-end
  (3-decimal JOD fils internally, formatted to two decimals in the UI).
- **Every integration is opt-in.** Missing credentials disable the
  feature cleanly (mock push, disabled OTP providers, grey map panel,
  tracking gate returning 503) instead of failing loudly in production.

## Features

### 1. Customer experience (web)

- Password sign-in with localized errors, language persistence, and
  consent-safe session handling; signed-out shells redirect to sign-in.
- Arabic (RTL) default with full English (LTR) switching, responsive
  layouts from 320px phones to desktop, and axe-core accessibility checks.
- Catalog browsing across branches with Arabic-aware search, filters,
  and deterministic ranking; prices rendered from live branch menus.
- Cart building with quantities, server-side quotes, idempotent order
  creation (`Idempotency-Key`, expected-total and quote-fingerprint
  guards), and order cancellation flows with reason capture.
- Order timeline showing backend actor attribution per transition,
  live status polling for in-flight orders, and delivery tracking.
- Profile management (saved full name, account summary computed from
  real order records: completed / failed / active / cancelled counts).
- **Loyalty program** with exact rules:
  - Earn **1 point per 1 JOD** on eligible subtotal, credited only after
    delivery *and* payment confirmation, replay-protected.
  - Point value **0.005 JOD** (100 points = 0.500 JOD).
  - Minimum redemption **100 points**; redemption capped at **50%** of
    the order subtotal after promotions; expiry and tier rules apply.
  - Balance, expiring-soon points, and ledger history in the account view.

### 2. Intelligent assistant (chatbot)

- Deterministic, grounded runtime as the production default: catalog
  search, restaurant/menu answers, cart building, order placement and
  tracking, all answered from live backend data with source labels that
  distinguish direct results from model-generated text.
- Guardrails: medical-advice refusal policy, no invented prices/items/
  statuses, emoji and tone policies, and conversation-state replay
  across reloads.
- Optional local-model path (Ollama) behind explicit configuration for
  development; voice input/output adapters are feature-gated.
- Restaurant-first conversation flows: generic food requests list
  restaurants first, named restaurants open their menus, and unknown
  restaurants are reported truthfully.

### 3. Courier application (Flutter)

- Secure courier sign-in (username or phone), online/offline availability,
  and pending-offer inbox with accept/reject (with confirmation).
- Trip execution: pickup confirmation with stationarity evidence,
  foreground GPS reporting while the screen is open (20m distance filter),
  delivery confirmation, and structured failed-delivery reasons
  (for example customer refusal) routed to review.
- Live 3D trip map with branch/customer/courier markers and route line;
  background/locked-screen tracking is intentionally not implemented
  (product/privacy decision documented in the Android manifest).
- Wallet, settlement declaration, and transaction history surfaces.
- Verified end-to-end on an emulator with injected GPS fixes:
  login → offers → accept → pickup → GPS reporting → delivered →
  second-branch trip → failed-delivery recording.

### 4. Restaurant operations

- Multi-branch catalog management (stores, branches, menus, items,
  branch-scoped pricing and availability) through the admin console.
- Order intake states (pending → accepted → preparing → ready) with
  idempotent transitions and audit events visible to customers.
- Delivery pricing policies/zones, promotion funding splits, and
  branch opening-hours enforcement.

### 5. Admin console and finance

- Administrator sign-in with **mandatory TOTP MFA**: a password alone
  never creates an admin session; challenges are single-use, digest-only,
  rate-limited, and lock after repeated failures. Enrollment requires a
  distinct, already-enrolled approver.
- User/role administration with permission-mapping RBAC (staff and
  courier roles are least-privilege; cross-role session minting is denied).
- Finance command center: double-entry ledger, payment intents/attempts,
  PayTabs webhook reconciliation (HMAC-verified, idempotent), refunds and
  chargebacks, commissions, COD collections/handovers, courier earnings,
  and scheduler jobs guarded by a PostgreSQL advisory lock.
- Audit trails are append-only; secret-shaped fields are rejected and
  historical audit copies are pseudonymized/redacted before export.

## Technology stack

| Layer | Technology |
|---|---|
| Customer web + BFF | Next.js 16.4, React 19.3, TypeScript 5, Tailwind CSS 4 |
| Backend API | Python 3.14, FastAPI, SQLAlchemy 2, Alembic, Pydantic |
| Database | PostgreSQL + PostGIS (Alembic, single head) |
| Courier mobile | Flutter 3.47 / Dart 3.x, MapLibre, Geolocator |
| Auth | Argon2id passwords, JWT (HS256, 120s access), rotating refresh tokens, TOTP MFA |
| Payments (optional) | PayTabs (sandbox-tested; live requires owner credentials) |
| Messaging (optional) | WAHA WhatsApp gateway (OTP/outbox), SMS fallback, FCM push (mock by default) |
| Maps | Bundled OpenFreeMap dark style; commercial providers via build-time defines |
| Testing | Playwright 1.65 (Chromium), pytest (ephemeral PostgreSQL), Flutter test + integration harnesses |
| CI | GitHub Actions Quality Gate (CodeQL ×3 + static/tests on every push) |
| Packaging | Docker (uv-locked backend image, non-root) + Compose (dev/prod) |

## Quick start (local development)

Prerequisites: Node.js 26, Python 3.14, PostgreSQL 18 with PostGIS,
Flutter stable (for the courier app), and Docker (optional, for Compose).

```bash
# 1. Backend environment (never commit the filled copy)
cp backend/.env.example backend/.env   # then set DATABASE_URL to your
                                       # local sofra_test database and
                                       # generate the three AUTH_* secrets

# 2. Frontend dependencies (uses the checked-in lockfile)
npm ci

# 3. One-command local stack (UI :3001, API :8001, database sofra_test)
start_dev_stack.bat
```

Notes:

- The dev stack script expects a prebuilt UI (`npm run build` once) and the
  backend virtualenv at `backend/.venv`.
- Tests never touch a shared database: pytest and the journey harnesses
  boot disposable PostgreSQL clusters (database name `sofra_test`) on
  random loopback ports and remove them afterwards.
- For browser verification, run the production build on a dedicated port
  and point Playwright at it, e.g.
  `SOFRA_BASE_URL=http://127.0.0.1:3102` with
  `SOFRA_TEST_PHONE` / `SOFRA_TEST_PASSWORD` from `.env.test.local`.

## Configuration

`backend/.env.example` is the canonical, fully-commented reference
(every variable the backend reads, fail-closed defaults, and test-only
guards). The root `.env.example` points to it. Highlights:

| Variable | Required in production | Notes |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL+PostGIS connection (psycopg 3) |
| `AUTH_JWT_SIGNING_SECRET` | Yes | ≥32 bytes, unique per deployment |
| `AUTH_OTP_HMAC_SECRET` | Yes | ≥32 bytes, distinct from JWT secret |
| `AUTH_MFA_ENCRYPTION_KEY` | Yes | URL-safe base64 of 32 random bytes (or `..._FILE`) |
| `FINANCE_WEBHOOK_SECRET(_PAYTABS)` | When PayTabs IPN is on | HMAC verification of provider callbacks |
| `PAYTABS_*` | Optional | Disabled unless profile/server key/region are set; `PAYTABS_MODE=sandbox` is the sample default |
| `AUTH_WAHA_*` | Optional | Disabled unless enabled with gateway URL/key/session |
| `FCM_*` + `firebase-admin` (`fcm` extra) | Optional | Mock provider until a service account is configured |
| `SOFRA_DELIVERY_TRACKING` | Optional | `disabled\|test\|live\|auto`; live still refuses test orders |
| `SOFRA_BACKEND_URL` (frontend) | Yes | Backend origin used by the Next BFF |
| `SOFRA_ENABLE_HSTS=1` | After HTTPS | Adds HSTS response header |

Generate secrets with a CSPRNG, never reuse them, and never commit a
filled `.env` (all `.env*` files are git-ignored except the templates).

## API and BFF

- **BFF relay:** browser calls go to `/api/console/<path>`; the route
  relays an allowlisted backend path (`admin`, `assistant`, `auth`,
  `branches`, `brands`, `catalog`, `delivery`, `finance`, `loyalty`,
  `orders`, `promotions`, `stores`) with forwarded contract headers
  (`Idempotency-Key`, quote guards), a 90s bound for chat turns, and
  transparent token refresh on 401 (single-flight rotation, cookie
  re-issue). Query parameters are allowlisted to block smuggled switches.
- **Session BFF routes:** `/api/session/login|mfa|logout` set HttpOnly,
  SameSite=Lax cookies (`Secure` in production) only on token payloads;
  MFA-pending logins return a challenge and no cookies.
- **Health:** backend `GET /health`, frontend `GET /api/health`,
  Prometheus `GET /metrics` on the backend.
- **OpenAPI:** FastAPI exposes the schema automatically; amount and
  status contracts are covered by schema-drift and client-contract tests.

## Deployment

See **[`docs/PRODUCTION_RUNBOOK.md`](docs/PRODUCTION_RUNBOOK.md)** for the
full procedure. Summary:

1. Take and verify a pre-deploy backup (`backend/scripts/backup_database.py`).
2. Build images from a verified commit; apply migrations
   (`alembic upgrade head`, single head `v20261211_staff_role`).
3. Start with the production Compose override (loopback-bound backend,
   required secrets, read-only filesystem, DB health-gated startup) behind
   a TLS-terminating reverse proxy (example: `deploy/production/Caddyfile.example`).
4. Build and serve the frontend (`npm ci && npm run build`), proxied at
   the public origin; verify `/api/health`, CSP headers, and MFA sign-in.
5. Rollback: freeze ingress, redeploy the previous verified commit/image,
   restore the pre-deploy backup if the schema changed (forward-only
   migrations), re-verify, reopen traffic.

## Testing and quality assurance

GitHub Actions (`.github/workflows/quality-gate.yml`) runs on every push
to `master`: CodeQL (JS/TS, Python, Actions) plus TypeScript, ESLint,
production build, Ruff, the finance pytest suite, and Renovate config
validation. Locally:

```bash
# Frontend
npm ci
npm run lint
npx tsc --noEmit
npm run build            # includes the CSP postbuild hash injection

# Browser E2E (Chromium only; evidence in EVIDENCE/)
npx playwright install chromium
SOFRA_BASE_URL=http://127.0.0.1:3102 npm run test:e2e

# Backend (ephemeral PostgreSQL; never the shared test database contents)
cd backend && python -m pytest -q tests/finance
python -m ruff check app tests

# Journey harnesses (real HTTP across Flutter/BFF/Admin on disposable DBs)
python tests/linked_order_journey_harness.py
python tests/courier_app_e2e_harness.py   # needs a booted Android emulator

# Courier mobile
cd mobile && flutter analyze && flutter test
flutter build apk --debug      # signed builds use android/key.properties
flutter build apk --release
```

AI/chat quality is covered by the assistant evaluation suites shipped
with the backend; deterministic paths are the production default.

## Security model

- **Transport & browser:** strict hash-based CSP (no `'unsafe-inline'`
  in production; SRI for framework scripts), `X-Frame-Options: DENY`
  style framing controls via headers, HSTS opt-in, JSON-only error
  bodies from the BFF (upstream 5xx details are never forwarded verbatim).
- **Sessions:** short-lived access tokens (120s) with rotating,
  reuse-detecting refresh tokens; HttpOnly cookies; logout revokes
  server-side; admin sessions additionally require a verified MFA flag
  *and* an enrolled credential on every request.
- **Abuse controls:** login/OTP rate limits with trusted-proxy-aware
  client-IP resolution, timing-safe comparisons, Argon2id password
  hashing, and redaction of secrets/PII from logs and audit exports.
- **Database:** least-privilege roles in the test harness
  (`NOSUPERUSER NOCREATEDB NOCREATEROLE` app role), append-only audit
  tables, and parameterized queries throughout.

## Integration readiness

| Integration | Status today | To go live (owner) |
|---|---|---|
| PayTabs | Sandbox contracts + IPN webhooks verified locally; disabled by default | Sandbox/live profile, region, public HTTPS IPN callback, webhook secrets |
| WhatsApp (WAHA) | Provider + outbox contract-tested; disabled by default | Reachable WAHA gateway, API key/session linked by QR, explicit send approval |
| FCM push | Mock provider by default; real provider behind optional `firebase-admin` | Firebase project, service-account JSON outside Git, mobile FCM wiring + `google-services.json` |
| Maps | Bundled OpenFreeMap dark style (no key) in the courier app and release builds | Optional commercial provider/key via `--dart-define=SOFRA_TILE_PROVIDER=...` |
| GPS tracking | Foreground tracking proven on emulator with injected fixes | Physical Android device validation; background tracking is a separate product decision |
| Google sign-in | Code present, **disabled by default** | Not part of the launch configuration |

## Project structure

```text
app/                 Next.js customer frontend + BFF routes (app/api)
backend/             FastAPI application
  app/               api routes · services · models · schemas · core
  migrations/        Alembic chain (single head)
  scripts/           backup, bootstrap, verification utilities
  tests/             pytest suites + journey harnesses (ephemeral PG)
mobile/              Flutter courier application (lib · test · integration_test)
deploy/              WAHA gateway + production proxy examples
infrastructure/      database & monitoring operations assets
docs/                production runbook and subsystem documentation
EVIDENCE/            verification logs and harness evidence
scripts/             build utilities (CSP postbuild hash injection)
```

## Contributing

- Work on `master` via small, focused commits; never force-push.
- Run the relevant suites before pushing (lint/typecheck/build for web,
  Ruff + affected pytest files for backend, analyze/test for Flutter).
- Keep secrets, dumps, and local env files out of Git — templates only.
- Preserve existing local work: review `git status` before staging and
  stage only the files your change owns.
