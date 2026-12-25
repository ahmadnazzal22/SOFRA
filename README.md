# SOFRA

### Conversation-First Food Ordering Platform

**Built by Ahmad Mohammad Nazzal**  
Zarqa, Jordan

SOFRA is a multi-interface food ordering and delivery platform designed for the Jordanian market. It connects customers, restaurants, couriers, and administrators through one integrated system, with Arabic-first RTL support, English support, order management, delivery operations, and an in-app AI assistant.

---

## 1. Platform Interfaces

SOFRA is organized into four dedicated interfaces, each designed around a specific user role.

| Interface | Access | Purpose |
|---|---|---|
| Customer | [Open Customer](https://sofra-frontend.onrender.com/customer) | Browse restaurants, explore menus, and place and track orders. |
| Admin | [Open Admin](https://sofra-frontend.onrender.com/admin) | Manage users, restaurants, couriers, orders, zones, and platform operations. |
| Courier | [Open Courier](https://sofra-frontend.onrender.com/courier) | Manage delivery availability, assigned orders, pickups, and deliveries. |
| Restaurant | [Open Restaurant](https://sofra-frontend.onrender.com/restaurant) | Manage restaurant operations, menus, incoming orders, and staff. |

*These are the known frontend service URLs and application routes. Their current live deployment status must be verified separately.*

### 1.1 Customer Interface

The customer experience provides the main food-ordering journey.

Features include:
- Customer registration and sign-in.
- Restaurant and food catalog browsing.
- Menu and item exploration.
- Cart and order placement.
- Order status and tracking experience.
- Customer account and profile flows.
- Arabic RTL and English LTR interface support.
- Access to the in-app SOFRA assistant.

**Route:** `/customer`

### 1.2 Admin Interface

The administration interface provides centralized platform management.

Features include:
- Admin authentication and protected access.
- User management.
- Restaurant and store management.
- Courier account management.
- Order monitoring and management.
- Payment and operational reporting views.
- Delivery-zone management.
- Permissions and access management.
- First-login password-change flow.
- Multi-factor authentication (MFA) support.

Admin sections:

| Section | Route |
|---|---|
| Main Dashboard | `/admin` |
| Couriers | `/admin/couriers` |
| Orders | `/admin/orders` |
| Payments | `/admin/payments` |
| Permissions | `/admin/permissions` |
| Reports | `/admin/reports` |
| Stores | `/admin/stores` |
| Users | `/admin/users` |
| Zones | `/admin/zones` |

Administrators are responsible for creating and managing restaurant and courier accounts.

### 1.3 Courier Interface

The courier experience supports the delivery workflow from order assignment through completion.

Features include:
- Courier authentication.
- Availability management.
- Delivery offers.
- Assigned deliveries.
- Order acceptance.
- Pickup and delivery completion actions.
- Location-related delivery functionality.
- Wallet and delivery history views.

**Web route:** `/courier`  
**Flutter application:** `mobile/`

The Flutter courier application is part of the SOFRA mobile experience.

### 1.4 Restaurant Interface

The restaurant experience provides tools for managing day-to-day restaurant operations.

Features include:
- Restaurant authentication.
- Store and partner information.
- Incoming order management.
- Order status operations.
- Catalog and menu management.
- Opening-hours management.
- Restaurant staff management.
- Staff permissions.

**Route:** `/restaurant`

---

## 2. In-App AI Assistant

SOFRA includes an in-app conversational assistant designed around the platform's actual data and workflows.

Its intended capabilities include:
- Arabic conversational interaction, including Jordanian Arabic.
- English-language interaction.
- Food and catalog discovery.
- Restaurant and menu information.
- Order-related assistance.
- Context-aware responses based on available platform data.
- Avoiding invented prices, availability, and restaurant information.

The assistant is part of the SOFRA application. It is separate from the WhatsApp bot infrastructure.

---

## 3. Architecture

```mermaid
flowchart TD
    Customer[Customer Interface]
    Admin[Admin Interface]
    Courier[Courier Interface]
    Restaurant[Restaurant Interface]

    Frontend[Next.js Frontend]
    Backend[FastAPI Backend]
    Database[(PostgreSQL / Neon)]
    Assistant[In-App AI Assistant]
    Mobile[Flutter Courier App]

    Customer --> Frontend
    Admin --> Frontend
    Courier --> Frontend
    Restaurant --> Frontend
    Mobile --> Backend

    Frontend --> Backend
    Backend --> Database
    Frontend --> Assistant
    Assistant --> Backend
```

### Order Lifecycle

```mermaid
flowchart LR
    A[Customer Places Order]
    B[Restaurant Receives Order]
    C[Restaurant Processes Order]
    D[Courier Assignment]
    E[Courier Picks Up Order]
    F[Delivery Completed]

    A --> B --> C --> D --> E --> F
```

---

## 4. Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, TypeScript |
| Backend | Python, FastAPI |
| Database | PostgreSQL, Neon |
| ORM / Migrations | SQLAlchemy, Alembic |
| Mobile | Flutter, Dart |
| Testing | Pytest, Playwright, Flutter Test |
| Code Quality | TypeScript, ESLint, Ruff |
| AI | LLM-based assistant architecture |
| Deployment | Render |
| Version Control | Git, GitHub |

---

## 5. Security and Authentication

SOFRA uses role-oriented access and protected authentication flows.

Security requirements include:
- Secure session handling.
- HttpOnly session cookies where applicable.
- Password hashing.
- Role-based authorization.
- Admin MFA support.
- First-login password-change enforcement.
- Rate limiting.
- CSRF and origin protections.
- Protected backend routes.

Security controls must remain enabled during development, testing, and deployment.

---

## 6. Integrations and External Services

The platform has integration work across several services:

| Integration | Scope / Status |
|---|---|
| Neon PostgreSQL | Test database and schema workflows |
| Render | Frontend and backend hosting |
| PayTabs | Sandbox integration and payment contract testing |
| WhatsApp / WAHA | Integration and testing workflows; live delivery not verified |
| Firebase Cloud Messaging | Push-notification implementation is partial |
| Google Sign-In | Disabled |
| Maps / Location | Location-related functionality; background location not implemented |

No real payments, settlements, or live customer messaging should be performed as part of ordinary testing.

---

## 7. Quality Assurance and Testing

The project has undergone backend, frontend, mobile, and integration testing.

### Recorded verification results

| Area | Recorded Result |
|---|---|
| Backend regression tests | 1,416 passed across 9 deterministic batches |
| Finance test runs | 344 passed across recorded runs; final reconciliation remains pending |
| Flutter tests | 196 passed |
| Flutter static analysis | Passed |
| TypeScript | Passed |
| Scoped ESLint checks | Passed |
| Next.js production build | Passed |
| Alembic migration heads | Single head verified |
| Dashboard API contract | 81 dashboard calls matched backend routes |
| Catalog verification | 1,152 rows checked; zero mismatches |
| Isolated order harness | 46 passed |
| Linked order journey harness | Passed |

**Important testing distinction:** the backend result of 1,416 tests represents multiple deterministic batches, not proof of one complete full-suite invocation. A full-suite single-run result has not been established.

### Remaining verification

- Resolve and reconcile the pending Finance test-run status.
- Verify the latest deployed frontend and backend versions.
- Verify all four interfaces against the deployed environment.
- Complete hosted authentication and session-flow verification.
- Verify external integrations in their appropriate test or sandbox environments.
- Do not treat mocked integration tests as proof of live third-party delivery.

---

## 8. Project Structure

```text
SOFRA/
├── app/
│   ├── api/
│   ├── components/
│   ├── customer/
│   ├── admin/
│   ├── courier/
│   ├── restaurant/
│   └── ...
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── services/
│   │   ├── schemas/
│   │   └── db/
│   ├── tests/
│   └── ...
│
├── mobile/
│   └── lib/
│       └── features/
│           └── courier/
│
├── docs/
├── scripts/
├── render.yaml
└── README.md
```

*This is a high-level overview, not an exhaustive file inventory.*

---

## 9. Development Setup

### Frontend

```bash
npm install
npm run dev
```

### Backend

Use the backend's documented Python environment and dependency setup, then start the FastAPI application using the project's configured entry point.

### Mobile

```bash
cd mobile
flutter pub get
flutter test
```

Use the project's documented environment configuration. Never commit credentials, populated environment files, or private tokens.

---

## 10. Project Status

SOFRA has four implemented application interfaces:

- Customer
- Admin
- Courier
- Restaurant

The project also includes backend services, a Flutter courier application, an in-app assistant, database migrations, and integration workflows.

Implementation status and deployment status are separate: a completed interface does not automatically mean that its latest version has been deployed and verified in the hosted environment.

The recorded test results above should be read with their stated scope and limitations.

---

## 11. Project Scope and Safety

- Development and verification must use the designated test environment.
- No production database should be used for test operations.
- No real payment or settlement operations during testing.
- No real OTP, WhatsApp, or push-message delivery during automated tests.
- Authentication and security protections must not be weakened.
- Secrets, tokens, and private configuration files must never be committed.

---

## 12. Author

**Ahmad Mohammad Nazzal**

Software project: SOFRA  
GitHub: [ahmadnazzal22](https://github.com/ahmadnazzal22)

Repository: [SOFRA](https://github.com/ahmadnazzal22/SOFRA)

---

*SOFRA — Connecting customers, restaurants, couriers, and platform operations through one integrated food-ordering experience.*
