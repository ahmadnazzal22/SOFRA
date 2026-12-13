# SOFRA — Payment / Loyalty Implementation Master Plan (Phase 3 Baseline)

**Date:** 2026-11-26; implementation-status addendum 2026-11-27  
**Status:** Planning baseline. The OpenCode-owned loyalty, funding-metadata,
review-persistence and privacy subset is implemented and locally verified;
payment/refund/settlement execution, finance posting and activation remain out of
ownership and unauthorized. See `OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md`.  
**Source of decisions:** `backend/docs/SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md`.

> The historical master plan referenced by the Phase 1 independent review lived
> outside the two authorized repositories and was not modified or copied over.
> This file is the authorized, repository-local planning baseline for this
> round. Identical synchronized copies are placed in OpenCode and Freebuff to
> avoid conflicting versions.

---

## 1. Planning principles

1. **Ownership is fixed.** OpenCode owns the order final amount, discounts,
   promotions and loyalty. Freebuff owns payment execution, PayTabs, COD
   collection execution, refunds, settlement, reconciliation and the finance
   ledger. No component moves without explicit owner approval.
2. **Phase 1 and Phase 2 stay closed.** They are engineering-complete and
   mock-tested, not operationally activated. No closed module is edited during
   planning.
3. **The approved decisions are inputs, not license to invent.** The
   OpenCode-owned subset is implemented; no amount, policy, account, schedule,
   ledger entry, funder default or state outside the approved text is invented.
4. **JOD uses `Decimal`.** Normal money has three decimals; only the courier cap
   `50.00 JOD` and reactivation threshold `1.00 JOD` use two decimals.
5. **Activation is a separate approval.** Mocks and isolated tests do not
   authorize providers, secrets, routes, workers, migrations or rollout.

---

## 2. Ownership and component map

| Area | Owner repo | Authoritative component | Not owned here |
|---|---|---|---|
| Final due / order total | OpenCode | `app/services/orders.py` quote and order calculation | Freebuff must not recompute |
| Promotions / discount creation | OpenCode | `app/services/promotions/**` | Freebuff executes no discount policy |
| Delivery-campaign funding source/percentages | OpenCode | Promotion fields, validation, deterministic fil split, order/redemption snapshots | Freebuff records the financial effect only |
| Loyalty earn / ledger | OpenCode | `app/services/loyalty/service.py` | Freebuff must not award or reverse points |
| Payment intent / PayTabs | Freebuff | `app/services/finance/**`, `app/services/payments.py` | OpenCode has no production provider path |
| COD collection / handover / reconciliation | Freebuff | `app/services/finance/service.py` | Delivery completion is not collection |
| Finance journal / settlement / refund | Freebuff | `app/services/finance/ledger/**` | OpenCode posts no journal entry |
| Wire contract / HMAC / outbox / inbox | Both repos | `backend/app/integration/**` | No business effect in the integration layer |

---

## 3. Approved decisions integrated into the plan

### 3.1 COD and courier wallet

| Impact area | Required planning effect |
|---|---|
| Contract | Add an authoritative collection-confirmation fact and separate it from delivery completion. Do not alter Phase 1 v1 wire semantics; use an additive, backward-compatible Phase 3 contract revision. |
| OpenCode | Keep the final amount authoritative. Emit receipt/order facts; do not mark a payment collected. |
| Freebuff | Record cash collection as an independent financial movement, keep delivery state separate, enforce the courier cap and trusted-settlement reactivation rule. |
| Tests | Cap boundary (`49.999`, `50.00`, `50.001` in appropriate precision), reactivation (`<1.00`, `1.00`, `>1.00`), no cancellation of in-progress orders, no reactivation on self-reported transfer. |
| Blocked items | Beneficiary account, proof of transfer, cadence, shortage/difference handling remain pending owner approval. |

### 3.2 Payment expiry and late success webhook

