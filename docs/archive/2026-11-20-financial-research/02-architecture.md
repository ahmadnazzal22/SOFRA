# SOFRA / KORSERA Financial Infrastructure — Phase 3 Architecture (draft to be reconciled with Phase 1 audit)

Status: design baseline; money precision revised to the proposed canonical `NUMERIC(12,3)` pending owner approval (see `06-precision-policy.md`). Sections marked **AUDIT-LINK** have been reconciled with the Phase 1 inventory; integration remains approval-gated.
The **Financial Command Center dashboard is explicitly excluded** from this phase.

## 0. Guiding principles

1. The double-entry ledger is the **authoritative** record of all money movement. Order/payment/settlement tables hold *state and references*, never authoritative balances.
2. Posted journal entries and lines are **immutable**. Corrections are made with explicit reversal/adjustment entries linked to the original source event.
3. Every financial mutation is **atomic** (single DB transaction) and **idempotent** (stable business key + unique constraint + stored request fingerprint).
4. Money uses `Decimal`/`NUMERIC` only; no `float`, no JavaScript numbers in financial paths. JOD uses 3 decimal places (ISO 4217 minor unit).
5. Provider responses are untrusted until signature-verified and re-read from the provider where required. Provider adapters fail closed until explicitly configured and approved.
6. All financial actions are attributed to an actor, role, permission and reason, and recorded in an append-only audit log.
7. No new external service or dependency is introduced for the core (see `01-github-research.md`).

## 1. Module map (KORSERA domain)

```
backend/app/models/finance/       SQLAlchemy models (ledger, payments, cod, commissions, refunds, settlements, controls)
backend/app/schemas/finance/      Pydantic request/response contracts
backend/app/services/finance/     Domain services (money.py, ledger.py, payments.py, cod.py, commissions.py,
                                  refunds.py, settlements.py, controls.py, outbox.py)
backend/app/repositories/finance/ Read/query helpers (balances, statements, reports) — no authority to post
backend/app/api/routes/finance/   REST routes + webhook endpoint
backend/migrations/versions/      Alembic migrations with constraints and append-only triggers
backend/tests/finance/            Isolated tests
docs/archive/2026-11-20-financial-research/                   Architecture, operations, verification register
```

**AUDIT-LINK:** reuse the existing `PaymentProvider` protocol shape in `app/services/payments.py` (it is a fail-closed stub) rather than deleting it; extend it behind the new orchestration service. Reuse the existing append-only audit mechanism rather than creating a parallel audit log.

## 2. Money and currency policy

- `CurrencyPolicy` registry: `JOD` exponent 3; other ISO codes only added with explicit exponent and provider compatibility check.
- Internal quantisation: `Decimal.quantize(Decimal('0.001'), ROUND_HALF_UP)` for JOD; stored as proposed canonical `Numeric(12,3)` with a DB check that the value is an exact multiple of the currency's minor unit where currency is known. Main remains `Numeric(10,3)` until the migration plan in `06-precision-policy.md` is approved.
- Helpers: `to_minor_units(amount, currency) -> int`, `from_minor_units(int, currency) -> Decimal`, `quantize_money`, `assert_same_currency`.
- All ledger lines in a journal entry must share one currency. Multi-currency transfers require two explicit entries linked by a `fx_reference` with an approved rate snapshot; no implicit conversion.
- Provider amounts are compared in **minor units** against the expected amount; mismatches are hard failures, never silently rounded.

## 3. Double-entry ledger

### 3.1 Tables

| Table | Purpose | Key invariants |
|---|---|---|
| `financial_accounts` (chart of accounts) | code, name, type (`asset`, `liability`, `equity`, `revenue`, `expense`), currency, parent_id, active, system flag | unique `(code, currency)`; acyclic parent; system accounts protected from deletion |
| `accounting_periods` | start/end, status (`open`, `closed`, `locked`), closed_by/at | no posting into closed/locked periods without an approved adjustment permission |
| `journal_entries` | id, entry_no (sequence), source_event_type, source_event_id, reference, currency, description, posting_at, period_id, status (`posted`, `reversed`), reversal_of_id, created_by | unique `(source_event_type, source_event_id, entry_type)`; append-only; immutable hash chain |
| `journal_lines` | entry_id, account_id, debit, credit, line_no, memo | exactly one of debit/credit > 0 per line; sum(debit)=sum(credit) per entry; append-only |
| `journal_entry_hashes` (or columns on entries) | previous_hash, entry_hash | tamper-evident chain over canonical entry+lines payload |
| `ledger_integrity_checks` | run_at, result, details, actor | scheduled/manual integrity verification history |

### 3.2 Posting rules (canonical templates)

Each template is a function that returns a balanced `JournalDraft` and is the **only** way to post for that event type:

