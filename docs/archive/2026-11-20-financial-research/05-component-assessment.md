# SOFRA / KORSERA — Verified Component Assessment and Integration Plan

Date: 2026-11-20.

Status: **assessment complete; integration NOT authorized**. This document records read-only verification of the three protected financial components. No source worktree, git state, database, migration, credential, provider account or test environment was changed by this work. The only files written are under `docs/archive/2026-11-20-financial-research/` in the main worktree.

## 1. Evidence standard

- Findings below were derived from direct file reads, searches and read-only git commands in:
  - `C:\dev\SOFRA` (main; `master`, HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3`)
  - `C:\dev\SOFRA\.worktrees\integration` (`integration/phase-closure`, HEAD `4e50e74d506e13257df8ee47e1987b70f3c341db`)
  - `C:\dev\SOFRA-email-otp` (detached HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3`)
  - `C:\dev\SOFRA-restaurant-catalog` (`agent/restaurant-catalog`, HEAD `4e50e74d506e13257df8ee47e1987b70f3c341db`)
- **No tests were executed during this assessment.** Test files were read; recorded logs/reports are identified as claims or recorded evidence, not as results reproduced here.
- No live or sandbox provider call was made. No credentials or `.env` contents were read or used.
- A component is not called “working” solely because a report says so. “Verified” means the source/constraint/test file was read; “recorded only” means a log/report asserts an outcome that was not re-executed here.

## 2. Executive summary

| Component | Source state | Verified implementation | Reuse decision |
|---|---|---|---|
| PayTabs card payments + order linkage | Integration worktree, **uncommitted**; adapter file tracked-modified, router/service/model/migration/tests untracked | Real `/payment/request` and `/payment/query` calls, JOD 3-decimal validation, HMAC-SHA256 callback verification, provider-query reconciliation, idempotent attempt creation, unique `provider_reference`, sticky paid state | **ADAPT**. Reuse adapter pattern and unit tests; do not transplant the order-payment service, routes or migration as-is. |
| COD reconciliation + courier cash settlement | Email-OTP worktree, **detached HEAD**; all COD files untracked | Net-of-change reconciliation, paid-before-delivered guard, store-scoped settlement ledger with overpayment rejection, 4 real-DB tests present | **ADAPT**. Reuse the cash math and validation ideas; re-author as finance-native ledger/handover/dispute logic. Do not port the delivery subsystem wholesale. |
| `NUMERIC(12,3)` money widening | Restaurant-catalog worktree, **uncommitted** | Migration `d20261118moneyprecision` widens 8 columns losslessly; ORM/schema/tests mostly aligned; recorded full-suite log ends `811 passed, 4 skipped` (not re-run) | **ADOPT POLICY, RE-AUTHOR MIGRATION**. `NUMERIC(12,3)` is the proposed canonical precision, but main stays `NUMERIC(10,3)` until explicitly approved. |

No double-entry ledger, commission engine, refund workflow, restaurant settlement engine, payout engine, finance permission set, or Financial Command Center dashboard exists in any inspected worktree. Reuse of the three components must therefore be fitted into the architecture in `02-architecture.md`, not treated as a complete financial system.

---

## 3. PayTabs / order-payment component

Source: `C:\dev\SOFRA\.worktrees\integration`.

### 3.1 Verified file inventory

