# SOFRA Core Ordering — Implementation and Closure Evidence

Date: 2026-11-16
Worktree: `C:\dev\SOFRA\.worktrees\integration`
Branch: `integration/phase-closure`
Scope: cart, checkout/order creation, dashboard order operations, order lifecycle, PayTabs–order integration, courier/delivery/tracking.

## 1. Executive result

The customer ordering path is implemented across the backend, partner Dashboard and Flutter client. The backend remains authoritative for prices, delivery fees, totals, payment state and order/delivery state. Card payments use a server-created, order-linked PayTabs attempt and verify the provider query before marking an order paid; callbacks are validated by HMAC and are never trusted as the only source of truth.

Local verification is green for backend, Dashboard and Flutter unit/widget suites. The Dashboard–backend journey is exercised by Playwright against a disposable PostgreSQL database. PayTabs sandbox/live acceptance and physical courier/device acceptance remain owner-blocked, so the overall phase stays **OPEN**.

## 2. Baseline

Before this work:

- The backend already had `orders`, `order_items`, `order_events`, idempotent creation, a status machine, cancellation decisions and store permissions.
- Customer Flutter had only a durable chat draft. There was no cart, checkout, payment, order history or tracking screen.
- The Dashboard told operators that order management was unavailable; there was no orders page, no courier assignment and no order API wrapper in the partner client.
- There was no PayTabs attempt linked to an order, no server-side provider reconciliation and no courier/delivery model or tracking endpoint.
- Phase-one test-only database gates blocked ordering outside a test database, which prevented a real local journey.

## 3. Research and decisions

| Decision | Reason |
|---|---|
| Reuse the existing order backend instead of replacing it | It already enforced one store/branch per order, immutable item snapshots, idempotency keys, status transitions, cancellation decisions and store permissions. Replacing it would duplicate proven invariants. |
| Remove test-only ordering database gates and validate live store/branch state | Production ordering must work without pretending the database is a test fixture. The legacy assistant-only test gate remains scoped to its test surface. |
| Server-side PayTabs attempt rows linked to orders | The client never supplies an amount, currency or order identity to the provider. Provider references and idempotency are persisted. |
| Verify the PayTabs transaction query before marking paid | Redirects and callbacks can be replayed or forged. HMAC validates callbacks, and the authoritative query confirms amount, currency, cart reference and transaction state. |
| Cash on delivery is marked paid on delivery; card orders require paid before acceptance | Avoids accepting a card order that has no captured payment while keeping COD usable. |
| Add `couriers`, `deliveries`, `delivery_events` and `courier_locations` | Separates order, payment and delivery state, allows one active delivery per order and one active delivery per courier, and supports customer-safe tracking. |
| Optimistic `version` on delivery updates | Prevents two operator/courier clients from silently overwriting each other. |
| Polling instead of WebSockets/Redis/queues | The existing deployment has no realtime infrastructure. Dashboard polls every 5 seconds and tracking polls every 5 seconds; all writes remain HTTP mutations. |
| Store-scoped courier registry | Couriers belong to one store; a store cannot assign another store's courier. |
| Flutter uses the backend quote and expected-total header | The client displays the server fee/total and sends `X-Expected-Order-Total`, so a fee change between quote and creation fails closed rather than charging an unexpected amount. |
| Payment checkout URL is copied/opened by the customer | No URL-launcher dependency was added. The secure PayTabs page is shown as a selectable URL with copy support, and the app polls the backend for the authoritative result. This is honest about the remaining redirect handoff. |

## 4. Root causes addressed

1. **No customer commit path.** A durable draft existed but no cart route, address/payment form, order creation or payment handoff.
2. **No order operations UI.** Operators could not accept, prepare, reject, cancel or assign orders from the Dashboard.
3. **No order-linked payments.** Provider code existed without attempts bound to an order, owner-scoped polling or authoritative reconciliation.
4. **No delivery domain.** There was no courier identity, assignment, transition history, location or customer tracking.
5. **Test-only gate.** Live store/branch validation was replaced with real state checks so ordering can run outside test fixtures.
6. **Dashboard route prefix mismatch.** Store order/courier routers are mounted at `/stores/{id}/...`; using a `/partner` prefix produced 404s. The client wrappers now use the mounted paths.

## 5. Implementation

### 5.1 Backend data model

New file: `backend/app/models/ordering.py`