- `order_cod_authorized`: debit `COD_Receivable_Customer`, credit `COD_Payable_Restaurant` + credit `SOFRA_Commission_Revenue` + credit `Courier_COD_Collection_Liability` per snapshot.
- `order_online_captured`: debit `Provider_Clearing`, credit `Customer_Prepaid` (or direct revenue split on capture), then split to restaurant payable / commission revenue / courier delivery payable.
- `cod_collected`: debit `Courier_Cash_Custody`, credit `COD_Receivable_Customer`.
- `cod_handover`: debit `SOFRA_Cash_Account`, credit `Courier_Cash_Custody`.
- `refund_issued`: reverse the applicable revenue/payable lines; debit refund liability, credit customer/provider clearing.
- `commission_adjusted`: approved delta between commission revenue and restaurant payable.
- `settlement_paid`: debit restaurant/courier payable, credit bank/cash account.
- `reversal`: exact inverse of an original entry, linked by `reversal_of_id`; never mutates the original.

### 3.3 Integrity

- DB triggers block `UPDATE`/`DELETE` on `journal_entries` and `journal_lines` except for a tightly scoped `status` transition to `reversed` on the entry (line rows never change).
- `verify_ledger()` recomputes per-entry balance, per-account balance from lines, hash-chain continuity, period validity, and orphan references; writes an integrity-check record.
- Balances are computed with `SUM(debit) - SUM(credit)` over lines. Any cached/reporting projection is explicitly derived and rebuildable; it is never used for posting decisions.

## 4. Payment orchestration

### 4.1 State machines

`payment_intent`: `requires_payment_method → requires_confirmation → processing → requires_action → succeeded | failed | canceled | expired`.
Only declared transitions are allowed; illegal transitions raise a domain error and are audit-logged.

`payment_attempt`: `created → authorized → captured | voided | failed`; each attempt has provider, method type, idempotency key, amounts, timestamps and raw (sanitized) provider error code.

`refund`: `requested → pending_approval → approved → provider_processing → succeeded | failed | rejected | canceled`.

### 4.2 Tables

- `payment_intents`: order_id, customer_id, amount, currency, method_type (`cod`, `card`, `wallet`), status, idempotency_key, expires_at, provider_reference, created/updated.
- `payment_attempts`: intent_id, provider_code, idempotency_key unique, request fingerprint, provider_reference, status, failure_code/message (sanitized), timestamps.
- `payment_methods`: customer_id, provider_code, token (opaque), brand/last4 only, expiry, status — no PAN/CVV storage.
- `webhook_events`: provider_code, provider_event_id unique, event_type, payload_hash, signature_verified_at, received_at, processing_status, error, processed_at. Unique `(provider_code, provider_event_id)` makes duplicate delivery harmless.
- `idempotency_keys`: scope, key, request_hash, status, response_json, locked_at, expires_at; unique `(scope, key)`. Concurrent replay returns the original result or a 409.
- `financial_outbox`: id, event_type, aggregate_type/id, payload_json, occurred_at, published_at, attempts, next_attempt_at, last_error. Transactional outbox: written in the same DB transaction as the state change and dispatched asynchronously.
- `reconciliation_batches`: provider_code, period_start/end, status, matched/unmatched counts, created_by; `reconciliation_items` link provider rows to intents/attempts with match status and discrepancy amounts.

### 4.3 Provider adapter boundary

```python
class PaymentProvider(Protocol):
    code: str
    supported_currencies: frozenset[str]
    def create_intent(req) -> ProviderIntent
    def get_intent(reference) -> ProviderIntent
    def capture(reference, amount) -> ProviderResult
    def void(reference) -> ProviderResult
    def refund(req) -> ProviderRefund
    def verify_webhook(raw_body: bytes, headers: Mapping[str, str]) -> VerifiedEvent
```

- `get_payment_provider(code)` reads configuration from settings/secrets, refuses unknown or unapproved providers (`PaymentProviderNotConfigured`).
- Adapters map provider-specific errors to a normalised `ProviderErrorCode`; raw payloads are sanitized before storage.
- COD is an internal adapter with no network calls; it follows the same intent/attempt state machine.
- Retry policy: bounded exponential backoff with jitter for transient errors, no retry on determinate failures (declined, invalid amount), all attempts recorded; per-provider timeout from config.
- Webhook verification: HMAC over raw bytes with provider secret, timestamp freshness window, constant-time comparison, unique event id, then outbox processing. Unknown secrets or failed signatures produce 400 and no state change.

**AUDIT-LINK:** preserve backward compatibility of `PaymentIntentRequest`, `PaymentIntent`, `PaymentProvider` and `PaymentProviderNotConfigured` currently defined in `app/services/payments.py`; the fail-closed test must continue to pass.

## 5. COD lifecycle