| Concern | Path / lines | Verified facts |
|---|---|---|
| Provider adapter | `backend/app/services/payments.py:215-433` | `PayTabsPaymentProvider`; real HTTP via shared stdlib transport. |
| Amount formatting | `backend/app/services/payments.py:59-73,145-171` | Exponent table incl. JOD = 3; `ALLOWED_CURRENCIES={"JOD"}`; `ROUND_HALF_UP` quantisation but extra precision is rejected, not silently rounded. |
| Create intent | `backend/app/services/payments.py:269-308` | `POST /payment/request`; `tran_type=sale`, `tran_class=ecom`, `cart_id=str(order_id)`, `cart_currency`, `cart_amount`; requires `tran_ref`; returns `checkout_url`. |
| Query | `backend/app/services/payments.py:331-353` | `POST /payment/query`; rejects mismatched `tran_ref`; exposes amount, currency and cart reference for reconciliation. |
| Callback signature | `backend/app/services/payments.py:310-324` | HMAC-SHA256 over the raw request body with `PAYTABS_SERVER_KEY`; `hmac.compare_digest`. |
| Config / fail-closed | `backend/app/services/payments.py:436-474` | `PAYMENTS_PROVIDER`, `PAYTABS_PROFILE_ID`, `PAYTABS_SERVER_KEY`, region/URL/callback/return/timeouts. Unset provider fails closed; unsupported provider or missing credentials raises `PaymentConfigurationError`. |
| Transport safety | `backend/app/services/payments.py:371-433` | `authorization` header, 64 KiB response cap, bounded retries on transport errors and 429/5xx, no secret in errors. |
| Orchestration | `backend/app/services/order_payments.py:135-397` | Idempotent attempt creation, one live attempt per order, provider-query reconciliation, amount/currency/cart checks, status mapping. |
| Attempt uniqueness | `backend/app/models/ordering.py:64-117`; migration `d20261118_core_ordering.py:71-141` | `order_payments`; unique `(order_id, idempotency_key)`, unique `provider_reference`, indexes, `amount Numeric(10,3)`, `currency='JOD'`. |
| Routes | `backend/app/api/routes/payments.py:29-147` | Initiate, poll, PayTabs callback, PayTabs return. |
| App wiring | `backend/app/main.py:16,97` | Router included in the worktree only. |
| Tests | `backend/tests/test_paytabs_provider.py`, `backend/tests/test_core_ordering_payments_delivery.py:313-561` | 29 provider cases via scripted transport; 31 core-ordering tests via `FakePayTabs`; no real PayTabs network calls. |
| Migration | `backend/migrations/versions/d20261118_core_ordering.py:18-19` | `revision="d20261118ordering"`, `down_revision="d20261117merge"`. |

### 3.2 Verified implementation details

- Payment status mapping is implemented: `A → authorised/paid`, `H/P → pending`, `V → cancelled`, `E/D → failed`, `X → expired`, unmapped → `unknown`. On successful reconciliation the order's `payment_status` becomes `paid`; failures map to `failed`; pending keeps `pending`.
- A paid attempt is sticky: delayed/duplicate reconciliations do not undo it (`order_payments.py:254-257`).
- Callback JSON is not trusted for money state. Only `tran_ref` is read; authoritative status comes from `get_intent()` (`routes/payments.py:81-105`, `order_payments.py:290-355`).
- Attempt creation uses `order.total` and `order.currency`, not client-supplied amounts (`order_payments.py:184-191`).
- Card orders are gated until paid in the worktree's modified `services/orders.py`; main has no such gate.
- No refund, capture, void, settlement, payout, commission or ledger code exists. The only refund artifact is the allowed string value `refunded` in the order `payment_status` check constraint.
- No periodic reconciliation sweep exists. Lost callbacks remain pending until a customer poll or return-URL visit triggers provider query.

### 3.3 Security findings

Controls present:

- Raw-body HMAC with constant-time comparison; body verified before JSON parsing.
- Unique provider reference and unique `(order_id, idempotency_key)`; order row lock during creation.
- Key format restricted to `[A-Za-z0-9._:-]{1,128}` (`order_payments.py:38,53-63`).
- Credentials are read with `os.getenv`; server key is not logged or echoed.

Gaps that must be fixed before KORSERA use:

1. **No provider-side idempotency.** The idempotency key is deliberately not sent to PayTabs (`payments.py:276-281`). If the provider call succeeds but the DB insert fails, a retry can create a second `tran_ref`. No orphan-transaction sweep matches by `cart_id`.
2. **No webhook event deduplication.** There is no timestamp, nonce, freshness window, `webhook_events` table, provider event id or payload hash. Replay re-triggers a provider query.
3. **No declared payment transition whitelist.** `_apply_provider_status()` maps status and assigns it unless already paid; `failed → paid`, `cancelled → paid` and `expired → paid` are not explicitly rejected (`order_payments.py:243-287`). `_TERMINAL` is defined but unused.
4. **Return URL triggers writes.** `GET /payments/paytabs/return` is unauthenticated and reconciles any known `tran_ref` (`routes/payments.py:114-147`).
5. **Locks held across network calls.** `create_attempt()` holds `SELECT ... FOR UPDATE` on the order during the provider call (`order_payments.py:107-113,182-239`).
6. **Conditional provider checks.** `reconcile_attempt()` validates cart, amount and currency only when the provider returns those fields (`order_payments.py:327-345`); incomplete responses are accepted.
7. **Configuration errors are not cleanly mapped** in `_provider()` (`order_payments.py:66-78`), so partial configuration can surface as an unhandled 500.
8. **`PAYTABS_API_URL` allows any HTTPS host**; no host allowlist is implemented.
9. **Unused webhook scaffolding** exists (`callback_signature`, `reconcile_by_provider_reference`, `constant_time_signature_matches`, `sha256_hex`), indicating an unfinished design.

