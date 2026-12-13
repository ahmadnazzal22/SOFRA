# SOFRA / KORSERA — Money Precision Policy Assessment and Migration Plan

Date: 2026-11-20.

Status: **proposal only**. `NUMERIC(12,3)` is adopted in this assessment as the proposed canonical precision for genuine money columns across SOFRA/KORSERA. **Main remains `NUMERIC(10,3)` and no schema change has been applied.** Integration and migration require explicit owner approval.

## 1. Decision requested

Approve a single canonical money representation:

- Storage: PostgreSQL `NUMERIC(12,3)` for genuine money columns (9 integer digits + 3 fractional digits).
- Application type: Python `Decimal`, never `float` or JavaScript `number` in financial paths.
- Currency: explicit currency on financial records; JOD is the current supported currency with 3 decimal places (fils).
- Rounding: one documented policy; no silent rounding of externally supplied amounts.
- History: widening is lossless; historical order/catalog values are not rewritten. Corrections use explicit reversal/adjustment records.
- Scope: existing main columns are not changed until the migration plan below is approved and executed in an authorized worktree.

Why `NUMERIC(12,3)`: it matches the catalog worktree's implemented widening, preserves JOD's 3 fils, and raises the cap from `9,999,999.999` (`10,3`) to `999,999,999.999` (`12,3`) without changing scale or stored values.

---

## 2. Verified money inventory

### 2.1 Main worktree — currently `NUMERIC(10,3)`

| Table.column | Python / SQL type | Evidence |
|---|---|---|
| `branches.delivery_fee` | `Decimal \| None`, `Numeric(10,3)` | `backend/app/models/catalog.py:145`; migration `backend/migrations/versions/d20261114_zarqa_test_catalog.py:61` |
| `branch_items.price` | `Decimal`, `Numeric(10,3)` | `backend/app/models/catalog.py:326`; migration `d20261111_catalog.py:238` |
| `source_catalog_items.price_amount` | `Decimal \| None`, `Numeric(10,3)` | `backend/app/models/catalog_sources.py:167`; migration `d20261111_source_staging.py:157` |
| `orders.subtotal` | `Decimal`, `Numeric(10,3)` | `backend/app/models/orders.py:92`; migration `d20261115_order_lifecycle.py:36` |
| `orders.delivery_fee` | `Decimal`, `Numeric(10,3)` | `backend/app/models/orders.py:93`; migration `d20261115_order_lifecycle.py:37` |
| `orders.total` | `Decimal`, `Numeric(10,3)` | `backend/app/models/orders.py:94`; migration `d20261115_order_lifecycle.py:38` |
| `order_items.unit_price` | `Decimal`, `Numeric(10,3)` | `backend/app/models/orders.py:151`; migration `d20261115_order_lifecycle.py:134` |
| `order_items.line_total` | `Decimal`, `Numeric(10,3)` | `backend/app/models/orders.py:153`; migration `d20261115_order_lifecycle.py:136` |

Non-money numeric columns (`orders.latitude/longitude` `Numeric(10,7)`) are out of scope. No commission, payout, balance or refund amount columns exist in main.

### 2.2 Catalog worktree candidate — already widened to `NUMERIC(12,3)`

`C:\dev\SOFRA-restaurant-catalog\backend\migrations\versions\d20261118_catalog_money_precision.py`:

- `revision = "d20261118moneyprecision"` (`:23`)
- `down_revision = "d20261117merge"` (`:24`)
- Widens exactly these 8 columns (`:30-39`):
  - `branches.delivery_fee`
  - `branch_items.price`
  - `source_catalog_items.price_amount`
  - `orders.subtotal`
  - `orders.delivery_fee`
  - `orders.total`
  - `order_items.unit_price`
  - `order_items.line_total`
- `OLD_TYPE = Numeric(10,3)`, `NEW_TYPE = Numeric(12,3)` (`:41-42`).
- `upgrade()` applies `NEW_TYPE`; `downgrade()` applies `OLD_TYPE` (`:45-60`).
- Rollback SQL exists at `backend/migrations/rollbacks/d20261118_catalog_money_precision_down.sql:1-22`.
- The migration docstring states the widening is lossless, adds/drops no columns, changes no constraints and does not rewrite data.

