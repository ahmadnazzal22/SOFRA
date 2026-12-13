# PayTabs Refund Lifecycle — End-to-End Completion Report

Date: 2026-11-26
Repository: `C:\dev\SOFRA` (backend only)
Scope: refund submission, durable `processing` state, PayTabs verification, reconciliation, admin HTTP surface, provider maintenance sweep, ledger settlement, tests.

## Completion status (read this first)

| Gate | State | Basis |
| --- | --- | --- |
| Engineering Complete | **YES** | Code, endpoints, sweep, tests and lint below |
| Mock / Integration Tests Passed | **YES** | Scripted provider + disposable PostgreSQL/SQLite suites (counts below) |
| PayTabs Sandbox Verified | **NO** | No real PayTabs request was made; the task forbids it |
| Operationally Activated | **NO** | No deployment, credentials, env or scheduler change |
| Production Ready | **NO** | Depends on sandbox verification (and the legacy-row audit noted in Limitations) |

Mocked refund tests prove the local lifecycle and the shape of the provider contract. They do **not** prove that PayTabs accepts our refund payload in its sandbox.

## 1. Root cause

`FinanceService.process_refund()` accepted a caller-supplied `provider_reference`, posted the refund journal, marked the refund `succeeded`, flipped the payment intent to `refunded`/`partially_refunded` and updated the order to `refunded` — without ever contacting PayTabs. The PayTabs refund adapter (`PayTabsPaymentProvider.refund_intent` / `get_refund`) existed in `app/services/payments.py` but was unwired, untested at provider level, and there was no refund reconciliation or sweep.

Net effect: any holder of the refund-approval permission could cause a ledger refund and an order marked refunded with no money moved, and a forged reference would be stored as if it were provider evidence.

## 2. Files and functions changed