| Impact area | Required planning effect |
|---|---|
| Contract | Add an approved expiry timestamp derived from intent creation plus 15 minutes. Preserve provider event identity and raw signed body. |
| OpenCode | Treat expiry as absence of local confirmation, not proof of provider failure. Do not change final amount. |
| Freebuff | Expire the local intent after 15 minutes, but verify and financially match any late provider success before changing paid state. |
| Tests | `t+14:59`, `t+15:00`, `t+15:01`; late success after expiry; signature/timestamp/replay verification; amount/order/currency binding; no double capture. |

### 3.3 Provider-state conflict before a new intent

| Impact area | Required planning effect |
|---|---|
| Contract | Carry stable intent idempotency keys and provider references; add a conflict/reconciliation outcome. |
| OpenCode | Do not create provider operations. Consume only verified payment facts. |
| Freebuff | Before creating a new intent, verify any prior pending operation with the provider. Block new creation while pending; allow retry only after verified failed/cancelled. |
| Tests | One pending intent → new creation denied; prior success → state updated; prior failed/cancelled → retry allowed; concurrent create → one intent only. |

### 3.4 Loyalty eligibility and refund behavior

| Impact area | Required planning effect |
|---|---|
| Contract | Emit a combined, idempotent loyalty-eligibility fact only after receipt and confirmed payment. |
| OpenCode | Move earn away from `delivered`-only; award once with the existing order-scoped idempotency key; do not reverse on partial/full refund. |
| Freebuff | Provide trusted collection/capture confirmation; do not award or reverse points. |
| Tests | Created/accepted/in-delivery → no points; delivered but unpaid → no points; delivered + paid → points once; duplicate event → no double earn; partial/full refund → points remain. |

### 3.5 Delivery-campaign funding

| Impact area | Required planning effect |
|---|---|
| Contract | Funding is chosen per campaign at creation: `SOFRA` 100/0, `Restaurant` 0/100, or `Shared` two explicit positive percentages summing to 100. No default funder; `created_by_user_id` is not a funding mapping. |
| OpenCode | Implemented: nullable funding fields, schema/service/engine validation, non-delivery metadata rejection, legacy fail-closed evaluation, integer-fil split, and snapshot in `orders.promotion_snapshot` plus `promotion_redemptions.snapshot`. |
| Freebuff | Out of ownership: consume the snapshot and post any financial effect in the finance ledger. Journal accounts, settlement timing and tax treatment are not decided here. |
| Tests | Funding validation, legacy non-activation/non-evaluation, post-redemption immutability, deterministic 1-fil split and snapshot propagation are covered by `tests/test_promotion_funding.py`. |

---

## 4. Contract strategy

- Phase 1 `SCHEMA_VERSION = 1` is immutable and remains covered by its closed
  suite.
- Phase 3 should introduce an **additive, backward-compatible revision** or new
  event types for collection confirmation, loyalty eligibility, expiry, provider
  conflict and discount funding.
- Compatibility rules must reject unknown sources, wrong targets, unsupported
  versions and unknown event types exactly as Phase 1 does.
- All money on the wire remains strict three-decimal JOD text. The two-decimal
  wallet values are internal Freebuff policy values and must not be sent as
  generic wire money amounts.
- HMAC, `kid`, replay protection, idempotency, retry, dead-letter and ordering
  continue to come from the Phase 2 boundary. No parallel security mechanism is
  introduced.

---

## 5. System change plan by phase stage

| Stage | Scope | Owner | Exit condition |
|---|---|---|---|
| P3-0 | Owner approves this plan and the four pending COD items that block implementation | Owner | Written approval recorded |
| P3-1 | Additive contract revision and mock fixtures in both repos | Both | Phase 1/2 suites still green; new contract tests green |
| P3-2 | OpenCode amount/discount/loyalty corrections | OpenCode | Loyalty and funding tests green; no amount logic moved |
| P3-3 | Freebuff expiry, conflict guard, COD wallet and finance records | Freebuff | Provider-mock and ledger tests green |
| P3-4 | Activate integration boundary only in isolated/sandbox mode with approvals | Both | Sandbox E2E evidence; no production secret |
| P3-5 | Phased rollout and monitoring, only after separate approval | Owner + both | Explicit rollout decision; acceptance criteria met |

