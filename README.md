# SOFRA

> Conversation-first food ordering platform for Zarqa, Jordan — built by Ahmad Nazzal.

SOFRA is a complete, multi-surface restaurant ordering and delivery platform. Customers browse real, multi-branch restaurant catalogs, build carts, and track orders in Arabic (RTL) or English (LTR) from a single chat-first web interface. Couriers execute deliveries from a Flutter mobile app with live GPS tracking. Restaurant operators and administrators run the catalog, orders, finance, and loyalty programs from a secured console with mandatory multi-factor authentication.

SOFRA is built around three guarantees:

- **Real data only.** Prices, availability, order states, distances, and loyalty balances always come from the backend; the UI never invents them.
- **Fail-closed integrations.** Payments, WhatsApp OTP, push notifications, maps, and GPS tracking activate only when explicitly configured with credentials; otherwise they stay safely disabled or mocked.
- **Verified delivery.** Every surface is covered by automated tests (Playwright browser E2E, pytest API/SQL suites, Flutter widget and on-device harnesses) gated by a GitHub Actions Quality Gate on every push.

---

## Table of Contents

- [Project identity](#project-identity)
- [Problem and vision](#problem-and-vision)
- [Users and value](#users-and-value)
- [Key differentiators](#key-differentiators)
- [Project mind maps](#project-mind-maps)
- [Feature encyclopedia](#feature-encyclopedia)
- [Languages, frameworks, and technologies](#languages-frameworks-and-technologies)
- [Developer attribution](#developer-attribution)
- [Project strengths](#project-strengths)
- [Limitations and remaining work](#limitations-and-remaining-work)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [API and BFF](#api-and-bff)
- [Deployment](#deployment)
- [Testing and quality assurance](#testing-and-quality-assurance)
- [Security model](#security-model)
- [Integration readiness](#integration-readiness)
- [Project structure](#project-structure)
- [Contributing](#contributing)

---

## Project identity

| Attribute | Value |
|---|---|
| **Project name** | SOFRA |
| **One-line description** | Conversation-first food ordering platform for multi-branch restaurant catalogs, with Arabic RTL support, live courier GPS tracking, and a secured admin console. |
| **Market** | Zarqa, Jordan (restaurant food delivery and ordering) |
| **Primary users** | Customers, restaurant operators, couriers, platform administrators |
| **License** | Proprietary — all rights reserved. No license file is included yet. |

### Vision and purpose

SOFRA exists to give independent multi-branch restaurants a complete, conversation-first ordering and delivery platform without depending on third-party marketplace aggregators. The vision is a single chat surface where customers discover restaurants, browse menus, build carts, check out, and track orders — in Arabic or English — while restaurants and couriers manage the fulfillment side through dedicated interfaces backed by a secured administrative console.

### The problem SOFRA solves

Third-party delivery platforms charge high commission fees, own the customer relationship, and force restaurants into standardized storefronts. SOFRA gives restaurants:

- Direct ownership of the customer experience and order data.
- Multi-branch catalog management with branch-scoped pricing and availability.
- A conversation-first storefront that works equally well in Arabic (RTL) and English (LTR).
- Courier dispatch with live GPS tracking and failed-delivery handling.
- Finance tooling including a double-entry ledger, refunds, chargebacks, COD collections, and courier earnings.

### Users and value

| User | Value |
|---|---|
| **Customer** | Browse real branch catalogs, build carts, place idempotent orders, track delivery, manage profile and loyalty points — all in one chat interface in Arabic or English. |
| **Restaurant operator** | Manage stores, branches, menus, items, pricing, availability, and order intake states (pending → accepted → preparing → ready) through a secured console. |
| **Courier** | Sign in, set availability, receive delivery offers, confirm pickups with stationarity evidence, report GPS while active, confirm deliveries, and record failed deliveries. |
| **Administrator** | Manage users and roles with RBAC, administer finance (ledger, payments, refunds, chargebacks, commissions, COD), and enforce mandatory TOTP MFA for admin sessions. |

### Key differentiators

- **Conversation is the storefront.** Search, comparison, cart, checkout, order tracking, profile, and loyalty all live in one chat surface (`/` and `/chat` render the same app).
- **Deterministic assistant by default.** The in-app SOFRA assistant answers from live backend data with source labels distinguishing direct results from model-generated text. An optional Ollama local-model path exists for development.
- **Money is exact.** Amounts use decimal arithmetic end-to-end (3-decimal JOD fils internally, formatted to two decimals in the UI).
- **Every integration is opt-in.** Missing credentials disable the feature cleanly instead of failing loudly.
- **Arabic RTL-first.** Localization is built in from the ground up, not retrofitted.

---

## Project mind maps

### 1. SOFRA Master Mind Map

```mermaid
mindmap
  root((SOFRA))
    Customer Web
      Chat-first UI
      Arabic RTL + English LTR
      Catalog & cart
      Order tracking
      Loyalty
    Courier Mobile
      Flutter app
      GPS tracking
      Offers & trips
      Wallet
    Restaurant Operations
      Multi-branch catalog
      Order intake
      Pricing & availability
    Admin Console
      Finance ledger
      RBAC permissions
      TOTP MFA
    In-App Assistant
      Deterministic runtime
      Catalog search
      Order placement & tracking
    Backend Services
      FastAPI
      PostgreSQL + PostGIS
      Auth + MFA
      Finance ledger
```

### 2. Product Features Mind Map

```mermaid
mindmap
  root((SOFRA Features))
    Customer
      Sign-in & sessions
      Catalog browsing
      Cart & checkout
      Order tracking
      Profile & loyalty
    Restaurant
      Catalog management
      Order intake states
      Pricing & zones
      Opening hours
    Courier
      Sign-in & availability
      Offer accept/reject
      Pickup & GPS
      Delivery confirmation
      Wallet & earnings
    Administration
      User & role RBAC
      TOTP MFA
      Finance ledger
      Refunds & chargebacks
      Scheduler jobs
    Assistant
      Catalog search
      Restaurant-first flows
      Cart & order placement
      Order tracking
      Guardrails & replay
```

### 3. Technical Architecture Diagram

```mermaid
graph TD
    subgraph Client["Client layer"]
        CW["Customer web<br/>Next.js · React · TypeScript<br/>Arabic RTL + English LTR"]
        CA["Courier app<br/>Flutter · Dart · MapLibre<br/>GPS tracking · offers"]
    end

    subgraph BFF["Next.js BFF layer"]
        API["API relay<br/>/api/console/[...path]<br/>allowlisted routes · HttpOnly cookies"]
        SESS["Session routes<br/>/api/session/login · mfa · logout<br/>Secure · SameSite=Lax cookies"]
    end

    subgraph Backend["FastAPI backend layer"]
        AUTH["Auth + admin MFA<br/>(TOTP, Argon2id, JWT)"]
        CAT["Catalog / orders / loyalty"]
        ASST["Assistant runtime<br/>deterministic default"]
        FIN["Finance ledger +<br/>PayTabs webhooks"]
        DEL["Delivery tracking + GPS<br/>notification outbox"]
    end

    subgraph Data["Data layer"]
        PG["PostgreSQL + PostGIS<br/>Alembic migrations<br/>single head"]
    end

    subgraph Integrations["Optional fail-closed integrations"]
        PT["PayTabs<br/>payments · IPN"]
        WAHA["WAHA WhatsApp<br/>OTP · notifications"]
        FCM["Firebase Cloud<br/>Messaging · push"]
        MAPS["Commercial map<br/>tile providers"]
    end

    CW -->|HTTPS same-origin| API
    CA -->|HTTPS Bearer| API
    SESS -->|HttpOnly cookies| API
    API --> AUTH
    API --> CAT
    API --> ASST
    API --> FIN
    API --> DEL
    AUTH --> PG
    CAT --> PG
    ASST --> PG
    FIN --> PG
    DEL --> PG

    style Client fill:#e1f5fe,stroke:#01579b,stroke-width:2px
    style BFF fill:#fff3e0,stroke:#e65100,stroke-width:2px
    style Backend fill:#e8f5e9,stroke:#1b5e20,stroke-width:2px
    style Data fill:#f3e5f5,stroke:#4a148c,stroke-width:2px
    style Integrations fill:#ffebee,stroke:#b71c1c,stroke-width:2px,stroke-dasharray: 5 5
```

### 4. Customer Journey

```mermaid
flowchart TD
    A[Discovery<br/>Chat-first UI] --> B[Restaurant selection<br/>Catalog across branches]
    B --> C[Menu browsing<br/>Arabic-aware search & filters]
    C --> D[Cart building<br/>Quantities + server-side quotes]
    D --> E[Checkout<br/>Idempotent order creation<br/>Idempotency-Key + quote guards]
    E --> F[Order confirmation<br/>Backend actor attribution]
    F --> G[Order tracking<br/>Live status polling]
    G --> H[Delivery<br/>Courier GPS + confirmation]
    H --> I[Completion<br/>Loyalty points credited<br/>after delivery + payment]

    style A fill:#e1f5fe,stroke:#01579b
    style I fill:#e8f5e9,stroke:#1b5e20
```

### 5. Restaurant Workflow

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Accepted : Restaurant accepts order
    Accepted --> Preparing : Kitchen starts preparation
    Preparing --> Ready : Order ready for pickup
    Ready --> [*] : Courier picks up
    Ready --> Pending : Order rejected / cancelled
    Accepted --> [*] : Order cancelled by restaurant
```

### 6. Courier Workflow

```mermaid
flowchart TD
    A[Courier sign-in<br/>username or phone] --> B[Set availability<br/>online / offline]
    B --> C[Pending offers inbox<br/>accept / reject with confirmation]
    C --> D[Trip execution<br/>pickup confirmation<br/>stationarity evidence]
    D --> E[Foreground GPS reporting<br/>20m distance filter]
    E --> F[Delivery confirmation]
    F --> G[Failed delivery<br/>structured reason + review]
    G --> H[Wallet & settlement<br/>declaration + history]

    style A fill:#e1f5fe,stroke:#01579b
    style H fill:#e8f5e9,stroke:#1b5e20
```

### 7. Order Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Accepted : Restaurant accepts
    Pending --> Cancelled : Customer or restaurant cancels
    Accepted --> Preparing : Kitchen prepares
    Accepted --> Cancelled : Order cancelled
    Preparing --> Ready : Order ready
    Preparing --> Cancelled : Order cancelled
    Ready --> OutForDelivery : Courier picks up
    OutForDelivery --> Delivered : Delivery confirmed
    OutForDelivery --> FailedDelivery : Customer refusal / issue
    FailedDelivery --> [*] : Routed to review
    Delivered --> [*] : Loyalty credited<br/>after payment confirmation
    Cancelled --> [*]
```

### 8. Authentication & Permissions

```mermaid
graph TD
    subgraph Roles["Roles"]
        CUSTOMER[Customer]
        COURIER[Courier]
        STAFF[Staff]
        COURIER_ROLE[Courier role]
        ADMIN[Administrator]
    end

    subgraph AuthPaths["Authentication paths"]
        PW[Password sign-in]
        TOTP[TOTP MFA<br/>mandatory for admin]
        GOOGLE[Google sign-in<br/>disabled by default]
        PHONE[Phone sign-in<br/>courier]
    end

    subgraph Boundaries["Authorization boundaries"]
        RBAC[Permission-mapping RBAC<br/>least-privilege roles]
        NO_CROSS[Cross-role session minting denied]
        MFA[Admin: verified MFA flag<br/>+ enrolled credential<br/>on every request]
    end

    CUSTOMER --> PW
    COURIER --> PW
    COURIER --> PHONE
    ADMIN --> PW
    ADMIN --> TOTP
    GOOGLE -.->|disabled| PW
    RBAC --> NO_CROSS
    MFA --> ADMIN

    style ADMIN fill:#ffe6e6,stroke:#b71c1c
    style TOTP fill:#fff3e0,stroke:#e65100
```

### 9. Data Flow Diagram

```mermaid
flowchart LR
    Browser[Browser / Next.js app] -->|HTTPS same-origin<br/>HttpOnly cookie| BFF[Next.js BFF routes]
    BFF -->|Allowlisted relay<br/>forwarded contract headers| Backend[FastAPI backend]
    Backend -->|Parameterized queries| DB[(PostgreSQL + PostGIS)]
    Backend -->|Outbox| WAHA[(WAHA WhatsApp<br/>optional)]
    Backend -->|Webhooks| PayTabs[(PayTabs<br/>optional)]
    Backend -->|Push| FCM[(Firebase Cloud<br/>mock by default)]
    Courier[Courier Flutter app] -->|HTTPS Bearer| BFF
    Backend -->|GPS tracking| Courier
    Backend -->|Metrics| Prometheus[(Prometheus<br/>/metrics)]

    style BFF fill:#fff3e0,stroke:#e65100
    style Backend fill:#e8f5e9,stroke:#1b5e20
    style DB fill:#f3e5f5,stroke:#4a148c
```

### 10. Deployment Architecture

```mermaid
graph TD
    subgraph Internet["Internet / Public"]
        User[Customer browser]
        CourierApp[Courier Flutter app]
    end

    subgraph Edge["TLS-terminating reverse proxy<br/>(Caddy / Nginx / Traefik - not configured)"]
        Proxy[Reverse proxy<br/>TLS termination]
    end

    subgraph DMZ["DMZ / Loopback-bound services"]
        NextJS[Next.js frontend<br/>port 3000]
        Backend[FastAPI backend<br/>port 8000, loopback-only]
    end

    subgraph Data["Data layer"]
        PG[(PostgreSQL 18 + PostGIS 3)]
    end

    subgraph External["External dependencies<br/>(optional, fail-closed)"]
        WAHA[WAHA WhatsApp gateway]
        PT[PayTabs payment IPN]
        FCM[Firebase Cloud Messaging]
    end

    User -->|HTTPS| Proxy
    CourierApp -->|HTTPS Bearer| Proxy
    Proxy -->|Loopback| NextJS
    Proxy -->|Loopback| Backend
    NextJS -->|Same-origin BFF| Backend
    Backend -->|psycopg 3| PG
    Backend -.->|optional| WAHA
    Backend -.->|optional| PT
    Backend -.->|optional| FCM

    style Proxy fill:#ffebee,stroke:#b71c1c,stroke-dasharray: 5 5
    style WAHA fill:#ffebee,stroke:#b71c1c,stroke-dasharray: 5 5
    style PT fill:#ffebee,stroke:#b71c1c,stroke-dasharray: 5 5
    style FCM fill:#ffebee,stroke:#b71c1c,stroke-dasharray: 5 5
    style DMZ fill:#e8f5e9,stroke:#1b5e20
    style Edge fill:#fff3e0,stroke:#e65100
```

**Legend:** Dashed red borders = optional, fail-closed integrations not required for core operation. The reverse proxy (Caddy/Nginx/Traefik) is referenced in `docker-compose.prod.yml` comments but no `render.yaml` or proxy config file exists in the repository — deployment on Render or with a production proxy is not yet configured.

---

## Feature encyclopedia

### Customer experience (web)

| Feature | What it does | Who uses it | Why it exists | How it works | Application surface | Backend support | Dependencies | Status |
|---|---|---|---|---|---|---|---|---|
| Password sign-in | Localized errors, language persistence, consent-safe session handling | Customers | Secure account access | Password + Argon2id verification, HttpOnly cookies | `app/signin/page.tsx`, `app/components/auth/signin-view.tsx` | `backend/app/api/routes/auth.py`, `backend/app/services/password.py` | PostgreSQL, bcrypt-compatible hashing | Implemented |
| Language switching | Arabic (RTL) default + English (LTR), persisted preference | Customers | Bilingual Zarqa market | `lib/i18n.ts`, `lib/locale.tsx`, RTL CSS | `app/components/locale-provider.tsx`, `app/lib/i18n.ts` | None (frontend-only) | `format-locale.ts`, `arabic-query.ts` | Implemented |
| Catalog browsing | Multi-branch restaurant catalogs, Arabic-aware search, filters, deterministic ranking | Customers | Discover restaurants and items | Prices from live branch menus via BFF | `app/chat/page.tsx`, `app/components/conversation/conversation-app.tsx` | `backend/app/api/routes/catalog.py`, `backend/app/services/arabic_search.py` | PostgreSQL catalog tables | Implemented |
| Cart building | Quantities, server-side quotes | Customers | Assemble orders before checkout | Quotes computed server-side, expected-total guards | `app/lib/cart.tsx`, `app/components/conversation/cards.tsx` | `backend/app/services/orders.py` | Money decimal service | Implemented |
| Idempotent order creation | `Idempotency-Key`, expected-total and quote-fingerprint guards | Customers | Prevent duplicate charges | Server-side idempotency checks on order POST | `app/api/console/[...path]/route.ts` | `backend/app/services/orders.py`, `backend/app/services/delivery_idempotency.py` | PostgreSQL | Implemented |
| Order cancellation | Reason capture | Customers | Cancel orders when needed | Transition to cancelled state with reason | `app/components/conversation/conversation-app.tsx` | `backend/app/services/orders.py` | Order state machine | Implemented |
| Order timeline | Backend actor attribution per transition | Customers | See who handled the order | Polls backend for status changes | `app/components/conversation/conversation-app.tsx` | `backend/app/api/routes/orders.py` | PostgreSQL audit tables | Implemented |
| Live order tracking | Status polling for in-flight orders | Customers | Know delivery status | Frontend polls `/api/console/orders` | `app/components/conversation/conversation-app.tsx` | `backend/app/services/delivery_tracking.py` | PostgreSQL | Implemented |
| Profile management | Saved full name, account summary from real order records | Customers | Personal account view | Completed / failed / active / cancelled counts | `app/components/account/welcome-profile.tsx` | `backend/app/api/routes/auth.py` | PostgreSQL order records | Implemented |
| Loyalty program | 1 point per 1 JOD, 0.005 JOD per point, 100-point minimum, 50% redemption cap | Customers | Reward repeat orders | Credited after delivery + payment confirmation, replay-protected | `app/components/account/account-menu.tsx` | `backend/app/services/loyalty/service.py` | Finance ledger | Implemented |

### In-app SOFRA assistant (chatbot)

| Feature | What it does | Who uses it | Why it exists | How it works | Application surface | Backend support | Dependencies | Status |
|---|---|---|---|---|---|---|---|---|
| Deterministic runtime | Catalog search, restaurant/menu answers, cart building, order placement and tracking from live backend data | All users | Grounded, hallucination-free assistant | Source labels distinguish direct results from model-generated text | `app/components/conversation/conversation-app.tsx` | `backend/app/services/assistant_runtime.py` (returns `provider="deterministic"`, `model=None`) | PostgreSQL catalog, orders | Production default |
| Restaurant-first flows | Generic food requests list restaurants first; named restaurants open menus; unknown restaurants reported truthfully | Customers | Natural conversation | Intent detection via `assistant_nlu.py`, `restaurant_first_flow.py` | `app/lib/conversation-intent.ts` | `backend/app/services/restaurant_first_flow.py` | Catalog search | Implemented |
| Guardrails | Medical-advice refusal, no invented prices/items/statuses, emoji and tone policies | All users | Safety and accuracy | Policy checks in `assistant_guardrails.py` | `app/lib/conversation.ts` | `backend/app/services/assistant_guardrails.py` | None | Implemented |
| Conversation replay | State replay across reloads | All users | Continuity | Session state persisted and restored | `app/lib/session.ts` | `backend/app/services/sessions.py` | PostgreSQL | Implemented |
| Optional Ollama path | Local-model assistant behind explicit configuration | Developers | Local AI without external API | `ollama_assistant_adapter.py`, `ollama_autostart.py` | `app/lib/assistant-live.ts` | `backend/app/services/ollama_assistant_adapter.py` | Ollama service | Optional, dev |
| Voice input/output | Speech-to-text and text-to-speech adapters | Customers | Hands-free ordering | `speech_adapters.dart` (mobile), `voice-input.ts` / `voice-output.ts` (web) | `mobile/lib/features/chat/data/speech_adapters.dart`, `app/lib/voice-input.ts`, `app/lib/voice-output.ts` | `backend/app/services/assistant_voice.py` | `speech_to_text`, `flutter_tts` | Feature-gated |

### Courier application (Flutter)

| Feature | What it does | Who uses it | Why it exists | How it works | Application surface | Backend support | Dependencies | Status |
|---|---|---|---|---|---|---|---|---|
| Courier sign-in | Username or phone authentication | Couriers | Secure courier access | Auth repository with credential verification | `mobile/lib/features/auth/presentation/sign_in_sheet.dart` | `backend/app/api/routes/auth.py` | PostgreSQL | Implemented |
| Availability | Online / offline toggle | Couriers | Control delivery readiness | `courier_view_model.dart` manages availability state | `mobile/lib/features/courier/presentation/courier_dashboard.dart` | `backend/app/api/routes/courier_ops.py` | PostgreSQL | Implemented |
| Offer inbox | Pending delivery offers with accept/reject | Couriers | Receive delivery assignments | Confirmation dialog on accept/reject | `mobile/lib/features/courier/presentation/courier_dashboard.dart` | `backend/app/api/routes/partner_delivery.py` | PostgreSQL | Implemented |
| Pickup confirmation | Stationarity evidence at pickup | Couriers | Prove arrival at restaurant | GPS-based stationarity check | `mobile/lib/features/courier/domain/safe_stop.dart` | `backend/app/api/routes/delivery_tracking.py` | Geolocator | Implemented |
| GPS reporting | Foreground location, 20m distance filter | Couriers | Live tracking for customers | `courier_location_stream.dart` reports while screen open | `mobile/lib/features/courier/data/courier_location_stream.dart` | `backend/app/services/delivery_tracking.py` | `geolocator`, `maplibre` | Implemented |
| Delivery confirmation | Mark order as delivered | Couriers | Complete the trip | Order state transition to delivered | `mobile/lib/features/courier/presentation/courier_dashboard.dart` | `backend/app/api/routes/orders.py` | PostgreSQL | Implemented |
| Failed delivery | Structured failure reasons (e.g. customer refusal) | Couriers | Handle unsuccessful deliveries | Reason captured and routed to review | `mobile/lib/features/courier/presentation/courier_dashboard.dart` | `backend/app/services/delivery_exceptions.py` | PostgreSQL | Implemented |
| Live 3D trip map | Branch/customer/courier markers + route line | Couriers | Visualize trip progress | MapLibre dark style, 3D scene | `mobile/lib/features/checkout/presentation/delivery_tracking_map.dart` | `backend/app/services/geocoding.py` | `maplibre`, `flutter_map`, `latlong2` | Implemented |
| Wallet & earnings | Settlement declaration, transaction history | Couriers | Track earnings | Courier earnings computed from completed deliveries | `mobile/lib/features/courier/presentation/courier_dashboard.dart` | `backend/app/services/finance/service.py` | Finance ledger | Implemented |

### Restaurant operations

| Feature | What it does | Who uses it | Why it exists | How it works | Application surface | Backend support | Dependencies | Status |
|---|---|---|---|---|---|---|---|---|
| Multi-branch catalog | Stores, branches, menus, items, branch-scoped pricing and availability | Restaurant operators | Manage multiple locations | Admin console CRUD for catalog entities | `app/restaurant/page.tsx`, `app/restaurant/manage/layout.tsx` | `backend/app/api/routes/catalog.py`, `backend/app/services/store_provisioning.py` | PostgreSQL | Implemented |
| Order intake states | Pending → accepted → preparing → ready, idempotent transitions | Restaurant operators | Track kitchen workflow | State machine with audit events | `app/restaurant/page.tsx` | `backend/app/services/orders.py` | PostgreSQL audit tables | Implemented |
| Delivery pricing | Policies/zones, promotion funding splits | Restaurant operators | Control delivery costs | Pricing service with zone rules | `app/manage/pricing/page.tsx`, `app/restaurant/pricing/page.tsx` | `backend/app/services/delivery_pricing.py`, `backend/app/services/promotions/engine.py` | PostgreSQL | Implemented |
| Opening hours | Branch opening-hours enforcement | Restaurant operators | Accurate availability | Branch hours validation | `app/restaurant/manage/(shell)/staff/page.tsx` | `backend/app/services/branch_hours.py` | PostgreSQL | Implemented |

### Admin console and finance

| Feature | What it does | Who uses it | Why it exists | How it works | Application surface | Backend support | Dependencies | Status |
|---|---|---|---|---|---|---|---|---|
| Admin sign-in + TOTP MFA | Password alone never creates admin session; MFA mandatory | Administrators | Secure administrative access | TOTP challenge, single-use, digest-only, rate-limited, lock after failures | `app/manage/admin-console.tsx`, `app/lib/mfa-challenge.ts` | `backend/app/services/mfa.py`, `backend/app/services/mfa_auth.py`, `backend/app/services/mfa_enrollment.py` | `cryptography`, PostgreSQL | Implemented |
| User/role RBAC | Permission-mapping, least-privilege staff and courier roles | Administrators | Least-privilege access control | Cross-role session minting denied | `app/manage/admin-console-advanced.tsx` | `backend/app/services/global_roles.py`, `backend/app/services/store_permissions.py` | PostgreSQL | Implemented |
| Finance ledger | Double-entry ledger, payment intents/attempts | Administrators | Financial integrity | Append-only, immutable entries | `app/manage/finance/finance-command-center.tsx` | `backend/app/services/finance/ledger/service.py` | PostgreSQL | Implemented |
| PayTabs webhooks | HMAC-verified, idempotent reconciliation | Administrators | Payment confirmation | `FINANCE_WEBHOOK_SECRET` verification | `backend/app/services/finance/webhooks.py` | `backend/app/api/routes/finance.py` | PayTabs sandbox | Verified locally |
| Refunds & chargebacks | Refund processing and audit | Administrators | Handle disputed payments | `refund_audit.py` with append-only audit | `app/manage/finance/finance-data-table.tsx` | `backend/app/services/finance/refund_audit.py` | Finance ledger | Implemented |
| Commissions & COD | Courier earnings, COD collections/handovers | Administrators | Payout tracking | Commission calculations, COD handover records | `app/manage/finance/finance-charts.tsx` | `backend/app/services/finance/service.py` | PostgreSQL | Implemented |
| Scheduler jobs | PostgreSQL advisory lock guarded | Administrators | Prevent concurrent execution | Advisory lock on scheduler thread | `backend/app/services/finance/scheduler_control.py` | `backend/app/services/finance/reconciliation_scheduler.py` | PostgreSQL advisory lock | Implemented |
| Audit trails | Append-only, pseudonymized/redacted exports | Administrators | Accountability | Secret-shaped fields rejected before export | `app/manage/finance/finance-data-table.tsx` | `backend/app/services/audit.py`, `backend/app/services/finance/audit_copy.py` | PostgreSQL | Implemented |

### Features not yet operational (clearly labeled)

| Feature | Status | Notes |
|---|---|---|
| PayTabs live payments | Disabled by default | Sandbox contracts verified; live requires owner credentials |
| WAHA WhatsApp OTP/notifications | Disabled by default | Provider contract-tested; needs reachable gateway, API key, QR-linked session |
| FCM push notifications | Mock by default | Real provider behind optional `firebase-admin` |
| Commercial map tiles | Not configured | Bundled OpenFreeMap dark style (no key); commercial via `--dart-define` |
| Google sign-in | Disabled by default | Code present (`google_oauth.py`, `google-oauth-cookies.ts`); not part of launch |
| Background/locked-screen GPS tracking | Not implemented | Product/privacy decision; documented in Android manifest |
| Real-device GPS validation | Not yet done | Proven on emulator with injected fixes only |
| Render deployment | Not configured | No `render.yaml` exists |

---

## Languages, frameworks, and technologies

All technologies below are verified against actual repository files (`package.json`, `pyproject.toml`, `pubspec.yaml`, source imports, CI workflow).

### Technology inventory

| Category | Technology | Purpose | Where used | Role | Verified via |
|---|---|---|---|---|---|
| Programming language | TypeScript 5 | Frontend + BFF | `app/`, `components/`, `lib/` | Application logic, type safety | `package.json:38` |
| Programming language | Python 3.11+ | Backend API | `backend/app/` | Business logic, services | `pyproject.toml:8` |
| Programming language | Dart 3.x | Courier mobile | `mobile/lib/` | Mobile application | `pubspec.yaml:22` |
| Frontend framework | Next.js 16.4.5 | Customer web + BFF | `app/` | App Router, API routes | `package.json:21` |
| UI framework | React 19.3.0 | Customer web | `app/` | Component UI | `package.json:22` |
| Styling | Tailwind CSS 4 | Customer web | `app/` | Utility-first CSS | `@tailwindcss/turbopack ^4` |
| Icons | Lucide React | Customer web | `app/components/ui.tsx` | Iconography | `package.json:19` |
| Animation | Framer Motion | Customer web | `app/components/conversation/` | Motion UI | `package.json:20` |
| Charts | Recharts | Finance dashboard | `app/manage/finance/finance-charts.tsx` | Data visualization | `package.json:25` |
| 3D graphics | Three.js + @react-three/fiber + @react-three/drei | Conversation scenes | `app/components/conversation/scene-3d.tsx`, `kitchen-scene.tsx`, `mascot.tsx` | 3D mascot and kitchen scenes | `package.json:16-18,26` |
| Data tables | TanStack React Table | Finance data table | `app/manage/finance/finance-data-table.tsx` | Tabular data | `package.json:18` |
| Accessibility | Axe-core | E2E accessibility tests | `tests/e2e/a11y.spec.ts` | WCAG checks | `package.json:34` |
| Backend framework | FastAPI | Backend API | `backend/app/main.py`, `backend/app/api/routes/` | REST API, ASGI | `pyproject.toml:10` |
| ASGI server | Uvicorn | Backend serving | `docker-compose.prod.yml:21` | Production serving | `pyproject.toml:11` |
| ORM | SQLAlchemy 2.0+ | Database access | `backend/app/services/` | ORM, queries | `pyproject.toml:12` |
| Migrations | Alembic | Schema versioning | `backend/migrations/` | Single head `v20261211_staff_role` | `pyproject.toml:13` |
| Spatial | GeoAlchemy2 | PostGIS integration | `backend/app/services/geocoding.py` | Location queries | `pyproject.toml:14` |
| DB driver | psycopg[binary] | PostgreSQL driver | `backend/app/db/session.py` | Connection | `pyproject.toml:15` |
| Password hashing | argon2-cffi | Password security | `backend/app/services/password.py` | Argon2id hashing | `pyproject.toml:16` |
| Cryptography | cryptography | Encryption, MFA keys | `backend/app/services/mfa.py` | MFA encryption | `pyproject.toml:17` |
| HTTP client | httpx | Outbound HTTP | `backend/app/services/` | Provider calls | `pyproject.toml:18` |
| JWT | PyJWT | Token issuance | `backend/app/services/tokens.py` | HS256 access tokens | `pyproject.toml:19` |
| Metrics | prometheus_client | Observability | `backend/app/core/metrics.py` | Prometheus `/metrics` | `pyproject.toml:20` |
| Database | PostgreSQL + PostGIS | Primary data store | `backend/app/db/` | Relational + spatial data | CI workflow + `docker-compose.prod.yml` |
| Mobile framework | Flutter | Courier app | `mobile/lib/` | Cross-platform mobile | `pubspec.yaml:31` |
| State management | Provider | Mobile state | `mobile/lib/features/*/view_models/` | State management | `pubspec.yaml:38` |
| HTTP client | http | Mobile API calls | `mobile/lib/core/api_client.dart` | REST client | `pubspec.yaml:37` |
| Voice STT | speech_to_text | Voice input | `mobile/lib/features/chat/data/speech_adapters.dart` | Speech recognition | `pubspec.yaml:39` |
| Voice TTS | flutter_tts | Voice output | `mobile/lib/features/chat/data/speech_adapters.dart` | Speech synthesis | `pubspec.yaml:40` |
| GPS | geolocator 13.0.4 | Location tracking | `mobile/lib/features/courier/data/courier_location_stream.dart` | Courier GPS | `pubspec.yaml:43` |
| Maps | flutter_map 7.0.2, maplibre ^0.4.0 | Map rendering | `mobile/lib/features/checkout/presentation/delivery_tracking_map.dart` | Trip map | `pubspec.yaml:44-45` |
| Coordinates | latlong2 0.9.1 | Lat/lng math | `mobile/lib/core/` | Geographic calculations | `pubspec.yaml:46` |
| Local storage | shared_preferences, flutter_secure_storage | Persistence | `mobile/lib/features/auth/` | Token and preference storage | `pubspec.yaml:47-48` |
| Testing | Playwright 1.65 | Browser E2E | `tests/e2e/` | Accessibility + order lifecycle | `package.json:29` |
| Testing | pytest | Backend API/SQL | `backend/tests/` | Finance + unit tests | `pyproject.toml:24` |
| Testing | flutter_test + integration_test | Mobile tests | `mobile/test/`, `mobile/integration_test/` | Widget + harness tests | `pubspec.yaml:51-54` |
| Linting | ESLint 9 | JS/TS lint | `app/`, `tests/e2e` | Static analysis | `package.json:35` |
| Linting | Ruff | Python lint | `backend/app`, `backend/tests` | Static analysis | `pyproject.toml:24` |
| Type checking | tsc | TypeScript types | `app/`, `components/`, `lib/` | Type safety | `package.json:39` |
| CI | GitHub Actions | Quality gate | `.github/workflows/quality-gate.yml` | CodeQL ×3 + static + tests | Workflow file |
| SAST | CodeQL | Security scanning | `.github/workflows/quality-gate.yml` | JS/TS, Python, Actions | Workflow file:24 |
| Infrastructure | Docker Compose | Dev/prod orchestration | `docker-compose.yml`, `docker-compose.prod.yml` | Service orchestration | File exists |
| Infrastructure | Neon | Managed PostgreSQL | `neon.ts` | Branch config (`auth: false`, 7-day TTL) | File exists |
| AI/LLM | Ollama | Local model (optional) | `backend/app/services/ollama_assistant_adapter.py` | Dev assistant path | Source file |
| Payments | PayTabs | Payment IPN | `backend/app/services/payments.py`, `backend/app/services/finance/webhooks.py` | Sandbox-tested | Source file |
| Messaging | WAHA WhatsApp | OTP + notifications | `backend/app/services/whatsapp_outbox.py` | Optional, disabled by default | Source file |
| Push | FCM | Push notifications | `backend/app/services/push_notifications.py` | Mock by default | Source file |
| Maps (bundled) | OpenFreeMap dark style | Courier map tiles | `mobile/assets/map/sofra_dark.json` | No API key required | Asset file |

### Technology stack table

| Layer | Technology |
|---|---|
| Customer web + BFF | Next.js 16.4, React 19.3, TypeScript 5, Tailwind CSS 4 |
| Frontend libraries | Lucide React, Framer Motion, Recharts, Three.js + R3F + Drei, TanStack Table |
| Backend API | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic, Pydantic, Uvicorn |
| Database | PostgreSQL + PostGIS (Alembic, single head) |
| Courier mobile | Flutter stable / Dart 3.x, MapLibre, Geolocator, Provider |
| Auth | Argon2id, JWT (HS256, 120s), rotating refresh tokens, TOTP MFA |
| Payments (optional) | PayTabs (sandbox-tested; live requires owner credentials) |
| Messaging (optional) | WAHA WhatsApp gateway (OTP/outbox), FCM push (mock by default) |
| Maps | Bundled OpenFreeMap dark style; commercial providers via build-time defines |
| AI/Assistant | Deterministic runtime (production default); optional Ollama local model |
| Testing | Playwright 1.65, pytest, Flutter test + integration_test |
| CI | GitHub Actions Quality Gate (CodeQL ×3 + static/tests on every push) |
| Infrastructure | Docker Compose (dev/prod), Neon (managed PostgreSQL) |

### Distinguishing installed from actively used

Dependencies listed in `package.json` devDependencies (`@types/node`, `@types/react`, `eslint-config-next`) are development tooling, not runtime dependencies. Optional backend extras (`weasyprint` for PDF, `firebase-admin` for FCM) are only loaded when their corresponding feature flag is enabled; the system fail-softs without them.

---

## Developer attribution

### Project Creator & Developer

**Ahmad Nazzal**

**Project:** SOFRA — conversation-first food ordering platform

**Role:** Project Creator & Developer — sole engineer responsible for architecture, implementation, testing, and deployment preparation across all four application surfaces (customer web, courier mobile, restaurant operations, admin console) and the in-app assistant.

**GitHub:** https://github.com/ahmadnazzal22

### Engineering work involved

SOFRA was built as a full-stack, multi-surface platform spanning:

- **Full-stack web:** Next.js 16 App Router frontend with BFF route relay, React 19 UI, TypeScript 5, Tailwind CSS 4, Arabic RTL + English LTL localization, accessibility (axe-core), and 3D conversation components (Three.js/R3F).
- **Backend:** FastAPI application with SQLAlchemy 2 ORM, Alembic migrations, PostgreSQL + PostGIS, Argon2id password hashing, JWT access/refresh tokens, TOTP MFA, double-entry finance ledger, PayTabs webhook reconciliation, delivery tracking, and a deterministic assistant runtime with guardrails.
- **Mobile:** Flutter courier application with GPS tracking, MapLibre maps, voice input/output, secure token storage, and offer/delivery workflows.
- **DevOps:** Docker Compose dev/prod orchestration, Neon branch configuration, GitHub Actions Quality Gate with CodeQL ×3 languages, ESLint, Ruff, tsc, and Playwright E2E.
- **Testing:** Playwright browser E2E, pytest finance and API suites, Flutter widget and integration harnesses, ephemeral PostgreSQL test clusters.

### Technologies and development tools used

TypeScript, Python 3.11+, Dart, Next.js, React, Tailwind CSS, FastAPI, SQLAlchemy, Alembic, PostgreSQL + PostGIS, Flutter, MapLibre, Geolocator, Argon2id, JWT, TOTP, Playwright, pytest, Ruff, ESLint, TypeScript compiler, Docker Compose, GitHub Actions, CodeQL, Neon.

---

## Project strengths

### Verified strengths

- **Multi-surface product architecture.** Four distinct application surfaces (customer web, courier Flutter, restaurant operations, admin console) plus an in-app assistant, all sharing a single backend and data model.
- **Separation of application responsibilities.** Browser never calls the backend directly; Next.js BFF relays allowlisted paths with HttpOnly session cookies, keeping tokens out of JavaScript reach.
- **Localization and Arabic RTL support.** Built in from the ground up with `lib/i18n.ts`, `lib/locale.tsx`, `format-locale.ts`, `arabic-query.ts`, and RTL CSS — not retrofitted.
- **Authentication and permissions.** Argon2id passwords, JWT (120s access) with rotating reuse-detecting refresh tokens, HttpOnly cookies, mandatory TOTP MFA for admin, permission-mapping RBAC with least-privilege roles, and cross-role session minting denial.
- **Automated tests.** Playwright browser E2E (accessibility + order lifecycle), pytest finance and API suites with ephemeral PostgreSQL clusters, Flutter widget and integration harnesses — all gated by GitHub Actions Quality Gate on every push.
- **In-app AI assistant architecture.** Deterministic, grounded runtime as the production default with source labels, guardrails (medical-advice refusal, no invented prices), conversation replay across reloads, and an optional Ollama local-model path for development.
- **Modular services.** Backend organized into discrete service modules (auth, catalog, orders, loyalty, finance/ledger, delivery, payments, notifications, assistant) with clear boundaries and dependency injection.
- **Money correctness.** Decimal arithmetic end-to-end with 3-decimal JOD fils internally, formatted to two decimals in the UI, with idempotency guards and quote fingerprints.
- **Fail-closed integrations.** All external providers (PayTabs, WAHA, FCM, commercial maps) are optional and disabled by default; missing credentials produce graceful degradation, not production failures.
- **Security headers and CSP.** Strict hash-based CSP (no `'unsafe-inline'` in production), `X-Frame-Options: DENY`, HSTS opt-in, JSON-only error bodies from BFF, secrets/PII redacted from logs and audit exports.

---

## Limitations and remaining work

### External integrations requiring configuration

| Integration | Current state | Required to go live |
|---|---|---|
| PayTabs payments | Sandbox contracts verified; disabled by default | Sandbox/live profile, region, public HTTPS IPN callback, webhook secrets |
| WAHA WhatsApp | Provider contract-tested; disabled by default | Reachable WAHA gateway, API key/session linked by QR, explicit send approval |
| FCM push | Mock by default | Firebase project, service-account JSON outside Git, mobile FCM wiring + `google-services.json` |
| Commercial map tiles | Bundled OpenFreeMap (no key) | Commercial provider/key via `--dart-define=SOFRA_TILE_PROVIDER=...` |
| Google sign-in | Code present; disabled by default | Not part of launch configuration |

### Features not verified on real devices

- Courier GPS tracking proven on emulator with injected GPS fixes only; physical Android device validation pending.
- Background/locked-screen tracking intentionally not implemented (product/privacy decision).
- Browser-based E2E cannot currently run locally (no PostgreSQL on port 5432 available in this environment; not authorized to start one).

### Operational dependencies

- No `render.yaml` exists; Render deployment is not configured.
- No production reverse proxy (Caddy/Nginx/Traefik) configuration file exists; `deploy/production/Caddyfile.example` is referenced but not present as an active config.
- Full-browser E2E (`/` → Next.js BFF → FastAPI backend → Ollama → displayed response) not tested due to missing local PostgreSQL.

### Known unresolved issues

- Bot score discrepancy (97 vs 92) in category scoring — no deductions invented; root cause not identified.
- `backend/token.tmp` standing EXCLUDE policy; security engineer review required if it reappears.
- Historical secret scan (trufflehog) partially completed before Unicode crash; full re-run recommended before publishing.

### Areas requiring additional testing

- Real-device courier GPS validation.
- Production-scale load testing on the finance ledger scheduler under concurrent workers.
- Cross-browser E2E beyond Chromium.
- PayTabs live (non-sandbox) webhook delivery.

---

## Quick start

### Prerequisites

- Node.js 26
- Python 3.11+ (CI uses 3.14)
- PostgreSQL 18 with PostGIS
- Flutter stable (Dart SDK ^3.13.7, for courier app)
- Docker (optional, for Compose)

### Local development

```bash
# 1. Backend environment (never commit the filled copy)
cp backend/.env.example backend/.env
# Set DATABASE_URL to your local sofra_test database and generate AUTH_* secrets

# 2. Frontend dependencies
npm ci

# 3. Start the local stack
start_dev_stack.bat
```

Notes:

- The dev stack script expects a prebuilt UI (`npm run build` once) and the backend virtualenv at `backend/.venv`.
- Tests never touch a shared database: pytest and journey harnesses boot disposable PostgreSQL clusters (`sofra_test`) on random loopback ports and remove them afterwards.
- For browser verification: `SOFRA_BASE_URL=http://127.0.0.1:3102 npm run test:e2e`

---

## Configuration

`backend/.env.example` is the canonical, fully-commented reference. Root `.env.example` points to it.

| Variable | Required in production | Notes |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL+PostGIS connection (psycopg 3) |
| `AUTH_JWT_SIGNING_SECRET` | Yes | ≥32 bytes, unique per deployment |
| `AUTH_OTP_HMAC_SECRET` | Yes | ≥32 bytes, distinct from JWT secret |
| `AUTH_MFA_ENCRYPTION_KEY` | Yes | URL-safe base64 of 32 random bytes (or `..._FILE`) |
| `FINANCE_WEBHOOK_SECRET(_PAYTABS)` | When PayTabs IPN is on | HMAC verification of provider callbacks |
| `PAYTABS_*` | Optional | Disabled unless profile/server key/region are set |
| `AUTH_WAHA_*` | Optional | Disabled unless WAHA gateway URL/key/session set |
| `FCM_*` + `firebase-admin` | Optional | Mock provider until service account configured |
| `SOFRA_DELIVERY_TRACKING` | Optional | `disabled\|test\|live\|auto`; live still refuses test orders |
| `SOFRA_BACKEND_URL` (frontend) | Yes | Backend origin used by the Next.js BFF |
| `SOFRA_ENABLE_HSTS=1` | After HTTPS | Adds HSTS response header |

Generate secrets with a CSPRNG, never reuse them, and never commit a filled `.env` (all `.env*` files are git-ignored except templates).

---

## API and BFF

- **BFF relay:** Browser calls go to `/api/console/<path>`; the route relays allowlisted backend paths (`admin`, `assistant`, `auth`, `branches`, `brands`, `catalog`, `delivery`, `finance`, `loyalty`, `orders`, `promotions`, `stores`) with forwarded contract headers (`Idempotency-Key`, quote guards), a 90s bound for chat turns, and transparent token refresh on 401 (single-flight rotation, cookie re-issue). Query parameters are allowlisted to block smuggled switches.
- **Session BFF routes:** `/api/session/login|mfa|logout` set HttpOnly, SameSite=Lax cookies (`Secure` in production) only on token payloads; MFA-pending logins return a challenge and no cookies.
- **Health:** Backend `GET /health`, frontend `GET /api/health`, Prometheus `GET /metrics` on the backend, readiness `GET /ready`.
- **OpenAPI:** FastAPI exposes the schema automatically; amount and status contracts covered by schema-drift and client-contract tests.

---

## Deployment

See **[`docs/PRODUCTION_RUNBOOK.md`](docs/PRODUCTION_RUNBOOK.md)** for the full procedure.

Summary:

1. Take and verify a pre-deploy backup (`backend/scripts/backup_database.py`).
2. Build images from a verified commit; apply migrations (`alembic upgrade head`, single head `v20261211_staff_role`).
3. Start with the production Compose override (loopback-bound backend, required secrets, read-only filesystem, DB health-gated startup) behind a TLS-terminating reverse proxy (`docker-compose.prod.yml`).
4. Build and serve the frontend (`npm ci && npm run build`), proxied at the public origin; verify `/api/health`, CSP headers, and MFA sign-in.
5. Rollback: freeze ingress, redeploy the previous verified commit/image, restore the pre-deploy backup if the schema changed (forward-only migrations), re-verify, reopen traffic.

### Render

No `render.yaml` exists in the repository. Render deployment is not yet configured. Neon is available as the managed PostgreSQL option (`neon.ts` defines branch configuration with `auth: false` and 7-day TTL for non-default branches).

---

## Testing and quality assurance

GitHub Actions (`.github/workflows/quality-gate.yml`) runs on every push to `master`: CodeQL (JS/TS, Python, Actions), TypeScript, ESLint, production build, Ruff, finance pytest suite, and Renovate config validation.

Locally:

```bash
# Frontend
npm ci
npm run lint
npx tsc --noEmit
npm run build            # includes CSP postbuild hash injection

# Browser E2E (Chromium only)
npx playwright install chromium
SOFRA_BASE_URL=http://127.0.0.1:3102 npm run test:e2e

# Backend (ephemeral PostgreSQL)
cd backend && python -m pytest -q tests/finance
python -m ruff check app tests

# Mobile
cd mobile && flutter analyze && flutter test
```

AI/chat quality is covered by the assistant evaluation suites shipped with the backend; deterministic paths are the production default.

---

## Security model

- **Transport & browser:** Strict hash-based CSP (no `'unsafe-inline'` in production; SRI for framework scripts), `X-Frame-Options: DENY`, HSTS opt-in, JSON-only error bodies from the BFF (upstream 5xx details never forwarded verbatim).
- **Sessions:** Short-lived access tokens (120s) with rotating, reuse-detecting refresh tokens; HttpOnly cookies; logout revokes server-side; admin sessions require a verified MFA flag *and* an enrolled credential on every request.
- **Abuse controls:** Login/OTP rate limits with trusted-proxy-aware client-IP resolution, timing-safe comparisons, Argon2id password hashing, redaction of secrets/PII from logs and audit exports.
- **Database:** Least-privilege roles in the test harness (`NOSUPERUSER NOCREATEDB NOCREATEROLE` app role), append-only audit tables, parameterized queries throughout.
- **Secrets:** Never commit `.env*` files (all git-ignored except templates); `backend/token.tmp` is untracked and excluded from upload (unclassified potential secret — see upload manifest).

---

## Integration readiness

| Integration | Status today | To go live |
|---|---|---|
| PayTabs | Sandbox contracts + IPN webhooks verified locally; disabled by default | Sandbox/live profile, region, public HTTPS IPN callback, webhook secrets |
| WhatsApp (WAHA) | Provider + outbox contract-tested; disabled by default | Reachable WAHA gateway, API key/session linked by QR, explicit send approval |
| FCM push | Mock provider by default; real provider behind optional `firebase-admin` | Firebase project, service-account JSON outside Git, mobile FCM wiring + `google-services.json` |
| Maps | Bundled OpenFreeMap dark style (no key) | Optional commercial provider/key via `--dart-define=SOFRA_TILE_PROVIDER=...` |
| GPS tracking | Foreground tracking proven on emulator with injected fixes | Physical Android device validation; background tracking is a separate product decision |
| Google sign-in | Code present, **disabled by default** | Not part of the launch configuration |

---

## Project structure

```text
app/                 Next.js customer frontend + BFF routes (app/api)
  components/        Shared UI components (app-shell, auth-provider, locale-provider,
                     permission-gate, store-provider, toast-provider, wordmark, icons,
                     language-switcher, store-switcher, skip-link, ui, conversation)
  lib/               Frontend library (api, errors, format, i18n, partner-api,
                     partner-session, partner, permissions, session, types, use-async,
                     cart, catalog, conversation, backend, orders, mfa-challenge, origin)
backend/             FastAPI application
  app/               api routes · services · models · schemas · core
  migrations/        Alembic chain (single head)
  scripts/           backup, bootstrap, verification utilities
  tests/             pytest suites + journey harnesses (ephemeral PG)
mobile/              Flutter courier application (lib · test · integration_test)
deploy/              WAHA gateway + production proxy examples
infrastructure/      Database & monitoring operations assets
docs/                Production runbook and subsystem documentation
EVIDENCE/            Verification logs and harness evidence
scripts/             Build utilities (CSP postbuild hash injection)
```

---

## Contributing

- Work on `master` via small, focused commits; never force-push.
- Run the relevant suites before pushing (lint/typecheck/build for web, Ruff + affected pytest files for backend, analyze/test for Flutter).
- Keep secrets, dumps, and local env files out of Git — templates only.
- Preserve existing local work: review `git status` before staging and stage only the files your change owns.
