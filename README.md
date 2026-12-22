<div align="center">

# سُـفـرة | SOFRA

**A conversation-first food ordering and delivery platform, built for Jordan**

من اختيار الوجبة إلى إدارة الطلب والتوصيل: تجربة واحدة مترابطة

![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=next.js&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Python_3.11+-009688?logo=fastapi&logoColor=white)
![Flutter](https://img.shields.io/badge/Flutter-Dart-02569B?logo=flutter&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-PostGIS-4169E1?logo=postgresql&logoColor=white)

[Features](#features) · [AI Assistant](#ai-assistant) · [Architecture](#architecture) · [Quick Start](#quick-start) · [Status](#project-status) · [Docs](#documentation)

</div>

<!-- Add 3–4 screenshots or a short GIF here: chat, menu, courier app, admin -->

## Overview

SOFRA connects customers, restaurants, couriers and administrators through one backend API and database. Customers can discover food through natural Arabic conversation, while prices, permissions and order state stay under server control.

The interface supports Arabic and English, with pricing in Jordanian Dinar (JOD).

## Features

| Role | What they can do |
|---|---|
| **Customer** | Discover restaurants, search menus, get delivery quotes, order, track, cancel where permitted, redeem loyalty points |
| **Restaurant** | Manage branches, menus, pricing, availability and incoming orders, scoped by store membership |
| **Courier** | Set availability, accept or reject offers, report foreground location, view wallet and cash-on-delivery data |
| **Administrator** | Manage users, roles, invitations, catalog, orders, promotions and finance modules, protected by MFA |

**Loyalty rules:** 1 point = 0.005 JOD · minimum redemption 100 points (0.500 JOD) · up to 50% of the eligible order value.

## AI Assistant

The assistant understands Arabic and Jordanian-style phrasing and helps customers narrow down what to eat, starting from restaurants when appropriate.

It interprets and responds, but it is **not a source of truth**:

- Catalog data is retrieved through controlled backend tools.
- The server validates products and calculates all totals.
- The assistant cannot confirm an order on its own.
- A fallback path handles unavailable models or providers.

Local development has been tested with Ollama and Qwen models. No hosted AI service is implied.

```mermaid
flowchart LR
    A[Chat or search] --> B[Restaurant and products] --> C[Delivery quote]
    C --> D[Server validation] --> E[Order] --> F[Restaurant] --> G[Courier] --> H[Completed]
```

## Architecture

```mermaid
flowchart TB
    WEB["Web: customer, restaurant, admin<br/>Next.js 16 / React 19"] --> BFF["Server-side BFF"]
    BFF --> API["FastAPI"]
    MOBILE["Flutter: customer and courier"] --> API
    API --> DB[("PostgreSQL + PostGIS")]
```

| Layer | Technologies |
|---|---|
| Web | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic |
| Data and maps | PostgreSQL, PostGIS, GeoAlchemy2, MapLibre |
| Mobile | Flutter, Dart |
| Quality | Pytest, HTTPX, Playwright, Flutter Test, ESLint, Ruff |
| Infrastructure | Docker, Docker Compose |

### Security

- Argon2id password hashing and JWT access tokens
- Refresh-token rotation with reuse detection
- TOTP MFA for administrators
- HttpOnly cookies and same-origin checks through the BFF
- Role-based and resource-level authorization
- Explicit CORS origins

## Quick Start

**Requirements:** Node.js and npm, Python 3.11+, [uv](https://docs.astral.sh/uv/), PostgreSQL with PostGIS, Flutter SDK, Git.

```bash
git clone https://github.com/ahmadnazzal22/SOFRA.git
cd SOFRA
cp .env.example .env      # set the database URL and your own secrets
```

**Backend**

```bash
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

On Windows you can also use `backend/start_backend.bat`.

**Web** (from the repository root)

```bash
npm ci
npm run dev
```

**Mobile**

```bash
cd mobile
flutter pub get
flutter run --dart-define=SOFRA_API_BASE_URL=<your-api-url>
```

> Never commit populated environment files, and never point development or tests at production data.

## Testing

```bash
cd backend && uv run pytest     # backend (integration tests require sofra_test)
npm run lint                    # web lint (from the root)
npm run test:e2e                # browser tests
cd mobile && flutter test       # mobile
```

Latest recorded assistant run (a snapshot, not a guarantee for later commits):

| Suite | Result |
|---|---|
| Automated assistant tests | 149 / 149 passed |
| Live local Ollama tests | 4 / 4 passed |
| Comprehensive E2E | 19 / 20 passed, 1 blocked (PostgreSQL unavailable) |

The full Chat UI → BFF → Backend → Ollama browser journey is not yet fully verified.

## Project Status

SOFRA is under active development. **No live production deployment is claimed.**

| Area | Status |
|---|---|
| Core API, web and mobile structure | ✅ Implemented |
| Role-based auth and admin MFA | ✅ Implemented |
| Local Ollama assistant | 🧪 Development-tested |
| MapLibre | 🟡 Integrated, production tiles unverified |
| WhatsApp (WAHA) | 🟡 Mock and testing only |
| Push notifications | 🟡 Not fully configured |
| Physical-device GPS | ⏳ Pending validation |
| PayTabs live payments | ⛔ Not enabled |
| Google sign-in | ⛔ Disabled |
| Background location | ⛔ Not implemented |

**Next milestones**

- [ ] Full browser-to-backend E2E verification
- [ ] Verification of all four experiences on a hosted environment
- [ ] Real-device GPS validation
- [ ] Production backup, restore and monitoring validation

## Documentation

- [API and Interface Map](docs/API_INTERFACE_MAP.md)
- [Production Runbook](docs/PRODUCTION_RUNBOOK.md)
- [Free-tier Deployment](docs/FREE_TIER_DEPLOYMENT.md)
- [Render Blueprint Guide](docs/RENDER_BLUEPRINT_GUIDE.md)
- [Real-device GPS Checklist](docs/REAL_DEVICE_GPS_CHECKLIST.md)
- [Test Accounts Plan](docs/TEST_ACCOUNTS_PLAN.md)
- [Project Roadmap](PROJECT_ROADMAP.md)

## Author

**Ahmad Mohammad Nazzal**, Python Developer · AI & Full-Stack Development
GitHub: [@ahmadnazzal22](https://github.com/ahmadnazzal22)

<div align="center">

Built with care in Jordan 🇯🇴

</div>