Recorded evidence only (not re-run): `backend/test-results/final_backend4.log` ends `811 passed, 4 skipped`; `SOFRA_RESTAURANT_CATALOG_TEST_MATRIX.md:25-31` claims manual `10,3 → 12,3 → 10,3 → 12,3` verification with no data loss. No automated downgrade test was found.

### 2.3 Additional money columns not covered by the candidate

These columns exist in protected worktrees and would need widening if their components are integrated, or creation as `NUMERIC(12,3)` in new KORSERA tables:

| Table.column | Source | Current type |
|---|---|---|
| `order_payments.amount` | integration `backend/app/models/ordering.py:96`; email-OTP `backend/app/models/ordering.py:99` | `Numeric(10,3)` |
| `assistant_order_confirmations.total` | integration `backend/app/models/assistant.py:179` | `Numeric(10,3)` |
| `branches.delivery_base_fee` | email-OTP `backend/app/models/catalog.py:188` | `Numeric(10,3)` |
| `branches.delivery_per_km_fee` | email-OTP `backend/app/models/catalog.py:189` | `Numeric(10,3)` |
| `order_quotes.subtotal` | email-OTP `backend/app/models/orders.py:250` | `Numeric(10,3)` |
| `order_quotes.delivery_fee` | email-OTP `backend/app/models/orders.py:251` | `Numeric(10,3)` |
| `order_quotes.total` | email-OTP `backend/app/models/orders.py:253` | `Numeric(10,3)` |
| `order_quote_items.unit_price` | email-OTP `backend/app/models/orders.py:335` | `Numeric(10,3)` |
| `order_quote_items.line_total` | email-OTP `backend/app/models/orders.py:337` | `Numeric(10,3)` |
| `deliveries.cod_amount_collected` | email-OTP `backend/app/models/ordering.py:242` | `Numeric(10,3)` |
| `deliveries.cod_change_given` | email-OTP `backend/app/models/ordering.py:243` | `Numeric(10,3)` |
| `courier_cash_settlements.amount` | email-OTP `backend/app/models/ordering.py:374` | `Numeric(10,3)` |

Non-money numerics to leave unchanged include `orders.delivery_distance_m Numeric(12,3)` (distance, not money), coordinates `Numeric(10,7)` and accuracy `Numeric(8,2)`.

No `commission`, `payout`, `balance` or `refund_amount` column exists in any inspected worktree. New KORSERA finance tables should be created directly with `NUMERIC(12,3)` if this policy is approved.

---

## 3. Runtime, schema and rounding alignment

### 3.1 Current caps and validation

| Concern | Verified location | Current behavior |
|---|---|---|
| Order money cap | main `backend/app/services/orders.py:44,335-339`; catalog `:45,310-314`; integration `:45,351` | `_MAX_MONEY = Decimal("9999999.999")`; caps totals at 7 integer digits even when DB is widened. |
| Email-OTP order cap | `backend/app/services/orders.py` | No equivalent cap found; DB rejects values beyond `10,3`. |
| Importer cap | all worktrees `backend/app/services/catalog_source_import.py:107` | Rejects staged prices `>= Decimal("10000000")`; not raised in the catalog worktree despite `12,3`. |
| Pydantic money fields | catalog `backend/app/schemas/catalog.py:313`, `assistant.py:70-71` | `max_digits=12, decimal_places=3` in the catalog worktree only. |
| Pydantic money fields | main `schemas/catalog.py:286`, `assistant.py:72-73`; integration `schemas/catalog.py:313`, `assistant.py:108-109`; email-OTP `schemas/cod.py:36`, `schemas/ordering.py:114-115` | Still `max_digits=10, decimal_places=3` or unconstrained. |
| Rounding | integration `backend/app/services/payments.py:145-171` | `ROUND_HALF_UP` quantisation to 3 decimals; rejects values with more precision instead of silently rounding. |
| Rounding | main/catalog/email-OTP money services | No `quantize`/`ROUND_*` found in money paths. |

