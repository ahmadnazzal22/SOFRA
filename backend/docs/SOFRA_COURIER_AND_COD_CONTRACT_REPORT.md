# SOFRA — Courier Offers, Availability and COD Contract Report

Status: **Engineering Complete for the existing contract; Availability and COD
collection remain Operationally Pending owner decisions.** No migration was
applied, no financial logic was added, and no Flutter code was changed.

Date: 2026-11-26
Repository: `C:\dev\SOFRA` (branch `master`, HEAD `2c893c0`)
Related: `docs/SOFRA_NOTIFICATIONS_BACKEND_IMPLEMENTATION_REPORT.md`,
`docs/SOFRA_FLUTTER_FINAL_ENGINEERING_CLOSURE_REPORT.md` (Flutter side).

---

## 1. What the system actually contains (verified, not assumed)

### 1.1 Courier offers

There is **no separate offer broadcast, queue or expiry entity**. The model is
`OrderDelivery` (`app/models/delivery.py`): one row per order, with
`courier_id`, `state ∈ {assigned, picked_up, delivered, cancelled}` and
`accepted_at`. A "new offer" is simply a delivery that is `state='assigned'`
with `accepted_at IS NULL`; an accepted task is `state='assigned'` with
`accepted_at IS NOT NULL`; an in-progress task is `state='picked_up'`.

Consequences:

* There is no multi-courier race for one offer, because the store assigns a
  specific courier (`POST /orders/{id}/courier-assignment`). The race that
  *does* exist — two staff assigning different couriers, or a reassignment
  while the courier is accepting — is handled with `SELECT ... FOR UPDATE` on
  `order_deliveries` and `orders` (see §4).
* There is no offer expiry timestamp. An assignment stays valid until it is
  accepted, picked up, delivered, cancelled or reassigned. Inventing an expiry
  would change business behaviour without an owner decision, so none was added.
* There is no reject/decline endpoint. A courier who cannot take a task has no
  self-service decline in the current model; the store reassigns before pickup
  (`assign_courier` refuses reassignment once `state='picked_up'`). This is
  documented as a gap, not silently papered over (§7).

### 1.2 Courier availability

There is **no availability flag, schedule or presence table**. Eligibility is
derived from two existing facts:

* `users.status == 'active'` and `users.phone_verified_at IS NOT NULL`
  (enforced by `get_current_user`);
* `users.global_role.key == 'courier'`.

`assign_courier` rejects any candidate that is not an active courier with
`422 "The selected user is not an active courier."`. That is the whole
availability gate today. A separate on/off toggle would introduce a new
concept and a new migration with no consumer in the Flutter client, so none
was added; the decision is recorded in §7.

### 1.3 COD

There is **no `payment_method` column and no COD collection/settlement flow**.
`orders.payment_status ∈ {unpaid, pending, paid, failed, refunded}` and every
order starts `'unpaid'`. The amount a courier must collect is already exposed
as authoritative fields on the delivery response: `total`, `currency`,
`item_count`, `delivery_address` (see `DeliveryTrackingResponse` and
`_tracking_payload`). No arithmetic is performed in Freebuff; the value comes
from `orders.total`, which OpenCode owns.

---

## 2. Final courier contract

Base path: `/orders/{order_id}/delivery/...` and `/courier/deliveries`.
All endpoints require `Authorization: Bearer <access token>` and (except where
noted) `SOFRA_DELIVERY_TRACKING != disabled` (test mode needs the disposable
test database; live mode rejects test orders).

### 2.1 List a courier's assignments (the "offers" + active tasks)

`GET /courier/deliveries?limit=20` → `200 list[DeliveryTrackingResponse]`

* Returns only deliveries where `courier_id == caller.id` and
  `state IN ('assigned', 'picked_up')`.
* In `live` mode, test orders are excluded.
* `403` if the caller is not a courier (or admin).
* Flutter derives `isOffer = state=='assigned' && accepted_at==null` and
  `isActive = (state=='assigned' && accepted_at!=null) || state=='picked_up'`.
  No client change required.

### 2.2 Accept an assignment (acknowledge an offer)

`POST /orders/{order_id}/delivery/accept` → `200 DeliveryTrackingResponse`

| Case | HTTP |
| --- | --- |
| Caller is the assigned courier, task `assigned`, not already accepted | `200`, sets `accepted_at`/`accepted_by_user_id` |
| Retried by the same courier | `200`, returns recorded state unchanged (idempotent) |
| Task already accepted by someone else | `409 "This delivery has already been accepted."` |
| Task not `assigned` (picked up / delivered / cancelled) | `409 "Only a delivery awaiting pickup can be accepted."` |
| Caller is not the assigned courier | `403` |
| Pending cancellation request on the order | `409` |
| Courier rate limit exceeded | `429` with `Retry-After` |
| No delivery row | `404 "No courier is assigned."` |

