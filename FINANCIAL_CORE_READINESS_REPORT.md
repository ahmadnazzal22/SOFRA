# KORSERA Financial Core Readiness Report

**Date:** 2026-11-21 (updated after Phase 9 dashboard upgrade and final integrated evidence)  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master` | **HEAD:** `2c893c071228bc9effe8c988757d7cab1f0e11d3`  
**Working tree:** finance work remains uncommitted/untracked. No Git write command, shared/production DB migration, container/volume/port change or infrastructure change was performed.

**FINANCIAL_CORE_READINESS_GATE = PASS (implementation, non-production)**  
**PRODUCTION_ACTIVATION_GATE = BLOCKED**

The gate covers implementation and isolated verification only. It does **not** authorize real money, production data, provider credentials, accountant sign-off substitutions or a "Production Ready" claim.

---

## 1. Gate criteria and evidence

| # | Criterion | Result | Executed evidence |
|---|---|---|---|
| G1 | Existing kernel preserved and proven | **PASS** | 63 kernel/money/idempotency/immutability/audit/integrity tests remain in the finance suite and pass unchanged. |
| G2 | Persistent schema and non-destructive migration | **PASS (ephemeral PG) / HOLD (deploy)** | `e20261121fin` applied to a throwaway PostgreSQL 18.7 cluster with full Alembic chain; `PORT=55491 TABLES=74 FINANCE_TABLES=22 PERMISSIONS=23`; not applied to any shared DB. |
| G3 | Ledger persistence, posting and reversal | **PASS** | `SqlLedgerStore`; balanced, idempotent, append-only journals; independent raw SQL verified balances and reversal links in PostgreSQL. |
| G4 | Financial operations end to end | **PASS** | Payments, refunds, chargebacks, commissions, settlements, COD, courier earnings, discounts, income/expense, periods, statements and reports in `FinanceService`; PG lifecycle tests verify each money flow. |
| G5 | Money correctness | **PASS** | Decimal/JOD `quantize_money`; API test rejects float input with 422; no cached balances. |
| G6 | Financial APIs registered | **PASS** | Finance router registered in `app.main`; `main import OK 20`; finance error handlers installed. |
| G7 | RBAC / IDOR with real authentication | **PASS** | 14 tests in ephemeral PG with real JWT, `RefreshSession`, active phone-verified users, roles and store memberships. Only `get_db`/`get_auth_settings` overridden; `get_current_user`/`get_admin_user` untouched. |
| G8 | Webhook security | **PASS (test provider only)** | Raw-byte HMAC-SHA256, timestamp/replay window, event-ID dedupe, sequence ordering, provider/intent binding, redacted audit; unknown/production providers fail closed. Production adapters/secrets remain external. |
| G9 | COD variance policy and maker-checker | **PASS** | `post_on_approval` posts the exact stored variance journal; `investigate_only` posts none; maker cannot approve; fingerprint revalidated at approve/reject/cancel; duplicate/overlapping windows blocked. |
| G10 | Concurrency / duplicate-write safety | **PASS** | PostgreSQL `FOR UPDATE NOWAIT`, rollback proof and concurrent same-key journal test: exactly one journal survives; COD concurrent approval test also passes. |
| G11 | Reports and exports | **PASS** | Reports derive only from posted ledger/business records; UTF-8-BOM CSV and Arabic RTL searchable PDF with embedded OFL Amiri fonts. 5-page extraction test passed. |
| G12 | Test isolation | **PASS** | SQLite fixtures + random-port ephemeral PostgreSQL only; shared `127.0.0.1:55620` explicitly out of scope. |
| G13 | Financial command center upgrade | **PASS (static / non-production)** | Recharts 3.11.0 charts and TanStack Table 9.3.1 search/sort/pagination/drill-down implemented from ledger-derived API values; TypeScript, targeted ESLint and production build exit 0; static browser render verified. Populated/real-auth interaction remains blocked. |

## 2. Commands executed (final evidence set)

```powershell
# Backend import and full finance suite — exit 0
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -c "from app.main import app; print('main import OK', len(app.routes))"
# main import OK 20
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -m pytest -q tests/finance -p no:cacheprovider --disable-warnings
# 133 passed, 621 warnings in 153.29s

