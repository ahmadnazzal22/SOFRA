# SOFRA Financial Infrastructure — Phase 1 Secondary Worktree Audit

Date: 2026-11-20. Read-only audit (git status / ls-files / show / diff only). No worktree was modified.

## 1. Per-worktree inventory

| Worktree | Branch / HEAD | Financial findings | Unique? | Modification risk |
|---|---|---|---|---|
| `C:\dev\SOFRA\.worktrees\integration` | `integration/phase-closure`, `4e50e74` | **Working PayTabs card-payment stack**: `backend/app/services/payments.py` (modified, +442 lines; `PayTabsPaymentProvider` at `:215-433`, JOD 3dp quantisation `:59-73,145-171`, HMAC-SHA256 callback verification `:310-329`, request/query payloads `:269-353`, env fail-closed `:436-474`); `backend/app/services/order_payments.py:135-355` (idempotent attempt creation, one live attempt per order, provider-ref/amount/currency validation, paid finality); `backend/app/api/routes/payments.py:32-147` (initiate, signed callback with provider query reconciliation, return URL never trusted); `backend/app/models/ordering.py:64-117`; migration `d20261118_core_ordering.py:71-141` (`order_payments` table, `payment_method ∈ {cash_on_delivery, card}`); tests `test_paytabs_provider.py`, `test_core_ordering_payments_delivery.py`; wired in `main.py:16,97-98`. Own docs mark PayTabs **PARTIAL — merchant sandbox/live blocked**; older full-run log shows payment tests erroring at DB setup. | **Yes — largest financial implementation in the repo** | **HIGH**: active integration branch, ~100 uncommitted files, owner approval needed for PSP/settlement policy. Protected. |
| `C:\dev\SOFRA\.worktrees\sms-otp` | `feature/otp-sms-providers`, `98bba95` | Same 37-line payment stub; `otp_webhooks.py` is signed OTP delivery webhook, not payments. `docs/phase-closure/SOFRA_WS_E_ORDER_PRICE.md:3-18` states Decimal money, no floats, append-only audit for financial mutations. | No | MEDIUM: active OTP work. |
| `C:\dev\SOFRA-admin-dashboard` | `agent/admin-dashboard-backend`, `1617fe5` | Only catalog price-edit API/UI (`routes/partner.py:963-1007`, `lib/partner.ts:268-271`). No financial command center. | No | MEDIUM: active dashboard work. |
| `C:\dev\SOFRA-ai-assistant` | `agent/sofra-ai-assistant`, `2c893c0` | Same stub; roadmap Phase H (`PROJECT_ROADMAP.md:94-100`) and provider-approval dependency (`external_integrations.md:50`). | No | **HIGH**: stale HEAD, massive uncommitted tree. |
| `C:\dev\SOFRA-customer-ordering` | `agent/customer-ordering`, `4e50e74` | `services/customer_ordering.py:135-407` server-side price recomputation/quote revalidation with Decimal; `delivery_webhooks.py` HMAC for **delivery status**, not money; migration `d20261118_customer_ordering.py`. | Partial (pricing flow only) | MEDIUM-HIGH: active workstream. |
| `C:\dev\SOFRA-email-otp` | **detached** `2c893c0` | **Working COD subsystem**: `services/cod.py:45-215` (per-courier reconciliation `collected_total − settled_total`, role-gated settlement, overpayment rejection); `api/routes/cod.py:20-67`; `schemas/cod.py`; migration `j20261127_cod_reconciliation.py:30-96` (`courier_cash_settlements`, `Numeric(10,3)`, JOD, append-only settlement ledger); `deliveries.py:1986-2040` COD confirmation sets `order.payment_status="paid"`; `tests/test_cod_reconciliation.py:99-178`. Own acceptance report claims 4 COD tests + live check and migration upgrade/downgrade applied to `sofra_test`. | **Yes — only COD reconciliation/custody implementation** | **HIGH**: detached HEAD, huge uncommitted tree, future-dated migration (`2026-11-27`), financial settlement logic. |
| `C:\dev\SOFRA-production-infra` | `agent/production-infra`, `4e50e74` | No financial code; evidence says PSP account is a blocker and payment was simulated fail-closed. | No | MEDIUM: protected infra work. |
| `C:\dev\SOFRA-restaurant-catalog` | `agent/restaurant-catalog`, `4e50e74` | **Money precision widening**: `d20261118_catalog_money_precision.py:28-42,55-60` widens 8 money columns to `Numeric(12,3)` (branches.delivery_fee, branch_items.price, source_catalog_items.price_amount, orders subtotal/delivery_fee/total, order_items unit_price/line_total), lossless, with rollback SQL and DB/ORM tests. Main remains `Numeric(10,3)`. | **Yes — schema divergence** | MEDIUM-HIGH: active catalog workstream. |
| `C:\dev\SOFRA-restaurant-data` | `agent/restaurant-data-ingestion`, `9feb3df` | Price provenance/snapshots only (`PROVENANCE_AND_LICENSING_REGISTER.md:64-66`, `restaurant_data_pipeline.md:52-56`). Historical order prices are not rewritten. | Partial | MEDIUM. |
| `C:\dev\SOFRA.worktrees\attachment-pasted-text-1` | `agents/attachment-pasted-text-1`, `2c893c0` | Only literal KORSERA artifact in any worktree: untracked **empty** `docs/KORSERA_EXECUTION_REPORT.md` (0 bytes). No dashboard, no code. | Placeholder only | HIGH: reserved worktree; do not modify. |

