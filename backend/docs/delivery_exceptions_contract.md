# Delivery exceptions, idempotency and courier transition contract

Status: implemented for SOFRA Driver closure (owner decisions A1–A7).
Applies to the Flutter driver client (`mobile/lib/features/courier/**`) and the
backend delivery surface.

Nothing in this document creates a financial movement. No courier action
described here changes `payment_status`, COD, the wallet, loyalty points or the
customer's totals.

---

## 1. Order and delivery state machine

`orders.status` (authoritative) and `order_deliveries.state` (courier stage) move
together in the same transaction.

```
pending ──accept──▶ accepted ──▶ preparing ──▶ ready ──assign──▶ (assigned)
   │                                                             │
   └─reject──▶ rejected                                          │ courier accepts
                                                                 ▼
                                                            picked_up  (order: out_for_delivery)
                                                                 │
                                            ┌────────────────────┼────────────────────┐
                                            ▼                                         ▼
                                        delivered                              delivery_failed
                                     (trip finished)                     (administrative review)
                                                                                      │
                                                                    review: reopened ─┘──▶ out_for_delivery
                                                                    review: upheld      (terminal)
```

Rules:

* `delivery_failed` is **not** `delivered` and **not** `cancelled`. The order is
  not marked delivered, is not cancelled automatically, and no refund, COD or
  loyalty movement happens.
* A failed delivery is final for the courier. `POST /orders/{id}/status` (store
  status endpoint) cannot leave `delivery_failed`; reopening is a separate
  administrative decision with its own endpoint and audit trail.
* `complete` on a `delivery_failed` delivery is refused with `409`
  (`delivery_not_failed` is not sent there; the refusal is the failed state).
* A courier `pickup` needs `state == assigned`; `complete` needs
  `state == picked_up`; `delivery_failed` needs `state == picked_up`.
* A pending customer cancellation request blocks `pickup`, `complete` and
  `delivery_failed` (unchanged rule).

Event types added to `order_events`: `delivery_failed`,
`delivery_failure_reviewed`, `delivery_location_exception`,
`delivery_gps_exception_requested`, `delivery_gps_exception_decided`.

## 2. Endpoints

All endpoints are gated by the delivery-tracking mode. With
`SOFRA_DELIVERY_TRACKING` unset outside the test environment the whole surface
answers `503`.

| Method | Path | Actor | Body | Idempotency-Key |
|---|---|---|---|---|
| POST | `/orders/{id}/delivery/accept` | assigned courier | — | not used |
| POST | `/orders/{id}/delivery/pickup` | assigned courier | — | optional |
| POST | `/orders/{id}/delivery/location` | assigned courier | `latitude, longitude, accuracy_m?, recorded_at?` | not used |
| POST | `/orders/{id}/delivery/complete` | assigned courier | `reason?, location_exception_id?` | optional |
| POST | `/orders/{id}/delivery/failed` | assigned courier | `reason, note?, location_exception_id?` | optional |
| POST | `/orders/{id}/delivery/location-exception` | assigned courier | `reason, note?` | **required** |
| POST | `/orders/{id}/delivery/gps-exception` | assigned courier | `reason` | optional |
| GET | `/courier/deliveries` | courier | — | — |
| GET | `/orders/{id}/delivery` | courier / customer / store / admin | — | — |
| POST | `/orders/{id}/delivery/failed/review` | admin | `decision: upheld\|reopened, reason` | — |
| GET | `/delivery/failures?status=` | admin | — | — |
| GET | `/delivery/location-exceptions` | admin | — | — |
| GET | `/delivery/gps-exceptions?status=` | admin | — | — |
| POST | `/delivery/gps-exceptions/{id}/decision` | **designated** admin | `decision: approved\|rejected, note?` | — |
| POST | `/admin/delivery-gps-exception-authorizations` | admin | `user_id, reason` | — |
| DELETE | `/admin/delivery-gps-exception-authorizations/{user_id}` | admin | — | — |

Ownership is checked before any replay is answered, on every operation.

## 3. Error codes

Conflicts carry a stable `X-Sofra-Reason` header. Messages stay Arabic on the
client; the server detail is English and is never rendered.

| Status | `X-Sofra-Reason` | Meaning |
|---|---|---|
| 409 | `idempotency_key_reused` | the key was already used with a different payload |
| 422 | `idempotency_key_invalid` | key malformed (8–128 of `A-Za-z0-9._:-`) or missing where required |
| 409 | `delivery_already_failed` | a failure exists with a different reason |
| 409 | `delivery_not_picked_up` | failure reported before pickup |
| 409 | `delivery_not_active` | exception requested for a closed delivery |
| 409 | `delivery_not_failed` | review on a delivery that is not failed |
| 409 | `delivery_failure_already_reviewed` | a different decision already exists |
| 422 | `delivery_failure_reason_invalid` | reason outside the approved five |
| 422 | `delivery_failure_note_required` | `reason = other` without a note |
| 422 | `location_exception_reason_required` | empty reason |
| 422 | `gps_exception_reason_required` | empty reason |
| 422 | `gps_exception_note_required` | rejection without a note |
| 429 | — | location budget exhausted, `Retry-After` sent |
| 403 | — | not the assigned courier, or not an authorized administrator |
| 404 | — | unknown order, delivery, or exception not owned by the caller |
| 503 | — | delivery tracking disabled |

## 4. Idempotency (A2)

