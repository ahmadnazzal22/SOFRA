# KORSERA Financial Audit Inventory

**Baseline recorded:** 2026-11-21 before edits.  
**Updated after remediation and Phase 9 dashboard upgrade:** 2026-11-21.  
**Repository:** `C:\dev\SOFRA`, branch `master`, HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3`, active worktree `C:/dev/SOFRA`. Eleven other worktrees exist; none were touched.

---

## 1. Baseline state (historical, before remediation)

This table is preserved as the pre-edit record from `FINANCIAL_REMEDIATION_BASELINE.md`. It is **superseded** by §2.

| Area | Baseline status | Baseline evidence |
|---|---|---|
| Money primitives | Complete, proven | `backend/app/services/money.py`, `tests/test_money.py`, `tests/finance/test_ledger_money.py` |
| Double-entry kernel | Complete, proven, not wired | `backend/app/services/finance/ledger/` — corrected count: **10 `.py` files / 55,881 bytes**, not 11 files / 1,332 lines |
| Ledger persistence | Missing | `ledger/store.py` said the SQL store "is not written yet" |
| Chart of accounts | Incomplete | Types existed; no business chart, DB table or API |
| Journal/reversal API | Missing | No finance router or schemas registered |
| Payments | Fail-closed stub | `backend/app/services/payments.py` always raised |
| Refunds/chargebacks | Missing | No entity, table, service or route |
| Commissions/settlements | Missing | Only proposed journal templates |
| COD reconciliation | Missing | No implementation code |
| Courier earnings | Missing | `courier` existed only as an auth role |
| Discount accounting | Incomplete | Calculation/redemption existed, no journal or cost bearer |
| Party statements | Missing | No financial APIs |
| Finance RBAC | Missing | 14 store permissions, none financial |
| Financial Command Center | Missing | `/manage` was catalog/pricing only |
| Tests for operations above | Missing | Kernel/money/pricing tests only |
| DB migrations for finance | Missing | 12 migrations, none financial |
| Shared/production DB | Not performed or permitted | No approval; SQLite only at baseline |

Nothing was deleted from the baseline implementation. The kernel, money module, payment fail-closed stub and their assertions remain intact.

---

## 2. Current state after remediation (evidence-based)

All figures below come from commands executed in this task, not from earlier reports.

| Area | Current status | Executed evidence |
|---|---|---|
| Money primitives and kernel | **PASS** | Preserved unchanged; `tests/finance/test_ledger_money.py` 11 tests, `test_ledger_posting.py` 12, `test_ledger_reversal.py` 14, immutability 10, audit 7, integrity 9, idempotency 8 |
| Persistent schema and migration | **PASS (ephemeral PostgreSQL only)** | `e20261121fin` applied to throwaway PostgreSQL 18.7 cluster: `PORT=55491 TABLES=74 FINANCE_TABLES=22 PERMISSIONS=23`; head `e20261121fin` |
| Append-only enforcement | **PASS** | PostgreSQL triggers reject UPDATE/DELETE on journal entries/lines, ledger audit, payment status events and finance audit log; verified by raw SQL in `test_postgres_lifecycle.py` |
| Financial operations | **PASS** | Payments, refunds, chargebacks, commissions, settlements, COD, courier earnings, discount allocation, income/expense, periods, statements and reports implemented in `FinanceService` |
| RBAC / IDOR | **PASS (real auth)** | `test_rbac_idor_postgres.py`: 14 tests using real JWT/session/user/role/store rows in ephemeral PG; `get_current_user`/`get_admin_user` not overridden; Admin, Owner, Manager, staff, courier, customer and cross-store UUID cases covered |
| COD policy and maker-checker | **PASS** | `test_cod_variance_policy.py` 9 tests + PG lifecycle tests; exact stored variance journal posted only for `post_on_approval`, none for `investigate_only`; maker cannot approve; source fingerprint revalidated |
| Webhook security | **PASS (test provider only)** | Raw-byte HMAC, constant-time compare, timestamp/replay, event-ID idempotency, provider/intent binding, sequence ordering, redacted audit; production providers still require adapters/secrets |
| PostgreSQL lifecycle/concurrency | **PASS (ephemeral)** | `test_postgres_lifecycle.py`: 9 tests, including rollback, `FOR UPDATE NOWAIT`, concurrent same-key journal, refund/commission/settlement/courier/COD flows, independent SQL verification |
| Exports | **PASS** | UTF-8-BOM CSV; Arabic RTL searchable PDF with self-hosted OFL Amiri fonts; 5-page extraction test verifies real Unicode Arabic and no `?`/presentation forms |
| Finance test suite | **PASS (non-production)** | `133 passed, 621 warnings in 153.29s`, exit 0 |
| Dashboard upgrade | **PASS (static / non-production)** | `recharts@3.11.0`, `@tanstack/react-table@9.3.1`, `react-is@19.3.0` installed exactly; ledger-linked charts, reusable v9 table with search/sort/pagination/drill-down, RTL/a11y styles; `npx tsc --noEmit`, targeted `npx eslint`, `npx next build` all exit 0; static browser render verified with empty data; populated drill-down and real auth remain `BLOCKED` |
| Shared/production database | **UNTOUCHED** | Only random-port temporary PostgreSQL clusters and SQLite fixtures used; shared `127.0.0.1:55620` never contacted |
| Dependency audit triage | **PASS for production graph / dev-only advisories documented** | `npm audit --omit=dev --json` exit 0 with 0 vulnerabilities; initial `npm audit --json` exit 1 with 7 moderate dev-only transitive ESLint/tooling advisories; final dev-inclusive audit exit 0 with 0 vulnerabilities after the pinned `typescript-eslint@8.73.0` override; no bulk `audit fix` or version drift |
| Git writes | **NONE** | No `add`, `commit`, `push`, `reset`, `clean`, `stash`, `merge` or `cherry-pick` was executed |

Phase 9 changed these frontend files only: `app/manage/finance/finance-command-center.tsx`, `app/manage/finance/finance-data-table.tsx`, `app/manage/finance/finance-charts.tsx`, `app/manage/finance/finance-command-center.module.css`, `package.json`, `package-lock.json`. The table/chart wrappers are client components. All displayed values remain derived from finance API/ledger data; no fixture number or invented trend is rendered. TanStack Table v9 API was used (`tableFeatures`, `useTable`, `createColumnHelper`, `table.FlexRender`), not the v8 `useReactTable`/`getCoreRowModel` pattern.

---

## 3. Classification rules applied

- **Complete and proven:** executable code plus executed passing tests in this task.
- **Pass with hold:** implementation proven only against ephemeral/non-production infrastructure.
- **Pending:** researched and selected but not yet implemented or verified.
- **Blocked:** requires an external owner/operator/credential/approval; never silently substituted.

## 4. Documentation corrections made

The earlier reports had stale claims of `91` tests, ASCII-only PDFs, no PostgreSQL rehearsal, no real RBAC/Webhook evidence and an incorrect kernel file/line count. Those claims were contradicted by the commands above and are corrected in the five revised reports listed in `FINANCIAL_REMEDIATION_BASELINE.md`.
