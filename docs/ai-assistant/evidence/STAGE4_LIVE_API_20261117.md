# Stage 4 — live backend / Flutter integration evidence, 2026-11-17

## Server actually started

```
uvicorn app.main:app --host 127.0.0.1 --port 8000
DATABASE_URL=postgresql+pg8000://<user>@127.0.0.1:55432/sofra_test
AUTH_JWT_SIGNING_SECRET / AUTH_OTP_HMAC_SECRET = development-only values
passed in the process environment (never written to a file)
```

Startup log: `evidence/backend-live-20261117.log`
("Application startup complete", "Uvicorn running on http://127.0.0.1:8000").
`sofra_dev` was never used as the API database; the server ran against the
isolated `sofra_test`.

## Observed over the wire

| Request | Result |
|---|---|
| `GET /branches` | `200 []` — route reachable; the test database holds no catalog fixtures |
| `GET /catalog/search?q=وجبة` | `200 {"query":"وجبة","results":[]}` — the exact endpoint the Flutter chat calls, answering over real HTTP |
| `GET /assistant/conversations` (no token) | `503 {"detail":"This endpoint is available only in the test environment."}` — the conversation routes are environment-gated and refuse anonymous callers |
| Foreign `Origin: http://evil.example` | no `access-control-allow-origin` echoed for a foreign origin (only `access-control-allow-credentials`), so a browser cannot read cross-origin responses |

The server was stopped after these checks; the port is free again.

## What this does and does not prove

Proven: the application boots against a real PostgreSQL database and serves the
public catalog contract the Flutter client depends on.

Not proven here: a live grounded order cycle (search → quantity → context
retention → quote → confirm → single order). `sofra_test` contains no branch,
menu or price fixtures (1 user, 0 orders), and the assistant chat/quote/confirm
routes require an authenticated customer, so a faithful end-to-end order could
not be produced over HTTP without seeding a catalog.

That flow is covered by the DB-backed integration suites instead, which run
against the same real PostgreSQL engine:

- `tests/test_orders_integration.py` — `test_create_order_http_endpoint_uses_real_test_database_transaction`
  (passes when run in isolation, see `STAGE1_CLAIM_AUDIT_20261117.md`)
- `tests/test_multi_branch_catalog_ingestion.py` — order-snapshot and price-change
  invariants
- `tests/test_assistant_order_confirmations.py` — five confirmation/idempotency
  tests, part of the 175-passing assistant suite

Also not executed: `integration_test/app_journey_test.dart`. It needs a booted
Android emulator plus a seeded backend; the AVD `Medium_Phone_API_37.0` was not
launched in this pass and no physical device is attached. This is reported as a
limitation, not as a pass.
