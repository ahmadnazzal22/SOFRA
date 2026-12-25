# KORSERA Financial End-to-End Test Report

**Date:** 2026-11-21 (updated after Phases 3–9 and final integrated evidence)  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master` | **HEAD:** `2c893c071228bc9effe8c988757d7cab1f0e11d3`  
**Environment:** Python 3.14.7 backend venv; isolated SQLite fixtures and temporary PostgreSQL 18.7 clusters on random ports (DB `sofra_test` inside the disposable cluster only). No shared database, container, volume, port, provider credential, secret or customer financial data was used.

---

## 1. Executed commands and results

| Command | Result / exit |
|---|---|
| `python -m compileall -q app/services/finance app/models/finance.py app/api/routes/finance.py app/schemas/finance.py migrations/versions/e20261121_finance_core.py` | `0` |
| `python -m compileall -q tests/finance/test_postgres_lifecycle.py` | `0` |
| `python -m compileall -q app/services/finance/pdf.py app/services/finance/reports.py tests/finance/test_arabic_pdf.py` | `0` |
| `python -c "from app.main import app; print('main import OK', len(app.routes))"` | `main import OK 20`, exit `0` |
| `python -m pytest -q tests/finance/test_rbac_idor_postgres.py -p no:cacheprovider --disable-warnings` | `14 passed, 621 warnings in 33.76s`, exit `0` |
| `python -m pytest -q tests/finance/test_postgres_lifecycle.py -p no:cacheprovider --disable-warnings` | `9 passed, 621 warnings in 32.99s`, exit `0` |
| `python -m pytest -q tests/finance/test_arabic_pdf.py tests/finance/test_finance_api.py -p no:cacheprovider --disable-warnings` | `14 passed, 621 warnings in 9.65s`, exit `0` |
| `python -m pytest -q tests/finance -p no:cacheprovider --disable-warnings` | **`133 passed, 621 warnings in 153.29s`**, exit `0` |
| `uv lock` after adding exact `pypdf==7.1.1` and optional `weasyprint==70.0` | exit `0`; only new packages added, no existing package upgraded |
| `npm install --save-exact recharts@3.11.0 @tanstack/react-table@9.3.1 react-is@19.3.0` | exit `0`; `added 43 packages, changed 1 package` |
| `npx tsc --noEmit` | exit `0`, no output |
| `npx eslint app/manage/finance/page.tsx app/manage/finance/finance-command-center.tsx app/manage/finance/finance-data-table.tsx app/manage/finance/finance-charts.tsx` | exit `0`, 0 errors, 0 warnings |
| `npx next build` | exit `0`; compiled successfully; TypeScript completed; 16/16 static pages |
| `npm audit --omit=dev --json` | exit `0`; 0 production vulnerabilities |
| `npm audit --json` | initial exit `1`; 7 moderate dev-only transitive ESLint/tooling advisories; final exit `0` / 0 vulnerabilities after pinned override |

The previous `91 passed` and later `116`/`120` figures are stale and superseded by `133 passed`.

Test collection by file: `test_arabic_pdf.py` 4, `test_cod_variance_policy.py` 9, `test_finance_api.py` 10, `test_finance_service_sql.py` 13, `test_ledger_audit.py` 7, `test_ledger_idempotency.py` 8, `test_ledger_immutability.py` 10, `test_ledger_integrity.py` 9, `test_ledger_money.py` 11, `test_ledger_posting.py` 12, `test_ledger_reversal.py` 14, `test_postgres_lifecycle.py` 9, `test_rbac_idor_postgres.py` 14, `test_report_integrity_regressions.py` 3.

---

## 2. Scenario matrix

All scenarios below were executed against real `FinanceService`/API code on the isolated fixtures unless marked otherwise.

| # | Scenario | Covered by | Result |
|---|---|---|---|
| S1 | Balanced posting, idempotent replay, balances reconstructed from lines, trial balance nets to zero | `test_finance_service_sql.py`, `test_ledger_integrity.py`, `test_ledger_posting.py` | **PASS** |
| S2 | Unbalanced/single-line/unknown-account/mixed-currency postings rejected | `test_posting_rejects_unbalanced_journal`, ledger posting tests | **PASS** |
| S3 | Full/partial reversal, over-reversal, replay fingerprint, original never mutated | `test_ledger_reversal.py` (14) | **PASS** |
| S4 | Append-only audit and immutable postings, increasing sequence | `test_ledger_immutability.py` (10), `test_ledger_audit.py` (7), PG trigger SQL checks | **PASS** |
| S5 | Decimal/JOD validation; floats, bools, negative/sub-minor-unit amounts rejected | `test_ledger_money.py` (11), API 422 test | **PASS** |
| S6 | Timezone-aware `as_of`, closed periods block late postings | `test_ledger_integrity.py` | **PASS** |
| S7 | Payment intent creation, idempotency, capture/fail/retry/reconcile, status history | service + API tests | **PASS** |
| S8 | Provider fail-closed; `test` provider gated by `SOFRA_ENVIRONMENT=test` | service/API tests | **PASS** |
| S9 | Webhook raw-body HMAC, replay window, event dedupe, missing-secret 503 | `test_rbac_idor_postgres.py` webhook tests, API regression | **PASS** |
| S10 | Webhook sequence ordering, stale-sequence ignore, provider/intent binding, redacted audit | `test_rbac_idor_postgres.py` | **PASS** |
| S11 | Refund request/approve/process, full and partial commission reversal, explicit policy required | service + PG lifecycle tests | **PASS** |
| S12 | Chargeback journal and unique provider case | service test | **PASS** |
| S13 | Commission rule/accrual, settlement approve/pay, payout idempotency | service + PG lifecycle tests | **PASS** |
| S14 | COD collection/handover/reconciliation, courier earnings/payout, cross-courier denial | service + PG lifecycle tests | **PASS** |
| S15 | COD `post_on_approval` vs `investigate_only`, maker-checker, fingerprint revalidation, terminal states | `test_cod_variance_policy.py` (9), PG lifecycle | **PASS** |
| S16 | Discount bearer posting, income/expense draft→approve→post→reverse | service/API tests | **PASS** |
| S17 | Reports: overview, trial balance, journal, revenue/expense, P&L, cash flow, payables, statements, audit | service + report integrity tests | **PASS** |
| S18 | Exports: UTF-8-BOM CSV and Arabic RTL searchable PDF with embedded Amiri fonts | `test_arabic_pdf.py` (4), updated API export test | **PASS** |
| S19 | Real-auth RBAC/IDOR across Admin, Owner, Manager, staff, courier, customer and cross-store UUID attempts | `test_rbac_idor_postgres.py` (14) | **PASS** |
| S20 | Full Alembic chain and 22 finance tables on ephemeral PostgreSQL 18.7 | PG fixture + `test_postgres_migration_and_finance_tables_are_present` | **PASS** |
| S21 | PostgreSQL rollback, row locking (`FOR UPDATE NOWAIT`), concurrent same-key journal posts exactly one entry | `test_postgres_lifecycle.py` (9) | **PASS** |
| S22 | Independent SQL verification of refunds, commissions, settlements, courier payouts and COD journals | `test_postgres_lifecycle.py` | **PASS** |
| S23 | Frontend static verification after Phase 9 dashboard upgrade | `npx tsc --noEmit`, targeted ESLint, `npx next build` | **PASS** — all exit 0 |
| S24 | Authenticated Playwright browser run against `/manage/finance` | Real credentials required | **BLOCKED** |
| S25 | Static browser render of upgraded dashboard | Local `npx next start -p 3101` + accessibility snapshot/evaluation | **PASS (static only)** — title/headings/controls present; API 502 because backend unavailable; no JS exception |
| S26 | Populated search/sort/pagination/row drill-down | Requires authorized live/auth or a non-production ledger fixture | **BLOCKED / NOT CLAIMED** |

Static browser evidence (no real auth): `npx next start -p 3101` served `http://127.0.0.1:3101/manage/finance` with title `سُفرة | المركز المالي · سُفرة`. The accessibility snapshot and DOM evaluation confirmed `اتجاهات الفترة من الدفتر`, `المستحققات حسب الطرف`, one search input, six sortable header buttons, two pagination buttons, one detail control, and a semantic table. Finance API requests returned HTTP 502 because no backend/auth service was started; these were resource-load errors, not JavaScript exceptions. The local preview process was stopped after verification.

