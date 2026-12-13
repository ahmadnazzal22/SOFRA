# Freebuff PayTabs Refund — Final Verification Report

Date: 2026-11-27  
Repository: `C:\dev\SOFRA` (backend only)  
Scope: Freebuff-owned refund submission, provider-backed verification, reconciliation, resolution, ledger settlement, and related tests. No bot/assistant, order, discount, loyalty, or final-amount contract was changed.

## Readiness labels (kept separate)

| Gate | State | Basis |
| --- | --- | --- |
| Engineering Complete | **YES** | Refund state machine, idempotency, provider binding, admin resolution, and regressions implemented; all local suites clean on final run |
| Local PayTabs Contract Verified | **YES** | Scripted PayTabs adapter and HTTP contract tests only; no network traffic |
| Webhook Signature/Timestamp Hardening Verified | **YES** | Freshness validation unchanged; stale/forged signatures still rejected; stale test fixture corrected |
| PayTabs Sandbox Verified | **NO** | Real PayTabs calls were explicitly out of scope |
| Operationally Activated | **NO** | No credentials, scheduler, deployment, or environment activation was performed |
| Production Ready | **NO** | Sandbox verification, legacy-row audit, credential/permission review, and recurring sweep ownership remain |

## 1. Audit findings and disposition

| # | Finding | Evidence before hardening | Disposition |
| --- | --- | --- | --- |
| 1 | Caller-supplied `provider_reference` could previously settle a refund without contacting PayTabs | Prior report `FREEBUFF_PAYTABS_REFUND_END_TO_END_COMPLETION_REPORT.md`, root cause section | Already fixed in the earlier implementation: settlement requires verified `ProviderRefund` evidence |
| 2 | Refund status transitions were implicit | Direct service review showed assignments such as `refund.status = "approved"`, `"processing"`, `"failed"`, `"succeeded"` scattered across paths | Added explicit `_ALLOWED_REFUND_TRANSITIONS` and `_transition_refund` with audited transitions |
| 3 | A local `failure_code` could mark a submitted refund `failed` after the provider request had started | `process_refund()` accepted `failure_code` while status was `processing` | Refused with `409`; only provider evidence may settle/fail a submitted refund |
| 4 | Idempotency-key replay returned any row with the same key, even for a different amount/reason/policy | `request_refund()` checked only key existence | Replay now requires exact intent/amount/reason/policy match; mismatches raise `409`; concurrent insert uses a savepoint |
| 5 | Provider success without `cart_id` binding could be accepted | `_apply_provider_refund()` treated `cart_id` as optional | `_verify_provider_refund()` now requires `cart_id == str(refund.id)`; missing/foreign cart fails closed |
| 6 | Reference-less ambiguous submission had no evidence-based recovery API | Earlier behavior returned only an operator instruction | Added admin-only `POST /finance/refunds/{id}/resolve`; operator reference is a query key only, never proof |
| 7 | Partial-refund settlement recorded a fake `captured -> refunded` payment status event | `_settle_refund()` fabricated the `from_status` | The real transition (`captured`/`partially_refunded` -> `refunded`/`partially_refunded`) is now recorded |
| 8 | Four finance webhook tests failed late in the full suite because a module-level `NOW` fixture went stale | All four returned `403 Webhook timestamp is outside the allowed window.` | Test-only `_fresh_now()` helper used for webhook body/header timestamps; production validation and tolerance unchanged |

## 2. Changed files and functions

All paths are relative to `C:\dev\SOFRA\backend`.

| File | Change in this final hardening pass / refund workstream |
| --- | --- |
| `app/services/finance/service.py` | Added `_ALLOWED_REFUND_TRANSITIONS`, `_transition_refund`, `_verify_provider_refund`, `resolve_ambiguous_refund`; hardened `request_refund`, `approve_refund`, `process_refund`, `submit_refund`, `_apply_provider_refund`, `_settle_refund`, `_revert_unsubmitted_refund`; corrected payment status events |
| `app/api/routes/finance.py` | Added admin-only `POST /finance/refunds/{refund_id}/resolve`; kept `/process`, `/reconcile`, and provider sweep surfaces |
| `app/schemas/finance.py` | Added `RefundResolutionRequest` with required, bounded `provider_reference` |
| `app/services/payments.py` | Earlier refund work: `ProviderRefund.cart_id` populated from PayTabs `cart_id`/`cartId` (request fallback) for binding checks |
| `app/services/finance/webhooks.py` | Formatting-only line wrap needed by full `ruff check app tests`; no behavior change |
| `tests/finance/test_paytabs_contract.py` | Added local-failure-after-submission, concurrent idempotency, real status-event, admin-only resolution, foreign-cart rejection, and missing-cart-binding regressions |
| `tests/finance/test_finance_service_sql.py` | Added idempotency-key binding regression and finance pagination-count guards |
| `tests/finance/test_rbac_idor_postgres.py` | Replaced stale module-level webhook timestamps with request-time values in test helpers; explicit stale-signature case preserved |
| `tests/finance/conftest.py`, `tests/finance/test_paytabs_payload.py`, `tests/finance/test_postgres_lifecycle.py` | Earlier refund work: scripted provider, adapter payload/query contracts, provider-backed lifecycle tests |

