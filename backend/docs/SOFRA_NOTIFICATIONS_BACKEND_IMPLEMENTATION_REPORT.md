# SOFRA — Customer Notifications Backend (Contract & Implementation)

Status: **IMPLEMENTED, NOT ACTIVATED**. Code, migration *file*, tests and this
report are in the worktree as uncommitted changes. No migration has been applied
to any database, no external channel is involved, and the Flutter app was not
modified.

Date: 2026-11-26
Repository: `C:\dev\SOFRA` (branch `master`, HEAD `2c893c0`)
Reference: `SOFRA-flutter-app/docs/SOFRA_FLUTTER_FINAL_ENGINEERING_CLOSURE_REPORT.md`
(where `/notifications` was a recorded Blocker: the endpoint did not exist).

---

## 1. What was checked before changing anything

| Area | Finding |
| --- | --- |
| Auth | `get_current_user` (`app/api/deps.py`): Bearer access token, `sid` must match a live `refresh_sessions` row, user active + phone verified, admin MFA enforced. No role gate needed for a per-user inbox. |
| Permissions | `app/services/authorization.py` (`require_admin`, `require_store_permission`, `require_customer`). Notification ownership is *identity*, not a store permission, so the inbox uses the authenticated principal only. |
| Orders | `app/models/orders.py`, `app/services/orders.py`: statuses `pending → accepted → preparing → ready → out_for_delivery → delivered` plus `rejected` / `cancelled`; every transition writes `order_events`. |
| Existing notification system | `app/models/notifications.py` (`notification_outbox`, channels `whatsapp`/`push`) + `app/services/notification_outbox.py` (transactional outbox, dedupe key, `FOR UPDATE SKIP LOCKED` worker) + `app/services/whatsapp_notifications.py` (`schedule_order_event`). **This is a delivery-attempt queue, not a user inbox**, and was left untouched. |
| Audit | `auth_audit_logs` is append-only and unrelated to notifications; no audit row is written per inbox read. |
| Data model | Users (`users.id`), orders (`orders.customer_id`), no existing inbox table. |
| Alembic | Single head `i20261126whook`; migrations are additive and guarded (see `tests/test_migration_sql_safety.py`). |
| Test harness | `tests/conftest.py` provisions a throwaway PostgreSQL 18 cluster per session and runs the migration chain there; `sofra_dev` and any shared instance are never contacted. |
| Flutter contract (read-only) | `lib/features/notifications/data/notifications_repository.dart` calls `GET /notifications` (optional `unread_only=true`), `POST /notifications/{id}/read`, `POST /notifications/read-all`; `models/notification_models.dart` reads `items[]`, `unread` and item fields `id`, `kind`, `title`, `body`, `entity_type`, `entity_id`, `read_at`, `created_at`. |

---

## 2. Final contract

Base path: `/notifications`. All endpoints require `Authorization: Bearer <access token>`
and are scoped to that token's user. There is **no** user/recipient parameter
anywhere in the API.

### 2.1 List the inbox

`GET /notifications?limit=20&offset=0&unread_only=false`

| Query | Type | Default | Notes |
| --- | --- | --- | --- |
| `limit` | int 1–100 | 20 | page size |
| `offset` | int ≥ 0, ≤ 10000 | 0 | page start |
| `unread_only` | bool | false | filter to `read_at IS NULL` |

```json
{
  "items": [
    {
      "id": "8f0f0d7c-6d1a-4b0f-9a1e-2f2b6f0a9c11",
      "kind": "order.out_for_delivery",
      "title": "طلبك في الطريق",
      "body": "المندوب في طريقه إليك بالطلب رقم #8F0F0D7C.",
      "entity_type": "order",
      "entity_id": "8f0f0d7c-6d1a-4b0f-9a1e-2f2b6f0a9c11",
      "read_at": null,
      "created_at": "2026-11-26T02:39:00.525235Z"
    }
  ],
  "unread": 3,
  "total": 12,
  "limit": 20,
  "offset": 0
}
```

