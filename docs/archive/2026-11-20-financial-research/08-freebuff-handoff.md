# SOFRA / KORSERA Financial Engineering — Technical Handoff to Freebuff

Date: 2026-11-20.

Owner instruction: the financial assessment is a **handoff to Freebuff**. OpenCode does **not** implement financial functionality.

## 0. Ownership boundaries

| Owner | Scope |
|---|---|
| **OpenCode** | Delivery, promotions, discounts, loyalty |
| **Freebuff** | Payments, money, KORSERA financial engineering |
| **Claude Code** | SOFRA AI Assistant |

This document transfers the verified assessment and decisions to Freebuff. It does not authorize OpenCode to implement financial functionality.

## 1. Safety and change record

- This handoff is **documentation-only**.
- The only new file is `docs/archive/2026-11-20-financial-research/08-freebuff-handoff.md` in `main`.
- Existing documentation and evidence are intact and unchanged by this handoff.
- Protected source worktrees were not modified, moved, copied, cherry-picked, merged, reset, cleaned or deleted.
- No Git write operation was performed: no commit, push, stash, checkout, branch change, cherry-pick, merge, reset or clean.
- No database, migration, credential, provider account or test environment was touched.
- No tests were executed by OpenCode during the assessment or handoff.

Reference-only source worktrees:

| Worktree | Branch / HEAD | Status |
|---|---|---|
| `C:\dev\SOFRA\.worktrees\integration` | `integration/phase-closure`, `4e50e74d506e13257df8ee47e1987b70f3c341db` | Reference only; payment work uncommitted |
| `C:\dev\SOFRA-email-otp` | detached `2c893c071228bc9effe8c988757d7cab1f0e11d3` | Reference only; COD work untracked |
| `C:\dev\SOFRA-restaurant-catalog` | `agent/restaurant-catalog`, `4e50e74d506e13257df8ee47e1987b70f3c341db` | Reference only; precision widening uncommitted |
| `C:\dev\SOFRA` | `master`, `2c893c071228bc9effe8c988757d7cab1f0e11d3` | Documentation handoff only |

## 2. Accepted handoff decisions

Freebuff receives the following owner-approved decisions and requirements.

### 2.1 PayTabs

- Preserve the existing adapter as a **reference implementation only**.
- Do not transplant the integration worktree's migration history or order-payment service as production financial authority.
- Freebuff must adapt PayTabs to the canonical KORSERA architecture and explicitly address:
  - webhook deduplication;
  - provider idempotency;
  - callback verification;
  - transaction state transitions;
  - refunds;
  - capture;
  - void;
  - reconciliation.
- Main's fail-closed payment stub and its test must remain compatible unless Freebuff proposes and obtains a deliberate replacement.

### 2.2 COD

- Reuse the delivery subsystem's **operational events** where appropriate.
- Keep financial collection, cash custody, reconciliation, disputes and ledger posting **inside KORSERA**.
- COD must not become a separate accounting system.
- No delivery table or `order.payment_status` string may be treated as authoritative financial truth.

### 2.3 Money precision

- Adopt `NUMERIC(12,3)` as the **proposed canonical precision** for monetary database columns.
- Before implementation, Freebuff must verify:
  - complete column coverage;
  - `Decimal` handling;
  - API schemas;
  - runtime limits;
  - rounding rules;
  - historical compatibility;
  - migration safety.
- Main remains `NUMERIC(10,3)` until Freebuff's approved migration is executed in an authorized KORSERA worktree.

### 2.4 Ledger-first architecture

- The double-entry ledger must precede payment and COD integration.
- All financial movements must be:
  - traceable to a source event;
  - balanced;
  - auditable;
  - safely reversible through proper compensating entries.
- Posted journal entries and lines are immutable; corrections are reversals/adjustments, never in-place rewrites.

### 2.5 Permissions

- Freebuff must propose a complete finance RBAC and separation-of-duties model **before implementation**.
- The model must cover requester/approver separation, poster/reverser separation, payout executor/approver separation, finance audit and bounded roles.

### 2.6 Migrations

- Re-author migrations against the **authorized KORSERA baseline**.
- Do not transplant incompatible migration histories.
- Do not introduce duplicate provenance structures.
- `d20261117provimport` and `d20261118provimport` must not both be ported.

### 2.7 Testing

- Use isolated databases only.
- Report actual test execution separately from historical recorded results.
- No unexecuted test may be marked passed.

### 2.8 Providers

