# سُفرة — SOFRA

### Conversation-first food ordering & delivery platform

A multi-surface food ordering platform built for Zarqa, Jordan, bringing customers, restaurants, couriers, and administrators together through one connected system.

<p align="center">
  <img src="https://img.shields.io/badge/TypeScript-Frontend-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Python-Backend-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Dart-Flutter-0175C2?style=for-the-badge&logo=dart&logoColor=white" alt="Dart" />
  <img src="https://img.shields.io/badge/Next.js-Web-000000?style=for-the-badge&logo=nextdotjs&logoColor=white" alt="Next.js" />
  <img src="https://img.shields.io/badge/FastAPI-API-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/PostgreSQL-Database-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL" />
</p>

<p align="center">
  <a href="https://github.com/ahmadnazzal22/SOFRA">
    <img src="https://img.shields.io/badge/GitHub-Repository-181717?style=flat-square&logo=github" alt="GitHub repository" />
  </a>
  <img src="https://img.shields.io/badge/Language-Arabic%20%7C%20English-gold?style=flat-square" alt="Arabic and English" />
  <img src="https://img.shields.io/badge/Status-Development-blue?style=flat-square" alt="Development status" />
</p>

---

## About SOFRA

SOFRA is a full-stack restaurant ordering and delivery platform designed around a simple idea: make ordering food easier for customers and daily operations clearer for restaurants and couriers.

The platform combines a chat-first customer experience with dedicated operational interfaces, supported by a shared backend and database.

Built with Arabic and English support, SOFRA is designed for the needs of the local Jordanian food delivery market.

## The four application surfaces

| Interface | Purpose |
|---|---|
| **Customer** | Discover restaurants, browse menus, manage a cart, place orders, and follow order progress. |
| **Restaurant** | Manage branches, menus, item availability, pricing, and incoming orders. |
| **Administration** | Manage platform operations, users, permissions, finance, and system oversight. |
| **Courier** | Manage availability, delivery offers, pickups, delivery progress, and earnings. |

The customer web experience is conversation-first. The courier experience is built with Flutter. Restaurant and administration workflows are provided through dedicated web application routes.

## Product highlights

- **Restaurant discovery:** Browse restaurant and branch catalogs using backend-provided data.
- **Ordering:** Build a cart, receive server-calculated quotes, and submit orders with duplicate-request protection.
- **Order progress:** Follow order status and delivery updates.
- **Restaurant operations:** Manage catalog information and process incoming orders.
- **Courier workflows:** Handle delivery offers, pickup confirmation, delivery completion, and earnings.
- **Platform administration:** Apply role-based permissions and protected administrative access.
- **In-app assistant:** Support food discovery and ordering through a deterministic, backend-grounded conversation flow.
- **Bilingual experience:** Arabic RTL and English LTR support.

## Technology

| Layer | Technologies |
|---|---|
| Web application | Next.js, React, TypeScript |
| UI and styling | Tailwind CSS, Framer Motion, Lucide |
| Backend | Python, FastAPI, SQLAlchemy |
| Database | PostgreSQL, PostGIS |
| Database migrations | Alembic |
| Mobile application | Flutter, Dart |
| Maps and location | MapLibre, Geolocator |
| Authentication | Argon2id, JWT, refresh tokens, TOTP MFA |
| Testing | Playwright, pytest, Flutter Test |
| Code quality | ESLint, Ruff, TypeScript |
| CI | GitHub Actions, CodeQL |
| Local infrastructure | Docker Compose |

## Architecture overview

```mermaid
flowchart TD
    CUSTOMER[Customer Web]
    RESTAURANT[Restaurant Interface]
    ADMIN[Admin Console]
    COURIER[Courier Flutter App]

    WEB[Next.js Application and BFF]
    API[FastAPI Backend]
    DB[(PostgreSQL + PostGIS)]

    CUSTOMER --> WEB
    RESTAURANT --> WEB
    ADMIN --> WEB
    COURIER --> API
    WEB --> API
    API --> DB
```

The web application uses a Next.js Backend-for-Frontend (BFF) to communicate with the backend. The backend handles authentication, business rules, catalog data, orders, delivery workflows, and persistence.

## Security and data principles

- Prices, availability, order states, and balances are obtained from backend services.
- Administrative access requires multi-factor authentication.
- Role-based permissions separate customer, restaurant, courier, and administrator access.
- Session credentials are protected using secure cookie practices.
- External integrations remain disabled unless correctly configured.
- Environment files, credentials, and private keys must never be committed.

## Integrations

Some integrations require additional provider accounts, credentials, or device testing before they can be used in a live environment.

| Integration | Current readiness |
|---|---|
| PayTabs | Sandbox contracts tested; live activation requires owner credentials and configuration. |
| WhatsApp / WAHA | Optional; real messaging is disabled until configured and authorized. |
| Firebase Cloud Messaging | Mock provider by default; production setup remains required. |
| Maps | Bundled OpenFreeMap style; commercial providers are optional. |
| Google sign-in | Disabled by default. |
| Courier GPS | Foreground functionality tested in an emulator; physical-device validation remains pending. |

## Getting started

### Requirements

- Node.js
- Python 3.11+
- PostgreSQL with PostGIS
- Flutter and Dart SDK (for the courier application)
- Docker (optional)

### Web and backend setup

```bash
# Install frontend dependencies
npm ci

# Create a local backend environment file
cp backend/.env.example backend/.env

# Configure the local database and required secrets.
# Use an isolated development/test database.

# Build the frontend
npm run build
```

Start the backend and frontend using the project's documented local development scripts.

For the full setup, environment variables, database preparation, and deployment procedure, see:

- `docs/PRODUCTION_RUNBOOK.md`
- `backend/.env.example`
- `docker-compose.yml`
- `docker-compose.prod.yml`

Never use production credentials or a production database for local testing.

## Testing

SOFRA includes automated tests across its main application layers.

| Area | Test tooling |
|---|---|
| Browser workflows | Playwright |
| Backend services and APIs | pytest |
| Mobile application | Flutter Test |
| TypeScript | `tsc` |
| Frontend linting | ESLint |
| Python linting | Ruff |
| Security analysis | CodeQL |

Run the relevant test suites before submitting changes. A successful build or a passing unit-test suite alone does not establish that every production workflow is operational.

## Project structure

```text
SOFRA/
├── app/                 Next.js application and BFF routes
├── components/          Shared web components
├── lib/                 Frontend utilities and application logic
├── backend/             FastAPI application, services and migrations
├── mobile/              Flutter courier application
├── docs/                Technical and operational documentation
├── infrastructure/      Database and monitoring resources
├── scripts/             Development and build utilities
├── tests/               Browser and integration tests
├── docker-compose.yml
├── docker-compose.prod.yml
└── README.md
```

## Development principles

- Keep business rules and authoritative data in the backend.
- Preserve clear boundaries between application roles.
- Keep Arabic RTL and English LTR behavior consistent.
- Test changes at the appropriate application layer.
- Keep secrets and environment-specific configuration out of Git.
- Document unfinished integrations honestly.
- Avoid destructive database or deployment operations without authorization.

## Project creator

**Ahmad Nazzal**

Project Creator & Developer

GitHub: [@ahmadnazzal22](https://github.com/ahmadnazzal22)

SOFRA is an independently developed project focused on restaurant technology, full-stack engineering, and practical digital services.

---

<p align="center">
  <strong>سُفرة — SOFRA</strong><br/>
  Built with care in Jordan.
</p>