### 3.4 Test evidence

| File | Coverage | Method |
|---|---|---|
| `test_paytabs_provider.py` | Formatting, precision rejection, payload, JOD-only, redaction, retries, status map, wrong `tran_ref`, NaN/Inf, env fail-closed, HTTPS validation | Scripted in-process `_Transport`; no network |
| `test_core_ordering_payments_delivery.py:313-561` | Idempotent attempts, cash rejection, card gate, amount/cart mismatch, paid finality, owner-scoped polling, signed/unsigned/duplicate callbacks | `FakePayTabs` monkeypatched; real DB fixtures; no provider network |

Recorded but **not re-run**:

- `backend/.pytest-tmp/run-int-final.log`: `969 passed, 4 skipped`.
- `docs/evidence/SOFRA_INDEPENDENT_FINAL_AUDIT_REPORT.md`: focused `test_paytabs_provider.py` claim of `29 passed`.
- `docs/evidence/SOFRA_DELIVERY_DRIVER_WORK_RECORD.md`: focused `test_core_ordering_payments_delivery.py` claim of `31 passed`.
- Docs explicitly state PayTabs sandbox/live verification is blocked by missing merchant credentials.

### 3.5 Git/dependency state

- Branch `integration/phase-closure`; `payments.py` is tracked-modified; router/service/model/migration/tests are untracked.
- No PayTabs-specific third-party Python package is required; transport uses the existing stdlib/OTP helper.
- Payment environment variables are read directly in the service and are absent from `.env.example`.
- Migration `d20261118ordering` requires `d20261117merge`, which does not exist in main. Main has two heads, `c20261113mfa` and `d20261117assistantmemory`; the integration worktree has neither `d20261117assistantmemory` nor a merge that consumes it.
- Many shared tracked files are modified in both main and this worktree (`main.py`, `models/__init__.py`, `orders.py`, `payments.py`, `pyproject.toml`, etc.); cherry-picking or bulk copying would drag unrelated work.

### 3.6 Reuse decision

| Artifact | Decision | Reason / adaptation |
|---|---|---|
| `services/payments.py` adapter and provider tests | **Reuse pattern, adapt code** | Keep fail-closed config, JOD amount formatting, request/query shape, HMAC verification and redaction. Extend to the KORSERA provider protocol: `code`, `supported_currencies`, `verify_webhook`, capture/void/refund, normalised errors, minor-unit comparison. |
| `services/order_payments.py` | **Adapt, mostly rewrite** | Keep query-based reconciliation and provider response checks. Replace status mutation with intent/attempt state machines, declared transitions, outbox, audit, row/version concurrency and provider-side idempotency. |
| `api/routes/payments.py` | **Reject target shape; adapt handlers** | Replace with `/finance/payment-intents`, `/finance/webhooks/{provider}` and permission-gated finance routes. Add webhook dedup/timestamp; remove unauthenticated return-triggered writes. |
| `models/ordering.py` / `d20261118_core_ordering.py` | **Reject as financial authority** | Single attempt row and `Numeric(10,3)` do not satisfy intent/attempt split or the proposed canonical precision. Re-author clean migrations in the authorized worktree. |
| Courier/delivery portions | **Adapt only if required** | They are prerequisites in the source worktree but not finance authority. Do not transplant wholesale. |

---

## 4. COD / courier cash reconciliation component

Source: `C:\dev\SOFRA-email-otp`.