| File | Change |
| --- | --- |
| `app/services/finance/service.py` | `process_refund` reduced to a failure-recording/refusing shim; added `_lock_refund`, `_refundable_intent`, `_revert_unsubmitted_refund`, `_apply_provider_refund`, `_settle_refund` (extracted settlement), `submit_refund`, `reconcile_refund`, `reconcile_provider_pending_refunds`; imported `ProviderRefund` |
| `app/services/payments.py` | `ProviderRefund.cart_id` added and populated from the provider response (request `cart_id` as fallback) in `refund_intent` and `get_refund` |
| `app/api/routes/finance.py` | `POST /finance/refunds/{id}/process` now submits through the provider (body `provider_reference` ignored as evidence; `failure_code` still records a terminal failure); new admin-only `POST /finance/refunds/{id}/reconcile`; `POST /finance/provider/reconciliation` now also sweeps eligible refunds under a `refunds` key |
| `app/main.py` | `PaymentProviderError` → HTTP 502 and `PaymentProviderNotConfigured` → HTTP 503 with fixed, sanitized messages (no provider text reaches the client) |
| `tests/finance/conftest.py` | `ScriptedRefundProvider` + `refund_provider` fixture (patches the service's provider factory; no network) |
| `tests/finance/test_paytabs_contract.py` | `ScriptedPayTabs` gained `refund_intent`/`get_refund`/`restage_refund`; 11 new HTTP-boundary refund tests |
| `tests/finance/test_paytabs_payload.py` | 2 new adapter contract tests (refund request payload/binding, query status mapping and foreign-transaction rejection) |
| `tests/finance/test_finance_service_sql.py` | Refund tests migrated to approved `paytabs` intents + `submit_refund`; capacity race renamed and asserted against `submit_refund`; legacy-entry assertions added |
| `tests/finance/test_postgres_lifecycle.py` | Refund lifecycle test uses a `paytabs` intent and `submit_refund`; replay via `submit_refund`/`reconcile_refund` |

No schema change and no migration were needed: `finance_refunds.status` already documented `processing`, and `provider_reference`/`failure_code`/`journal_entry_id` already existed.

## 3. Lifecycle and state rules

```
requested → approved → processing → succeeded | failed
```

| Rule | Implementation |
| --- | --- |
| `processing` is durable before the external call | `submit_refund` sets `processing` and `session.commit()`s **before** `provider.refund_intent()` |
| Only verified provider success settles | `_apply_provider_refund` requires `status == "succeeded"` from the provider, then calls `_settle_refund` |
| Binding to the original payment | provider result `original_reference` must equal the captured intent's `provider_reference`; a refund reference equal to the sale reference is rejected |
| Binding to this refund | provider `cart_id` must equal the local refund id (SOFRA sends `cart_id = refund.id`) |
| Amount / currency must match | provider amount and currency must equal the approved refund's `amount` / `currency` |
| Ambiguous outcome stays `processing` | timeouts/connection errors/reset responses keep `processing`; `PaymentProviderError` is raised and the reference (if any) is persisted |
| No second submission while unresolved | `processing` with a reference → reconcile only; `processing` without a reference → `409 Conflict` |
| Retry reconciles first | any `provider_reference` present short-circuits `submit_refund` into `reconcile_refund` |
| Capacity guarded under lock | `_refundable_intent` locks the intent `FOR UPDATE`; `_refunded_total` counts `requested`, `approved`, `processing`, `succeeded`, excluding the refund itself |
| Caller reference never trusted | `provider_reference` is written only from `ProviderRefund.provider_reference`; the HTTP body field is ignored |

## 4. Provider contract and idempotency

Refund creation (existing adapter, now wired):

- `POST {PAYTABS_HOST}/payment/request`
- body: `profile_id`, `tran_type="refund"`, `tran_class="ecom"`, `tran_ref=<original sale tran_ref>`, `cart_currency`, `cart_amount` (3 dp, half-up), `cart_description`, `cart_id=<local refund id>`
- response: refund's own `tran_ref` (must be present and must differ from the sale reference), `payment_result.response_status`, `cart_amount`, `cart_currency`, `cart_id`
- mapping: `A → succeeded`, `P → pending`, `D`/`E` → `failed`, anything else → `pending`

Refund query (used by reconciliation):

- `POST {PAYTABS_HOST}/payment/query` with `profile_id`, `tran_ref=<refund reference>`
- returned `tran_ref` must equal the queried one, otherwise `PaymentProviderError`
- same status mapping; amount parsed from `cart_amount`

Idempotency strategy: PayTabs' refund endpoint has no client idempotency key. SOFRA therefore makes the **local refund row** the idempotency unit:

1. Lock the refund row; refuse a second submission once `provider_reference` exists.
2. Commit `processing` before the network call (crash-safe claim).
3. Persist the provider reference immediately after a usable response, in its own commit, so an unverifiable/mismatched answer still blocks resubmission.
4. The refund journal uses `idempotency_key = refund.settle:<refund id>`, so repeated callbacks/reconciliation cannot double-post.

If the provider answers ambiguously and no `tran_ref` was returned, the refund remains `processing` with `provider_reference = NULL` and **cannot** be auto-queried: PayTabs' query needs the refund's own `tran_ref`. Because SOFRA sent `cart_id = <refund id>`, the operator can locate the refund transaction in the PayTabs dashboard by cart id and then record the outcome. Until then the row correctly holds capacity and refuses a second refund.

## 5. Settlement

`_settle_refund(refund)` is the only settlement path and runs only from verified provider success:

- Posts exactly one balanced journal: `debit liability.customer_advance / credit cash.psp`, `source_type="refund"`, `source_id=refund.id`, `idempotency_key="refund.settle:<id>"`.
- Applies commission reversal using the pre-existing proportional rules when `commission_policy="reverse"` (same rounding and partial-refund behavior as before); reversed-in-full commission is marked `reversed`.
- Sets intent to `refunded` only when the sum of non-failed refunds (this one included) equals the captured amount, otherwise `partially_refunded`; sets `order.payment_status="refunded"` only for a full refund.
- Re-reads `refunded_before` excluding the current refund, so full refunds are not misclassified as partial.
- Returns early when the refund is already `succeeded`; repeated entry is a no-op.
- Capacity is **not** re-checked here: the money has already moved at PayTabs, so settlement must not fail on a capacity race.

Provider-confirmed failure sets `failed` + `failure_code` with **no** journal and no intent/order change; capacity is released because `_refunded_total` excludes `failed`.

## 6. Reconciliation

`FinanceService.reconcile_refund(refund_id)`:

- Locks the refund; returns immediately for `succeeded`/`failed` (replay-safe).
- Requires `processing`; `approved` is rejected (not submitted yet).
- Requires a provider reference; otherwise raises `InvalidState` explaining the operator recovery procedure (cart id = refund id) — it does not invent a lookup.
- Queries PayTabs, binds the result (payment/cart/amount/currency) and applies success → `_settle_refund`, failure → `failed`, pending → stays `processing`.
- Audits `refund.reconciled` with only the provider status, and `refund.reconciliation_failed` with only the exception class name on errors.

HTTP: `POST /finance/refunds/{id}/reconcile`, gated by `get_admin_user`. Concurrent reconciliation is serialized by the refund row lock; duplicate journals are additionally blocked by the settlement idempotency key.

## 7. Provider maintenance sweep

`reconcile_provider_pending_refunds(limit=1..100)` selects `processing` refunds with a non-empty reference on PayTabs intents, ordered oldest-first, `FOR UPDATE OF finance_refunds SKIP LOCKED` on PostgreSQL, and reconciles each row inside its own try/except. Failures are isolated (recorded in `failed`, audited by exception class), pending rows counted as `skipped`, terminal changes as `changed`, and `attempted` lists every visited row. `POST /finance/provider/reconciliation` (admin-only) runs the payment sweep first, then the refund sweep, committing once; payment counters are unchanged and refund counters appear under `refunds`. No worker or scheduler was added.

## 8. Legacy `process_refund()` safety

`process_refund()` no longer settles refunds:

- `refund.status == "succeeded"` → returns the row unchanged (idempotent read; no journal is created).
- `failure_code` on `approved`/`processing` → `failed` + code, no journal (terminal failure moves no money).
- anything else, including a `provider_reference` argument → `PolicyRequired` ("A refund settles only from verified provider success…") and no journal.

`provider_reference` is retained in the signature only for backward compatibility and is never used. The HTTP `/process` route no longer passes it to the service; it submits through PayTabs (or records `failure_code` when supplied). Existing tests that used the unsafe local-success path were migrated to `submit_refund`, and a dedicated test asserts the legacy refusal. No unsafe production path remains (`grep` over `app/` shows only `submit_refund`, `reconcile_refund`, and the failure-only `process_refund` call).

## 9. Tests and evidence

### Required-case coverage

| # | Requirement | Test |
| --- | --- | --- |
| 1 | Approved refund submits to PayTabs | `test_refund_submission_is_provider_backed_and_settles_once` (payload binds sale ref, amount, currency, `cart_id=refund id`) |
| 2 | Provider pending → stays `processing` | `test_pending_provider_refund_stays_processing_until_verified` |
| 3 | Provider success → one settlement journal | same test + `_refund_ledger == (1, 2)` |
| 4 | Provider failure → no success journal | `test_provider_refund_failure_marks_failed_without_journal` |
| 5 | Timeout after possible acceptance → `processing` | `test_ambiguous_submission_stays_processing_and_never_resubmits` (502, row `processing`, no reference, no journal) |
| 6 | Retry after ambiguity does not duplicate | same test (second submit → 409, one provider request) |
| 7 | Reconciliation finds a pending success | `test_pending_provider_refund_stays_processing_until_verified` |
| 8 | Reconciliation finds a terminal failure | `test_provider_refund_failure_marks_failed_without_journal` + query mapping test; failure discovery via reconcile also covered by `_apply_provider_refund` failure branch |
| 9 | Repeated reconciliation does not duplicate journals | pending test (second reconcile) and `test_partial_and_full` replay |
| 10 | Concurrent submissions → one provider refund | `test_concurrent_submissions_create_one_provider_refund` (2 threads, one provider call, one journal) |
| 11 | Capacity cannot be exceeded | `test_refund_capacity_is_enforced_before_provider_submission` + `test_submit_refund_rechecks_capacity_under_race` (SQL) |
| 12 | Incorrect provider reference rejected | `test_provider_refund_evidence_must_match_the_local_refund` (foreign `original_reference` → 403); adapter test rejects a foreign queried `tran_ref` |
| 13 | Wrong payment/amount/currency rejected | same binding test (cart id, amount, original reference; currency check in `_apply_provider_refund`) |
| 14 | Partial and full refunds keep accounting correct | `test_partial_and_full_refunds_preserve_accounting` (20.000 sale, 8.000 then 12.000; `partially_refunded` → `refunded`, balanced ledger), `test_partial_refund_reversal_balances`, `test_payment_capture_commission_and_full_refund`, `test_postgres_refund_with_commission_reversal_is_balanced` |
| 15 | Legacy `process_refund()` cannot bypass verification | `test_legacy_process_refund_cannot_bypass_provider_verification`, plus legacy-refusal assertions in the SQL lifecycle test |
| 16 | Unauthorized callers cannot submit or reconcile | `test_refund_http_boundary_is_store_scoped_and_admin_gated` (customer/owner 403 on reconcile, customer 403 on submit with real permission helper restored) |
| 17 | Provider errors/sensitive data redacted | `test_ambiguous_submission_stays_processing_and_never_resubmits` (audit reason is `RuntimeError`, no token/email stored); client body is the fixed 502 message |
| 18 | Sweep includes refunds and isolates failures | `test_refund_maintenance_sweep_reconciles_and_isolates_failures` (one changed, one failed, failed row still `processing`, counters consistent) |
| — | Real HTTP reconcile boundary + authorization | `test_refund_http_boundary_is_store_scoped_and_admin_gated` and `test_pending_provider_refund_stays_processing_until_verified` call `POST /finance/refunds/{id}/reconcile` through `TestClient` |

### Counts

- `tests/finance` (whole directory, after the final code edit): **181 passed, 0 failed, 0 skipped** in 294 s
- `tests/finance/test_paytabs_contract.py`: **33 passed** (20 pre-existing + 13 refund cases; includes the real HTTP reconcile boundary)
- `tests/finance/test_paytabs_payload.py`: **4 passed** (2 pre-existing + 2 refund adapter contract)
- `tests/finance/test_finance_service_sql.py`: **22 passed** (refund subset: 6)
- `tests/finance/test_postgres_lifecycle.py`: **9 passed**
- Full backend suite: **TBD**
- Scoped Ruff on touched files: `All checks passed!`
- `python -m compileall` on touched app modules: exit 0
- Alembic: single head `l20261126financecustody` (unchanged; no migration created or applied outside disposable databases)

## 10. Environment evidence

- Every DB-backed refund test used the disposable PostgreSQL cluster fixture (`tests/ephemeral_postgres.py`), which runs `initdb` into a temporary directory, prints `[ephemeral-pg] disposable cluster on port <random> ... no shared database contacted`, and removes the cluster on teardown. SQLite-backed service tests used the in-memory `finance_db` fixture.
- No connection to `sofra_dev`, staging, production or any shared database was made; `PAYTABS_*` values in tests are local fakes (`PAYTABS_ENABLED=true`, profile `123456`, server key `local-server-key`).
- No real PayTabs traffic: the provider is either `ScriptedPayTabs` (finance service path) or an `httpx.Client` recorder (adapter contract tests). No card data, customer data or production credential was used.
- No Docker volume, migration, deploy, notification or Git mutation was performed.

## 11. Remaining limitations and operational requirements

1. **Sandbox verification is outstanding.** Endpoint paths, field names, `cart_id` echo behavior and refund status codes come from the existing adapter contract and were exercised only against fakes. Before production: run one full and one partial refund against the PayTabs sandbox, confirm the refund `tran_ref`, `cart_id` echo, `A/P/D` statuses, and a query round-trip, then record the result here.
2. **Ambiguous submissions without a reference need an operator.** The row stays `processing` and blocks resubmission by design. Recovery procedure: locate the refund transaction in the PayTabs dashboard by `cart_id = <refund id>` (or from the original sale's refund list). If it exists, record its reference/status for reconciliation; if it does not, the operator may record a terminal failure via the failure path. There is no API to attach a reference to a reference-less row.
3. **Sweep is operator-driven only.** No worker/scheduler was added. Production should invoke `POST /finance/provider/reconciliation` from the existing admin maintenance runbook on a bounded cadence.
4. **Refunds are PayTabs-only.** `submit_refund` fails closed (`422`) for non-PayTabs or non-captured intents; the sweep ignores them.
5. **Legacy rows.** Refunds that the old code marked `succeeded` from caller evidence (if any exist outside test databases) are not re-verified; an audit query is advisable before enabling real refunds.
6. **Unpublished readiness.** Operationally activating refunds also requires `PAYTABS_ENABLED`, `PAYTABS_PROFILE_ID`, `PAYTABS_SERVER_KEY`, `PAYTABS_REGION` in the target environment and the refund permission grants (`finance.refund.approve`) reviewed.