- No PayTabs sandbox/live transactions.
- No merchant credentials.
- No external provider activation.
- All require separate approval.

### 2.9 Dashboard

- Financial Command Center is the **final feature**.
- Build it after all financial services, APIs, ledger, COD, refunds, commissions, settlements and integrations are complete.
- Schedule it immediately before final system testing.

## 3. Evidence index

| Document | Purpose |
|---|---|
| `docs/archive/2026-11-20-financial-research/00-phase1-audit.md` | Main-worktree baseline; fail-closed stub; missing finance domains |
| `docs/archive/2026-11-20-financial-research/01-github-research.md` | OSS research; no new core dependency recommended |
| `docs/archive/2026-11-20-financial-research/02-architecture.md` | Draft canonical architecture; finance modules, APIs, events, transaction boundaries |
| `docs/archive/2026-11-20-financial-research/03-security.md` | Threat/control assessment |
| `docs/archive/2026-11-20-financial-research/04-worktree-audit.md` | Protected-worktree inventory and owner decision record |
| `docs/archive/2026-11-20-financial-research/05-component-assessment.md` | Verified PayTabs/COD/precision assessment; reuse decisions; integration sequence |
| `docs/archive/2026-11-20-financial-research/06-precision-policy.md` | Complete money inventory; `NUMERIC(12,3)` policy and migration plan |
| `docs/archive/2026-11-20-financial-research/07-verification-register.md` | Status register; actual results must be recorded there |

Historical logs and reports in protected worktrees are evidence of claims only. They were not re-executed and must not be represented as current test results.

---

# 4. Verified reference implementation: PayTabs

Source: `C:\dev\SOFRA\.worktrees\integration`.

## 4.1 Reference files

| Concern | Path / lines | Verified facts |
|---|---|---|
| Provider adapter | `backend/app/services/payments.py:215-433` | `PayTabsPaymentProvider`; real HTTP calls to `/payment/request` and `/payment/query` via shared stdlib transport |
| Amount formatting | `backend/app/services/payments.py:59-73,145-171` | JOD exponent 3; `ALLOWED_CURRENCIES={"JOD"}`; `ROUND_HALF_UP`; excess precision rejected |
| Create intent | `backend/app/services/payments.py:269-308` | Payload includes `profile_id`, `tran_type=sale`, `tran_class=ecom`, `cart_id=order_id`, `cart_currency`, `cart_amount`; requires `tran_ref` |
| Query | `backend/app/services/payments.py:331-353` | `POST /payment/query`; rejects mismatched `tran_ref`; exposes amount/currency/cart reference |
| Callback HMAC | `backend/app/services/payments.py:310-324` | HMAC-SHA256 over raw body; `hmac.compare_digest` |
| Config/fail-closed | `backend/app/services/payments.py:436-474` | `PAYMENTS_PROVIDER`, `PAYTABS_PROFILE_ID`, `PAYTABS_SERVER_KEY`, region/URL/callback/return/timeout/attempts |
| Transport | `backend/app/services/payments.py:371-433` | Authorization header, 64 KiB response cap, bounded retries on OSError/TimeoutError and 429/5xx, no secret in errors |
| Orchestration | `backend/app/services/order_payments.py:135-397` | Idempotent attempt creation, one live attempt per order, provider-query reconciliation, amount/currency/cart checks |
| Model | `backend/app/models/ordering.py:64-117` | `OrderPayment`; unique `(order_id, idempotency_key)`, unique `provider_reference` |
| Migration | `backend/migrations/versions/d20261118_core_ordering.py:18-19,71-141` | `revision="d20261118ordering"`, `down_revision="d20261117merge"`; creates `order_payments` and delivery tables |
| Routes | `backend/app/api/routes/payments.py:29-147` | Initiate, poll, callback, return |
| App wiring | `backend/app/main.py:16,97` | Router included in reference worktree only |
| Tests | `backend/tests/test_paytabs_provider.py`; `backend/tests/test_core_ordering_payments_delivery.py:313-561` | 29 provider cases via scripted transport; 31 core tests via `FakePayTabs`; no provider network |

## 4.2 Existing API surface