If `NUMERIC(12,3)` is approved, the runtime cap must be consciously set to `Decimal("999999999.999")` or retained as a stricter business cap with a documented reason. Schema `max_digits` and tests must be updated atomically with the DB migration.

### 3.2 Proposed canonical rules

1. **Type:** every genuine money column is `NUMERIC(12,3)`; every money value is `Decimal`.
2. **Currency:** every financial record carries an explicit ISO currency; journal entries are single-currency. JOD has exponent 3. New currencies require an explicit exponent and provider compatibility review.
3. **Precision:** accepted values have at most 3 fractional digits for JOD. Input with more precision is rejected, not rounded. Internally derived values use `ROUND_HALF_UP` to 0.001 and are recorded with the same policy everywhere.
4. **Minor units:** helpers `to_minor_units` / `from_minor_units` use the currency exponent; provider amounts are compared in minor units against the expected amount. Mismatch is a hard failure.
5. **No float boundary:** JSON parsers and frontend monetary values must preserve decimal strings; no JavaScript number may be used for calculation.
6. **Limits:** DB range is `999,999,999.999`; stricter business caps are separate configuration and must be documented.
7. **Immutability:** widening does not rewrite historical values. Corrections are reversals or adjustments linked to the original source event; journal rows remain append-only.
8. **Totals:** `SUM(NUMERIC(12,3))` may exceed the column range. Report/reconciliation DTOs must use `Decimal` with no artificial `10,3` cap; persistence of derived totals must use an explicitly approved wider type if needed.

### 3.3 Test coverage gaps

Present:

- Catalog worktree `test_catalog_money_precision.py:32-47` asserts `information_schema.columns` is `("numeric", 12, 3)` for the 8 covered columns.
- Catalog `test_catalog_models.py:39-40` asserts ORM precision 12/scale 3.
- Catalog schema test accepts `123456789.123` and rejects `1234567890.123`, `1.1234`, `0` and `-1.000`.
- Integration `test_paytabs_provider.py:75-83` asserts JOD 3-decimal formatting and rejection of `12.5555`.

Missing:

- Boundary behavior at `9999999.999` vs `1000000000.000`.
- Automated downgrade/overflow behavior for the precision migration.
- 12,3 schema validation for order, COD, payment, quote and assistant money fields.
- Rounding, refund, commission and reconciliation tests under the canonical policy.
- A single-head merged migration graph test after combining main and worktree lineages.

---

## 4. Compatibility and conflict assessment

1. **Candidate parent is absent in main.** `d20261118moneyprecision` has `down_revision="d20261117merge"`; main has no such revision. Direct cherry-pick will fail.
2. **Main has two heads.** `c20261113mfa` and `d20261117assistantmemory`. A new finance migration must merge them, as proposed in `02-architecture.md:202`.
3. **Worktree chains diverge.** Integration/catalog use `d20261116claims → d20261117provimport → d20261117merge`; email-OTP uses `d20261118provimport` and a separate downstream chain. Both leave main's `d20261117assistantmemory` unmerged.
4. **Duplicate provenance.** `d20261117provimport` and `d20261118provimport` appear to add the same provenance columns and `catalog_import_runs` table. Do not port both.
5. **Sibling children.** Catalog precision (`d20261118moneyprecision`) and integration ordering (`d20261118ordering`) both attach to `d20261117merge`; they must be linearized or explicitly merged.
6. **Future-dated COD revision.** `j20261127cod` is dated after 2026-11-20 and should be re-authored with a controlled revision id.
7. **Downgrade claim unverified.** The catalog migration says PostgreSQL raises on a narrowing overflow; no executed test was found.
8. **Schema assertions conflict.** Main and two other worktrees assert precision 10 in `test_catalog_models.py:39-40`; the catalog worktree asserts 12. These must be reconciled in the same change set.
9. **Currency is hardcoded.** JOD check constraints exist in order/settlement/payment models. Multi-currency requires schema and service changes.
10. **Approval is absent.** Main reports explicitly state widening was recommended but not approved. No approval document was found in this assessment.

