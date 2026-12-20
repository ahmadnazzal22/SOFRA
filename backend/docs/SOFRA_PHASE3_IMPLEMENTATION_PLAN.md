# SOFRA — Phase 3 Implementation Plan (Planning Only)

**Date:** 2026-11-26; implementation-status addendum 2026-11-27  
**Status:** Planning baseline retained for historical review.  
**Implementation status:** The OpenCode-owned loyalty, funding-metadata,
explicit review-decision, privacy and zero-grant phone-reveal subset is
implemented and locally verified. Payment/refund/settlement execution, finance
posting and activation remain out of ownership and unauthorized. See
`OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`.  
**Inputs:** `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` and
`SOFRA_PAYMENT_LOYALTY_IMPLEMENTATION_MASTER_PLAN.md`.

---

## 1. Goal and boundaries

### 1.1 Goal

Prepare an executable, testable and reviewable plan to implement the owner's
approved COD, payment-expiry, provider-conflict, loyalty and delivery-discount
decisions in the correct owner repository, using the closed Phase 1 foundation
and the default-disabled Phase 2 boundary.

### 1.2 Hard boundaries

This plan does **not** authorize or perform:

- Phase 3 implementation;
- starting a Worker, Receiver, Listener, HTTP route or integration runtime;
- real PayTabs/provider contact, payment, refund or settlement;
- creating or applying migrations;
- touching `sofra_dev` or any shared database;
- Docker/service/volume changes;
- production secrets or production configuration changes;
- sending webhooks or external messages;
- Flutter/UI changes;
- changing price, order, discount or loyalty logic during planning;
- deleting or replacing prior work;
- Git write operations.

Phase 1 remains `PHASE 1 CLOSED`. Phase 2 remains `Engineering Complete` +
`Integration Tested with Mocks` only. Both are mock-tested and **not**
operationally activated.

---

## 2. Proposed architecture

```text
OpenCode (owns amount / loyalty)
  authoritative order total + discount creator/funder
  receipt + payment-confirmed fact -> idempotent loyalty award
                |
                | additive contract event (Phase 3 revision)
                v
Phase 2 boundary (still disabled until approval)
  HMAC + kid | replay | outbox | inbox | ordering | retry
                |
                v
Freebuff (owns money execution)
  payment intent | 15-minute expiry | provider conflict check
  COD collection | courier wallet cap | handover | settlement
  finance ledger | refund | reconciliation
```

### 2.1 Architectural rules

1. Phase 1 wire primitives are reused; no parallel security layer is created.
2. Phase 2 receiver/worker remain caller-invoked and default-disabled. They are
   not wired into startup by this plan.
3. OpenCode emits facts; Freebuff executes money. Freebuff never recomputes the
   final amount. OpenCode never posts a financial journal entry.
4. All new contract changes are additive and backward-compatible. Phase 1 v1
   event semantics and strict three-decimal JOD money remain unchanged.
5. The two-decimal courier values `50.00 JOD` and `1.00 JOD` are internal policy
   values, not generic wire money fields.
6. All calculations use `Decimal`. Floating point is forbidden for money.

---

## 3. Responsibility distribution

| Capability | OpenCode | Freebuff |
|---|---|---|
| Final due amount | Authoritative calculation and emission | Read and execute only; no recomputation |
| Promotion / delivery discount creation | Creates discount and records creator | Records funded financial effect |
| Delivery-discount funder | Records SOFRA vs restaurant funder | Ledger records funding party |
| Delivery receipt | Owns order state transition to received/delivered | Reports delivery execution facts, not payment collection |
| Payment intent | No production provider path | Creates, expires, verifies and reconciles intents |
| 15-minute expiry | Treats expiry as lack of confirmation | Owns expiry timestamp and state |
| Late provider success | Consumes verified payment fact | Verifies provider, matches financially, then updates state |
| Provider conflict | No new provider operation | Queries provider before any new intent |
| COD collection | Does not mark collected on delivery | Records independent collection movement |
| Courier wallet | Does not own wallet | Derives trusted balance, enforces cap and reactivation |
| Loyalty | Owns eligibility check, award and ledger | Supplies trusted confirmation; no award/reversal |
| Refund | Consumes verified refund fact; points remain | Executes and records refund |
| Finance ledger | None | Sole owner |

---

## 4. COD and courier-wallet flow

### 4.1 Flow