| Method | Path | Auth | Behavior |
|---|---|---|---|
| `POST` | `/orders/{order_id}/payments` | Bearer, customer/order owner | Requires `Idempotency-Key` header; creates `OrderPayment` and calls PayTabs; returns `201 PaymentAttemptResponse` |
| `GET` | `/orders/{order_id}/payment` | Bearer, owner-scoped | Returns latest attempt; reconciles active/unknown attempts through provider query |
| `POST` | `/payments/paytabs/callback` | Unauthenticated; HMAC `Signature` header | Verifies raw body, reads `tran_ref`, reconciles with provider query, returns `ok`/`ignored` |
| `GET` | `/payments/paytabs/return?tran_ref=...` | Unauthenticated | HTML return page; triggers authoritative provider query for known `tran_ref` |

The payment router has no test-environment guard in the reference worktree. KORSERA finance routes must apply the project's test-environment guard where applicable.

## 4.3 Existing model and constraints

`order_payments` (`backend/app/models/ordering.py:64-117`):

- `id` UUID PK.
- `order_id` FK `orders.id ON DELETE RESTRICT`.
- `provider` default `paytabs`.
- `provider_reference` unique.
- `cart_reference` NOT NULL.
- `amount Numeric(10,3)`, check `amount > 0`.
- `currency String(3)`, default/check `JOD`.
- `status` whitelist: `created`, `pending`, `paid`, `failed`, `expired`, `cancelled`, `unknown`.
- `checkout_url`, `idempotency_key`, `failure_reason`, timestamps, `paid_at`.
- Unique `(order_id, idempotency_key)`.
- Indexes `(order_id, created_at)` and `(status, created_at)`.
- No `version_id`, `expires_at`, request fingerprint, normalized provider error code, raw event payload, webhook event id, or intent/attempt split.

## 4.4 Environment variables in reference

Read directly with `os.getenv` in `payments.py`, not centralized settings:

- `PAYMENTS_PROVIDER`
- `PAYTABS_PROFILE_ID`
- `PAYTABS_SERVER_KEY`
- `PAYTABS_REGION`
- `PAYTABS_API_URL`
- `PAYMENTS_CALLBACK_URL`
- `PAYMENTS_RETURN_URL`
- `PAYMENTS_TIMEOUT_SECONDS`
- `PAYMENTS_MAX_ATTEMPTS`

These variables are absent from `.env.example`. Freebuff must move provider configuration into approved settings/secrets handling with no real values committed.

## 4.5 Reference test evidence — not reproduced

| Evidence | Recorded claim |
|---|---|
| `backend/.pytest-tmp/run-int-final.log` | `969 passed, 4 skipped` |
| `docs/evidence/SOFRA_INDEPENDENT_FINAL_AUDIT_REPORT.md` | focused `test_paytabs_provider.py`: `29 passed` |
| `docs/evidence/SOFRA_DELIVERY_DRIVER_WORK_RECORD.md` | focused `test_core_ordering_payments_delivery.py`: `31 passed` |
| Implementation reports | PayTabs sandbox/live blocked by missing merchant credentials |

OpenCode did not execute these tests. Freebuff must re-run its own tests on isolated infrastructure and record actual output separately.

## 4.6 Gaps Freebuff must close

1. **Provider idempotency:** stored idempotency key is not sent to PayTabs (`payments.py:276-281`); DB failure after provider success can create a new `tran_ref` on retry.
2. **Webhook dedup:** no timestamp, nonce, freshness window, `webhook_events` table, provider event id or payload hash.
3. **Callback verification:** raw-body HMAC is present, but must be extended to KORSERA `verify_webhook(raw_body, headers) -> VerifiedEvent`.
4. **State transitions:** `_apply_provider_status()` has no declared whitelist; `failed/cancelled/expired → paid` is not explicitly rejected.
5. **Refund/capture/void:** absent; must be designed with provider capability checks and ledger postings.
6. **Reconciliation:** provider query validates cart/amount/currency only when fields are returned; no batch reconciliation sweep.
7. **Return endpoint:** unauthenticated `tran_ref` knowledge can trigger provider query and state write.
8. **Locks:** order row lock is held across the outbound provider call.
9. **Configuration:** partial config can surface as unhandled 500; provider URL allows any HTTPS host.
10. **Unused scaffolding:** `callback_signature`, `reconcile_by_provider_reference`, `constant_time_signature_matches`, `sha256_hex`, dead `_TERMINAL`.

## 4.7 Freebuff adaptation direction