- `OrderPayment`: order, provider, provider reference, status, amount, currency, checkout URL, failure reason, paid timestamp.
- `Courier`: store-scoped courier profile linked to a user, display name, phone, active flag.
- `Delivery`: one per order, status, optimistic `version`, courier, assignment/pickup/delivery/failure timestamps, failure reason.
- `DeliveryEvent`: append-only delivery transition history.
- `CourierLocation`: latest recorded courier position with recording time and accuracy.

Extended `Order`:

- `payment_method` (`cash_on_delivery` | `card`), `customer_phone_e164`, `customer_note`.

Extended `OrderEvent`:

- Nullable actor (system events), actor type and metadata.

### 5.2 Migration

File: `backend/migrations/versions/d20261118_core_ordering.py`
Revision: `d20261118ordering` (revises `d20261117merge`)

Upgrade:

- Adds order payment/contact columns.
- Makes `order_events.actor_user_id` nullable.
- Extends actor/event type checks.
- Creates `order_payments`, `couriers`, `deliveries`, `delivery_events`, `courier_locations` and their indexes/constraints.
- Adds a partial unique index allowing one active delivery per courier.

Downgrade:

- Drops the new tables/indexes, restores the previous event constraints and actor nullability, and drops the order columns.

Rollback procedure:

```bash
DATABASE_URL=postgresql+psycopg://…/sofra_test \
SOFRA_MIGRATION_DATABASE=sofra_test \
uv run --offline alembic downgrade d20261117merge
```

Round-trip (`upgrade → downgrade → upgrade`) was executed on disposable databases `sofra_test`, `sofra_test_coreorder` and `sofra_e2e`. `sofra_dev` was not migrated, seeded or modified.

### 5.3 Services

- `backend/app/services/orders.py`: live branch/store validation, quote, contact snapshot, payment gates, lifecycle and audit events.
- `backend/app/services/order_payments.py`: idempotent attempt creation, provider query, amount/currency/order reconciliation, paid/failed finality, signed callback verification, owner-scoped polling.
- `backend/app/services/deliveries.py`: courier registration, assignment, duplicate/conflict rules, versioned transitions, location throttle/monotonicity, delivery tracking privacy.
- `backend/app/services/payments.py`: PayTabs provider signature verification, cart reference, query contract.

### 5.4 API endpoints and authorization

Customer (authenticated):

| Method | Path | Authorization |
|---|---|---|
| POST | `/orders/quote` | Customer; live store/branch and availability checks |
| POST | `/orders` | Customer; idempotency key required; optional expected total |
| GET | `/orders` | Customer; own orders only |
| GET | `/orders/{id}` | Customer; own order only |
| POST | `/orders/{id}/payments` | Customer; own card order only; idempotency key |
| GET | `/orders/{id}/payment` | Customer; own order only |
| GET | `/orders/{id}/tracking` | Customer (own order), owning store staff, or assigned courier; minimal courier fields |
| POST | `/orders/{id}/cancel` | Customer/own order; lifecycle rules |

Partner (store permission checks):

| Method | Path | Permission |
|---|---|---|
| GET | `/stores/{id}/orders` | Store order read/manage permission |
| PATCH | `/orders/{id}/status` | Store order management |
| POST | `/orders/{id}/cancellation-request` | Store order management |
| POST | `/orders/{id}/cancellation-decision` | Store order management |
| POST | `/orders/{id}/delivery/assign` | Store order/delivery management; courier must belong to the order's store |
| GET | `/stores/{id}/couriers` | Store order/delivery read |
| POST | `/stores/{id}/couriers` | Store permission to manage couriers/staff |
| GET | `/courier/deliveries` | Courier only; own deliveries |
| GET | `/courier/deliveries/{id}` | Courier only; own delivery |
| PATCH | `/courier/deliveries/{id}/status` | Courier only; own delivery; version check |
| POST | `/courier/location` | Courier only; assigned active delivery |

Provider:

| Method | Path | Protection |
|---|---|---|
| POST | `/payments/paytabs/callback` | `Signature` HMAC-SHA256 over the raw body; unknown transaction references are rejected |
| GET | provider return page | Informational only; never marks an order paid |

Client-supplied user IDs, store IDs, courier IDs, prices, totals and payment statuses are not trusted. Queries are scoped by the authenticated principal.