- `cod_collections`: order_id, intent_id, courier_id, expected_amount, collected_amount, currency, status (`assigned`, `collected`, `partially_collected`, `failed`, `handed_over`, `disputed`), collected_at, evidence_ref, created/updated.
- `courier_cash_ledgers` are **views over journal lines** on `Courier_Cash_Custody` accounts, not mutable balance columns.
- `cash_handovers`: courier_id, from/to actor, amount, currency, handover_at, status, discrepancy_amount, notes, approved_by.
- `cod_disputes`: collection_id, opened_by, reason, status, resolution, resolved_by/at.
- Rules: partial collection requires explicit reason and approval; shortage/excess posts an adjustment entry; failed collection reverses the COD receivable but keeps an immutable event trail; every amount is traceable `order → intent → collection → handover → journal entry`.

## 6. Marketplace commissions

- `commission_rules`: id, scope (`global`, `store`, `branch`), scope_id, rate (`Numeric(9,6)`), fixed_amount, min_amount, max_amount, effective_from/to, currency, status, created_by.
- `commission_snapshots`: order_id, rule_id, rate, fixed/min/max, computed_amount, computed_at, immutable. Historical orders always read their snapshot, never the current rule.
- `commission_adjustments`: snapshot_id, amount_delta, reason, approved_by, created_at; each adjustment posts a ledger adjustment.
- Calculation order: base = order subtotal (delivery fee excluded unless configured), percent + fixed, clamp min/max, quantize to currency exponent, then snapshot. Refunds reverse commission proportionally to refunded item amounts.

## 7. Refunds and cancellations

- `refund_requests`: order_id, payment_intent_id, requested_by, reason, amount, currency, scope (`full`, `partial`, `items`, `delivery_fee`), status, approver_id, approved_at, provider_refund_reference, created_at.
- `refund_items`: request_id, order_item_id, quantity, amount.
- Approval policy: customer-requested below threshold may be auto-approved by store; above threshold or admin-initiated requires a finance role; every approval recorded in audit log and in `approval_decisions`.
- Online payments call provider refund through adapter with idempotency key `refund:<request_id>`; COD refunds are ledger adjustments/cash reversal only.
- Refund never mutates the original posting; it posts linked reversal/adjustment journal entries and updates the order payment status through a controlled transition.

## 8. Settlements

- `settlement_periods`: party_type (`restaurant`, `courier`), party_id, start/end, status, cutoff_at.
- `settlement_statements`: period_id, party, gross, commission_deduction, refund_deduction, adjustments, net_payable, currency, status (`draft`, `reviewed`, `approved`, `paid`, `disputed`), approved_by/at.
- `settlement_lines`: statement_id, source_type (`order`, `refund`, `adjustment`, `cod_shortage`), source_id, amount, direction.
- `payout_requests`: statement_id, method (`bank`, `cash`), reference, status (`requested`, `approved`, `processing`, `paid`, `failed`, `canceled`), approved_by, paid_at, failure_reason.
- Concurrency: one active payout per statement enforced by unique index; amounts recomputed from ledger and immutable lines at approval time; disputes freeze payout.

## 9. Financial controls

- New permissions (added via a seeded migration, reusing existing role/permission tables): `finance.ledger.read`, `finance.journal.post`, `finance.journal.reverse`, `finance.refund.approve`, `finance.settlement.approve`, `finance.payout.execute`, `finance.cod.reconcile`, `finance.report.read`, `finance.admin`.
- Separation of duties: requester ≠ approver; poster ≠ reverser; payout executor ≠ statement approver. Enforced in services, not just UI.
- Limits: per-action max amounts by role; velocity checks (count/amount per actor/customer per hour); suspicious-activity flags stored with evidence and review status.
- Append-only audit: every financial command writes actor, action, target, before/after state summary, reason, request id, IP/UA, timestamp. Audit rows are never updated or deleted.
- Alerts: reconciliation mismatch, ledger imbalance, duplicate-event conflict, failed payout, approval breach — written to `financial_alerts` with severity/status/owner.

## 10. API surface (all under existing authenticated + test-environment router guard unless stated)