- Keep the fail-closed provider boundary and JOD amount formatting behavior as a reference.
- Introduce KORSERA `payment_intents`, `payment_attempts`, `webhook_events`, `idempotency_keys` and `financial_outbox`.
- Implement explicit intent/refund/attempt state machines with declared transitions.
- Verify webhooks with raw-body HMAC, timestamp freshness, nonce/event id and constant-time comparison.
- Compare provider amounts in minor units; mismatch is a hard failure.
- Add provider-side idempotency or a proven recovery path for “provider succeeded, DB failed”.
- Move outbound provider calls outside held DB row locks.
- Add refund/capture/void support with normalized provider errors and ledger templates.

---

# 5. Verified reference implementation: COD

Source: `C:\dev\SOFRA-email-otp`.

## 5.1 Reference files

| Concern | Path / lines | Verified facts |
|---|---|---|
| Reconciliation | `backend/app/services/cod.py:45-131` | Per-courier `collected_total − settled_total`; net cash uses `cod_amount_collected − COALESCE(cod_change_given,0)` |
| Settlement | `backend/app/services/cod.py:141-215` | Store-scoped settlement; `orders.manage`; amount `<= outstanding` |
| COD confirmation | `backend/app/services/deliveries.py:1986-2068` | Locked delivery, version check, amount validation, sets `payment_status="paid"`, appends delivery event |
| Delivery guard | `backend/app/services/deliveries.py:983-992` | `delivered` refused while COD order unpaid |
| Lock/profile helpers | `backend/app/services/deliveries.py:772-796,750-766` | `SELECT ... FOR UPDATE`; active courier profile ownership check |
| Routes | `backend/app/api/routes/cod.py:20-67`; `backend/app/api/routes/deliveries.py:240-257` | Reconciliation, settlement and COD confirm endpoints |
| Schemas | `backend/app/schemas/cod.py:12-50`; `backend/app/schemas/ordering.py:111-117` | `Decimal`, 3 decimals, `max_digits=10` |
| Model | `backend/app/models/ordering.py:167-264,342-390` | `Delivery` COD columns; `CourierCashSettlement` described append-only but not enforced |
| Migration | `backend/migrations/versions/j20261127_cod_reconciliation.py:24-25,30-96` | `revision="j20261127cod"`, `down_revision="i20261126dfp"`; future-dated |
| Tests | `backend/tests/test_cod_reconciliation.py:42-199`; `test_delivery_dispatch.py:216-261`; `test_delivery_journey_e2e.py:229-304` | Real DB fixtures; no COD-specific mocks |

## 5.2 Existing API surface

| Method | Path | Permission | Behavior |
|---|---|---|---|
| `POST` | `/courier/deliveries/{delivery_id}/cod/confirm` | Active assigned courier | Request: `amount_collected`, `change_given`, `version`; sets COD fields, `payment_status="paid"`, delivery event |
| `GET` | `/stores/{store_id}/cod/reconciliation` | `orders.read` | Query: `period_start`, `period_end`; returns per-courier collected/settled/outstanding |
| `POST` | `/stores/{store_id}/cod/couriers/{courier_id}/settlements` | `orders.manage` | Creates `courier_cash_settlements` row; `201` |

No COD router uses `require_test_environment`. KORSERA finance routes must apply the appropriate guard.

## 5.3 Existing model and constraints

`deliveries` additions (`j20261127_cod_reconciliation.py:30-48`):

- `cod_amount_collected Numeric(10,3)` nullable, nonnegative check.
- `cod_change_given Numeric(10,3)` nullable, nonnegative check.
- `cod_collected_at timestamptz` nullable.
- No `change <= collected` constraint.
- No tie to order total.
- No unique constraint on COD confirmation.

`courier_cash_settlements` (`j20261127_cod_reconciliation.py:50-96`):

- `id`, `store_id`, `courier_id`, `amount Numeric(10,3)`, `currency='JOD'`, `period_start`, `period_end`, `recorded_by_user_id`, `notes`, `created_at`.
- Checks: `amount > 0`, `period_end > period_start`, `currency = 'JOD'`.
- Non-unique index `(store_id, courier_id, created_at)`.
- No unique business key, idempotency key, `version_id`, audit row, ledger link or immutability trigger.

## 5.4 Operational pieces appropriate for reuse

Freebuff may reuse these operational concepts:

- `delivery_events` as an operational event source, but not as financial truth.
- `delivered`-blocked-until-COD-confirmed guard.
- Assigned-courier ownership check.
- Version check and `SELECT ... FOR UPDATE` on the delivery.
- Net-of-change reconciliation formula.

## 5.5 KORSERA boundary

Financial authority must live in KORSERA:

- `cod_collections` with expected/collected amounts, currency, status, evidence and actor.
- `cash_handovers` with from/to actor, discrepancy amount, approval and status.
- `cod_disputes` with reason, resolution and resolver.
- Journal posting templates:
  - `cod_collected`;
  - `cod_handover`;
  - `settlement_paid`;
  - `reversal`/compensating adjustment.
- Ledger-derived custody balances, not mutable balance columns in delivery tables.

`courier_cash_settlements` and `deliveries.cod_*` must not be treated as an independent accounting system.

## 5.6 Gaps Freebuff must close

1. No delivery-status gate at confirmation; courier can confirm immediately after assignment.
2. Over-collection allowed; only `amount_collected >= total − change_given` enforced.
3. No `change_given <= amount_collected` constraint.
4. No settlement idempotency or unique key.
5. No lock around overpayment check; concurrent settlements can both pass.
6. Settlements filtered by `created_at`, not stored period fields; overlaps/back-dating can double count.
7. Negative outstanding possible.
8. Couriers with no collection row are omitted from totals.
9. COD confirmation can overwrite prior cash with a fresh version.
10. `payment_status="paid"` set directly; no order-level payment event.
11. No finance audit record, reason, request id, IP/UA or approval.
12. No dispute, shortage/excess, partial collection or courier acknowledgement.
13. Hardcoded JOD and `Numeric(10,3)`.
14. Mixed naive/aware datetime inputs can raise before validation.
15. `j20261127cod` is future-dated relative to 2026-11-20.

## 5.7 Reference test evidence — not reproduced

- `test_cod_reconciliation.py`: 4 real-DB tests for paid-before-delivered, net math, over-settlement/store scoping, inverted period.
- `test_delivery_journey_e2e.py`: full COD journey.
- `docs/DELIVERY_ACCEPTANCE_REPORT.md` claims `878 passed, 12 skipped` and `24/24` live check.
- No raw pytest stdout/JUnit log for those exact claims was found.
- OpenCode did not execute these tests.

---

# 6. Money precision handoff

## 6.1 Proposed canonical policy

- `NUMERIC(12,3)` for genuine money columns.
- Python `Decimal`; no `float` in financial paths.
- JOD exponent 3.
- At most three fractional digits; reject extra precision rather than silently rounding.
- Internally derived values use `ROUND_HALF_UP` to `0.001`.
- Explicit currency on financial records.
- Single currency per journal entry; no implicit FX.
- Boundary: `999,999,999.999`.
- Historical values are not rewritten; corrections are reversals/adjustments.

## 6.2 Eight main columns covered by the catalog candidate

All currently `Numeric(10,3)` in main:

| Table.column | Evidence |
|---|---|
| `branches.delivery_fee` | `backend/app/models/catalog.py:145`; `d20261114_zarqa_test_catalog.py:61` |
| `branch_items.price` | `backend/app/models/catalog.py:326`; `d20261111_catalog.py:238` |
| `source_catalog_items.price_amount` | `backend/app/models/catalog_sources.py:167`; `d20261111_source_staging.py:157` |
| `orders.subtotal` | `backend/app/models/orders.py:92`; `d20261115_order_lifecycle.py:36` |
| `orders.delivery_fee` | `backend/app/models/orders.py:93`; `d20261115_order_lifecycle.py:37` |
| `orders.total` | `backend/app/models/orders.py:94`; `d20261115_order_lifecycle.py:38` |
| `order_items.unit_price` | `backend/app/models/orders.py:151`; `d20261115_order_lifecycle.py:134` |
| `order_items.line_total` | `backend/app/models/orders.py:153`; `d20261115_order_lifecycle.py:136` |

Catalog candidate:

- `C:\dev\SOFRA-restaurant-catalog\backend\migrations\versions\d20261118_catalog_money_precision.py`
- `revision = "d20261118moneyprecision"` (`:23`)
- `down_revision = "d20261117merge"` (`:24`)
- Shared 8-column list at `:30-39`
- `OLD_TYPE = Numeric(10,3)`, `NEW_TYPE = Numeric(12,3)` at `:41-42`
- Rollback SQL: `backend/migrations/rollbacks/d20261118_catalog_money_precision_down.sql:1-22`
- Recorded evidence only: `backend/test-results/final_backend4.log` ends `811 passed, 4 skipped`.

## 6.3 Twelve uncovered money columns