No schema change or migration was needed. `finance_refunds.status` already documented `processing`, and `provider_reference`, `failure_code`, and `journal_entry_id` already existed.

## 3. Refund contract after hardening

```text
requested -> approved -> processing -> succeeded | failed
                       \-> approved (only when provider was not configured; no request sent)
```

| Rule | Enforcement |
| --- | --- |
| Durable claim before provider call | `submit_refund()` commits `processing` before `refund_intent()` |
| Verified success required | Only `ProviderRefund.status == "succeeded"` may call `_settle_refund()` |
| Reference is never evidence | Caller-supplied `provider_reference` is ignored by `/process`; resolution reference is used only to query PayTabs |
| Strict provider binding | Refund reference must exist and differ from the sale reference; `original_reference`, `cart_id`, amount, and currency must match the local refund |
| Cart binding is mandatory | A provider answer without `cart_id == refund.id` is rejected |
| Ambiguous outcome stays `processing` | Timeout/connection/reset keeps the row locked against resubmission; reference, if returned, is persisted immediately |
| Idempotency key is bound to the full request | Same key with different intent/amount/reason/policy raises `409` |
| Concurrency is safe | Unique idempotency key plus savepoint; the refund row is locked before submit/reconcile/resolve |
| Local failure window is explicit | `failure_code` is accepted only while `approved`; `processing` local failure returns `409` |
| Intent events are truthful | Payment status events use actual `from_status`; partial refunds no longer fabricate `captured` |
| Ledger invariants preserved | One balanced `refund.settle:{refund.id}` journal, commission reversal under existing policy, COD excluded from PayTabs refunds |

## 4. API changes

### New endpoint

`POST /finance/refunds/{refund_id}/resolve`

```json
{"provider_reference": "<PayTabs refund transaction reference>"}
```

- Admin-only (`get_admin_user`).
- Intended for a `processing` refund with no stored provider reference after an ambiguous submission.
- The supplied reference is a lookup key only. PayTabs must return a refund bound to the same original payment, `cart_id`, amount, and currency before any status change or journal post.
- Terminal refunds are replay-safe; non-`processing` refunds are rejected; provider-not-configured remains `503`; provider query failures remain sanitized `502`.
- A foreign/mismatched cart returns `403` and does **not** persist the operator reference, so the operator can retry with the correct transaction.

### Existing endpoints preserved

- `POST /finance/refunds` — create with bound idempotency.
- `POST /finance/refunds/{id}/process` — submit through PayTabs; `failure_code` only records a pre-submission failure.
- `POST /finance/refunds/{id}/reconcile` — admin-only provider query using the stored reference.
- `POST /finance/provider/reconciliation` — admin-driven sweep; refund results remain under the `refunds` key.

## 5. Authorization and security evidence

- `resolve` is denied for customer and store-owner actors in HTTP tests before any provider query occurs.
- A foreign `cart_id` from PayTabs is rejected with `403`; the local refund stays `processing`, `provider_reference` stays `NULL`, no journal is posted, and the intent/order remain unchanged.
- Missing-cart provider success never settles; the durable reference is retained so no second PayTabs refund is submitted.
- Explicit stale webhook signature (`_fresh_now() - 1 hour`) still returns `403`; forged and malformed signatures remain rejected. Production code still verifies raw-byte HMAC and freshness at request time.
- Audit rows record transitions, resolution status, and exception class names only; provider free text is not stored.
- No real customer data, card data, production credential, notification, payment, or refund was used.

## 6. Verification results

All backend commands were run from `C:\dev\SOFRA\backend` with `C:\dev\SOFRA\backend\.venv\Scripts\python.exe`. The global Python interpreter cannot collect HTTP suites because `prometheus_client` is missing there.

