# SOFRA Delivery System — Driver App Work Record

**Date:** 2026-11-19
**Worktree:** `C:\dev\SOFRA\.worktrees\integration` (branch `integration/phase-closure`, HEAD `4e50e74`)
**Scope owner:** Freebuff — delivery system only. No AI Assistant/chatbot or KORSERA work was touched.

This record replaces earlier claims that the driver app was "largely present". A direct audit of
the worktree showed it was **absent**: `mobile/lib/features` contained `auth`, `chat`, `location`,
`orders`, `profile`, `welcome` and no courier feature, and `login_screen.dart` sent every account
to `/chat` regardless of role.

## Environment findings (these were the real blockers, not Git)

| Item | Finding |
| --- | --- |
| OS / shell | Windows 11 (MINGW64_NT-10.0-26200), Git Bash `/usr/bin/bash` |
| Git | **Available** at `/ucrt64/bin/git`, version 2.56.0.windows.2 — the earlier "Git unavailable" diagnosis was wrong |
| Project root | `C:/dev/SOFRA`; active worktree `C:/dev/SOFRA/.worktrees/integration` (130 uncommitted entries: 71 modified, 59 untracked) |
| Flutter / Dart | Flutter 3.47.9, Dart 3.13.7 |
| Python | `3.14.7`; `.venv/Scripts/python.exe` is **blocked by Windows Application Control (os error 4551)**. Workaround used: `py -3` with `PYTHONPATH=.venv/Lib/site-packages` |
| Docker | Docker Desktop cannot start (`unable to start`) |
| Disk | Drive C: was **100% full**, which made `flutter test` fail with `errno 112`. Cleared 2.0 GB of regenerable `mobile/build` artifacts (kept `reports/` and `test-logs/`) |
| Postgres | A native server listens on `:5432`; the documented default password for user `sofra` is rejected. `TEST_DATABASE_URL` is unset and `:55432` (compose) is closed |

## Implemented

### Backend — courier offers (the missing half of the requirement)

`GET /courier/deliveries` only ever returned deliveries **already assigned** to the courier, so
"offers / accept / reject" had no server surface at all. Added:

| Endpoint | Behaviour |
| --- | --- |
| `GET /courier/offers` | Unassigned `awaiting_courier` deliveries for the courier's stores, excluding offers that courier already declined |
| `POST /courier/offers/{id}/accept` | Self-assigns the delivery, bumps `version`, appends a `courier` delivery event and an order event, 409 on race or on an existing active delivery |
| `POST /courier/offers/{id}/decline` | Records `offer_declined` in the existing `delivery_events` table and hides it from that courier only; the delivery stays `awaiting_courier` for others |
| `POST /orders/{id}/delivery/request` | Store-side dispatch: puts an accepted order into the `awaiting_courier` pool, idempotently, so an offer can actually exist |

No migration was needed: declines are recorded as `delivery_events.new_status = 'offer_declined'`,
which the existing check constraint allows (it constrains `actor_type`, not `new_status`).

The dispatch step matters because **nothing in the application code created an
`awaiting_courier` delivery before this change**: `assign_courier` always inserted
`status='assigned'`, and `awaiting_courier` existed only as a column default. Without
`POST /orders/{id}/delivery/request` the offers endpoint would have been unreachable in practice.

Files: `backend/app/services/deliveries.py`, `backend/app/schemas/ordering.py`,
`backend/app/api/routes/deliveries.py`.

### Android driver app (Flutter)

| File | Purpose |
| --- | --- |
| `mobile/lib/features/courier/models/courier_models.dart` | `CourierDelivery`, `DeliveryLocation`, `DeliveryStatus` with the server's exact `_TRANSITIONS` map |
| `mobile/lib/features/courier/data/courier_repository.dart` | offers, deliveries, accept, decline, status PATCH with `version`, GPS POST |
| `mobile/lib/features/courier/presentation/courier_dashboard_screen.dart` | Offers / Active tabs, Accept / Decline with readable 409 and 403 messages |
| `mobile/lib/features/courier/presentation/courier_delivery_screen.dart` | Lifecycle buttons, auto GPS ping every 20 s plus manual ping, failure reason dialog, proof-of-delivery capture |
| `mobile/lib/core/router/app_router.dart` | `/courier` and `/courier/delivery` |
| `mobile/lib/app.dart` | `CourierRepository` provider |
| `mobile/lib/features/auth/presentation/login_screen.dart` | `homeRouteForRole()`: a `courier` account lands on `/courier`, everyone else on `/chat` (this was defect D-AND-11) |

Cash on delivery is handled by the existing backend rule: transitioning to `delivered` sets
`payment_status = 'paid'` for an unpaid cash order. The app shows the amount to collect, and no
separate cash ledger was added — collection is recorded only through the delivery transition and
`payment_status`, so finance stays with the existing system (KORSERA untouched).

## Proof of delivery (added after the first audit)

The first audit correctly recorded that only a text reason was persisted. That gap is now closed by
a real endpoint rather than a comment:

