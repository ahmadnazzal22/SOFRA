# SOFRA — Full System Integration Report (Workstream 5)

**Integration workspace:** `C:\dev\SOFRA\.worktrees\integration` (branch `integration/phase-closure`, dirty state preserved as-is)  
**Protected main checkout:** `C:\dev\SOFRA` — **not modified**.  
**Date:** 2026-11-18

## 1. Architecture & boundaries (mapped)

- **Clients:** Flutter app (`C:\dev\SOFRA-flutter-app`), Partner web/dashboard (Next.js in integration, Playwright e2e in `e2e/`).
- **BFF/API:** FastAPI app `backend/app/main.py` with routers: auth, catalog, partner, orders, payments, deliveries, assistant/capabilities/tools/chat/confirm, admin.
- **Data/services:** PostgreSQL 16 + PostGIS (`backend-db-1`, `127.0.0.1:55432`, authorized `sofra_test*` DBs), Alembic migrations, Redis referenced in deployment topology (not exercised in this test run); OTP/assistant/provider adapters and payment/delivery services as implemented.
- **Safety/contract:** Pydantic schemas, SQLAlchemy models, quote/order confirmation and idempotency logic, permission/tenant scoping, assistant tool constraints.

## 2. Research log (tooling selection)

| Problem | Queries / sources | Candidates | Selected & why | Rejected |
|---|---|---|---|---|
| API/integration correctness at real boundaries | pytest + FastAPI patterns, SQLAlchemy/Postgres integration testing; Schemathesis (OpenAPI fuzz) https://github.com/schemathesis/schemathesis | pytest-httpx/ASGI tests, **existing pytest+real PostgreSQL suite**, Schemathesis, Playwright/Patrol/k6 | **Leverage and execute the existing real-Postgres pytest suite** (82+ modules covering auth/catalog/orders/assistant/payments/deliveries/permissions/migrations) as primary evidence; added/fixed tests where defects found. Schemathesis/Playwright/k6 not added/run as new frameworks in this pass. | Adding redundant E2E stacks without stable seeded env; mocked-only integration claims. |
| Direct route-call behavior (test/utility reuse) | FastAPI `Query`/`Annotated` docs & discussions 7913/16139 (https://fastapi.tiangolo.com/tutorial/query-params-str-validations, https://github.com/fastapi/fastapi/discussions/7913) | Break route signatures vs normalize markers | **Normalized `Query` markers** for internal/direct calls to keep one correct path. | Forcing HTTP-only for all utility checks. |

## 3. End-to-end test matrix (coverage vs evidence)

| # | Journey / area | Evidence (automated) | Status |
|---|---|---|---|
| 1 | Customer registration and OTP | sms-otp suite **710 passed**; integration auth/OTP tests passed | **Covered** (mocked providers); live delivery **blocked** |
| 2 | Login, refresh, logout, session/device behavior | Auth/token lifecycle/refresh/concurrency/rate-limit tests | **Covered** |
| 3 | Restaurant and branch discovery | `test_catalog_*`, `test_catalog_customer_journey` (7/7), routes/search/open-now/publication | **Covered** (real DB + real dataset import) |
| 4 | Menu and item retrieval | Catalog CRUD/routes/customer journey | **Covered** |
| 5 | Search and filtering | `test_catalog_search_*`, customer journey (AR/EN, price/browse) | **Covered** |
| 6 | Location and delivery calculation | Delivery/geo/availability/order integration tests | **Partially covered** (backend logic) |
| 7 | Cart changes and pricing | Order/quote pricing snapshot tests | **Partially covered** (backend) |
| 8 | Quote generation and immutable snapshot | `test_orders_integration`, `test_order_price_history_e2e`, assistant quote/confirm tests | **Covered** |
| 9 | Exact quote presentation to customer | Backend quote responses/snapshots tested; Flutter UI not fully implemented | **Backend covered / Client gap** |
| 10 | Explicit confirmation | Assistant/order confirmation flows | **Covered (backend)** |
| 11 | Successful order creation | Orders integration, idempotency | **Covered** |
| 12 | Duplicate requests and idempotency | Orders/payment/delivery idempotency tests | **Covered** |
| 13 | Stale/expired/invalidated quote rejection | Assistant/order confirmation tests | **Covered** |
| 14 | Concurrent confirmation | Concurrency/idempotency/locking behaviors in suites | **Partially covered** |
| 15 | Order history and tracking | Orders queries/events, delivery tracking tests | **Covered** |
| 16 | Cancellation and status transitions | Status history/cancellation decision tests | **Covered** |
| 17 | Restaurant dashboard order handling | Store-scoped routes/tests; web build/lint OK | **Partially covered** (Playwright e2e **not run**) |
| 18 | Permissions and tenant/branch isolation | Extensive authorization/scope tests | **Covered** |
| 19 | Admin functionality and audit logs | Audit/admin tests | **Covered** |
| 20 | Assistant tool restrictions and safe failure behavior | Assistant runtime/NLU/tool/eval/conversation/provider tests | **Covered** |
| 21 | Arabic/English and RTL journeys | Flutter RTL/l10n tests (28 pass); web RTL bootstrap/i18n; AR/EN catalog journey | **Partially covered** (no full visual browser/device E2E) |
| 22 | Network/timeout/retry/service failure behavior | OTP delivery uncertainty/timeout tests; readiness; typed client errors | **Partially covered** |

## 4. Defects found, fixed, and regression-tested (this pass)

| Defect | Root cause | Fix | Tests |
|---|---|---|---|
| Catalog import failed on seeded DBs (brand collision) | Duplicate-name guard matched `is_test_data` fixture brands | Exclude fixture brands in `app/services/catalog_import/writer.py` | 2 new integration tests + customer journey green |
| `search_public_catalog`/`list_public_branches` crashed on direct invocation | FastAPI default markers not materialized outside request handling | `_query_default` normalization in `app/api/routes/catalog.py` | Unblocked 17 ranking/route/journey cases |
| Customer journey fixture collisions/errors | Opening hours inserted twice; chicken/dessert could select same branch | Idempotent hours + distinct branch selection in `tests/test_catalog_customer_journey.py` | 7/7 journey tests pass |
| Migration target guard test stale vs implementation | `sofra_catalog_dev` allowlist not reflected in test | Updated `tests/test_migration_target_guard.py` + confirmation regression | Pass in full suite |
| No DB-backed readiness probe | `/health` liveness-only | Added `/readyz` with `SELECT 1` in `app/main.py` | `tests/test_readiness_endpoint.py` (4) |

## 5. Commands executed & actual results

| Target | Command | DB / env | Result |
|---|---|---|---|
| OTP worktree backend | `pytest tests -q -p no:cacheprovider --basetemp=.pytest-tmp/bt` | `TEST_DATABASE_URL=postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test` (authorized) | **710 passed, 4 skipped, 0 failed** |
| Integration backend (final) | `pytest tests -q -p no:cacheprovider --basetemp=.pytest-tmp/bt10` | `sofra_test` @ 127.0.0.1:55432 | **969 passed, 4 skipped, 0 failed, 0 errors** (221s) |
| Flutter client | `flutter analyze`; `flutter test`; `flutter gen-l10n` | local SDK | **No issues; 28 passed; ok** |
| Web/dashboard | `npm run lint`; `npm run build` | Node/npm | **Pass / Pass** |
| Docker compose | `docker compose config -q` (sms-otp, integration) | — | **Valid (exit 0)** |

**Database safety:** only `sofra_test*` authorized DBs used; **no `sofra_dev`/production access, no migrations applied, synthetic fixtures only**.

## 6. Not executed (and why)

- **Playwright browser e2e (`e2e/`)**: not run end-to-end (requires orchestrated app+API+seeded browser env); web lint/build passed. **NOT RUN.**
- **Schemathesis/OpenAPI fuzz, k6/Locust load, Patrol/mobile device E2E**: not installed/executed. **NOT RUN.**
- **Live provider/Redis/production-like multi-service run**: credentials/services not available. **BLOCKED/NOT RUN.**

## 7. GO / NO-GO

| Area | Decision |
|---|---|
| Backend + DB integration (automated, real Postgres semantics on authorized DB) | **GO** — 969/0/0 integration, 710/0/0 OTP |
| Cross-component UI/device/browser E2E and load/security-fuzz tooling | **NO-GO (not fully executed)** |

**Workstream 5 overall: CONDITIONAL GO** — core system boundaries extensively verified with real-DB integration tests and defects fixed; full browser/device/load/fuzz campaigns not executed.