### 4.1 Verified file inventory

| Concern | Path / lines | Verified facts |
|---|---|---|
| Reconciliation | `backend/app/services/cod.py:45-131` | Per-courier `collected_total − settled_total` using net cash (`cod_amount_collected − COALESCE(cod_change_given,0)`). |
| Settlement | `backend/app/services/cod.py:141-215` | Store-scoped settlement row, `orders.manage`, positive amount, courier must belong to store, amount must not exceed outstanding. |
| COD confirmation | `backend/app/services/deliveries.py:1986-2068` | Locked delivery, version check, non-negative amounts, `amount_collected >= order.total − change_given`, sets `payment_status="paid"`, appends delivery event. |
| Delivery guard | `backend/app/services/deliveries.py:983-992` | `delivered` is refused while a COD order is unpaid. |
| Routes | `backend/app/api/routes/cod.py:20-67`; `backend/app/api/routes/deliveries.py:240-257` | Reconciliation, settlement and courier COD confirm endpoints. |
| Schemas | `backend/app/schemas/cod.py:12-50`; `backend/app/schemas/ordering.py:111-117` | `Decimal`, 3 decimals, `max_digits=10`; timezone-aware period validation in service. |
| Model | `backend/app/models/ordering.py:167-264,342-390` | `Delivery` COD columns; `CourierCashSettlement` described as append-only but not enforced. |
| Migration | `backend/migrations/versions/j20261127_cod_reconciliation.py:24-25,30-96` | `revision="j20261127cod"`, `down_revision="i20261126dfp"`; future-dated relative to 2026-11-20. |
| Tests | `backend/tests/test_cod_reconciliation.py:42-199`; `test_delivery_dispatch.py:216-261`; `test_delivery_journey_e2e.py:229-304` | 4 focused reconciliation tests plus delivery/E2E coverage using real DB fixtures. |

### 4.2 Verified implementation details

- Reconciliation filters orders by `store_id`, `payment_method="cash_on_delivery"` and `cod_collected_at` inside `[period_start, period_end)`. Settlements are filtered by `created_at`, **not** by their stored `period_start`/`period_end`.
- `outstanding_total = collected_total − settled_total`; it can become negative on overlapping or back-dated periods.
- Settlement records are insert-only by convention: `session.add()` + `flush()`. No trigger, revocation, hash chain or separate immutable audit row exists.
- COD confirmation appends a `delivery_events` row but does **not** append an order-level payment transition event.
- `payment_status="refunded"` exists as an allowed string; no writer or refund path was found.
- Permissions are store permissions: `orders.read` for reconciliation, `orders.manage` for settlement. `menu_staff` has neither; `admin` bypasses store checks. No `finance.*` permission, approver, requester/approver separation or reason field exists.
- No discrepancy entity, shortage/excess handling, dispute workflow, courier acknowledgement or evidence reference exists.

### 4.3 Security and correctness findings

1. **No delivery-status gate on COD confirmation.** A courier can confirm cash immediately after assignment, before hand-off.
2. **Over-collection is allowed.** Only `amount_collected >= total − change_given` is enforced; inflated collection becomes settleable cash.
3. **No `change_given <= amount_collected` constraint.** Net cash can be negative.
4. **No settlement idempotency.** No idempotency key, unique business key or `version_id`; duplicate POSTs create duplicate ledger rows.
5. **Time-of-check/time-of-use race.** `record_settlement()` recomputes outstanding and inserts without a row lock.
6. **Period/creation mismatch.** Back-dated or overlapping periods can double-count or hide settlements; couriers with no collection row are omitted from totals.
7. **Mutable custody fields.** `deliveries.cod_*` and `orders.payment_status` can be updated; no append-only enforcement.
8. **No finance audit trail.** No `record_event()` call, actor reason, request id, IP/UA or approval record for settlements.
9. **Mixed naive/aware datetimes** can raise before `_validate_aware()` (`cod.py:54-57`), producing a 500.
10. **Hardcoded JOD** and `Numeric(10,3)` conflict with the proposed canonical `NUMERIC(12,3)`.

### 4.4 Test evidence