* Order: `created_at DESC, id DESC` — stable across equal timestamps.
* `unread` is always the **whole inbox** count, even when `unread_only=true`
  (so the badge does not drop when the client filters).
* `total` is the count of the filtered set.
* `limit` / `offset` / `total` are additive; the Flutter client ignores them.

### 2.2 Unread badge

`GET /notifications/unread-count` → `{"unread": 3}`

### 2.3 Mark one notification read

`POST /notifications/{notification_id}/read` → `200` with the item JSON above
(`read_at` set). Idempotent: a second call returns the original `read_at`.
A notification that does not exist **or belongs to another user** → `404`
`{"detail": "Notification not found."}` (never `403`, so ids cannot be probed).

### 2.4 Mark everything read

`POST /notifications/read-all` → `{"unread": 0, "marked": 2}`

`marked` is the number of rows changed (0 on a repeat call), `unread` is the
recomputed inbox count.

### 2.5 Error surface

| Case | Response |
| --- | --- |
| Missing/invalid/expired token | `401` (existing `get_current_user` behaviour) |
| Foreign or unknown notification id | `404` |
| `limit`/`offset` out of range | `422` (existing validation handler shape) |

### 2.6 Flutter compatibility

The paths, field names and the `{items, unread}` envelope match
`NotificationsRepository` exactly — **no Flutter change is required**. The only
new client-visible behaviour is that the screen now has real data instead of the
"unavailable" state.

---

## 3. Security and ownership decisions

1. **Recipient is derived, never supplied.** `record_notification` is called
   only by server-side lifecycle services with `order.customer_id`; no route
   accepts a user id, phone or recipient.
2. **Reads and writes are owner-scoped.** Every statement in
   `app/services/customer_notifications.py` filters on `user_id`; `mark_read`
   resolves a foreign id to `404`.
3. **No sensitive content.** Notification text carries a short order reference
   (`#` + first 8 hex of the UUID) and a fixed sentence. Phone numbers,
   addresses, totals, payment data and free-text cancellation reasons are never
   copied into `title`/`body`.
4. **Trusted event source.** Only the server-side order/delivery lifecycle
   produces inbox rows. Client input cannot create a notification.
5. **Idempotency.** `UNIQUE (user_id, dedupe_key)` + `ON CONFLICT DO NOTHING`.
   Keys are the same ones the WhatsApp producer already uses:
   `order-created:{id}`, `order-status:{id}:{status}`,
   `order-cancelled:{id}`. Two status paths (store staff and courier) therefore
   yield one row.
6. **Retry-safe failure.** The insert runs inside the business transaction and
   is only flushed, never committed, by the service. If it fails, the business
   change rolls back with it; the client's retry re-enters the producer with the
   same key and writes exactly one row. There is no second queue to fall out of
   sync and no notification describing an uncommitted change.
7. **Inbox is not the outbox.** Nothing reads `notification_outbox` to build the
   inbox, and no inbox row triggers WhatsApp/SMS/push. Channels can be disabled
   while the inbox still works.
8. **Existing SOFRA auth.** No new token, permission or role model was added.

---

## 4. Storage and migration (not applied)

New table `customer_notifications`:

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid PK | stable notification id |
| `user_id` | uuid → `users.id` `ON DELETE CASCADE` | recipient/owner |
| `kind` | varchar(48) | `order.created`, `order.accepted`, `order.rejected`, `order.preparing`, `order.ready`, `order.out_for_delivery`, `order.delivered`, `order.cancelled`, `order.status`, `delivery.status` |
| `title` | varchar(200) | Arabic, human readable |
| `body` | text null | Arabic sentence + short order reference |
| `entity_type` | varchar(32) null | `'order'` only (DB check) |
| `entity_id` | uuid null | must be set together with `entity_type` (DB check) |
| `dedupe_key` | varchar(200) null | unique per user |
| `read_at` | timestamptz null | unread ⇔ `NULL` |
| `created_at` | timestamptz not null, `now()` | sort key |