### 2.3 Pickup

`POST /orders/{order_id}/delivery/pickup` → `200 DeliveryTrackingResponse`

* Only the assigned courier, only while `state='assigned'`.
* Transitions the order to `out_for_delivery`, sets `state='picked_up'`,
  `picked_up_at`, notifies the customer.
* `409` if not awaiting pickup, or a cancellation request is pending.
* `403` for anyone else.

### 2.4 Complete

`POST /orders/{order_id}/delivery/complete` body `{"reason": str|null}` →
`200 DeliveryTrackingResponse`

* Only the assigned courier, only while `state='picked_up'`.
* Transitions the order to `delivered`, sets `delivered_at`, awards loyalty
  exactly once (idempotent retry returns the recorded state without a second
  event or a second loyalty award).
* `409` if not picked up yet, or a cancellation request is pending.
* `403` for anyone else.

### 2.5 Location reporting

`POST /orders/{order_id}/delivery/location` body
`{latitude, longitude, accuracy_m?, recorded_at?}` → `200`

Existing guards (unchanged): assigned-courier only, active state only, monotonic
timestamps, future/age limits, per-delivery and per-courier budgets, `429` with
`Retry-After`. See `app/services/delivery_tracking.py`.

### 2.6 Tracking read

`GET /orders/{order_id}/delivery?history=20` → `200` for the courier, the
customer, an admin or store staff with `orders.read`; `404` otherwise (existence
hidden).

### 2.7 Staff assignment (unchanged)

`POST /orders/{order_id}/courier-assignment` body `{"courier_id": uuid}` →
`201`, requires `orders.manage`. Validates the courier is active with the
courier role (`422` otherwise), refuses cancelled/delivered/picked-up
reassignment (`409`), clears `accepted_at` on reassignment.

---

## 3. COD contract (documentation only — no new money logic)

### 3.1 What the courier client already receives

`DeliveryTrackingResponse` contains, from the authoritative order row:

* `total` (Decimal, 3 decimal places for JOD),
* `currency`,
* `item_count`,
* `delivery_address`,
* `delivery_latitude` / `delivery_longitude`.

These are the only values the courier app may display as "amount to collect".
**No new amount may be computed in Freebuff.**

### 3.2 What is supported today

* The order's `payment_status` starts `'unpaid'` and is visible on
  `OrderResponse`.
* Completing a delivery transitions the order to `delivered` and awards loyalty
  once. It does **not** change `payment_status` and does **not** record a cash
  collection.
* Cancellation reverses benefits and keeps the order consistent.

### 3.3 What is deliberately not implemented

The following require an owner decision and are **not** in this change:

* A "cash collected / not collected" confirmation endpoint.
* Any write to `payment_status` as a result of delivery completion.
* Settlement, reconciliation, refund or chargeback logic for COD.
* A `payment_method` field distinguishing COD from card/online.

Reason: the money ownership split (OpenCode owns the final amount and discounts;
Freebuff owns execution/settlement/refunds) means the collection confirmation
and settlement state machine must be designed by the owner. Implementing them
here would invent financial policy, which is explicitly forbidden. The
contract above records the data already available and the exact gap.

### 3.4 JOD precision

All monetary fields are `Decimal` with 3 decimal places, matching the existing
order/finance contract. No rounding or conversion is performed in the delivery
layer.

---

## 4. Concurrency, idempotency and safety (verified in code)

| Guarantee | Mechanism |
| --- | --- |
| Assignment + acceptance cannot both own a task | `SELECT ... FOR UPDATE` on `order_deliveries` and `orders`; `accepted_at` cleared on reassignment |
| Idempotent accept | returns recorded state when `accepted_by_user_id == caller` |
| Idempotent complete | returns recorded state without a second event or loyalty award |
| Idempotent cancellation | `cancel_delivery_for_order` (see delivery tests) |
| Replayed/older GPS fix | rejected (`409`), trail stays monotonic |
| Per-delivery ping cap | `MAX_PINGS_PER_DELIVERY = 5000` |
| Per-courier rate limit | `COURIER_PING_LIMIT = 30 / COURIER_PING_WINDOW = 1 min`, `429` + `Retry-After` |
| Test/live separation | `_require_tracking_mode`, `_live_rejects_test_order`, test DB guard |
| No cross-user reads | `get_delivery` hides existence (`404`) for unrelated users |