| Endpoint | Behaviour |
| --- | --- |
| `POST /courier/deliveries/{id}/proof` | `record_proof`: requires the delivery to be picked up (409 otherwise), validates the base64 image (422 on bad base64, 413 above 5 MiB), writes the bytes to a **private** directory (`SOFRA_DELIVERY_PROOF_DIR`, default `backend/var/delivery-proofs`, git-ignored), stores recipient, note, signature hash, GPS and a `proof_recorded` delivery event. Returns metadata + SHA-256, never a public URL |
| `GET /courier/deliveries/{id}/proof` | `delivery_proof`: readable by the assigned courier, the store staff and the order's customer; any other courier gets 404 |

The Flutter screen submits this before the `delivered` transition, with the device GPS fix when a
position is available; the same text still travels as the transition reason so `delivery_events`
stays readable. A proof failure is surfaced but does not trap the driver with a finished job. No
paid storage service and no public bucket is involved.

## Store dashboard (dispatch)

`lib/partner.ts` gained `requestCourier`, `getOrderTracking` and the `OrderTracking` type; the order
detail page shows **Send to couriers**, switches to **Offered to couriers** once dispatched, exposes a
**Track** action (courier position, last-update staleness) and refuses to send an order twice. Only
the existing store-authenticated endpoints are used, so no new permission was granted.

## Arabic / RTL

All driver strings are in `app_ar.arb` / `app_en.arb` and generated through `flutter gen-l10n`
(~210 keys); the screens never hard-code copy, and the RTL layout follows the app locale.

## Test database used

The shared `sofra_test` database carries a schema from another worktree (missing
`branches.source_key`), so these tests ran against an isolated database `sofra_test_driver` on the
local PostgreSQL at `127.0.0.1:55600`, migrated from this worktree (`alembic upgrade head`,
head `d20261119confirm`) and seeded with `app.scripts.seed_global_roles`. The catalog seeding was
made worktree-local (`_seed_catalog` / `_seed_branch` fixtures) instead of patching the seed script.

```bash
cd backend
export PYTHONPATH=".venv/Lib/site-packages" SOFRA_ENVIRONMENT=test SOFRA_TESTING=1 \
  SOFRA_TEST_DATABASE_NAME=sofra_test_driver \
  TEST_DATABASE_URL="postgresql+psycopg://sofra@127.0.0.1:55600/sofra_test_driver"
py -3 -m pytest tests/test_core_ordering_payments_delivery.py -q
```

## Verification actually executed

| Check | Command | Result |
| --- | --- | --- |
| Backend lifecycle + offers + proof tests | `py -3 -m pytest tests/test_core_ordering_payments_delivery.py -q` on `sofra_test_driver` | **31 passed** |
| Python lint | `py -3 -m ruff check app/services/deliveries.py app/api/routes/deliveries.py app/schemas/ordering.py tests/test_core_ordering_payments_delivery.py` | **All checks passed** |
| Backend import / routes | `import app.main` + `app.openapi()` | OK; 11 delivery/courier paths including `/courier/deliveries/{delivery_id}/proof` |
| Flutter static analysis | `flutter analyze --no-pub` | **No issues found** |
| Flutter full suite | `flutter test --no-pub` | **216 passed, all tests passed** |
| Driver screen widget tests | `flutter test --no-pub test/courier_delivery_screen_test.dart` | **7 passed** (lifecycle button sends version, 409/403 copy, blocked permission, GPS ping, proof-before-delivered) |
| Web dashboard types | `npx tsc --noEmit` | exit 0 |
| Debug APK | `flutter build apk --debug` | **Built:** `mobile/build/app/outputs/flutter-apk/app-debug.apk` (169,373,609 bytes). Log: `docs/evidence/apk-build.log` |
| Web dashboard lint | `npx eslint 'app/(dashboard)/orders/page.tsx' lib/partner.ts lib/i18n.ts` | exit 0 |

Evidence logs: `docs/evidence/flutter-driver-full-suite.log`,
`docs/evidence/flutter-driver-delivery-screen-tests.log`.

A real bug was found and fixed by these widget tests: after a failed status change, the automatic
GPS ping reset the error line, so the 409/403 explanation vanished immediately. `_transition` now
returns success and only a successful change triggers the ping.

## Blocked / not verified

| Item | Reason |
| --- | --- |
| Real-device GPS and notifications | No physical Android device attached; emulator path only |
| Live OTP / live payments | No WhatsApp/Twilio or PayTabs sandbox credentials |
| Release signing | No upload keystore; `applicationId` is `com.sofra.sofra_client`, so only a debug APK can be produced |
| Background location while the app is closed | Manifest has `ACCESS_FINE_LOCATION` but not `ACCESS_BACKGROUND_LOCATION`; pings run while the driver screens are open |
| Capturing a photo/signature inside the app | Needs a camera plugin (`image_picker` or `camera`) that is not installed; the API accepts base64 photos and is tested, the UI captures recipient/note/GPS only |

## Remaining work

1. Add `image_picker` (or `camera`) and pass `photoBase64` from the delivery dialog — the backend side
   is already tested.
2. Release signing, then a physical-device run of the whole journey.
3. Production credentials for OTP, payments and maps.