1. OpenCode determines the authoritative order amount and emits the order fact.
2. Courier delivers the order. Delivery completion changes delivery state only.
3. Courier collects cash from the customer. This creates a separate financial
   collection movement in Freebuff.
4. Collection is recorded with order id, courier id, expected amount from
   OpenCode, collected amount, currency `JOD`, idempotency key and journal
   reference.
5. The courier transfers collected amounts. A **trusted** receipt/settlement
   confirmation is required before the balance used for the cap is reduced.
6. When the trusted balance is `>= 50.00 JOD`, the courier is blocked from new
   orders. Already in-progress orders are not cancelled.
7. The block is lifted only after trusted settlement confirmation and a
   remaining balance `< 1.00 JOD`. Zero is not required.
8. A courier's own claim of having transferred money does not lift the block.

### 4.2 Proposed engineering state labels

These labels are **engineering proposals**, not new financial policy.

| Object | Proposed states | Meaning |
|---|---|---|
| Delivery | `created → accepted → in_delivery → delivered`; `cancelled` from allowed pre-delivery states | Existing delivery lifecycle; never implies collection |
| COD collection | `none → collected → settlement_pending → settled` | Independent financial track |
| Courier wallet | `active → blocked → active` | Derived from trusted settled balance only |
| Handover | `pending → confirmed` or `rejected` | Confirmation must be trusted, not self-reported |
| Reconciliation | `pending → approved / rejected / cancelled` | Existing maker-checker direction retained |

Allowed transitions must reject: `delivered → collected` as an automatic
transition, `blocked → active` without trusted settlement, and any direct
transition that bypasses the `< 1.00 JOD` rule.

### 4.3 Blocked sub-flows

Implementation of these items cannot proceed until the owner answers them:

- beneficiary account for courier transfers;
- proof of transfer and trusted confirmation method;
- transfer/settlement cadence;
- shortage and cash-difference handling.

---

## 5. Electronic-payment flow and 15-minute expiry

1. Freebuff receives the authoritative due amount from OpenCode.
2. Before creating an intent, Freebuff runs the provider-conflict guard in §6.
3. On allowed creation, Freebuff stores `created_at` and derived
   `expires_at = created_at + 15 minutes`.
4. At `expires_at`, the local operation becomes expired. This is **not** proof
   that the provider failed.
5. A late provider success notification is accepted, verified and matched:
   raw HMAC verification, `kid`/timestamp/replay checks, provider query,
   order/amount/currency/reference match, idempotent finance posting, then
   payment and order state update.
6. A late failure/cancel cannot undo a verified settled capture.
7. No amount is recomputed in Freebuff.

Tests must cover `t+14:59`, `t+15:00`, `t+15:01`, late success after local
expiry, duplicate/late/out-of-order notifications and no double capture.

---

## 6. Provider-conflict prevention

### 6.1 Rule

Before any new electronic payment intent for an order, Freebuff must determine
whether a prior operation for that order is still pending at the provider.

### 6.2 Decision table

| Prior provider state | New intent allowed? | Required action |
|---|---|---|
| Pending / unknown / query failed | **No** | Keep local operation pending; verify/reconcile with provider first |
| Confirmed success | No | Update payment and order state per approved contract; post verified finance record once |
| Confirmed failed or cancelled | Yes, after recorded verification | Allow exactly one new attempt with a fresh idempotency key |
| No prior operation found and provider query succeeded | Yes | Create one intent bound to order id, amount, currency and idempotency key |

Concurrent creates for the same order must converge on one intent. Conflicting
operations that could deduct the amount twice are forbidden.

---

## 7. Late webhook handling

1. Preserve raw body, signature, event id and provider reference.
2. Verify HMAC with the provider adapter and reject replay/tampering.
3. Query the provider for the authoritative operation state; do not trust the
   notification alone for financial effect.
4. Match order id, amount, currency, cart/reference and idempotency key.
5. Apply effects in one transaction with idempotency; record a duplicate result
   for repeats.
6. If the provider state is success after local expiry, transition to paid and
   post the finance record once.
7. If verification or matching fails, quarantine with retry/dead-letter; never
   silently ignore.

---

## 8. Loyalty eligibility and no reversal on refund

### 8.1 Eligibility rule

OpenCode awards points only when both facts are present:

1. customer actually received the order;
2. payment of the order value is confirmed.

For COD, payment confirmation means a trusted independent collection/settlement
fact from Freebuff, not delivery completion and not a courier self-claim. For
online payment, it means a verified provider result and matching finance record.