## 2. Cross-worktree synthesis

- **No KORSERA implementation, no double-entry ledger, no commission engine, no restaurant/courier settlement (beyond courier cash settlements), no payout engine, no Financial Command Center dashboard exists anywhere in the repository.**
- Three *implemented but uncommitted and protected* financial components exist:
  1. PayTabs card-payment adapter/order integration (integration worktree) — live provider blocked on merchant onboarding; own status PARTIAL.
  2. COD reconciliation/courier cash settlement (email-otp worktree, detached HEAD) — self-contained with recorded test claims.
  3. `Numeric(12,3)` money widening (restaurant-catalog worktree) — lossless and reversible, but not applied to main.
- “Implemented” means source files, schemas, migrations and tests were read in `05-component-assessment.md`; recorded pass counts were **not** re-executed and are not treated as independently verified results.
- All three are outside the main worktree, uncommitted, and belong to active/detached workstreams. They must not be modified without explicit authorization.

## 3. Owner decision (2026-11-20)

The owner answered: **reuse all three components in principle** as potential foundations for KORSERA, subject to mandatory rules:

1. Do not modify, move, copy, cherry-pick, merge, reset, clean, commit or otherwise alter any of the three protected source worktrees.
2. Perform strictly read-only inspection in the original worktrees.
3. Verify the actual implementation, file paths, APIs, database models, migrations, dependencies, test coverage, test results and git state — **do not classify a component as working based only on previous reports**.
4. Evaluate compatibility with KORSERA's target architecture (double-entry ledger, payment lifecycle, COD custody/reconciliation, courier settlements, refunds, commissions, financial audit trail).
5. Identify shared dependencies and conflicts, especially the `Numeric(12,3)` widening; verify precision, rounding, currency handling and compatibility with existing records.
6. Produce a component-by-component reuse/integration assessment with exact source files, required adaptations, risks, dependencies and integration sequence.
7. Keep PayTabs credentials and live operations out of testing; use isolated infrastructure and mocks.
8. No unnecessary duplication; if a component is unsuitable, explain precisely why and propose the smallest safe alternative.

**Critical constraint:** do not begin integration or change any source worktree yet. First deliver the verified assessment and proposed integration plan. Actual integration into an explicitly authorized KORSERA worktree requires further owner approval.

## 4. Decision record

- Status: **assessment complete; integration NOT authorized yet**.
- Verification deliverables completed: `05-component-assessment.md` (PayTabs + COD + precision) and `06-precision-policy.md`.
- Verified reuse decisions: PayTabs **ADAPT**, COD **ADAPT**, precision policy **ADOPT `NUMERIC(12,3)` as proposed canonical / RE-AUTHOR migration**. No component was moved, copied or cherry-picked.
- No tests were executed in this assessment; recorded logs and reports are explicitly marked as recorded evidence, not reproduced results.
- Main worktree precision remains `Numeric(10,3)`; no schema change will be applied without explicit approval.
- No source worktree, git state, database, credential or provider account was altered. Only `docs/archive/2026-11-20-financial-research/*.md` files in main were written.

Implementation of domains that exist nowhere (double-entry ledger, commissions, payouts, financial permissions, reconciliation framework, webhook deduplication for finance) is not part of this assessment stop; it will be sequenced after the owner approves the integration plan.