Constraints/indexes: `uq_customer_notifications_dedupe (user_id, dedupe_key)`,
`ck_customer_notifications_entity_type`, `ck_customer_notifications_entity_pair`,
`ix_customer_notifications_inbox (user_id, created_at)`,
`ix_customer_notifications_unread (user_id, read_at)`.

Migration file: `backend/migrations/versions/j20261126_customer_notifications.py`
(`revision = "j20261126inbox"`, `down_revision = "i20261126whook"`).

* Additive only: one `create_table` + two `create_index`. No data seeded, no
  existing table/column touched, no DDL against `sofra_dev`.
* `downgrade()` refuses to run while the table has rows
  (`_assert_downgrade_safe`), matching the finance/webhook rollback guards.
* **It has not been applied anywhere.** Applying it is a separate approval (see
  §7).

---

## 5. Producer integration points

These are the only files outside the notification module that were touched, and
each change is a single additional call beside the existing WhatsApp enqueue.
Lifecycle logic, payment, loyalty, discounts and delivery pricing were not
modified.

| Location | Event | Dedupe key |
| --- | --- | --- |
| `services/orders.py` — `create_order` | `order_created` | `order-created:{order.id}` |
| `services/orders.py` — store status transition | `order_status_update` (+ status) | `order-status:{order.id}:{status}` |
| `services/orders.py` — customer cancellation | `order_cancelled` | `order-cancelled:{order.id}` |
| `services/orders.py` — approved cancellation request | `order_cancelled` | `order-cancelled:{order.id}` |
| `services/delivery_tracking.py` — `_notify_customer` | `delivery_update` / status | `order-status:{order.id}:{status}` |

---

## 6. Files

New:

* `app/models/notifications.py` — added `CustomerNotification` (existing
  `NotificationOutbox` unchanged).
* `app/schemas/notifications.py`
* `app/services/customer_notifications.py`
* `app/api/routes/notifications.py`
* `migrations/versions/j20261126_customer_notifications.py`
* `tests/test_customer_notifications.py`
* `docs/SOFRA_NOTIFICATIONS_BACKEND_IMPLEMENTATION_REPORT.md` (this file)

Modified:

* `app/main.py` — mount the router.
* `app/models/__init__.py` — register the model for Alembic/imports.
* `app/services/orders.py`, `app/services/delivery_tracking.py` — producer calls
  (imports + 5 calls, no logic change).

Untouched: Flutter, admin dashboard, payment/finance, loyalty, promotions,
delivery pricing, `sofra_dev`, Docker, outbox workers.

One detail worth knowing: timestamps are serialized **always in UTC** by an
explicit `field_serializer`. Without it the same row came back as `...Z` when
freshly written and `+03:00` when reloaded from the database (the test suite
caught this), which is a needless ambiguity for the client.

---

## 7. Tests

### 7.1 New suite — `tests/test_customer_notifications.py` (13 tests, all pass)

| Test | What it proves |
| --- | --- |
| `test_inbox_is_owner_scoped` | two users see disjoint inboxes; counts are per-owner |
| `test_pagination_is_newest_first_and_stable` | `created_at DESC, id DESC`, `limit`/`offset`, whole-inbox `total` |
| `test_pagination_bounds_are_validated` | `limit` 0/101 and negative `offset` → 422 |
| `test_unread_count_and_unread_only_filter` | badge count, `unread_only`, badge stays whole-inbox |
| `test_mark_read_is_idempotent_and_persists` | `read_at` set once, repeat returns same value, persists in list |
| `test_mark_all_read_only_touches_the_caller` | `marked`, idempotent second call, other user untouched |
| `test_foreign_or_unknown_notification_id_is_not_found` | IDOR → 404 for another user's id and for a random id; victim stays unread |
| `test_unauthenticated_requests_are_rejected` | 401 on all four endpoints, including an invalid token |
| `test_duplicate_event_writes_one_notification` | same dedupe key twice → one row, same id |
| `test_retry_after_rollback_writes_exactly_one_row` | rolled-back attempt leaves nothing; retry + duplicate retry → one row |
| `test_order_notification_shape_and_privacy` | `entity_type`/`entity_id`, UTC `created_at`, exact field set, no phone in text |
| `test_openapi_matches_the_flutter_client_contract` | paths and `items`/`unread` + item field names in OpenAPI |
| `test_dedupe_key_is_required` | empty key is rejected loudly |