- `test_cod_reconciliation.py` contains 4 real-DB tests: unpaid delivery blocked, net math, over-settlement/store scoping, inverted period.
- `test_delivery_journey_e2e.py` covers the full COD delivery and reconciliation journey.
- Recorded claims in `docs/DELIVERY_ACCEPTANCE_REPORT.md` mention `878 passed, 12 skipped`, a `24/24` live check and migration upgrade/downgrade. No raw pytest stdout/JUnit log for those exact claims was found, and there is no `.pytest_cache` proof that the COD tests specifically passed. Treat as **recorded claims, not reproduced results**.
- The live delivery script uses `DATABASE_URL`, not the test-only database variable, and requires uvicorn/PostgreSQL; it must not be used for KORSERA verification without isolation approval.

### 4.5 Git/dependency state

- Detached HEAD at `2c893c0`; COD files and their delivery prerequisites are untracked.
- `backend/app/main.py` is tracked-modified with many unrelated router registrations.
- The COD migration chain requires `d20261118provimport → d20261119quotes → … → i20261126dfp`; none exists in main. Main's second head `d20261117assistantmemory` is not consumed by that chain.
- A different worktree lineage uses `d20261117provimport`; porting both would duplicate `catalog_import_runs` and provenance columns.
- No COD-specific third-party package is required.

### 4.6 Reuse decision

| Artifact | Decision | Reason / adaptation |
|---|---|---|
| `services/cod.py` reconciliation math | **Adapt** | Keep net-of-change math and overpayment idea; move to `services/finance/cod.py`, derive from ledger, add actor/reason/approval/idempotency. |
| `api/routes/cod.py` | **Reject paths, adapt handlers** | Replace with `/finance/cod/reconcile`, `/finance/cod/collections/{id}/collect`, `/finance/cod/handovers`; add `finance.*` permissions and test-environment guard. |
| `schemas/cod.py` | **Adapt** | Keep exact `Decimal`; add currency, reason, evidence, approval, idempotency and handover/dispute fields; align to canonical precision. |
| `j20261127_cod_reconciliation.py` | **Reject as-is; rewrite** | Incompatible parent chain, future-dated id, no immutability/uniqueness/versioning, no ledger. Re-author as `f<yyyymmdd>_finance_cod.py` on the main head set. |
| `tests/test_cod_reconciliation.py` | **Adapt and extend** | Keep the exact math assertions; add replay/concurrency/period reuse/over-collection/change-greater-than-collected/refund/rounding/permission/audit tests. |
| `confirm_cod_collection()` | **Adapt guard, replace authority** | Keep `FOR UPDATE`, version check and paid-before-delivered rule. Replace direct `payment_status="paid"` with a `cod_collected` journal posting and controlled order transition/order event. |
| `h20261125_delivery_domain.py`, `i20261126_delivery_pricing.py`, `models/ordering.py` | **Adapt only as prerequisites** | Do not port unrelated delivery pricing or the whole untracked subsystem; decide whether KORSERA needs the delivery domain or can model COD finance natively. |

---

## 5. Precision component — summary

Full analysis is in `06-precision-policy.md`.

- The catalog worktree migration `d20261118_catalog_money_precision.py` has `revision="d20261118moneyprecision"`, `down_revision="d20261117merge"` and widens exactly 8 columns from `Numeric(10,3)` to `Numeric(12,3)` losslessly.
- Main remains `Numeric(10,3)`. The candidate migration cannot be cherry-picked onto main because `d20261117merge` is absent and main has a second head not consumed by the worktree chain.
- `NUMERIC(12,3)` is adopted here as the **proposed** canonical precision for genuine money columns, pending owner approval. No main schema change has been applied.
- The widening covers only 8 catalog/order columns. 12 additional money columns from payment/COD/quote/assistant worktrees need a separate widening revision or must be created directly as `NUMERIC(12,3)` in new KORSERA tables.

---

## 6. Cross-component conflicts and dependencies

### 6.1 Migration lineage