### 8.2 Proposed state labels

| Loyalty state | Meaning |
|---|---|
| `ineligible` | One or both conditions absent |
| `eligible` | Both conditions present, award not yet applied |
| `awarded` | Award posted once with order-scoped idempotency |
| `preserved_after_refund` | Award remains after partial/full refund |

### 8.3 Required corrections

- Remove the current `delivered`-only earn trigger in both repos.
- Do not award on created, accepted, in-delivery or quote events.
- Award once using the existing order-scoped key pattern.
- Do not reverse points on partial or full refund.
- Cases outside the literal approved text must be escalated; no automatic
  reverse-on-cancel-after-award policy is invented by this plan.

---

## 9. Delivery discounts and funding source

1. Funding is selected explicitly per campaign at creation: `SOFRA` 100/0,
   `Restaurant` 0/100, or `Shared` two positive percentages summing to 100.
2. There is no default funder; `created_by_user_id` is audit metadata and never
   a funding mapping. Earlier creator-based cost wording is superseded.
3. No delivery discount may be emitted without valid funding metadata; legacy
   unfunded campaigns fail closed and are not backfilled or activated.
4. OpenCode keeps the final amount authoritative and snapshots the deterministic
   integer-fil split in the order and redemption records.
5. Freebuff/finance owns the accounting path and consumes the snapshot; no
   journal account, posting, settlement or tax treatment is decided here.
6. Funding metadata is restricted to `free_delivery`, `delivery_percent` and
   `delivery_fixed` promotions.

---

## 10. System states and allowed transitions summary

| Object | Allowed | Forbidden / guarded |
|---|---|---|
| Order | existing order lifecycle; receipt fact emitted only on actual receipt | client-submitted amount/points; payment status set by delivery completion |
| Payment intent | `unpaid → pending → paid/failed`; verified retry after failed/cancelled | new intent while provider pending; `failed → captured` without verification; double capture |
| COD collection | `none → collected → settlement_pending → settled` | automatic collection on delivery; two collections for one order |
| Courier wallet | `active → blocked` at `>=50.00`; `blocked → active` only after trusted settlement and `<1.00` | reactivation on courier claim; cancellation of in-progress orders due to cap |
| Loyalty | `ineligible → eligible → awarded`; preserved on refund | earn before both conditions; reversal on partial/full refund |
| Discount funding | source/percentages selected → validated → snapshotted | unfunded or legacy discount; funding change after redemption |

All labels above are engineering state names. Values and policies come only
from the owner decisions document.

---

## 11. Idempotency and replay protection

- Reuse Phase 1 envelope `event_id`, idempotency key, canonical body, HMAC and
  replay cache; reuse Phase 2 receiver/worker only after activation approval.
- One stable key per business effect:
  - payment intent: per order/attempt;
  - webhook event: provider event id + provider code;
  - COD collection: per order;
  - handover / reconciliation: existing unique idempotency keys;
  - loyalty award: per order;
  - discount funding: per order/discount line.
- Duplicate delivery must return the recorded result, not repeat the effect.
- Replayed signed bytes are rejected within the Phase 1 replay window.
- Late/out-of-order events use the Phase 1 inbox cursor and deferred drain.
- No new security mechanism is introduced alongside the closed boundary.

---

## 12. Concurrency and double-charge / double-collection prevention

| Risk | Control |
|---|---|
| Two payment intents for one order | Provider conflict guard + unique intent key + per-order lock |
| Two captures from duplicate webhook | Provider event dedupe + raw HMAC replay check + ledger idempotency |
| Two COD collections for one order | Existing unique `order_id` constraint on collection + per-order lock |
| Courier cap bypass | Trusted-balance derivation under per-courier lock; block new orders at threshold |
| Block lifted too early | Trusted settlement confirmation required; self-claim rejected |
| Double loyalty award | Order-scoped idempotency key and single eligibility fact |
| Refund reversing points | Explicitly forbidden path; regression test |
| Concurrent discount funding postings | Idempotent finance key and order/discount uniqueness |
| Restart mid-cycle | Phase 1 stale-lock reclaim; no manual table rewrite |

---

## 13. Unit, integration, failure and recovery tests

### 13.1 Unit tests

- `Decimal` precision and no float usage in touched paths.
- 15-minute expiry boundaries at `14:59`, `15:00`, `15:01`.
- Wallet boundaries: `49.999`, `50.00`, `50.001` (converted to the approved
  two-decimal policy values only for the wallet comparison), and reactivation
  `<1.00`, `1.00`, `>1.00`.