| Check | Command | Result |
| --- | --- | --- |
| Changed-suite regression | `python -m pytest tests/test_catalog_search_ranking.py tests/test_catalog_crud_integration.py tests/test_courier_contracts.py tests/finance/test_finance_service_sql.py tests/finance/test_paytabs_contract.py tests/test_admin_management_endpoints.py -q` | **126 passed, 621 warnings in 207.38s (0:03:27)** |
| Four previously stale webhook tests | Explicit node-id rerun | **4 passed, 621 warnings in 87.94s (0:01:27)** |
| Finance suite | `python -m pytest tests/finance -q` | **189 passed, 621 warnings in 419.44s (0:06:59)** |
| Full backend suite — first run | `python -m pytest -q` | 1 order-dependent flake: `1 failed, 1168 passed, 4 skipped, 621 warnings in 1078.56s` |
| Flaked test in isolation | `python -m pytest tests/test_order_lifecycle_e2e.py::test_full_order_cycle_over_http -q` | **1 passed, 621 warnings in 46.13s** |
| Full backend suite — clean rerun | `python -m pytest -q` | **1168 passed, 4 skipped, 621 warnings in 693.36s (0:11:33)** |
| Lint | `python -m ruff check app tests` | **All checks passed!** |
| Compile | `python -m compileall -q app tests` | Exit 0, no output |
| Alembic offline heads | `python -m alembic heads` | `l20261126financecustody (head)` |

The one full-suite failure was `test_full_order_cycle_over_http`, asserting that a fixture item appeared in `/catalog/search` with `q`, latitude, longitude, and `limit=10`. That query shape already applied the same ranking and slice before this work; the test passed alone and the complete suite passed on rerun. No production or test contract was changed in response. The four skips are Ollama integration tests requiring `SOFRA_OLLAMA_MODEL`. The 621 warnings are dependency-level deprecations from `pytest-asyncio`, `deepeval`, and `langsmith`.

## 7. Migration and environment state

- Alembic inspection was offline: `heads` reported a single head `l20261126financecustody`; `history` showed the existing chain ending at that head.
- No migration file was added, modified for schema, upgraded, or downgraded in this work.
- No shared database, `sofra_dev`, staging, or production database was contacted. Tests used disposable PostgreSQL clusters and in-memory SQLite fixtures.
- No Docker volume/service, deployment config, production secret, real PayTabs endpoint, or notification path was touched.
- Git: HEAD remained `2c893c071228bc9effe8c988757d7cab1f0e11d3`; no add, commit, push, merge, reset, clean, checkout, restore, stash, or revert was performed. Pre-existing working-tree changes were preserved.

## 8. Residual blockers and owner actions

1. **Sandbox verification:** run one full and one partial refund against PayTabs sandbox; confirm `cart_id` echo, `tran_ref`, `A/P/D` status mapping, and a query round-trip.
2. **Legacy rows:** audit any pre-hardening `succeeded` refunds for false-success evidence before enabling real refunds.
3. **Sweep ownership:** no scheduler/worker was added. Production must invoke `POST /finance/provider/reconciliation` on a bounded cadence from an approved runbook.
4. **Credentials and grants:** verify `PAYTABS_ENABLED`, `PAYTABS_PROFILE_ID`, `PAYTABS_SERVER_KEY`, `PAYTABS_REGION`, and `finance.refund.approve` role grants in the target environment.
5. **Reference-less submissions:** operators must locate the PayTabs transaction by `cart_id = <refund id>` and call `/resolve`; the system deliberately does not guess a reference.
6. **Non-reproducible full-suite flake:** one initial full run failed in an order-lifecycle catalog assertion; isolated and clean full reruns passed. It is recorded as an observation, not a confirmed defect in the refund work.

## 9. Exclusions

- No bot/assistant route, service, model, prompt, or test was changed.
- No order, discount, loyalty, or final-amount contract was changed.
- No Flutter, Next.js admin UI, Qoder, delivery/maps, or closed COD design work was reopened. The COD change in the companion admin report is limited to the existing `GET /courier/cod/due` page filter, not a delivery redesign.

## 10. Acceptance

Refund hardening is engineering-complete and locally verified with provider fakes. The remaining gates are operational/external and must be closed by the owner before production activation.  
Final status: **ENGINEERING COMPLETE — SANDBOX AND OPERATIONS PENDING**.