| Lineage | Heads / key revisions | Compatibility with main |
|---|---|---|
| Main | Heads `c20261113mfa` and `d20261117assistantmemory` | Baseline; two heads must be merged by the finance migration. |
| Integration | Single head `d20261119confirm`; requires `d20261116claims → d20261117provimport → d20261117merge` | `d20261118ordering` cannot apply directly; `d20261117assistantmemory` is absent. |
| Email-OTP | Single head `j20261127cod`; requires `d20261118provimport → d20261119quotes → … → i20261126dfp` | Cannot apply directly; uses a different provenance revision id and leaves main's assistant-memory head unmerged. |
| Catalog precision | Single head `d20261118moneyprecision`; parent `d20261117merge` | Cannot apply directly; parent absent in main. |

Additional conflict: `d20261117provimport` (integration/catalog) and `d20261118provimport` (email-OTP) appear to add the same provenance columns and `catalog_import_runs` table. Only one lineage may be chosen, or a new de-duplicated revision authored.

### 6.2 Shared-file collisions

Files modified or differently untracked across main and source worktrees include:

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

These must be manually reconciled in the authorized KORSERA worktree. No cherry-pick or bulk copy is safe.

### 6.3 New work still required regardless of reuse

- Double-entry ledger: accounts, periods, journal entries/lines, immutability triggers, hash chain, integrity checks.
- Finance permissions seeded with the existing UUID5 namespace.
- Payment intents/attempts, webhook event dedup, idempotency keys, transactional outbox.
- COD custody, cash handovers, disputes, shortage/excess adjustments.
- Commission snapshots, refund approval workflow, restaurant/courier settlements, payout approvals and dual control.
- Append-only financial audit records and reconciliation reports.

---

## 7. Proposed integration sequence — approval-gated

This sequence is a proposal only. Step 1 requires explicit owner approval.

1. **Authorize the target.** Nominate an explicit KORSERA worktree and database. Do not modify the three protected source worktrees.
2. **Freeze the migration baseline.** In the authorized worktree, re-author a finance migration set on main's two heads (`("c20261113mfa","d20261117assistantmemory")`). Choose one provenance lineage or omit provenance entirely until needed. Do not port `d20261117merge` as-is.
3. **Approve and implement the money policy.** Apply `NUMERIC(12,3)` as described in `06-precision-policy.md`, atomically with ORM/schema/runtime-cap/test updates. Leave historical values unchanged.
4. **Build ledger first.** Implement `financial_accounts`, `accounting_periods`, journal entries/lines, append-only triggers, hash chain, integrity check and posting templates before connecting payment/COD state to money movement.
5. **Port the payment adapter deliberately.** Extract the PayTabs adapter pattern into `services/finance/payments.py`; add the KORSERA provider protocol, webhook verification/dedup, declared transitions, minor-unit comparison, normalized errors and refund/void/capture policy. Keep main's fail-closed stub test passing.
6. **Port COD as finance-native logic.** Reuse the net-cash math and paid-before-delivered guard; replace mutable status-as-truth with `cod_collected`, `cod_handover` and ledger postings. Add idempotency, locking, approval, dispute and audit.
7. **Wire APIs.** Add `/finance/*` routes with `get_current_user`, finance permissions and the test-environment guard where applicable. Keep webhooks unauthenticated by user but verified by HMAC, timestamp and event id.
8. **Port and extend tests.** Start from the provider unit tests and COD math assertions; add ledger balance/reversal, precision boundary, rounding, reconciliation, webhook replay, concurrency and permission/audit tests. Run only against an isolated database literally named `sofra_test` with PostGIS.
9. **Verify before any live work.** Record actual command output in `07-verification-register.md`. No test may be marked passed without executed output.
10. **Provider activation last.** Only after owner-approved credentials and sandbox verification. No live/sandbox activity during integration.

The Financial Command Center dashboard remains deferred to the final stage.

---

## 8. Decisions required from the owner

1. Approve an explicit KORSERA worktree and authorize content transfer from the three protected sources.
2. Approve `NUMERIC(12,3)` as canonical and approve the migration plan in `06-precision-policy.md`.
3. Decide whether to port the delivery subsystem as a prerequisite or model COD finance independently.
4. Approve the finance permission model and separation-of-duties policy.
5. Approve PayTabs merchant onboarding before any sandbox/live activity.
6. Approve the target API namespace and whether legacy `/orders/{id}/payments` compatibility routes are needed.

Until those approvals are recorded, the correct state is: **assessment delivered; no integration started**.
