# Launch-readiness evidence index — 2026-12-15 (session runs)

All runs on C:\dev\SOFRA against sofra_test / ephemeral disposable clusters only.
No production services, no real OTP/messages/payments, no secrets recorded here.

## Playwright (full suite, against http://127.0.0.1:3102)
- See `final-verification-2026-12-15.log`: 57 passed / 0 failed / 3 skipped, EXIT=0.

## Linked order journey harness (ephemeral cluster)
- Command: `backend\.venv\Scripts\python.exe tests\linked_order_journey_harness.py`
- Result: EXIT=0 — Flutter create (pending) -> Admin MFA transition via real
  Next BFF (Playwright linked spec 1 passed) -> Flutter verify (accepted,
  events=2). Disposable cluster removed after run.

## Courier app harness (emulator Medium_Phone_API_37.0, adb geo fix)
- Command: `backend\.venv\Scripts\python.exe tests\courier_app_e2e_harness.py`
- Final result: EXIT=0 — login -> offers -> accept -> pickup -> GPS location
  reporting via `adb emu geo fix` -> delivered -> second branch re-login ->
  stop verification -> pickup -> failed-delivery recorded (COURIER_E2E_PASS).
- Full log: `courier-app-e2e.log` (harness-generated; test-only credentials
  inside that log are disposable and must not be reused in production).

## Backend contract subsets (ephemeral test DB)
- PayTabs IPN/contract/region + OTP providers/reconciliation: 109 passed.
- WhatsApp transport/outbox + push notifications: 11 passed.
- MFA security/lifecycle: 22 passed.

## Backup
- Fixed `backup_database.py` to normalize SQLAlchemy URL for pg_dump
  (strip `+psycopg` driver and `options` param).
- Manual verification dump of sofra_test (excluding only
  `otp_delivery_receipts`, where the app user lacks LOCK permission):
  custom-format dump 1,347,064 bytes; `pg_restore --list` = 954 lines.
- Restore drill EXECUTED on an isolated database inside a disposable
  ephemeral cluster (never the shared sofra_test): created an empty
  database, `pg_restore` exit 0, verified restored counts
  users=52, orders=24, qa-ready orders=2 (`RESTORE_VERIFY_PASS`), then
  dropped the check database and the cluster was removed.
  Correction note (2026-12-15 follow-up): an earlier revision of this file
  stated the drill had not been executed; that was written before the
  drill run and is superseded by the executed result above.

## Compose validation (config only, placeholder env in temp copy)
- Root prod stack (3 files incl. backend/docker-compose.db.yml): exit 0.
- deploy/waha-external (placeholder .env in temp copy): exit 0.
- sofra-whatsapp-server: exit 0.

## Flutter builds
- `flutter analyze`: No issues found.
- `flutter test`: 189 passed.
- `flutter build apk --debug`: built app-debug.apk.
- `flutter build apk --release`: built app-release.apk (91,397,848 bytes);
  `apksigner verify`: Verifies, v2 scheme true (keystore configured locally).
