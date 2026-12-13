# SOFRA Financial Infrastructure — Phase 1 Existing-System Audit

Date: 2026-11-20. Read-only audit; no files, git state, databases or external systems were modified.

## 1. Scope and safety

- Main worktree `C:\dev\SOFRA` audited in full for payment/financial code, execution paths, tests, config and docs.
- Supporting infrastructure (DB/migrations/test/auth/audit/deployment) audited separately.
- Ten secondary worktrees are being audited separately; findings will be appended in §7 when that audit completes.
- The main worktree contains substantial uncommitted and untracked work; **none of it was touched**. Protected worktrees were not modified.

## 2. What exists and works

| Area | Evidence |
|---|---|
| Order quoting/creation with server-side pricing | `backend/app/api/routes/orders.py:41-80`; `backend/app/services/orders.py:262-346,408-520`. JOD-only enforcement (`services/orders.py:307-321`), money cap `Decimal("9999999.999")` (`services/orders.py:44,335-339`), quote fingerprint/TTL (`services/orders.py:46,196-237,534-556`). |
| Order idempotency | `Idempotency-Key` header (`routes/orders.py:53`), key validation + advisory lock + duplicate replay (`services/orders.py:73-83,421-447`), unique `(customer_id, idempotency_key)` (`models/orders.py:53-57`). |
| Test-only safety gates | Router dependency `require_test_environment` (`routes/orders.py:35-38`, `deps.py:22-32`); DB guard `current_database() == "sofra_test"` (`services/orders.py:49-54`). |
| Money precision | `Numeric(10,3)` on order totals and item lines (`models/orders.py:92-94,151-153`), branch prices/delivery fee (`models/catalog.py:145,326`), staging prices (`models/catalog_sources.py:167`). Exact `Decimal` round-trip demonstrated in catalog ingestion tests. |
| Order state machine | Allowed transitions (`services/orders.py:31-40`), status updates (`641-681`), cancellation request/approval (`699-856`), immutable `OrderEvent` history (`models/orders.py:158-191`). |
| Auth, roles, permissions | 120-second JWT with refresh-session check and admin MFA (`core/auth_settings.py:46-112`, `api/deps.py:45-107`); store permission catalogue and deterministic UUID5 seeding (`services/store_permissions.py:8-110`, `c20261112_permission_seed.py:33-104`). |
| Append-only audit | `AuthAuditLog` model and DB triggers blocking UPDATE/DELETE/TRUNCATE (`c20261112_audit_append_only.py:39-79`); `record_event()` rejects credential-like detail keys (`services/audit.py:11-66`). |
| Migration safety | Allowlist `{sofra_test, sofra_dev}`, `SOFRA_TESTING` hard block, live DB-name verification, dev confirmation requirement (`app/db/migration_target.py:49-85`, `migrations/env.py:48-104`). |
| Fail-closed provider boundary | `services/payments.py:9-37` — minimal `PaymentIntentRequest`/`PaymentIntent`/`PaymentProvider` protocol; `get_payment_provider()` always raises `PaymentProviderNotConfigured`. Test pins this (`tests/test_payment_provider.py:9-14`). |

## 3. What is incomplete / stubbed / disconnected (main worktree)

