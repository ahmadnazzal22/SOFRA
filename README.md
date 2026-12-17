# سُـفـرة | SOFRA
### A conversation-first food ordering and delivery platform

<p align="center">
  <strong>من اختيار الوجبة إلى إدارة الطلب والتوصيل — تجربة واحدة مترابطة.</strong>
  <br/>
  <em>Discover food. Place orders. Manage operations. Deliver with confidence.</em>
</p>

<p align="center">
  <a href="https://github.com/ahmadnazzal22/SOFRA">
    <img src="https://img.shields.io/badge/Repository-SOFRA-181717?style=for-the-badge&logo=github" alt="GitHub repository" />
  </a>
  <img src="https://img.shields.io/badge/Next.js-16-000000?style=for-the-badge&logo=next.js&logoColor=white" alt="Next.js" />
  <img src="https://img.shields.io/badge/React-19-149ECA?style=for-the-badge&logo=react&logoColor=white" alt="React" />
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Python-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Flutter-Dart-02569B?style=for-the-badge&logo=flutter&logoColor=white" alt="Flutter" />
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Language-Arabic%20%26%20English-94723A?style=flat-square" alt="Arabic and English" />
  <img src="https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square" alt="FastAPI backend" />
  <img src="https://img.shields.io/badge/Database-PostGIS-4169E1?style=flat-square" alt="PostGIS" />
  <img src="https://img.shields.io/badge/Origin-Jordan-333333?style=flat-square" alt="Made in Jordan" />
</p>

---

## 📖 Table of Contents