---

## 3. Blocked scenarios (not skipped silently)

| Scenario | Reason | Fail-closed behaviour |
|---|---|---|
| Real payment provider sandbox/live webhook | No approved merchant credentials or webhook secret | Unknown providers rejected; webhook 503 without secret |
| Production webhook providers | Provider adapters/secrets unspecified | Only local `test` adapter registered; unknown provider fails closed |
| Authenticated Playwright browser run | No authorized real test credentials | Browser status remains `BLOCKED`; synthetic tokens are never claimed as real auth |
| Production/shared DB migration | No approval to touch shared infrastructure | Migration rehearsal only on random-port ephemeral PG |
| Accountant-signed chart/journal templates and business policy values | Owner/accountant sign-off pending | No automatic chart seeding; missing policies raise `PolicyRequired` |
| Production PDF runtime packaging | Backend image not proven to include Node + Chromium | Fallback proven locally only; production claim withheld |
| Dashboard populated live verification | No authorized real credentials or live ledger fixture; static preview backend unavailable | Static controls verified with empty data; no populated drill-down or synthetic value claimed |

---

## 4. Conclusion

Every in-scope financial scenario executed in isolated non-production environments passed in the final integrated set: **133 finance tests**, clean import, real-JWT RBAC/IDOR on ephemeral PostgreSQL, webhook security, COD policy, PostgreSQL lifecycle/concurrency, searchable Arabic RTL PDF, and Phase 9 frontend static verification. The upgraded dashboard renders its RTL/chart/table controls in a static browser check with empty data; no synthetic figures were used.

The blocked items are external approvals, credentials or live-environment verification, not hidden implementation failures. They prevent a real-money or production-ready claim. Overall status remains **PARTIALLY COMPLETE**; `FINANCIAL_CORE_READINESS_GATE = PASS (implementation, non-production)`, `PRODUCTION_ACTIVATION_GATE = BLOCKED`, and the real authenticated browser run remains `BLOCKED`.