### 7.2 Commands and results

| Command | Result |
| --- | --- |
| `python -m ruff check <all touched files>` | **All checks passed** |
| `python -m ruff check app tests` | 1 pre-existing error: `app/services/finance/webhooks.py:104` E501 — finance file, not touched, not fixed |
| `pytest tests/test_customer_notifications.py` | **13 passed** |
| `pytest tests/test_order_lifecycle_e2e.py tests/test_orders_integration.py tests/test_delivery_tracking.py tests/test_order_integration_closure.py tests/test_notification_outbox.py tests/test_client_contracts.py tests/test_query_efficiency.py tests/test_migration_sql_safety.py` | **85 passed, 1 failed** — see below |
| `pytest tests/test_catalog_search_ranking.py tests/test_catalog_search_normalization.py` | **15 passed** |
| `pytest` (whole suite) | see §7.4 |

The migration chain was exercised only inside the disposable test cluster
(`j20261126inbox (head)`); nothing was applied to a durable database.

### 7.3 The one failure in the subset run (reported as-is, not masked)

`tests/test_order_lifecycle_e2e.py::test_full_order_cycle_over_http` fails **when
that eight-file subset is run**, at its first assertion, before any order is
created:

```
assert any(row["item_id"] == str(item.id) for row in search.json()["results"])
```

`GET /catalog/search` no longer returns the fixture item in the top 10. That
endpoint filters branches by the current open state
(`app/api/routes/catalog.py:1061-1067`, `branch_accepts_orders`), which is
independent of notifications. The test file is **untracked** (`??`), i.e. it
comes from an earlier, uncommitted session, and it fails deterministically when
run alone as well, and **passes in the full suite** (§7.4). It is therefore
ordering/seed dependent, not a notification regression: no notification code
runs before that assertion, and the only filter involved is the branch open
state. It was left as-is rather than edited or skipped.

### 7.4 Full suite

```
pytest -q -p no:cacheprovider
1084 passed, 4 skipped, 621 warnings in 565.85s (0:09:25)
```

1088 collected → 1084 passed, 4 skipped (the skips are the pre-existing Ollama
local-model tests that require `SOFRA_OLLAMA_MODEL`). Zero failures, including
the notification suite and the lifecycle test discussed in §7.3.

---

## 8. What needs your approval before activation

1. **Apply the migration**: `alembic upgrade head` (creates only
   `customer_notifications`). Until then, any order transition would fail on
   the missing table, so migration and deployment must happen together.
2. **Localization / wording**: titles and bodies are Arabic strings chosen by
   the backend. If you prefer English or client-side localization, `kind` is
   already the stable machine key — say which way to go.
3. **Retention**: rows are kept indefinitely (no purge job). A retention window
   (for example 90 days read / 180 days unread) needs a product decision.
4. **Push/FCM/APNs**: deliberately not implemented. The existing `push` outbox
   channel is untouched and unused by the inbox.
5. **Non-order notifications** (promotions, loyalty, account): the model and
   API support any `kind`, but only order/delivery events produce rows today.
   Adding more producers is a separate, small change per event.
6. **Courier/ops inbox**: a courier account can call the API and sees its own
   (currently empty) inbox; if couriers should receive delivery-assignment
   notifications, that is a new producer + agreed content.

Deferred by design: read receipts/analytics, per-notification deletion,
grouping, and any external delivery. Each is additive to this contract.
