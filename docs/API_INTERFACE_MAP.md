# API-to-interface map (audit, 2026-12-15)

Endpoint groups are the actual FastAPI routers in `backend/app/main.py`.
"Via BFF" means the Next.js server relays `/api/console/<path>` to the
backend path verbatim (allowlisted roots); "Direct" means the client
calls the backend origin with a Bearer token.

## Authentication mechanisms (existing, unchanged)

| Mechanism | Implementation |
|---|---|
| Password login (customer/staff/courier by phone) | `POST /auth/login` → TokenResponse, or MFA challenge for admins |
| Courier username login | `POST /auth/courier/login` (courier role required) |
| Admin username login | `POST /auth/admin/login` → challenge only; never issues tokens directly |
| MFA verify / enrollment | `POST /auth/mfa/verify`, enrollment request/approve/reject (distinct approver) |
| Refresh rotation | `POST /auth/refresh` (single-use; reuse revokes session) |
| Logout | `POST /auth/logout`, `POST /auth/logout-all` |
| Session transport (web) | Next BFF HttpOnly cookies (`sofra_access` 120s, `sofra_refresh` 30d), set only on token payloads |
| Session transport (Flutter/direct API) | `Authorization: Bearer` access token (120s) |
| CSRF | BFF same-origin checks on mutations; Bearer header is non-ambient for direct API clients |
| CORS | Off by default; `SOFRA_CORS_ORIGINS` exact-origin list enables credentialed CORS (wildcards ignored) |

## Customer interface

Original code: Next.js app (`app/(app)`, `app/chat`, conversation
components) via BFF, and the Flutter app (`mobile/lib/features/chat`,
`checkout`, `auth`) direct.

| Capability | Endpoint(s) | Mode |
|---|---|---|
| Sign-in / refresh / logout | `POST /auth/login`, `/auth/refresh`, `/auth/logout` | BFF cookies / Bearer |
| Profile + saved name | `GET /auth/me`, `PATCH /auth/me/profile` | BFF / Bearer |
| Conversation | `POST /assistant/chat`, `GET /assistant/capabilities` | BFF / Bearer |
| Catalog search/prices | `GET /catalog/search`, `/catalog/branches...` | BFF / Bearer |
| Delivery quote | `POST /delivery/quote` | Bearer/BFF |
| Cart/order create | `POST /orders` (idempotency + quote guards) | BFF (forwarded headers) |
| Order history/tracking/cancel | `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/cancel`, delivery tracking reads | BFF / Bearer |
| Loyalty | `GET /loyalty/account` (+ redeem in order flow) | BFF / Bearer |

Incompatible on GitHub Pages: the Next.js build calls relative BFF paths
(`/api/console/...`), which do not exist on static hosting — the Pages
customer surface therefore needs same-origin server hosting (runbook) or
a future API-base configuration. The Flutter build accepts
`SOFRA_API_BASE_URL` at build time and works cross-origin once CORS +
that define are set.

## Admin interface

Original code: `app/manage/*` in the same Next.js app (role-based
landing after admin sign-in).

| Capability | Endpoint(s) | Gate |
|---|---|---|
| Admin sign-in + MFA | `POST /auth/admin/login`, `POST /auth/mfa/verify` | TOTP enrollment required; password alone never yields a session |
| Users/roles/invitations | `GET/POST/PATCH /admin/users...`, `POST /admin/invitations...` | `require_admin` / staff-or-admin per route |
| Stores/branches/catalog | catalog + store routers (admin/staff scoped) | store membership permissions |
| Orders operations | admin order reads/transitions | admin/staff |
| Finance | `finance` router (ledger, intents, webhooks, COD, settlements) | finance permissions + MFA for sensitive actions |
| Loyalty/promotions admin | `loyalty`/`promotions` admin routers | admin |
| Monitoring | `GET /health`, `GET /metrics` | unauthenticated liveness (no data) |

Missing on Pages: everything (BFF + cookies + MFA server flow). Live
admin operations require the server deployment; static Pages shows the
original console shell with honest backend-unavailable states.

## Restaurant interface (partner workspace)

There is **no standalone restaurant application** in this repository.
The original restaurant surface is the partner workspace inside the
Next.js admin app (`/manage`, `/manage/pricing`) plus restaurant-first
chat flows. Endpoints are the catalog/order/pricing routers above,
scoped by store-membership permissions for staff tokens — there are no
restaurant-specific auth endpoints to map. Publishing `/restaurant/`
serves that same original workspace (statically exported); live order
handling requires the server + a branch-staff session.

## Courier interface

Original code: Flutter app (`mobile/lib/features/courier/*`), deployed
for web at `/SOFRA/app/` and `/SOFRA/courier/`; native builds use the
same repositories.

| Capability | Endpoint(s) |
|---|---|
| Courier sign-in | `POST /auth/courier/login` (username) or `/auth/login` (phone, courier role) |
| Availability | `GET/PUT /courier/availability` |
| Offers accept/reject | `GET /courier/offers`, accept/reject POSTs in `courier_ops` |
| Trip lifecycle | customer-order tracking + `delivery_tracking` router (pickup/attempt/deliver via tracking service endpoints) |
| Location reporting | courier location pings via tracking endpoints (foreground, screen-open) |
| Failed delivery | delivery exceptions endpoints (reason + review) |
| Wallet/COD | `GET /courier/wallet`, `/courier/cod/due`, settlement declaration |

Missing on Pages until configured: approved backend base URL
(`SOFRA_API_BASE_URL` build define) — the deployed web build currently
has an empty/default base URL, so sign-in correctly reports the server
as unreachable instead of simulating success. Physical-device GPS
remains blocked on hardware (see `docs/REAL_DEVICE_GPS_CHECKLIST.md`).