| Table.column | Source |
|---|---|
| `order_payments.amount` | integration `backend/app/models/ordering.py:96`; email-OTP `backend/app/models/ordering.py:99` |
| `assistant_order_confirmations.total` | integration `backend/app/models/assistant.py:179` |
| `branches.delivery_base_fee` | email-OTP `backend/app/models/catalog.py:188` |
| `branches.delivery_per_km_fee` | email-OTP `backend/app/models/catalog.py:189` |
| `order_quotes.subtotal` | email-OTP `backend/app/models/orders.py:250` |
| `order_quotes.delivery_fee` | email-OTP `backend/app/models/orders.py:251` |
| `order_quotes.total` | email-OTP `backend/app/models/orders.py:253` |
| `order_quote_items.unit_price` | email-OTP `backend/app/models/orders.py:335` |
| `order_quote_items.line_total` | email-OTP `backend/app/models/orders.py:337` |
| `deliveries.cod_amount_collected` | email-OTP `backend/app/models/ordering.py:242` |
| `deliveries.cod_change_given` | email-OTP `backend/app/models/ordering.py:243` |
| `courier_cash_settlements.amount` | email-OTP `backend/app/models/ordering.py:374` |

## 6.4 Runtime/schema alignment required

- `_MAX_MONEY = Decimal("9999999.999")`:
  - main `backend/app/services/orders.py:44,335-339`
  - catalog `backend/app/services/orders.py:45,310-314`
  - integration `backend/app/services/orders.py:45,351`
- Importer cap `amount >= Decimal("10000000")` at `backend/app/services/catalog_source_import.py:107` in all worktrees.
- Pydantic `max_digits=12, decimal_places=3` exists in catalog `backend/app/schemas/catalog.py:313` and `assistant.py:70-71`.
- Main/integration/email-OTP money schemas remain 10/3 or unconstrained:
  - main `schemas/catalog.py:286`, `assistant.py:72-73`
  - integration `schemas/catalog.py:313`, `assistant.py:108-109`
  - email-OTP `schemas/cod.py:36`, `schemas/ordering.py:114-115`
- ORM tests asserting precision 10 exist in main/integration/email-OTP `backend/tests/test_catalog_models.py:39-40`; catalog asserts 12.
- Only integration provider formatting uses `ROUND_HALF_UP` with extra-precision rejection (`payments.py:145-171`).

## 6.5 Freebuff verification gate before implementation

Freebuff must produce a coverage matrix proving:

- every genuine money column is `NUMERIC(12,3)` after the approved migration;
- non-money numeric columns are excluded;
- all ORM definitions match DB types;
- all API schemas allow 12/3 and reject >3 decimals;
- runtime caps are either updated to `999999999.999` or consciously documented as stricter business caps;
- rounding policy is single and tested;
- downgrade behavior is tested on a disposable database;
- historical values are byte-identical after widening;
- `alembic heads` is exactly one in the authorized KORSERA baseline.

---

# 7. Migration conflicts and authorized baseline

## 7.1 Main baseline

Main has two Alembic heads:

- `c20261113mfa`
- `d20261117assistantmemory`

The finance migration baseline must merge them or be part of a sequence that results in exactly one head.

## 7.2 Reference lineages — do not transplant

| Worktree | Head | Missing from main |
|---|---|---|
| integration | `d20261119confirm` | `d20261116claims`, `d20261117provimport`, `d20261117merge`, `d20261118ordering`, `d20261119assistant`, `d20261119confirm` |
| email-OTP | `j20261127cod` | `d20261118provimport`, `d20261119quotes`, `d20261120qna`, `d20261121qnne`, `e20261122ode`, `f20261123odl`, `g20261124qof`, `h20261125dd`, `i20261126dfp`, `j20261127cod` |
| restaurant-catalog | `d20261118moneyprecision` | `d20261116claims`, `d20261117provimport`, `d20261117merge`, `d20261118moneyprecision` |

## 7.3 Duplicate provenance

- integration/catalog use `d20261117provimport`;
- email-OTP uses `d20261118provimport`;
- both appear to add the same provenance columns and `catalog_import_runs` table.

Rule: choose one lineage or author a new de-duplicated revision. Never port both.

## 7.4 Direct conflicts

- `d20261118ordering` and `d20261118moneyprecision` are both children of `d20261117merge`; they must be linearized or merged.
- `j20261127cod` is future-dated relative to 2026-11-20.
- No reference lineage consumes main's `d20261117assistantmemory` head.
- `d20261118_core_ordering.py` drops `ck_orders_test_only`; this is a business/data-policy decision, not an automatic change.