- Idempotency key generation and conflict on key reuse.
- Discount creator/funder validation for SOFRA and restaurant cases.
- Loyalty eligibility truth table and refund preservation.

### 13.2 Mock integration tests

- Additive contract compatibility and peer repository round-trip.
- COD collection independent from delivery.
- Late success after local expiry, verified and matched once.
- Provider pending blocks new intent; verified failed allows retry.
- Duplicate, late, out-of-order, replay and dead-letter handling.
- Cross-repo ownership assertions: no Freebuff amount recomputation, no
  OpenCode finance posting or loyalty action from Freebuff.

### 13.3 Failure injection and recovery

- Transport timeout/disconnect → retry; unknown exception → dead-letter.
- Provider query unavailable → no new intent.
- Missing trusted settlement confirmation → wallet stays blocked.
- Restart with stale lock → Phase 1 reclaim.
- Duplicate webhook after restart → recorded result, no second effect.

### 13.4 Regression

- Phase 1 and Phase 2 suites in both repos remain green and unchanged.
- OpenCode full suite and Freebuff integration suites are compared against the
  evidence in the Phase 2 report. The pre-existing Freebuff
  `prometheus_client` blocker and the known order-dependent loyalty test are
  reported as external observations, not silently changed.

---

## 14. Sandbox and phased rollout plan

| Stage | Environment | Scope | Approval required |
|---|---|---|---|
| 0 | Repository only | This plan and owner decisions | This planning approval |
| 1 | Disposable PostgreSQL, mocks | Contract, domain logic, retry/replay, no external contact | Owner plan approval |
| 2 | Isolated DB + mock provider | Full COD and online state machines with injected providers | Owner implementation approval |
| 3 | PayTabs sandbox | Credentials, test cards, webhook signature, provider query, no production secret | Sandbox account/credential approval |
| 4 | Shadow / read-only projection | Observe events without money effects | Operational approval |
| 5 | Limited canary | Small approved scope with monitoring and rollback | Explicit rollout approval |
| 6 | Production | Only after all acceptance criteria | Explicit production approval |

Rollback must be possible by disabling the Phase 2 boundary and reverting the
approved change set; no destructive data operation is assumed.

---

## 15. Risks and pending decisions

| Item | Status |
|---|---|
| COD beneficiary account | Pending owner decision |
| Transfer proof / trusted receipt confirmation | Pending owner decision |
| Transfer and settlement cadence | Pending owner decision |
| Shortage / cash-difference handling | Pending owner decision |
| Migration design and application window | Pending owner approval |
| Secret store, durable replay, monitoring export | Pending owner approval |
| Production transport and authenticated receiver | Pending owner approval |
| PayTabs sandbox credentials/account | Pending owner approval |
| Existing earn-on-delivery and refund reversal code | Known conflict to fix in Phase 3 |
| Existing intent creation without pending-provider guard | Known conflict to fix in Phase 3 |
| Missing wallet cap and trusted-settlement gate | Known conflict to fix in Phase 3 |
| Missing delivery-discount funding metadata | Known conflict to fix in Phase 3 |
| Freebuff full-suite `prometheus_client` blocker | Pre-existing external work |
| OpenCode order-dependent loyalty test history | Owner investigation needed |

---

## 16. Acceptance and closure criteria

Phase 3 implementation may be closed only when:

1. All five approved decisions are implemented in the correct owner repository
   with test evidence.
2. The four pending COD items are either owner-approved or their sub-path is
   explicitly left disabled.
3. No ownership boundary changed without approval.
4. Phase 1 and Phase 2 closed suites remain green and unmodified.
5. All required migrations are reviewed on the then-current head, never absorb
   the Freebuff notification revision, and are applied only in approved
   environments.
6. Sandbox evidence exists for every provider interaction.
7. No production activation is claimed unless explicit operational approval and
   monitoring evidence exist.
8. The final Phase 3 report separates `Engineering Complete`,
   `Integration Tested with Mocks`, `Sandbox Tested`, `Operationally Activated`
   and `Production Ready`.

---

## 17. Final status of this planning round

**`PHASE 3 PLANNING COMPLETE — AWAITING OWNER APPROVAL`**

Do not start Phase 3 implementation until this plan and the remaining owner
decisions are explicitly approved.