### 5.5 Order state machine

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> accepted
  pending --> rejected
  pending --> cancelled
  accepted --> preparing
  accepted --> cancelled
  preparing --> ready
  preparing --> cancelled
  ready --> out_for_delivery
  ready --> cancelled
  out_for_delivery --> delivered
  out_for_delivery --> cancelled
  delivered --> [*]
  rejected --> [*]
  cancelled --> [*]
```

Rules:

- Card orders cannot be accepted until the linked payment is `paid`.
- COD orders become `paid` on delivery.
- Store direct `ready → out_for_delivery → delivered` transitions are allowed only when no delivery record exists, preventing the dashboard and courier from both owning the same transition.
- Cancellation requests and decisions are audited separately from the order status.

### 5.6 Payment state machine

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> paid
  pending --> failed
  paid --> refunded
  paid --> paid: idempotent reconciliation
  failed --> failed: duplicate callback
  refunded --> refunded
```

- `paid` and `refunded` are final for reconciliation.
- Duplicate callbacks and duplicate reconciliation are idempotent.
- Provider amount, currency, cart reference and order identity must match the stored attempt.

### 5.7 Delivery state machine

```mermaid
stateDiagram-v2
  [*] --> awaiting_courier
  awaiting_courier --> assigned
  assigned --> heading_to_restaurant
  heading_to_restaurant --> picked_up
  picked_up --> heading_to_customer
  heading_to_customer --> delivered
  assigned --> failed
  heading_to_restaurant --> failed
  picked_up --> failed
  heading_to_customer --> failed
  delivered --> [*]
  failed --> [*]
  cancelled --> [*]
```

- One delivery per order; duplicate assignment is idempotent only for the same courier/order.
- A courier with an active delivery cannot take a second order.
- Every transition appends a `delivery_events` row; order status is updated only from the delivery transition, not by client status claims.
- Courier location writes are authenticated, throttled and monotonic by recording time.

### 5.8 Dashboard

New page and navigation:

- `app/(dashboard)/orders/page.tsx`: active/completed/all tabs, 5-second polling while visible, accept/prepare/ready, reject with reason, cancellation decisions, courier assignment, details modal and audit timeline.
- `components/app-shell.tsx`: Orders navigation item.
- `lib/partner.ts`: order/courier API wrappers at `/stores/{id}/orders` and `/stores/{id}/couriers`.
- `lib/types.ts`: order, item, event and courier types.
- `lib/i18n.ts`: Arabic/English order, status, payment and actor labels.
- `components/icons.tsx`: receipt/truck icons.
- Removed obsolete “orders unavailable” copy from overview/settings and added an Orders quick card.

### 5.9 Flutter customer app

New feature: `mobile/lib/features/orders/`

- `models/order_models.dart`: order, item, event, quote, payment attempt, tracking and decimal-string money formatting.
- `data/ordering_repository.dart`: quote, idempotent create with expected total, list/detail, tracking, payment start and payment refresh; maps 401/403/404/409/422/503, timeout, network and malformed responses.
- `presentation/cart_screen.dart`: durable draft-backed cart, quantity editing, clear, total, login gate.
- `presentation/checkout_screen.dart`: device location, server quote, address/phone/note, COD/card selection, idempotent submission, `X-Expected-Order-Total`, error guidance.
- `presentation/payment_screen.dart`: PayTabs URL, copy action, authoritative payment polling and paid handoff.
- `presentation/order_result_screen.dart`: success summary, clears the cart, tracking link.
- `presentation/orders_screen.dart`: customer order history, payment/status labels, pull-to-refresh and tracking.
- `presentation/order_tracking_screen.dart`: 5-second tracking polling, courier/contact, location, stale marker and order timeline.
- `presentation/ordering_error_text.dart`: localized network/session/conflict/validation messages.
- `app.dart`, `core/router/app_router.dart`: repository provider and routes `/cart`, `/checkout`, `/payment`, `/order-result`, `/orders`, `/orders/track`.
- `chat_screen.dart`: “متابعة الطلب” now opens the cart.
- `profile_screen.dart`: order history opens the live orders page.
- Arabic/English ARB keys for the whole ordering flow.

The cart and checkout default to Arabic RTL and switch to English LTR through the existing locale controller. Money is displayed with three decimals in JOD.

## 6. Commands and results

### Backend

```bash
cd backend
TEST_DATABASE_URL='postgresql+psycopg://…/sofra_test' \
uv run --offline python -m pytest -q
```

Result: **851 passed, 4 skipped** (1 Starlette deprecation warning).

Targeted ordering suite:

```bash
uv run --offline python -m pytest -q \
  tests/test_core_ordering_payments_delivery.py \
  tests/test_orders_integration.py \
  tests/test_paytabs_provider.py \
  tests/test_order_migration.py
```

Result: **55 passed**.

Covered cases include: quote/contact snapshots, idempotent card attempts, cash rejection, card acceptance gate, amount/order mismatch, final paid state, owner-scoped payment polling, signed/unsigned/duplicate callbacks, duplicate assignment, courier active-delivery conflict, cross-store courier, COD paid on delivery, delivery version conflict, courier own-delivery scope, throttled/monotonic locations, tracking privacy and courier registration permission.

### Dashboard

```bash
cd .
npm run lint
npx tsc --noEmit
npm run build
```

Result: lint clean, TypeScript clean, production build succeeds (`/orders` prerendered).

### Flutter

```bash
cd mobile
flutter analyze
flutter test
```

Result: **No issues found**; **163 tests passed**.

New tests:

- `test/cart_checkout_test.dart`: cart load/quantity/clear, server quote, idempotency key, expected total, COD creation, card payment handoff, expired-session handling, English LTR copy.
- `test/orders_flow_test.dart`: order history, network retry, paid payment polling, tracking/courier/notes, cart clearing on result.
- `test/ordering_repository_test.dart`: auth/idempotency/expected-total headers, quote contract, 401, 409 detail, malformed response, empty payment refresh.
- `test/routes_test.dart`: direct navigation to every new route, including invalid-argument fallbacks.

### Dashboard end-to-end

```bash
E2E_DATABASE_URL='postgresql+psycopg://…/sofra_e2e' npm run test:e2e
```

The disposable `sofra_e2e` database is migrated and seeded by `backend/scripts/seed_e2e_environment.py` (idempotent orderable branch/menu/item, customer, courier). Playwright starts the real API on `:8010` and Dashboard on `:3100`.

Latest focused orders run: **4 passed**. The assignment journey accepts, prepares, marks ready, assigns a real seeded courier, opens details/address/note, completes the courier lifecycle through the courier API and verifies the Dashboard shows `Delivered`. Rejection, read-only role visibility and store-scoped courier list are also covered.

Broader browser run: **30 passed** — every browser test except the import-protection re-import test, which shells out to the host Python import CLI. On this machine the host `psycopg` binary extension is blocked by an Application Control policy, so that subprocess cannot open PostgreSQL. The import itself was executed successfully against `sofra_e2e` inside the isolated backend container (`2270` catalog records created, no failures) and the provenance API test passed. On an unblocked host, run the full suite with `npm run test:e2e` (31 tests).

## 7. Journey evidence

Verified locally:

1. A customer can add dishes to a durable cart, edit quantities, clear it and reach checkout.
2. Checkout obtains a server quote, shows server fee/total, rejects submission without location/quote, and sends an idempotency key plus expected total.
3. COD checkout creates an order and clears the cart; card checkout creates an order, creates a linked payment attempt and moves to the payment screen.
4. The Dashboard operator sees the order, accepts it, prepares it, marks it ready and assigns the seeded courier.
5. The courier API moves the delivery through pickup/on-the-way/delivered; the order becomes delivered and COD becomes paid.
6. The customer tracking screen polls order and delivery state and shows courier name/phone, location and timeline.
7. Payment reconciliation and callbacks are covered by backend tests with a fake provider; the app polls authoritative payment state.

Not verified locally:

- PayTabs sandbox/live transaction, real merchant credentials, hosted callback delivery and provider return page on a public URL.
- Physical device/browser handoff to the PayTabs checkout page.
- Real courier GPS, background location and physical delivery confirmation.
- Flutter app against the live local backend on an emulator/device; widget tests use a fake ordering repository.
- The one Playwright import-protection test that runs the import CLI through host Python; this machine blocks its `psycopg` binary, although the import ran successfully in the backend container.
- Production signing, store submission or production deployment.

## 8. Defect register