## 7.5 Shared tracked-file collisions

These files are modified or differently untracked across main/reference worktrees and require manual reconciliation:

- `backend/app/main.py`
- `backend/app/models/__init__.py`
- `backend/app/api/deps.py`
- `backend/app/db/session.py`
- `backend/app/core/config.py`
- `backend/app/services/orders.py`
- `backend/app/services/payments.py`
- `backend/app/api/routes/orders.py`
- `backend/app/models/orders.py`
- `backend/app/schemas/orders.py`
- `backend/migrations/env.py`
- `backend/pyproject.toml`
- `backend/tests/conftest.py`

## 7.6 Required baseline rule

Freebuff must author new migrations in the authorized KORSERA worktree. Suggested first finance revision shape from `02-architecture.md:202`:

```python
down_revision = ("c20261113mfa", "d20261117assistantmemory")
```

This may be implemented as a direct merge or a deliberate linearized sequence, but the end state must be one head and no duplicate provenance.

---

# 8. Dependencies and infrastructure

## 8.1 Existing stack to reuse

- FastAPI
- SQLAlchemy
- Pydantic
- Alembic
- PostgreSQL + PostGIS
- Python `Decimal`
- stdlib `hmac`, `hashlib`, `json`, `urllib` via existing OTP transport
- Existing order idempotency pattern
- Existing permission UUID5 namespace from `c20261112_permission_seed.py`
- Existing append-only audit helper `backend/app/services/audit.py`
- Existing migration target guards in `backend/app/db/migration_target.py` and `backend/migrations/env.py`

## 8.2 No new core OSS dependency

`01-github-research.md` concluded that no new open-source core dependency is required. Adapt patterns only; do not add a financial framework without a demonstrated need and approval.

## 8.3 Test infrastructure rules

- Database name must be literally `sofra_test`.
- PostgreSQL + PostGIS required.
- `SOFRA_TESTING=1` disables application DB engine/migrations.
- `SOFRA_ENVIRONMENT=test` routes API sessions to the test engine.
- Tests must use outer transaction + SAVEPOINT rollback patterns already present.
- Provider tests must use mocks/fakes only.
- Actual test output must be recorded separately from historical claims in `07-verification-register.md`.

---

# 9. Target API and permission surface

`02-architecture.md` provides the draft target API. Freebuff must refine and propose the final finance RBAC before implementation.