No stage is started by this document.

---

## 6. Test strategy summary

| Test layer | Required coverage |
|---|---|
| Unit | `Decimal` precision; 15-minute expiry boundaries; wallet cap thresholds; idempotency keys; discount-funder validation |
| Contract | Additive version compatibility; source/target validation; strict three-decimal wire amounts; two-decimal wallet exceptions not leaked to wire |
| Mock integration | Cross-repo events, duplicate/late/out-of-order, retry/dead-letter/recovery, concurrency, no secret leakage, financial gates disabled |
| Failure injection | Timeout/disconnect, provider query failure, late success after expiry, missing settlement confirmation, replay, stale lock |
| Domain regression | Existing Phase 1 and Phase 2 suites unchanged; OpenCode full suite and Freebuff integration suites remain green |
| Sandbox | PayTabs sandbox only after credentials approval; no production account, no production secret, no real money |
| Acceptance | Evidence must distinguish mock-tested from sandbox-tested and operationally activated |

---

## 7. Risks and open gates

| Gate / risk | Status |
|---|---|
| Four COD items in `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` §7 | Pending owner approval — blocks COD implementation |
| Migration creation/application and production grants | Pending owner approval — not done here |
| Secret store, durable replay strategy, authenticated endpoint, production transport, monitoring | Pending owner approval — Phase 2 remains disabled |
| PayTabs sandbox account/credentials | Pending owner approval |
| Existing loyalty reversal on refund and earn-on-delivery behavior | CLOSED in OpenCode ownership: trusted-paid gate, no reversal after award, explicit owner-authorized `KEEP_POINTS`/`REVERSE_POINTS` review decisions |
| Existing ability to start another pending intent with a new key | OUT OF OWNERSHIP: Freebuff payment-intent conflict guard; untouched |
| Absent courier wallet cap and trusted-settlement gate | OUT OF OWNERSHIP: Freebuff COD execution; untouched |
| Absent delivery-campaign funding metadata | CLOSED in OpenCode ownership: fields, validation, split and snapshots; finance posting remains OUT OF OWNERSHIP |
| Global interpreter missing `prometheus_client` | NOT APPLICABLE: backend gates use `backend/.venv/Scripts/python.exe`; global interpreter gap is not a code defect |
| Known order-dependent loyalty test in OpenCode full-suite history | CLOSED: final backend suite passed with the loyalty listener guarded for SQLite finance fixtures |

---

## 8. Acceptance and closure criteria for Phase 3

Phase 3 may be called complete only when:

1. Every approved decision in
   `SOFRA_PAYMENT_LOYALTY_OWNER_DECISIONS.md` has an implemented,
   idempotent, test-covered path in the correct owner repository.
2. The four pending COD items are resolved by the owner or the affected COD
   sub-path remains explicitly disabled.
3. No ownership responsibility has moved without approval.
4. Phase 1 and Phase 2 suites remain green; closed modules were not modified.
5. All new migrations, if any, are reviewed on the then-current head and never
   absorb the Freebuff notification revision.
6. Sandbox evidence exists for provider interactions, and production activation
   has a separate explicit approval.
7. A final report states the exact closure level per gap (`CLOSED`, `BLOCKED`,
   `OUT OF OWNERSHIP`, `NOT APPLICABLE`) and does not claim sandbox, operational
   or production readiness without evidence.

---

## 9. Current status

**OpenCode-owned implementation:** `CLOSED` and locally verified.  
**Payment/refund/settlement/finance-ledger work:** `OUT OF OWNERSHIP`.  
**Loyalty-review final decision and phone reveal:** `CLOSED` with owner-designation and zero-grant gates; operational use still requires owner designation/grant.  
**Production activation:** `NOT APPLICABLE` to this round and unauthorized.  
**Evidence:** `backend/docs/OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`.