---

## 5. Permissions matrix

| Endpoint | customer | courier (assigned) | courier (other) | store staff (orders.manage/read) | admin |
| --- | --- | --- | --- | --- | --- |
| `GET /courier/deliveries` | 403 | 200 (own) | 200 (own, empty) | 403 | 403 |
| `POST .../accept` | 403 | 200/409 | 403 | 403 | 403* |
| `POST .../pickup` | 403 | 200/409 | 403 | 403 | 403* |
| `POST .../complete` | 403 | 200/409 | 403 | 403 | 403* |
| `POST .../location` | 403 | 200/409/429 | 403 | 403 | 403* |
| `GET .../delivery` | 200 (own order) | 200 (assigned) | 404 | 200 (orders.read) | 200 |
| `POST .../courier-assignment` | 403 | 403 | 403 | 201/409 | 201/409 |

\* Admin is intentionally **not** allowed to accept/pick up/complete on a
courier's behalf today (`_require_assigned_courier` rejects unless the caller is
the assigned courier; admin only bypasses ownership for reads). This is the
existing, tested behaviour and was not changed.

---

## 6. Migrations

**None created and none applied.** Availability and COD collection would require
new tables/columns, but both are blocked on owner decisions (§7), and creating
them now would be schema for unapproved behaviour. The notification migration
(`j20261126inbox`) from the previous task is untouched.

---

## 7. Gaps and owner decisions (explicitly pending)

1. **Offer rejection / decline.** Not supported. Adding it needs a decision on
   whether a declined assignment unassigns the courier, notifies the store, or
   re-queues the order, and what happens to an already-picked-up task.
2. **Offer expiry.** Not supported. Needs an owner-defined TTL and the
   reassignment policy when it lapses.
3. **Courier availability toggle.** Not supported. Today availability is
   `users.status='active'` + the courier role. A real on/off flag needs a
   product decision on whether an unavailable courier keeps in-flight tasks.
4. **COD collection confirmation and settlement.** Not implemented (§3.3).
   Needs owner approval of the state machine and the Freebuff/OpenCode split.
5. **Production tracking.** Still gated behind `SOFRA_DELIVERY_TRACKING=live`
   plus a migration lifting the test-order constraint; unchanged.

---

## 8. Tests and results

| Command | Result |
| --- | --- |
| `pytest tests/test_delivery_tracking.py` | passed (part of the full suite) |
| `pytest tests/test_client_contracts.py` | passed |
| `pytest tests/test_order_lifecycle_e2e.py` | passed in the full run |
| `pytest -q -p no:cacheprovider` | **1084 passed, 4 skipped, 0 failed** (9 min 25 s) |
| `ruff check app tests` | 1 pre-existing error in `app/services/finance/webhooks.py:104` (E501); not touched |

No new tests were added for this task: the existing `test_delivery_tracking.py`
and `test_client_contracts.py` already cover accept idempotency, completion
idempotency, cancellation idempotency, ownership hiding, location monotonicity,
rate limits and the Flutter field contract. Adding duplicate assertions would
not increase coverage; the report records the exact guarantees above instead.

---

## 9. Files

Modified: none (this task added no code; it closed the contract on paper and
verified the existing implementation).

Added: `backend/docs/SOFRA_COURIER_AND_COD_CONTRACT_REPORT.md`.

Untouched: Flutter, notifications contract/migration, payment/finance, loyalty,
promotions, delivery pricing, `sofra_dev`, Docker, secrets.

---

## 10. Flutter compatibility

No change required. `CourierRepository` already calls only endpoints that exist
(`/courier/deliveries`, `/orders/{id}/delivery/{accept,pickup,complete}`,
`/orders/{id}/delivery/location`), and `CourierDelivery.fromJson` reads fields
the backend returns (`total`, `currency`, `item_count`, `delivery_address`,
`accepted_at`, `picked_up_at`, location, …). The "offers" are derived
client-side from `state`/`accepted_at`, which matches the backend model
exactly.

## 11. Closure level

* **Engineering Complete** for the existing courier delivery contract (assign →
  accept → pickup → track → complete), including concurrency and idempotency
  guarantees listed in §4 and the permissions matrix in §5.
* **Integration Ready** for the Flutter client as shipped (no client change).
* **Operationally Activated** only for test mode (`SOFRA_DELIVERY_TRACKING=test`
  / `auto` in the test environment). Production tracking remains disabled by
  default and requires an owner decision.
* **Production Ready** for COD: **not claimed**. COD collection/settlement is
  explicitly pending owner approval (§3.3, §7.4).