Indicative target routes:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/finance/payment-intents` | create intent |
| `POST` | `/finance/payment-intents/{id}/confirm` | confirm/attempt capture |
| `GET` | `/finance/payment-intents/{id}` | status |
| `POST` | `/finance/refunds` | request refund |
| `POST` | `/finance/refunds/{id}/approve` | approve/reject with reason |
| `POST` | `/finance/webhooks/{provider}` | verified, deduplicated provider webhook |
| `GET` | `/finance/ledger/accounts` | chart of accounts |
| `GET` | `/finance/ledger/accounts/{id}/balance` | balance from lines |
| `POST` | `/finance/ledger/journal-entries` | post draft |
| `POST` | `/finance/ledger/journal-entries/{id}/reverse` | reversal |
| `POST` | `/finance/ledger/verify` | integrity check |
| `POST` | `/finance/cod/collections/{id}/collect` | record cash collection |
| `POST` | `/finance/cod/handovers` | record cash handover |
| `POST` | `/finance/cod/reconcile` | reconcile period |
| `GET`/`POST`/`PATCH` | `/finance/commissions/*` | rules/snapshots |
| `POST` | `/finance/settlements/periods` | open period |
| `GET` | `/finance/settlements/statements` | statements |
| `POST` | `/finance/settlements/statements/{id}/approve` | approve statement |
| `POST` | `/finance/payouts` | request payout |
| `POST` | `/finance/payouts/{id}/execute` | execute payout with dual control |
| `GET` | `/finance/reports/*` | reports |

Permission keys in the architecture are a starting point, not a final model. Freebuff must propose the complete RBAC and separation-of-duties design before implementation, including:

- `finance.ledger.read`
- `finance.journal.post`
- `finance.journal.reverse`
- `finance.refund.approve`
- `finance.settlement.approve`
- `finance.payout.execute`
- `finance.cod.reconcile`
- `finance.report.read`
- `finance.admin`

Use the deterministic UUID5 namespace and idempotent seed pattern from `c20261112_permission_seed.py`.

---

# 10. Unresolved risks transferred to Freebuff

| # | Risk | Severity | Required action |
|---|---|---|---|
| 1 | Incompatible Alembic histories in all three reference worktrees | Critical | Re-author against authorized KORSERA baseline; one head only |
| 2 | Duplicate provenance revisions `d20261117provimport` / `d20261118provimport` | Critical | Choose one or author de-duplicated revision |
| 3 | No ledger exists in main or any reference worktree | Critical | Ledger-first implementation before payment/COD integration |
| 4 | PayTabs provider idempotency key not sent to provider | Critical | Add provider idempotency or recovery path |
| 5 | Webhook replay/no dedup/no timestamp | High | Add `webhook_events`, freshness window, event id, payload hash |
| 6 | No declared payment transition whitelist | High | Implement state machines with explicit allowed transitions |
| 7 | Refund/capture/void/absent provider capabilities | High | Design and implement before enabling payments |
| 8 | COD settlement idempotency and concurrency race | High | Unique business key, locking, versioning, locked recomputation |
| 9 | COD settlement period uses `created_at`, not stored period | High | Define cutoff semantics; prevent overlap/back-dating double count |
| 10 | COD can over-collect and confirm before physical hand-off | High | Enforce status gate, exact/approved amount rules, `change <= collected` |
| 11 | Precision mismatch across DB/ORM/schema/runtime caps | High | Complete coverage matrix and atomic alignment |
| 12 | Main remains `Numeric(10,3)` | High | Do not widen until approved migration in authorized worktree |
| 13 | Finance RBAC and SoD not yet proposed | High | Freebuff deliverable before implementation |
| 14 | Shared tracked-file collisions across worktrees | High | Manual merge; no cherry-pick/bulk copy |
| 15 | Recorded test results not reproduced | Medium-High | Re-run on isolated DB; report actual output separately |
| 16 | Provider credentials/activation not approved | Critical | No sandbox/live work without separate approval |
| 17 | `j20261127cod` future-dated | Medium | Re-author with controlled revision id |
| 18 | Append-only settlement claim not enforced | High | DB triggers/privileges or correction-only API |
| 19 | `SUM(Numeric(12,3))` may exceed column range | Medium | Use `Decimal` DTOs; approve wider persistence if needed |
| 20 | Dashboard timing risk | Medium | Keep Financial Command Center final, after all infrastructure |

---

# 11. Required Freebuff deliverables before implementation

1. **Ownership acknowledgement**
   - Confirm Freebuff owns payments, money and KORSERA financial engineering.
   - Confirm OpenCode will not implement financial functionality.

2. **Authorized baseline**
   - Name the authorized KORSERA worktree/database.
   - Confirm no protected source worktree will be modified.
   - Confirm migration strategy from main's two heads.

3. **Ledger-first design**
   - Chart of accounts, periods, journal entries/lines, immutability triggers, hash chain, integrity check.
   - Posting templates for payment, COD, refunds, commissions, settlements and reversals.

4. **Finance RBAC and separation-of-duties proposal**
   - Complete permission keys.
   - Role matrix.
   - Requester/approver, poster/reverser, executor/approver constraints.
   - Seed strategy using existing UUID5 namespace.

5. **Precision verification matrix**
   - All money columns.
   - DB/ORM/schema/runtime cap alignment.
   - Rounding and historical compatibility evidence.
   - Migration safety and rollback plan.

6. **PayTabs adaptation design**
   - Provider protocol.
   - State machines.
   - Webhook dedup and callback verification.
   - Provider idempotency and recovery.
   - Refund/capture/void and reconciliation design.

7. **COD boundary design**
   - Operational event reuse from delivery subsystem.
   - KORSERA-owned collection, custody, reconciliation, disputes and ledger postings.
   - No separate accounting system.

8. **Test plan**
   - Isolated `sofra_test` only.
   - Mocks/fakes for providers.
   - Actual execution output recorded separately from historical claims.
   - No unexecuted test marked passed.

9. **Provider activation gate**
   - Written approval before any sandbox/live credentials, transactions or activation.

10. **Dashboard sequencing**
   - Financial Command Center explicitly last, immediately before final system testing.

## 12. Handoff status

- Status: **handoff delivered to Freebuff**.
- OpenCode implementation status: **none; financial implementation is out of OpenCode ownership**.
- Integration status: **not started**.
- Protected worktrees: **unchanged**.
- Git write operations: **none performed by this handoff**.
- Existing documentation and evidence: **intact**; only this new handoff document was added.