* Header: `Idempotency-Key: <8..128 of A-Za-z0-9._:->`.
* Stored per `(courier_id, operation, key)` in `delivery_idempotency_keys`, with
  the request fingerprint, the resulting order status and delivery state.
* Same key + same payload → the recorded transition is answered, no second
  event, `idempotent_replay: true` in the response.
* Same key + different payload → `409 idempotency_key_reused`.
* Different key → the state machine still decides; an invalid transition stays a
  `409`.
* Concurrency: a transaction-scoped advisory lock serialises the same key and a
  unique constraint makes a lost race impossible to double-apply. Verified with
  two real connections (`tests/test_delivery_idempotency.py`).
* The header is optional on pickup/complete/delivery-failed so existing clients
  keep working; it is required on the new out-of-address record.

The client keeps one key per attempt and reuses it on retry
(`CourierViewModel._keyFor`), so a timed-out `complete` that actually succeeded
is answered instead of repeated.

## 5. Delivery failure (A1)

Approved reasons: `customer_unreachable`, `customer_refused`, `wrong_address`,
`access_issue`, `other`. `other` requires a note (also enforced by a database
check constraint).

Recording a failure writes: the order status, the delivery state, one
`delivery_failures` row (reason, note, courier, time, status
`pending_review`), one `order_events` row and one audit entry. The card stays
visible in the courier client with the recorded reason and the review state
until the list is refreshed.

Administrative review (`delivery_failure_reviews`, one immutable row per
failure):

* `upheld` — the failure stands; the order stays `delivery_failed`.
* `reopened` — the order returns to `out_for_delivery` and the delivery to
  `picked_up` so the trip can be retried; the failure row is preserved and an
  event records the decision.
* A second, different decision is `409`; the same decision is a replay.

No review decision moves money, cancels the order or touches loyalty.

## 6. Out-of-address hand-over (A6)

* The hand-over is never blocked on GPS alone.
* `proximity` is computed by the **server** from the last accepted courier fix
  and the customer's address, and is returned with every tracking payload:
  `{state: within|outside|unknown, distance_m, tolerance_m}`.
* `state = unknown` whenever the operator has not configured
  `SOFRA_DELIVERY_ADDRESS_TOLERANCE_M` (unset by default) or one of the two
  points is missing. No radius is invented: an unapproved tolerance is reported
  as unknown, never as inside.
* `POST .../location-exception` records the courier's reason, the server-measured
  distance, the proximity verdict at the time and the fix snapshot. The client
  never sends a distance.
* The client shows a clear warning for `outside`, asks for a reason and records
  it before completing; for `unknown` it says the position cannot be confirmed
  and still allows the hand-over.
* Exceptions are visible to administration (`GET /delivery/location-exceptions`)
  and are linked to the completion when one is provided
  (`complete {location_exception_id}`), including in the event trail.

## 7. GPS exception (A7)

* A device that cannot produce a valid stationary reading cannot unlock
  `pickup`/`complete` by itself.
* The courier may *request* relief: `POST .../delivery/gps-exception {reason}`.
  One live (pending or approved) request per order; a rejected one may be
  followed by a new request.
* Only an administrator listed in `delivery_gps_exception_authorizations` may
  decide (`approved`/`rejected`; rejection requires a note). No row is seeded by
  migration, an administrator cannot designate themselves, and a fresh
  deployment therefore cannot approve a single exception.
* An approval is a **permission**, not evidence: it stores no coordinate, adds
  no ping, and the UI says so explicitly.
* Every request and decision writes an event and an audit row (actor, reason,
  time, order).

## 8. Offer expiry (A3)

`courier_offers.expires_at` stays `NULL`. No countdown is displayed, no offer is
refused for expiring, and no TTL is enforced client-side or server-side. The
column exists only so a future owner-approved TTL does not need a rewrite.

## 9. Courier statistics (A4)

The driver client shows only values the API returns: totals, item counts, the
server's remaining distance and its ETA basis. There is no "today's deliveries",
earnings, success-rate or rating figure, because no API provides one. Any future
statistic must come from a documented API, not from client arithmetic.

## 10. Running and testing

```bash
# backend (disposable PostgreSQL 18 cluster, database literally named sofra_test)
cd backend
./.venv/Scripts/python.exe -m pytest tests/test_delivery_exceptions.py \
    tests/test_delivery_idempotency.py -q
# migration + contract regressions
./.venv/Scripts/python.exe -m pytest tests/test_delivery_tracking.py \
    tests/test_courier_contracts.py tests/test_courier_migration.py \
    tests/test_phase1_integration.py -q

# mobile
cd mobile
flutter analyze
flutter test
flutter test test/screenshots_test.dart   # writes mobile/screenshots/*.png
```

The suite never touches `sofra_dev` or a production database: `conftest.py`
replaces `TEST_DATABASE_URL` with a throwaway cluster on a random loopback port.

## 11. Known limitations

* The stop gate is a **client** control. The server never accepts a client speed,
  so it cannot prove a stop; it enforces ownership, state, reasons,
  idempotency and the administrative exception instead.
* Real-device GPS behaviour (backgrounding, OEM battery savers, accuracy on
  different Android vendors) is not covered by unit or widget tests.
* `delivery_failed` has no customer-facing notification template; the customer
  sees the status only where the order status is displayed.
* Reopening a failed delivery reuses the same courier assignment and the same
  delivery row; reassignment still requires the store endpoint before pickup.

## 12. Production readiness

See `backend/docs/SOFRA_DRIVER_PRODUCTION_READINESS.md`. Live tracking stays
disabled until every condition there is met and the owner approves it.