---

## 5. Migration plan — approval-gated

### Step 0 — approvals and preservation

- Obtain explicit owner approval for `NUMERIC(12,3)` and for an authorized KORSERA worktree/database.
- Do not modify `C:\dev\SOFRA-restaurant-catalog`, `.worktrees\integration` or `C:\dev\SOFRA-email-otp`.
- Back up schema, data and `alembic_version` on the isolated target. Never use a production or shared database.

### Step 1 — establish a valid migration baseline

- Author a new revision in the authorized worktree. Do not copy `d20261118_catalog_money_precision.py` unchanged.
- The first finance revision should declare `down_revision = ("c20261113mfa", "d20261117assistantmemory")`, or a deliberate sequence that ultimately merges both heads.
- Choose at most one provenance lineage. Do not port both `d20261117provimport` and `d20261118provimport`.
- If payment/COD prerequisite chains are needed, re-author them against the chosen KORSERA baseline; do not transplant `d20261117merge` as-is.

### Step 2 — widen the 8 existing main money columns

Use one shared column list and `op.alter_column(..., existing_type=sa.Numeric(10,3), type_=sa.Numeric(12,3))` for:

- `branches.delivery_fee`
- `branch_items.price`
- `source_catalog_items.price_amount`
- `orders.subtotal`
- `orders.delivery_fee`
- `orders.total`
- `order_items.unit_price`
- `order_items.line_total`

The widening is scale-preserving and lossless. Do not add data rewrites, drop constraints or change defaults in this revision.

### Step 3 — widen or create the remaining 12 money columns

- When integrating payment/COD/quotes, widen the 12 columns in §2.3 in a separate revision or create the new KORSERA finance tables directly as `NUMERIC(12,3)`.
- Do not widen non-money numeric columns.

### Step 4 — align code atomically

In the same authorized change set:

- Update ORM column definitions to `Numeric(12,3)`.
- Update Pydantic `max_digits=12, decimal_places=3` for every money input.
- Set or document `_MAX_MONEY` and importer caps.
- Add `CurrencyPolicy`, minor-unit helpers and a single `quantize_money` implementation.
- Update tests that currently assert precision 10.
- Add boundary, rounding, refund, commission and reconciliation tests.

### Step 5 — verify on isolated infrastructure

Acceptance criteria before any approval to proceed:

| Check | Required result |
|---|---|
| `alembic heads` | Exactly one head |
| Upgrade on `sofra_test` | All target columns report `("numeric", 12, 3)` in `information_schema.columns` |
| Data preservation | Row counts and exact historical money strings unchanged |
| Downgrade on disposable copy | Strict narrowing behavior verified; overflow never silently rounds |
| ORM/schema tests | All money columns and validators aligned to 12,3 |
| Boundary tests | `999999999.999` accepted; `1000000000.000` and `1.234` rejected according to policy |
| Finance tests | Exact Decimal results for payment, COD, refunds, commissions and reconciliation |
| Test execution | Actual command output recorded in `07-verification-register.md`; no claimed pass without output |

### Step 6 — rollout constraints

- Run migrations only through the existing guard in `backend/app/db/migration_target.py` and `backend/migrations/env.py`.
- Use `sofra_test` for verification; `sofra_dev` only with explicit `SOFRA_MIGRATION_CONFIRM` and owner approval. This assessment does not approve dev or production execution.
- No real PayTabs credentials, sandbox activation or live provider activity during migration verification.

---

## 6. Current state and next decision

- No migration, model, schema, cap, test or database change has been made by this assessment.
- Main remains `NUMERIC(10,3)`.
- The catalog worktree's `NUMERIC(12,3)` implementation remains isolated and unmodified.
- The proposed canonical policy is `NUMERIC(12,3)` with exact `Decimal`, JOD 3 decimals, explicit currency, one rounding policy and immutable history.
- Next step is owner approval, not implementation. Upon approval, integration starts in a newly authorized KORSERA worktree using the sequence in `05-component-assessment.md` §7 and this document §5.