- **Payment orchestration:** no router, no concrete adapter, no config, no capture/void/refund, no webhook endpoint, no retry/timeout policy, no reconciliation. `app/main.py:5-26` has no finance router.
- **Order payment status:** only ever set to `"unpaid"` (`services/orders.py:481`); no path writes `pending`, `paid`, `failed` or `refunded`. Tests assert only `unpaid` (`tests/test_orders_integration.py:176,444`).
- **Refunds/cancellations:** cancellation changes order status only (`services/orders.py:834`); no refund table, amount, event type, endpoint, or provider refund.
- **Ledger/accounting:** no chart of accounts, journal entries, lines, periods, balances or integrity checks anywhere in main `backend/app`.
- **COD:** only assistant refusal text (`services/assistant_nlu.py:1265-1269`) and eval case `unapproved_cash_payment` (`evals/assistant_conversations.json:1671-1677`). No cash custody, handover, reconciliation or dispute logic.
- **Commissions/settlements/payouts:** absent.
- **Permissions:** no finance/payment/refund/payout/settlement permission keys; `reports.read` is the only finance-adjacent store permission.
- **Audit integration:** `record_event()` is unused by order/payment services; order events use a separate `OrderEvent` table.
- **Quote confirmation gaps:** frontend path in `app/components/conversation/conversation-app.tsx:337-352` forwards only `X-Expected-Order-Total`, not quote fingerprint/expiry; no tests for fingerprint mismatch/expiry.
- **Precision decision:** reports recommend widening money to `Numeric(12,3)` but it is **not approved or executed**; no `CLAUDE.md` exists to confirm authority (`SOFRA_PHASE_DG_FINAL_DESIGN.md:113-123`, `SOFRA_PROJECT_CONTEXT_REPORT.md:284,309,439`). Finance work must not silently widen existing order/catalog columns.
- **No KORSERA implementation or financial Command Center dashboard** exists in the main tree; no documented deferral decision for the latter exists here (the user's instruction is the authoritative source for that deferral).

## 4. What is duplicated/disconnected

- Evidence reports under `docs/evidence/` describe a different worktree (`.worktrees/integration`, branch `integration/phase-closure`) containing `backend/app/api/routes/payments.py`, `backend/app/models/ordering.py`, `backend/app/services/order_payments.py`, `backend/migrations/versions/d20261118_core_ordering.py`, `backend/tests/test_paytabs_provider.py` and `backend/tests/test_core_ordering_payments_delivery.py`. Those files are **not present in main**; they are separate worktree work. Fintech reports mention PayTabs sandbox/live verification as owner-required. This must be examined in the worktree audit before any implementation to avoid duplicating a working component.
- Permission seeding is duplicated between `c20261112_permission_seed.py` and `d20261111_catalog.py:259-274` intentionally (so Phase D did not depend on Phase C). Finance seeding should follow the same idempotent `ON CONFLICT DO NOTHING` pattern.

## 5. What must be reused

1. Fail-closed `PaymentProvider` protocol and its dataclasses (backward-compatible extension points).
2. Server-side pricing/quote logic in `services/orders.py` — never reimplement price calculation in finance services.
3. Order idempotency pattern (validation + advisory lock + unique constraint) for finance idempotency.
4. Test-environment and `sofra_test` database guards on every new financial route/service.
5. Existing audit `record_event()` and append-only trigger pattern.
6. Existing permission UUID5 namespace and idempotent seed pattern.
7. Existing `Numeric(10,3)` money type for compatibility; proposed canonical for KORSERA is `Numeric(12,3)` (see `06-precision-policy.md`), but main must not be widened or silently migrated without explicit approval.
8. Migration target guards and two-head merge strategy.

## 6. What must be redesigned / built fresh

- Payment intent/attempt orchestration, state machines, provider adapter registry, webhook verification and deduplication, outbox, retries.
- Immutable double-entry ledger with chart of accounts, periods, balanced postings, reversals, hash chain and integrity checks.
- COD lifecycle, commission snapshots, refunds, restaurant/courier settlements, payouts, reconciliation, alerts and financial permissions.

## 7. Secondary worktree audit — summary

Full details in `docs/archive/2026-11-20-financial-research/04-worktree-audit.md`.

- **Working PayTabs card-payment stack** exists uncommitted in `.worktrees/integration` (adapter, signed callbacks, provider-query reconciliation, order linkage, model, migration, tests, wired router). Its own docs mark it PARTIAL and blocked on merchant sandbox/live onboarding.
- **Working COD reconciliation + courier cash settlement ledger** exists uncommitted in `C:\dev\SOFRA-email-otp` (detached HEAD): service, routes, schema, migration, tests, and COD confirmation setting `order.payment_status="paid"`.
- **`Numeric(12,3)` money-precision widening** exists uncommitted in `C:\dev\SOFRA-restaurant-catalog` with rollback SQL and tests; main is still `Numeric(10,3)`.
- **No ledger, commission engine, restaurant/courier payout engine, KORSERA domain, or Financial Command Center dashboard exists in any worktree.**
- All three components live in protected/in-progress worktrees and cannot be modified without authorization. A reuse decision is recorded in §3 of `04-worktree-audit.md` and has been escalated to the owner.

Domains with no existing implementation anywhere (double-entry ledger, commissions, payouts, financial permissions, reconciliation framework, webhook dedup for finance) are safe to implement now under any decision, provided the design leaves integration seams for the three worktree components.