- [Overview](#-overview)
- [The Product](#-the-product)
- [Application Experiences](#-application-experiences)
- [Features](#-features)
- [AI Assistant](#-ai-powered-food-assistant)
- [Order Lifecycle](#-order-lifecycle)
- [Technology Stack](#-technology-stack)
- [System Architecture](#-system-architecture)
- [Authentication and Security](#-authentication-and-security)
- [Database and Business Logic](#-database-and-business-logic)
- [Maps and Delivery](#-maps-and-delivery)
- [Integrations and Readiness](#-integrations-and-readiness)
- [Project Structure](#-project-structure)
- [Getting Started](#-getting-started)
- [Environment Configuration](#-environment-configuration)
- [Running the Applications](#-running-the-applications)
- [Testing and Quality](#-testing-and-quality)
- [Deployment](#-deployment)
- [Development Principles](#-development-principles)
- [Roadmap](#-roadmap)
- [Documentation](#-documentation)
- [Author](#-author)

---

## 🍽️ Overview

**SOFRA** is a food ordering and delivery platform designed to connect customers, restaurants, couriers, and platform administrators through a shared application ecosystem.

The project combines a bilingual customer experience, conversational food discovery, restaurant and order operations, courier workflows, and administrative tools.

Instead of treating food ordering as a simple form submission, SOFRA organizes the process into connected stages: discovering food, selecting a restaurant, reviewing its menu, calculating delivery costs, creating an order, processing operational updates, and following the delivery workflow.

The platform is designed around the needs of the Jordanian market, with Arabic and English experiences and support for Jordanian Dinar (JOD).

### The problem SOFRA addresses

Food ordering involves several parties, and each party needs different information and actions.

- Customers need a clear way to discover food, compare options, and place orders.
- Restaurants need to manage their menus and respond to incoming orders.
- Couriers need access to delivery assignments and delivery-related information.
- Administrators need operational visibility, access control, and management tools.

SOFRA brings these workflows into one connected system backed by a central API and database.

## 🎯 The Product

SOFRA is organized around four primary user experiences:

| Experience | Primary audience | Main purpose |
|---|---|---|
| Customer | People ordering food | Discover restaurants, explore menus, and place orders |
| Restaurant | Restaurant owners and staff | Manage restaurant operations, menus, pricing, and orders |
| Courier | Delivery couriers | Manage availability, delivery offers, and delivery progress |
| Administration | Platform administrators | Manage users, operations, permissions, and platform activity |

Each experience has its own role-based workflows while using shared backend services and business rules.

## 🧭 Application Experiences

### 1. Customer Experience

The customer experience is the entry point for discovering food and placing orders.

It combines a web-based experience with Flutter application functionality.

Key capabilities include:

- Customer authentication and session management.
- Arabic and English interface support.
- Conversational food discovery.
- Restaurant and branch discovery.
- Menu and product exploration.
- Product and category search.
- Delivery quotation.
- Order creation and order history.
- Order details and tracking information.
- Order cancellation where permitted.
- Customer profile information.
- Loyalty account information and eligible redemption workflows.

The customer workflow is designed to keep important information visible before an order is submitted, including item selection, pricing, and delivery-related details.

### 2. Restaurant Experience

The restaurant experience supports the operational needs of restaurant owners and staff.

In the current repository, restaurant and partner operations are implemented within the shared management workspace and related restaurant-first workflows, rather than as a separate standalone application.

Its responsibilities include:

- Managing restaurant and branch information.
- Managing product catalogs and menu information.
- Maintaining product prices and availability.
- Accessing incoming order information.
- Supporting restaurant-side order operations.
- Working within assigned store and branch permissions.
- Using restaurant-scoped access rather than unrestricted administrative access.

The backend applies role and store-membership checks to protect restaurant data and operational actions.

### 3. Courier Experience

The courier experience is built with Flutter and supports delivery-related workflows.

Its capabilities include:

- Courier authentication.
- Availability management.
- Receiving delivery offers.
- Accepting or rejecting offers.
- Accessing delivery information.
- Following delivery progress.
- Reporting delivery-related location updates while the application is active.
- Recording delivery exceptions where supported.
- Accessing wallet and cash-on-delivery information.

The courier application uses the shared backend API, so delivery actions are subject to server-side authorization and business rules.

**Location limitation:** Foreground location reporting is implemented in the current workflow. Physical-device GPS validation and background location tracking remain separate validation and development tasks.

### 4. Administration Experience

The administration workspace provides tools for managing the platform.

Administrative capabilities include:

- Administrator authentication and MFA.
- User and role management.
- Invitation and access-management workflows.
- Restaurant, branch, and catalog administration.
- Order oversight and operational actions.
- Loyalty and promotion administration.
- Finance-related operational modules.
- Monitoring endpoints and platform health information.

Sensitive administrative operations are protected by authorization checks and additional authentication requirements where applicable.

---

## ✨ Features

### Food discovery and catalog

- Search restaurants and products.
- Browse restaurant branches and menus.
- Retrieve product and catalog information.
- Support category-based discovery.
- Use location-aware capabilities where configured.
- Keep restaurant and branch data within the relevant access scope.

### Conversational ordering

- Chat-oriented food discovery.
- Arabic conversational interaction.
- Restaurant-first discovery flow.
- Structured assistant capabilities.
- Backend-controlled tools for catalog and ordering operations.
- A fallback path when an assistant capability is unavailable.

### Order management

- Create orders through the backend.
- Validate order information before creation.
- Calculate prices and fees on the server.
- Protect order creation against duplicate submissions.
- Maintain order information and status transitions.
- Retrieve order history and details.
- Apply cancellation rules according to order state.

### Restaurant operations

- Manage restaurant and branch data.
- Maintain menu and product information.
- Manage product pricing and availability.
- Restrict staff operations according to store membership.
- Support restaurant-side order workflows.

### Courier operations

- Manage courier availability.
- Retrieve and respond to delivery offers.
- Access delivery information.
- Report foreground location updates.
- Access wallet and COD-related information.
- Record delivery exceptions through supported workflows.

### Administration and finance

- Role-based administrative access.
- MFA-protected administrator login.
- User and invitation management.
- Restaurant and catalog oversight.
- Order administration.
- Loyalty and promotion management.
- Finance and ledger-related modules.
- Health and monitoring endpoints.

### Loyalty and pricing

SOFRA includes loyalty-related business logic and server-side pricing rules.

The documented loyalty model includes:

- Point earning and account information.
- Eligible redemption during the order workflow.
- A documented point value of 0.005 JOD per point.
- A documented minimum redemption threshold of 100 points (0.500 JOD).
- A documented maximum redemption limit of 50% of the eligible order value.

All monetary values are represented in Jordanian Dinar with **two decimal places** for display. The backend remains responsible for authoritative calculations and validation.

---

## 🤖 AI-Powered Food Assistant

The SOFRA assistant is designed to help customers discover food through natural conversation instead of requiring them to navigate every catalog category manually.

It is part of the SOFRA application experience and communicates with backend capabilities through controlled application services.

### Assistant capabilities

- Understand food discovery requests.
- Support Arabic and Jordanian-style phrasing.
- Handle restaurant and food-related queries.
- Help customers narrow down food choices.
- Use restaurant-first discovery when appropriate.
- Retrieve relevant catalog information through application tools.
- Support a structured fallback when a model or provider is unavailable.

### Controlled tool execution

The assistant does not own the authoritative business data.

The backend is responsible for:

- Retrieving real catalog information.
- Applying access rules.
- Validating product and restaurant information.
- Calculating prices and delivery-related values.
- Enforcing order rules.
- Rejecting unsupported operations.

The language model is used for conversational interpretation and response generation; it must not be treated as the source of truth for product availability, prices, or final order totals.

### Local model support

The development workflow has included local Ollama-based testing with Qwen models.

Local model availability is a development configuration, not a claim that a hosted AI service is already deployed for every user.

---

## 🔄 Order Lifecycle

SOFRA separates conversational discovery from authoritative order processing.

A simplified customer ordering flow is:

```mermaid
flowchart TD
    A[Customer starts discovery] --> B[Assistant or catalog search]
    B --> C[Restaurant and menu selection]
    C --> D[Product selection]
    D --> E[Delivery quote]
    E --> F[Server-side price validation]
    F --> G[Order submission]
    G --> H{Order accepted?}
    H -->|Yes| I[Restaurant operations]
    H -->|No| J[Return an actionable result]
    I --> K[Courier workflow when applicable]
    K --> L[Delivery progress]
    L --> M[Order completion]
```

Important principles:

1. The backend validates order data.
2. The server calculates authoritative totals.
3. Duplicate submissions are controlled through idempotency protections.
4. Order state transitions are handled by backend services.
5. The assistant does not independently confirm an order or invent a successful transaction.

---

## 🧰 Technology Stack

SOFRA uses a multi-layer architecture with separate responsibilities for the web application, backend services, mobile application, and data layer.

| Layer | Technology | Responsibility |
|---|---|---|
| Web framework | Next.js 16 | Web application and server-side routes |
| UI library | React 19 | Interactive user interfaces |
| Language | TypeScript | Typed web application development |
| Styling | Tailwind CSS 4 | Interface styling |
| Backend language | Python 3.11+ | Backend business logic |
| API framework | FastAPI | HTTP API and service endpoints |
| ORM | SQLAlchemy 2 | Database access and models |
| Migrations | Alembic | Database schema migrations |
| Database | PostgreSQL | Persistent application data |
| Geospatial | PostGIS / GeoAlchemy2 | Location-aware data and queries |
| Mobile framework | Flutter | Cross-platform mobile application |
| Mobile language | Dart | Mobile application development |
| Maps | MapLibre | Map rendering and map-related experiences |
| Authentication | JWT, Argon2id, TOTP MFA | Authentication and access protection |
| API testing | Pytest, HTTPX | Backend tests |
| Browser testing | Playwright | Browser and end-to-end tests |
| Mobile testing | Flutter Test | Flutter application tests |
| Code quality | ESLint, Ruff | Static analysis and linting |
| Containers | Docker, Docker Compose | Local and deployment infrastructure |

### Why this stack?

- **Next.js and React** provide the web application foundation and server-side functionality.
- **FastAPI** provides a Python API layer for application services and business rules.
- **PostgreSQL and PostGIS** support relational data, transactional workflows, and location-aware queries.
- **Flutter** supports mobile experiences through a shared codebase.
- **Playwright and Pytest** provide automated testing at different application layers.

---

## 🏗️ System Architecture

The system separates user interfaces from backend business logic.

Web experiences communicate with backend services through the Next.js application and its server-side BFF routes. Flutter clients use the backend API directly with bearer-token authentication.

```mermaid
flowchart TB
    subgraph Clients["Application Experiences"]
        CUSTOMER["Customer Web"]
        RESTAURANT["Restaurant Workspace"]
        ADMIN["Administration Workspace"]
        COURIER["Flutter Courier App"]
        MOBILE["Flutter Customer Features"]
    end

    subgraph Web["Web Application"]
        NEXT["Next.js / React"]
        BFF["Server-side BFF"]
    end

    subgraph Backend["Backend Services"]
        API["FastAPI"]
        AUTH["Authentication and Authorization"]
        ASSISTANT["Assistant Services"]
        CATALOG["Catalog and Search"]
        ORDERS["Orders and Delivery"]
        FINANCE["Finance and Loyalty"]
    end

    subgraph Data["Data Layer"]
        DB[("PostgreSQL")]
        GEO["PostGIS"]
    end

    CUSTOMER --> NEXT
    RESTAURANT --> NEXT
    ADMIN --> NEXT
    NEXT --> BFF
    BFF --> API

    COURIER --> API
    MOBILE --> API

    API --> AUTH
    API --> ASSISTANT
    API --> CATALOG
    API --> ORDERS
    API --> FINANCE

    AUTH --> DB
    ASSISTANT --> DB
    CATALOG --> DB
    ORDERS --> DB
    FINANCE --> DB
    DB --- GEO
```

### Backend responsibilities

The FastAPI backend is responsible for:

- Authentication and session-related operations.
- Role-based access control.
- Customer and staff operations.
- Restaurant and catalog services.
- Assistant capabilities.
- Order creation and validation.
- Delivery and courier operations.
- Loyalty and promotion logic.
- Finance-related workflows.
- Health and monitoring endpoints.

### Web BFF

The web application uses server-side backend-for-frontend routes to relay approved API requests.

The BFF provides a controlled boundary between browser requests and backend services, including cookie-based session transport and same-origin protections for state-changing requests.

### Mobile API access

Flutter clients use the backend API directly with bearer-token authentication.

The mobile application requires an appropriate API base URL and corresponding backend CORS configuration where cross-origin access applies.

---

## 🔐 Authentication and Security

Security is treated as part of the application architecture rather than an optional interface feature.

### Authentication mechanisms

| Area | Implementation |
|---|---|
| Password protection | Argon2id |
| API authentication | JWT access tokens |
| Administrator protection | TOTP-based MFA workflow |
| Session renewal | Refresh-token rotation |
| Web session transport | HttpOnly cookies through the BFF |
| Mobile/direct API transport | Authorization bearer tokens |
| Request protection | Same-origin checks for BFF mutations |
| API origin policy | Explicit CORS origin configuration |
| Role access | Role and resource-level authorization |

### Administrative authentication

Administrator access uses a dedicated username-based login and MFA challenge workflow.

A password alone does not complete administrator authentication. The challenge must be verified before an administrative session is established.

### Session security

The application includes refresh-token rotation and logout workflows.

Refresh-token reuse is treated as a security event and can result in session revocation.

### Security principles

- Never commit credentials or private keys.
- Keep environment-specific secrets outside source control.
- Use least-privilege access for users and services.
- Validate permissions on the server.
- Do not trust client-provided prices or totals.
- Keep test and production databases isolated.
- Keep external integrations disabled until their credentials and operational requirements are configured.
- Do not expose sensitive operational information through health endpoints.

---

## 🗄️ Database and Business Logic

SOFRA uses PostgreSQL as its central relational database and PostGIS for geospatial capabilities.

SQLAlchemy provides database access, while Alembic manages schema migrations.

The data layer supports the platform's main business areas:

- User identities and roles.
- Restaurant and branch information.
- Catalog and product information.
- Orders and order-related records.
- Delivery and courier operations.
- Loyalty and promotions.
- Finance-related records.
- Authentication and session data.

### Data integrity

The backend is responsible for validating business operations before they are persisted.

Examples include:

- Checking whether a user can access a resource.
- Ensuring restaurant and branch data is properly scoped.
- Recalculating order totals on the server.
- Preventing duplicate order creation.
- Applying permitted order-state transitions.
- Enforcing loyalty redemption rules.
- Keeping finance-related operations within their authorization boundaries.

### Test database isolation

Automated integration tests are expected to use the dedicated `sofra_test` database.

The test configuration includes a guard that refuses to run integration tests against an unintended database.

Never point automated test execution at production data.

---

## 🗺️ Maps and Delivery

SOFRA includes MapLibre-based mapping functionality and geospatial support through PostgreSQL/PostGIS.

The delivery-related architecture is designed to support:

- Location-aware restaurant and branch discovery.
- Delivery-related geographic calculations.
- Courier location reporting.
- Delivery progress workflows.
- Map-based courier experiences.

### Current limitations

- A production map tile provider and its required configuration must be verified.
- Physical-device GPS behavior has not been fully validated.
- Background location tracking is not implemented.
- Foreground location reporting does not imply continuous background tracking.

See the [real-device GPS checklist](docs/REAL_DEVICE_GPS_CHECKLIST.md) for the validation requirements.

---

## 🔌 Integrations and Readiness

The repository contains integration code and configuration paths, but the existence of code does not mean that a third-party service is enabled for live use.

| Integration | Current state | Notes |
|---|---|---|
| Core FastAPI services | Implemented | Continue to validate against the target environment |
| PostgreSQL / PostGIS | Implemented | Requires correctly configured database |
| Local Ollama | Development-tested | Local model availability is not a hosted production service |
| Google sign-in | Disabled | Not required for the current launch scope |
| PayTabs | Not enabled for live payments | Live credentials and merchant configuration are not available |
| WhatsApp / WAHA | Mock or testing only | No real message delivery should be assumed |
| Push notifications | Not fully configured | Backend outbox support does not prove device push delivery |
| MapLibre | Integrated | Tile provider and deployment configuration require verification |
| Physical-device GPS | Pending validation | Requires real-device testing |
| Background location | Not implemented | Must not be advertised as available |
| Production hosting | Deployment configuration documented | A live deployment must be independently verified |

### Important distinction

SOFRA's local development and automated testing results are not equivalent to production readiness.

Live payments, messaging, push notifications, real-device GPS, and production hosting require their own configuration, approval, and verification.

---

## 📁 Project Structure

The repository is organized around the web application, backend, mobile application, infrastructure, and supporting documentation.

```text
SOFRA/
│
├── .github/                    # GitHub repository configuration
├── app/                        # Next.js application routes
├── components/                 # Shared web UI components
├── lib/                         # Shared frontend utilities and logic
│
├── backend/
│   ├── app/                    # FastAPI application and services
│   ├── migrations/             # Alembic database migrations
│   ├── scripts/                # Backend maintenance and setup scripts
│   ├── tests/                  # Backend automated tests
│   ├── deploy/                 # Backend deployment resources
│   ├── docker/                 # Backend Docker resources
│   ├── docs/                   # Backend documentation
│   ├── pyproject.toml          # Python project configuration
│   ├── uv.lock                 # Locked Python dependencies
│   └── start_backend.bat       # Windows backend startup helper
│
├── mobile/
│   ├── lib/                    # Flutter application source
│   ├── assets/                 # Mobile application assets
│   └── pubspec.yaml            # Flutter dependencies and configuration
│
├── infrastructure/              # Infrastructure-related resources
├── deploy/                      # Deployment configuration and resources
├── docs/
│   ├── API_INTERFACE_MAP.md
│   ├── FREE_TIER_DEPLOYMENT.md
│   ├── PRODUCTION_RUNBOOK.md
│   ├── REAL_DEVICE_GPS_CHECKLIST.md
│   ├── RENDER_BLUEPRINT_GUIDE.md
│   └── TEST_ACCOUNTS_PLAN.md
│
├── DATA/                        # Project data resources
├── EVIDENCE/                    # Project evidence resources
│
├── docker-compose.yml           # Local container configuration
├── docker-compose.prod.yml      # Production-oriented Compose configuration
├── package.json                 # Web dependencies and scripts
├── package-lock.json            # Locked web dependencies
├── next.config.ts               # Next.js configuration
├── playwright.config.ts         # Browser test configuration
├── .env.example                 # Environment variable template
├── PROJECT_ROADMAP.md           # Project roadmap
└── README.md                    # Project documentation
```

---

## 🚀 Getting Started

This section describes the main development setup. The exact environment values depend on the machine and database configuration.

### Prerequisites

Install the following tools before running SOFRA:

| Requirement | Purpose |
|---|---|
| Node.js and npm | Next.js web application |
| Python 3.11+ | FastAPI backend |
| uv | Python dependency and environment management |
| PostgreSQL | Application database |
| PostGIS | Geospatial database capabilities |
| Flutter SDK | Mobile application |
| Dart SDK | Flutter development |
| Git | Repository management |

Docker and Docker Compose can also be used where the relevant services are configured for the local environment.

### 1. Clone the repository

```bash
git clone https://github.com/ahmadnazzal22/SOFRA.git
cd SOFRA
```

### 2. Install web dependencies

```bash
npm ci
```

### 3. Install backend dependencies

From the backend directory:

```bash
cd backend
uv sync --extra dev
```

Return to the repository root when you need to run the web application.

### 4. Configure the database

Create a PostgreSQL database with the required PostGIS extension.

Configure the backend database connection using the local environment template and the actual database credentials for your development environment.

Apply the project's database migrations using the documented backend migration workflow.

Do not use a production database for local development or automated testing.

### 5. Configure the environment

Use `.env.example` as a reference for the backend configuration.

Create local environment files as required by the application, and populate them with locally generated secrets and the appropriate service URLs.

Never commit populated environment files.

### 6. Install Flutter dependencies

From the mobile application directory:

```bash
cd mobile
flutter pub get
```

---

## ⚙️ Environment Configuration

SOFRA uses environment-based configuration so that local, test, and deployment environments can be managed separately.

The repository includes `.env.example` as a reference for backend configuration.

Important configuration categories include:

| Variable / Category | Purpose |
|---|---|
| `DATABASE_URL` | Backend database connection |
| `TEST_DATABASE_URL` | Dedicated integration-test database |
| `AUTH_JWT_SIGNING_SECRET` | JWT signing secret |
| `AUTH_OTP_HMAC_SECRET` | OTP-related HMAC secret |
| `AUTH_MFA_ENCRYPTION_KEY` | Administrative MFA secret encryption |
| `GOOGLE_CLIENT_ID` | Optional Google sign-in configuration |
| `GOOGLE_CLIENT_SECRET` | Optional Google sign-in credential |
| `GOOGLE_REDIRECT_URI` | OAuth callback configuration |
| `SOFRA_API_BASE_URL` | Flutter API base URL at build time |

The exact set of variables depends on the service being configured. Consult `.env.example`, the backend configuration code, and the relevant deployment documentation before adding new values.

### Secret handling

- Generate unique secrets using a cryptographically secure random generator.
- Never reuse JWT, OTP, and MFA encryption secrets.
- Do not copy secrets into source files.
- Do not expose credentials in screenshots, logs, commits, or issue reports.
- Keep test credentials separate from real user credentials.

---

## ▶️ Running the Applications

### Web application

From the repository root:

```bash
npm run dev
```

The Next.js development server starts using the local framework configuration.

For a production build:

```bash
npm run build
npm run start
```

### Backend API

Use the backend startup helper or the documented Python application startup command for the configured environment.

The backend exposes health and readiness endpoints. A successful health response alone does not prove that every dependency or integration is ready.

### Flutter application

From `mobile/`:

```bash
flutter pub get
flutter run
```

For a web build:

```bash
flutter build web
```

The Flutter application requires the correct API base URL for the target environment.

### Local development checklist

Before testing a complete workflow, verify:

1. The backend is running.
2. The intended PostgreSQL database is available.
3. Database migrations have been applied.
4. The web application can reach its BFF routes.
5. The BFF can reach the backend.
6. The mobile application has the correct API base URL.
7. External integrations are either configured or explicitly treated as unavailable.

---

## 🧪 Testing and Quality

SOFRA uses multiple testing layers because a successful unit test does not prove that a complete customer workflow works across the browser, backend, database, and external services.

| Test layer | Tooling | Purpose |
|---|---|---|
| Backend unit tests | Pytest | Validate service and business logic |
| Backend integration tests | Pytest / HTTPX | Validate API and database behavior |
| Assistant tests | Pytest | Validate assistant responses and tool behavior |
| Live local model tests | Ollama-based test workflow | Validate local model integration |
| Browser tests | Playwright | Validate web application behavior |
| Mobile tests | Flutter Test | Validate Flutter application behavior |
| Static checks | ESLint / Ruff / Flutter Analyze | Detect code-quality issues |

### Recorded assistant test snapshot

The latest reported assistant-specific test run recorded:

| Test group | Result |
|---|---:|
| Assistant automated tests | 149 / 149 PASS |
| Live local Ollama tests | 4 / 4 PASS |
| Comprehensive E2E tests | 19 / 20 PASS |
| Remaining comprehensive E2E test | 1 BLOCKED |

The blocked comprehensive E2E test was associated with PostgreSQL being unavailable on the expected local port.

The full browser journey across Chat UI, BFF, backend, and Ollama was not fully verified in that run.

These are recorded test results from a particular development session, not a permanent guarantee that every later commit or deployment passes the same tests.

### Running tests

Backend tests:

```bash
cd backend
uv run pytest
```

Web lint:

```bash
npm run lint
```

Browser tests:

```bash
npm run test:e2e
```

Flutter tests:

```bash
cd mobile
flutter test
```

Review skipped, blocked, and environment-dependent tests separately. A skipped or blocked test must not be counted as a pass.

---

## 🚢 Deployment

The repository includes deployment-related resources and documentation for preparing SOFRA for hosted environments.

Relevant files include:

- `docker-compose.prod.yml`
- `deploy/`
- `backend/deploy/`
- `docs/FREE_TIER_DEPLOYMENT.md`
- `docs/PRODUCTION_RUNBOOK.md`
- `docs/RENDER_BLUEPRINT_GUIDE.md`

### Deployment components

A complete hosted deployment requires the following application components to be configured:

1. Next.js web application.
2. FastAPI backend.
3. PostgreSQL database with required extensions.
4. Environment variables and secret management.
5. Backend-to-database connectivity.
6. Web BFF-to-backend connectivity.
7. Mobile API base URL, where applicable.
8. HTTPS and domain configuration.
9. Health monitoring and backup procedures.

### Deployment verification

A deployment should not be considered complete merely because a hosting provider reports a successful build.

Each application experience must be checked against the deployed backend, and the following should be verified:

- Authentication and role access.
- Customer catalog and order workflows.
- Restaurant operational workflows.
- Courier access and delivery operations.
- Administrative workflows.
- Database connectivity.
- Health and readiness behavior.
- External integration status.
- Backup and recovery procedures.

**No live production URL is claimed in this README.** Hosting configuration and a verified running deployment are separate milestones.

---

## 🧭 Development Principles

The project follows several core principles:

### Correctness over appearance

A visible button or interface element should correspond to a real supported operation. The interface must not imply that an action succeeded when the backend has not confirmed it.

### Server-side business rules

Prices, delivery calculations, authorization, and order transitions are validated by backend services rather than trusted to the browser or AI assistant.

### Clear integration boundaries

Optional services must remain clearly identified until their credentials, configuration, and real-world behavior are verified.

### Environment isolation

Development, testing, and production environments must remain separate. Automated tests must not modify production data.

### Maintainability

The web, backend, and mobile layers should retain clear responsibilities and communicate through documented interfaces.

---

## 🗺️ Roadmap

The following areas represent important verification and completion work. They should be marked complete only after the relevant implementation and testing evidence exists.

- [x] Establish the web, backend, and mobile project structure.
- [x] Implement core API and application workflows.
- [x] Add role-based authentication and administrative MFA workflows.
- [x] Add automated assistant tests and local model test coverage.
- [x] Document API-to-interface relationships.
- [ ] Complete full browser-to-backend end-to-end verification.
- [ ] Verify all four user experiences against the intended hosted environment.
- [ ] Complete physical-device GPS validation.
- [ ] Configure and verify production map tile services.
- [ ] Configure optional notification and messaging providers when approved.
- [ ] Enable live payment processing only after merchant configuration and explicit approval.
- [ ] Complete production backup, restore, monitoring, and recovery validation.

---

## 📚 Documentation

The repository includes additional documentation for specific operational and technical areas.

| Document | Description |
|---|---|
| [API and Interface Map](docs/API_INTERFACE_MAP.md) | Maps application experiences to backend API routes and authentication mechanisms |
| [Free-tier Deployment](docs/FREE_TIER_DEPLOYMENT.md) | Deployment planning and hosting considerations |
| [Production Runbook](docs/PRODUCTION_RUNBOOK.md) | Production operations and deployment procedures |
| [Real-device GPS Checklist](docs/REAL_DEVICE_GPS_CHECKLIST.md) | Physical-device location validation requirements |
| [Render Blueprint Guide](docs/RENDER_BLUEPRINT_GUIDE.md) | Render deployment guidance |
| [Test Accounts Plan](docs/TEST_ACCOUNTS_PLAN.md) | Test-account planning |
| [Project Roadmap](PROJECT_ROADMAP.md) | Project phases, dependencies, and acceptance criteria |
| [GitHub Upload Manifest](GITHUB_UPLOAD_MANIFEST.md) | Repository upload manifest |

---

## 👨‍💻 Author

**Ahmad Mohammad Nazzal**

Python Developer · AI & Full-Stack Development

Interested in building practical software with Python, AI, automation, modern web technologies, and application architecture.

- GitHub: [@ahmadnazzal22](https://github.com/ahmadnazzal22)
- Project: [SOFRA Repository](https://github.com/ahmadnazzal22/SOFRA)

---

<p align="center">
  <strong>سُـفـرة — SOFRA</strong>
  <br/>
  <em>Discover more. Order smarter. Deliver better.</em>
  <br/><br/>
  Built with care in Jordan 🇯🇴
</p>