# Targeted PostgreSQL lifecycle — exit 0
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -m pytest -q tests/finance/test_postgres_lifecycle.py -p no:cacheprovider --disable-warnings
# 9 passed, 621 warnings in 32.99s

# Real-auth RBAC / IDOR + webhook security — exit 0
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -m pytest -q tests/finance/test_rbac_idor_postgres.py -p no:cacheprovider --disable-warnings
# 14 passed, 621 warnings in 33.76s

# Arabic PDF + API regression — exit 0
C:\dev\SOFRA\backend\.venv\Scripts\python.exe -m pytest -q tests/finance/test_arabic_pdf.py tests/finance/test_finance_api.py -p no:cacheprovider --disable-warnings
# 14 passed, 621 warnings in 9.65s

# Frontend static verification — all exit 0
npx tsc --noEmit
npx eslint app/manage/finance/page.tsx app/manage/finance/finance-command-center.tsx app/manage/finance/finance-data-table.tsx app/manage/finance/finance-charts.tsx
npx next build
# ✖ Compiled successfully; TypeScript completed; 16/16 static pages

# Dependency audit triage
npm audit --omit=dev --json
# exit 0; 0 production vulnerabilities
npm audit --json
# initial exit 1; 7 moderate dev-only transitive ESLint/tooling advisories; final exit 0 / 0 vulnerabilities after pinned override
```

Earlier Phase 4/5 targeted runs also passed: RBAC/webhook `14 passed, 621 warnings in 32.08s` and the then-current finance suite `120 passed`. The `91 passed` figure in the original report is stale and superseded by `133 passed`.

## 3. Readiness decision

The implementation gate is **PASS** for the financial core, PostgreSQL lifecycle, RBAC/IDOR, webhook verification, COD policy, reports, Arabic PDF fallback and the Phase 9 dashboard static implementation in isolated non-production environments. The gate does not cover a real authenticated browser run, populated ledger interaction in a live environment, provider credentials, accountant sign-off or any production activation.

## 4. Deliberately not done

- No migration applied to a shared/dev/production database; only ephemeral clusters with random ports and DB name `sofra_test`.
- No user/customer financial data changed; all records are synthetic test rows in disposable databases.
- No Git staging/commit/push/reset/clean/stash/merge/cherry-pick and no other worktree touched.
- No Rancher Desktop/Moby/volume/port/infrastructure change.
- No real payment provider credentials, secrets or unauthorized test credentials used.
- No weakened security/accounting assertion, no invented commission/refund/discount/COD policy value.
- No fake dashboard numbers; charts/tables are ledger-linked and no synthetic trend or fixture value was rendered.

## 5. Open production holds

| Hold | Why it matters | Current fail-closed behaviour |
|---|---|---|
| Payment provider credentials + webhook secret | No approved real provider; only local `test` adapter registered | Unknown providers rejected; webhook 503 without secret; `test` only in `SOFRA_ENVIRONMENT=test` |
| Production webhook adapters | Provider-specific normalization must be approved | `webhooks.py` registers only the local test adapter; unknown provider fails closed |
| Accountant sign-off on chart and journal templates | Accounting correctness must be owned | Chart seeded only by explicit admin action |
| Commission/refund/discount/COD business values | Cannot be invented by engineering | Explicit policy required; missing value raises `PolicyRequired` |
| Real authenticated browser credentials | Live dashboard flow cannot be claimed | Browser run remains `BLOCKED`; synthetic tokens are never claimed as real auth |
| PDF runtime packaging | Backend container must supply Node + Chromium for the fallback | Local evidence only; production image not proven |
| Real authenticated dashboard verification | No authorized live credentials; backend unavailable during static preview | Static controls verified with empty data; populated drill-down and real auth are not claimed; API returned 502 in preview |

**Final status of this gate document: PASS (implementation, non-production).**

**FINAL STATUS:** PARTIALLY COMPLETE  
**FINANCIAL_CORE_READINESS_GATE:** PASS (implementation, non-production)  
**PRODUCTION_ACTIVATION_GATE:** BLOCKED  
**REAL_AUTHENTICATED_BROWSER_RUN:** BLOCKED  
**PRODUCTION READY:** NOT CLAIMED