| Method | Path | Purpose |
|---|---|---|
| POST | `/finance/payment-intents` | create intent (idempotency key required) |
| POST | `/finance/payment-intents/{id}/confirm` | confirm/attempt capture |
| GET | `/finance/payment-intents/{id}` | status |
| POST | `/finance/refunds` | request refund |
| POST | `/finance/refunds/{id}/approve` | approve/reject with reason |
| POST | `/finance/webhooks/{provider}` | provider webhook (signature verified, deduped) — unauthenticated by design, verified by HMAC |
| GET | `/finance/ledger/accounts` | chart of accounts (permission-gated) |
| GET | `/finance/ledger/accounts/{id}/balance` | balance from lines as-of timestamp |
| POST | `/finance/ledger/journal-entries` | post a draft (permission-gated) |
| POST | `/finance/ledger/journal-entries/{id}/reverse` | reversal (permission-gated) |
| POST | `/finance/ledger/verify` | run integrity check |
| POST | `/finance/cod/collections/{id}/collect` | record cash collection |
| POST | `/finance/cod/handovers` | record cash handover |
| POST | `/finance/cod/reconcile` | reconcile period |
| GET/POST/PATCH | `/finance/commissions/rules` and `/finance/commissions/snapshots/{order_id}` | rules and snapshots |
| POST | `/finance/settlements/periods` | open period |
| GET | `/finance/settlements/statements` | statements with filters |
| POST | `/finance/settlements/statements/{id}/approve` | approve statement |
| POST | `/finance/payouts` | request payout |
| POST | `/finance/payouts/{id}/execute` | execute payout (dual control) |
| GET | `/finance/reports/*` | financial reports (permission-gated) |

Webhook route must be mounted **without** the user-auth dependency but with the test-environment guard where applicable; signature verification replaces user authentication.

## 11. Events and background processing

- Domain events: `payment_intent.created/confirmed/succeeded/failed/expired`, `payment_attempt.created/succeeded/failed`, `webhook.received/verified/rejected`, `cod.collected/handed_over/reconciled/disputed`, `refund.requested/approved/succeeded/failed`, `commission.snapshot_created/adjusted`, `settlement.statement_created/approved`, `payout.requested/paid/failed`, `ledger.entry_posted/reversed`, `alert.raised`.
- Transactional outbox ensures event publication cannot be lost after commit. Dispatcher is idempotent by outbox row id and event key; delayed/duplicate events cannot produce duplicate postings (unique source-event constraints on journal entries).
- Scheduled jobs: intent expiry scan, webhook/outbox retry, provider reconciliation import, ledger integrity check, settlement period rollover, alert escalation.

## 12. Transaction boundaries and concurrency

- A single `Session` transaction covers: state transition + journal posting + outbox event + audit record.
- Optimistic concurrency via `version_id` columns on mutable state tables; stale writes raise 409.
- Pessimistic `SELECT ... FOR UPDATE` on statements, intents and cash custody accounts when posting; unique indexes provide the final guard.
- All posting services accept a `Session` and never commit internally unless they own the unit of work; route layer owns commit boundaries.

## 13. Deferred work

- Financial Command Center dashboard: **deferred** until all infrastructure, APIs, integrations and operations are complete, immediately before final end-to-end testing.
- Live provider adapters/merchant accounts: blocked on human approval/credentials (see research doc §3).

## 14. AUDIT-LINK resolution (Phase 1 infrastructure audit, 2026-11-20)

1. **Migrations:** two current heads — `c20261113mfa` (auth chain) and `d20261117assistantmemory` (catalog/orders chain). The finance migration will declare `down_revision = ("c20261113mfa", "d20261117assistantmemory")`, merging them into one head. Naming: `f<yyyymmdd>_finance_<feature>.py` with compact revision ids (`f20261120financecore`). Guards in `app/db/migration_target.py` and `migrations/env.py` are strict; finance migration must never be run outside `sofra_test` (or explicitly confirmed `sofra_dev`, which this work will not do).
2. **Permissions/audit:** reuse deterministic UUID5 namespace `6f1c2f5e-6b0b-4f5a-9d1e-2b5a7c9e8f10` and `uuid5(ns, "sofra-permission:<key>")` from `c20261112_permission_seed.py`; use `app.services.audit.record_event(session, event_type, actor_id, subject_id, details)` and avoid its forbidden detail keys (password, otp, code, token, secret, mfa_*, authorization, etc.). Admin routes require MFA via existing `get_current_user`.
3. **Order integration (main worktree):** quote/create path is `orders.py:41-80` → `services/orders.py:262-346` (`_calculate_order`) → `create_order` (`services/orders.py:408-520`). Server recomputes prices; JOD-only; `Numeric(10,3)`; `payment_status` is set to `"unpaid"` once and **never** advanced. Cancellation (`services/orders.py:699-856`) only changes order status; no refund/event exists. Finance services must add state transitions without rewriting order pricing logic. The `PaymentProvider` stub's dataclass shapes must remain compatible (`test_payment_provider.py:9-14` pins fail-closed `get_payment_provider()`).
4. **Tests:** PostgreSQL + PostGIS required; `TEST_DATABASE_URL` must point at database literally named `sofra_test`; `SOFRA_TESTING=1` disables the application engine and migrations; `SOFRA_ENVIRONMENT=test` routes API sessions to the test engine. Tests use outer transaction + SAVEPOINT rollback. No PostgreSQL/PostGIS finance dependency beyond existing stack.
5. **Worktree reuse:** pending final Phase 1 worktree audit (in progress). No financial code exists in the main worktree beyond the fail-closed `PaymentProvider` stub.