| ID | Severity | Status | Description | Resolution |
|---|---|---|---|---|
| ORD-01 | High | Fixed | Dashboard order/courier wrappers used a `/partner` prefix while routers are mounted at `/stores/{id}/...`, producing 404s. | Wrappers corrected; Playwright validates live lists. |
| ORD-02 | High | Fixed | Test-only ordering database gate blocked live ordering. | Replaced with live store/branch validation; test gate kept only for assistant tests. |
| ORD-03 | High | Fixed | Migration made `order_events.actor_user_id` NOT NULL, conflicting with system events. | Migration alters to nullable and restores on downgrade. |
| ORD-04 | Medium | Fixed | Playwright details modal had two Close buttons (strict-mode violation). | Scoped to `.modal-foot`. |
| ORD-05 | Medium | Fixed | Re-running the assignment journey left the seeded courier busy, causing 409 in the next run. | The test now releases stale active E2E deliveries before starting, completes the new delivery lifecycle and verifies Delivered. |
| ORD-06 | Medium | Fixed | React lint rejected synchronous state updates in the orders polling effect. | Initial load deferred by a timer tick; interval cleanup retained. |
| ORD-07 | Low | Open | Payment URL cannot be opened directly by the Flutter app; the customer copies it to a browser. | Documented; adding a URL launcher is a follow-up requiring dependency/device verification. |
| ORD-08 | Low | Open | Courier has API coverage but no dedicated Flutter courier app. | Backend/dashboard/tracking complete; courier mobile UI remains out of this closure. |

## 9. Six-capability closure matrix

| Capability | Backend | UI | Authz | Migration | Failure recovery | Tests | Integrated journey | Status |
|---|---|---|---|---|---|---|---|---|
| Cart | Draft persistence reused | Flutter cart with quantity/clear/total | Customer session required for checkout | n/a | Load failure falls back to empty cart; save failures do not crash | Cart widget tests | Cart → checkout route verified in widget tests | **CLOSED (local)** |
| Checkout / order creation | Quote, idempotent create, expected total, live branch checks | Flutter checkout with location/address/payment | Customer own order; server totals | Order columns added | Network/session/conflict messages; same key on retry | Repository + checkout tests; backend integration | Playwright creates real orders; Flutter widget tests | **CLOSED (local)** |
| Dashboard order operations | Store order list/status/cancel/assign | Orders page, tabs, modals, polling | Store permissions enforced | n/a | Error banner, action errors, refresh | Playwright 4 journeys; lint/typecheck/build | Real Dashboard → API → DB in Playwright | **CLOSED (local)** |
| Order lifecycle | State machine, audit, COD/card gates, cancellation | Customer status/timeline; dashboard actions | Customer/store/courier scopes | Event actor fix | Version conflicts and invalid transitions rejected | Backend lifecycle tests | Dashboard + courier API delivery | **CLOSED (local)** |
| PayTabs–order integration | Attempts, query reconciliation, HMAC callbacks | Card checkout + payment polling screen | Own order only; server amount | Payment tables | Duplicate/failed/mismatch handling; unsigned callback rejected | Fake-provider backend tests; Flutter payment tests | No real provider transaction | **PARTIAL** — merchant sandbox/live blocked |
| Courier / delivery / tracking | Couriers, assignment, transitions, location, tracking | Dashboard assignment; customer tracking | Store-scoped courier; courier own deliveries; tracking privacy | Delivery tables | Duplicate assignment, busy courier, version conflict, location throttle | Backend delivery tests; Flutter tracking tests | Seeded courier delivery via API; no physical device/GPS | **PARTIAL** — physical courier/device blocked |

Overall phase: **OPEN** until PayTabs sandbox/live and physical courier/device verification are completed by the owner.

## 10. Safety and environment

- Work was confined to `.worktrees/integration`; no branch, commit, push, merge, reset or stash was performed.
- `sofra_dev` was not migrated, seeded or modified. Only disposable `sofra_test*` and `sofra_e2e` databases were used.
- Docker volumes and existing databases were preserved.
- No production signing keys, real payment credentials, real OTPs, paid services or AI-assistant phase work were introduced.
- No secrets are stored in this report or in client code. The local database URL used in commands contains only the development-only password already committed in project tooling.

## 11. Remaining work / blockers

1. **PayTabs sandbox/live:** requires merchant credentials and a public callback URL. Run one card transaction, verify callback signature, query reconciliation, paid state and refund handling.
2. **Physical courier/device:** verify GPS permissions/background behavior, location freshness, courier app, and delivery confirmation on real devices.
3. **Mobile device journey:** run the Flutter app against the local API on an Android/iOS emulator, including the PayTabs browser handoff and session expiry.
4. **Courier mobile UI:** if courier operations must be first-party mobile, add the courier delivery list and status screens.
5. **Production release:** signing, store artifacts, CI secrets and deployment are outside this local closure.
