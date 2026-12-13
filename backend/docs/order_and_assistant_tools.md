# Test order lifecycle and assistant tools

## Status and safety boundary

The order API, order snapshots, timeline events, and internal tool registry are
implemented in code. The required tables are defined in
`migrations/versions/d20261115_order_lifecycle.py`. Check the live
`sofra_test` Alembic revisions before relying on database-backed order
operations; this document does not assert the current database revision.
Applying the migration requires separate explicit approval and must target
`sofra_test` only.

Order services reject any database other than `sofra_test`. They also reject
branches that are not tagged test fixtures, not accepting test orders, or
missing test-only location and fee metadata. Delivery quotes and orders are
marked `test_fixture`/test-only; they are not real delivery offers. Orders
remain `unpaid`; there is no payment provider or charge operation. The API
router rejects requests unless `SOFRA_ENVIRONMENT=test` before authentication
or database dependencies execute; test database setup independently validates
that `TEST_DATABASE_URL` names `sofra_test`.

## Order endpoints

All endpoints require the existing authenticated-user dependency. Creating an
order requires a customer account; store reads and transitions require the
existing store permission mechanism.

- `POST /orders` creates an order from a branch and item IDs/quantities. The
  server fetches prices and availability, validates the test delivery radius,
  calculates totals, snapshots item names/descriptions/prices and the delivery
  address/location, and requires an `Idempotency-Key` header. The current
  test-fixture delivery fee is JOD, so the service rejects a mixed-currency
  order. The customer client sends the server-quoted total in
  `X-Expected-Order-Total`; the service returns `409` without creating an order
  if a current price or fee no longer matches that quote.
- `POST /orders/quote` validates the same branch, item availability, prices,
  currency and test delivery range as order creation, and returns a server
  calculation without persisting an order. Quotes are not payment intents and
  do not reserve prices or inventory.
- `GET /orders` and `GET /orders/{order_id}` expose only the customer's own
  orders, except that a store member may read an order for a store where their
  role grants `orders.manage`.
- `GET /stores/{store_id}/orders` requires `orders.read` for that exact store.
- `PATCH /orders/{order_id}/status` permits only the approved sequence:
  `pending → accepted → preparing → ready → out_for_delivery → delivered`;
  a store may reject only while `pending`.
- `POST /orders/{order_id}/cancel` lets a customer cancel while `pending`, or
  request cancellation after acceptance.
- `POST /orders/{order_id}/store-cancellation-request` and
  `POST /orders/{order_id}/cancellation-decision` implement store cancellation
  requests and decisions. Transitions and cancellation actions are recorded as
  order events.

There is no persistent cart API; the web cart remains client-side. It is
submitted only as a validated item list and the server owns all quote and order
calculations.

## Internal assistant tool contract

`GET /assistant/tools` returns the registered tool descriptions and input/output
JSON schemas. `POST /assistant/tools/execute` requires authentication, accepts
only a registered tool name, validates arguments, and validates structured
results:

- `search_catalog` searches the actual catalog and branch-level price and
  availability through the existing catalog API query.
- `search_restaurants` lists actual publicly visible branches.
- `check_delivery` uses the test-only PostGIS quote and is unavailable outside
  `sofra_test`.
- `create_order` delegates to the same validated, idempotent order service.
- `track_order` enforces customer ownership or store authorization.

`POST /assistant/chat` is the provider-neutral tool-calling entry point. A
provider adapter must be explicitly installed on
`app.state.assistant_model_adapter`; without it the endpoint returns `503`. No
provider is selected or configured by default. The model may invoke catalog,
restaurant, test delivery and authorized order-tracking tools, but **cannot
create an order**. The customer must review a server quote and explicitly
confirm through `POST /orders`. Provider selection, credentials, data-sharing
policy and live end-to-end verification remain external prerequisites.

The Next.js customer cart now signs in through the existing HttpOnly session
cookie routes, obtains a server quote, confirms an idempotent test order, lists
the signed-in customer's orders and timeline, and submits cancellation
requests. It enables order creation only for catalog rows explicitly tagged as
test data. This does not make synthetic branches or delivery fees suitable for
real customer orders.
