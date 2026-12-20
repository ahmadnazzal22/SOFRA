# SOFRA — Payment, COD, Loyalty & Delivery-Discount Owner Decisions

**Date:** 2026-11-26; implementation-status addenda 2026-11-27  
**Status:** Approved decision record. The OpenCode-owned metadata, ledger, explicit review decisions, privacy and phone-reveal subset is implemented and locally verified; see `OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md` for the final closure and `OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md` for the earlier classification history. Payment execution, refund execution, settlement, finance-ledger posting and operational activation remain out of ownership and are not authorized here.  
**Repositories:** `C:\dev\SOFRA` (OpenCode) and `C:\dev\SOFRA-admin-dashboard` (Admin Dashboard); Freebuff-owned surfaces are handoff only.

>This document records the approved decisions exactly as issued. It does not
>change, reinterpret, or add assumptions to them. Where the approved text does
>not decide an item, the item is explicitly listed as pending owner approval.

---

## 0. Ownership boundary (unchanged)

| Owner | Responsibility | Must not be transferred without owner approval |
|---|---|---|
| **OpenCode** | Order final amount / due calculation, promotions and discounts, delivery-discount creation metadata, loyalty points and ledger, and reversal only when an approved policy says so | Final amount, loyalty ledger, discount ownership |
| **Freebuff** | Payment execution, PayTabs, collection execution, refunds, settlement, reconciliation and financial ledger records for payment movements | Payment execution, provider state, finance ledger |

Integration events cross the boundary; money authority does not. OpenCode never
executes a payment or posts a financial journal entry. Freebuff never recomputes
the order final amount or owns the loyalty ledger.

---

## 1. Approved decision 1 — COD (cash on delivery)

### 1.1 Approved rules

- The customer pays the amount **in cash to the courier when the order is received**.
- The courier transfers collected amounts to the **approved account**. The
  beneficiary account itself is still pending; see §5.1.
- Recording cash collection must be an **independent financial movement**.
- **Completing delivery does not automatically mean the amount was collected.**
- The delivery state and the financial collection state must be separate.

### 1.2 Courier wallet — approved limits

| Item | Approved value | Precision |
|---|---:|---|
| Courier wallet cap | `50.00 JOD` | two decimal places — explicit exception |
| Reactivation threshold | `< 1.00 JOD` | two decimal places — explicit exception |

Approved behavior:

1. When the courier balance reaches **`50.00 JOD` or more**, the courier stops
   receiving new orders.
2. Orders that are already in progress are **not cancelled** because the cap
   was reached.
3. After the courier transfers the amounts **and** a trusted confirmation of
   receipt and settlement exists, the stop is lifted only when the remaining
   balance becomes **less than `1.00 JOD`**.
4. The balance does **not** have to become zero.
5. The stop is **not** lifted merely because the courier entered that a
   transfer was made. A trusted settlement confirmation is required.

### 1.3 Explicitly not decided

The beneficiary account, proof of transfer, transfer/settlement cadence, and
shortage/difference handling are **not decided here**. They are recorded in §5.

---

## 2. Approved decision 2 — Electronic payment validity

- The payment operation validity period is **15 minutes from creation**.
- If the period ends without payment, the operation expires.
- A **late success notification from the payment provider must not be ignored**.
- The late notification must be **verified, processed and financially matched**
  so that a deduction that actually occurred is not lost.
- Expiry after 15 minutes is **not sufficient evidence** that the operation
  failed at the provider.

`15 minutes` is now an **approved policy value**. Earlier Phase 2 planning text
called it a proposal because the decision was still pending; this document
records the owner approval and supersedes that planning wording only. No Phase 1
or Phase 2 file is changed by this document.

---

## 3. Approved decision 3 — Pending operation at the payment provider

- If a previous payment operation is still pending for the same order, **do not
  create a new electronic payment operation**.
- First verify the result of the previous operation with the provider.
- If it succeeded, update the payment and order state according to the approved
  contract.
- If it failed or was cancelled, a new attempt may be allowed.
- Conflicting operations that could cause the amount to be deducted twice are
  forbidden.

---

## 4. Approved decision 4 — Loyalty points and refunds

- Loyalty points are **not awarded** merely because an order was created,
  accepted, or delivery started.
- Points are awarded only when **both** conditions are met:
  1. The customer actually received the order.
  2. Payment of the order value is confirmed.
- If the customer received the points after receipt and payment, the points
  **remain as they are**.
- Points are **not withdrawn** on later partial or full refund.

No automatic reverse-on-refund policy is added. Cases outside the literal
approved text must be escalated rather than resolved by assumption.

---

## 5. Approved decision 5 — Delivery-campaign funding (superseding rule)

- Funding is selected explicitly for each campaign at creation time. There is no
  default funder.
- Approved sources and percentages:
  - `SOFRA`: `100%` SOFRA, `0%` restaurant.
  - `Restaurant`: `0%` SOFRA, `100%` restaurant.
  - `Shared`: explicit SOFRA and restaurant percentages, both positive, summing
    to exactly `100%`.
- Funding metadata applies only to `free_delivery`, `delivery_percent` and
  `delivery_fixed` promotions. Non-delivery promotions must not carry funding
  metadata.
- Legacy delivery campaigns without funding data are not backfilled, assumed,
  activated for new discounts or used for new discounts. They fail closed in the
  owned service and engine.
- `promotions.created_by_user_id` is audit metadata only; it is never a funder
  mapping.
- The applied funding is snapshotted in `orders.promotion_snapshot` and mirrored
  in `promotion_redemptions.snapshot`. The split is deterministic in integer
  fils: the restaurant share is floored first and SOFRA receives the residual
  (a 50/50 split of one fil gives the fil to SOFRA).

The earlier creator-based cost rule is superseded by this per-campaign source
rule. OpenCode owns the funding metadata, validation, deterministic split and
authoritative amount. Freebuff/finance owns any journal account selection,
posting, settlement and tax treatment; none of those was decided here.

---

## 6. Currency and precision rules

| Rule | Value |
|---|---|
| Base currency | `JOD` — Jordanian dinar |
| Normal SOFRA monetary amounts | Calculated, stored and displayed with **three decimal places** |
| Explicit exception 1 | Courier wallet cap `50.00 JOD` — two decimal places |
| Explicit exception 2 | Courier reactivation threshold `1.00 JOD` — two decimal places |
| Calculation type | `Decimal`, never floating point |

The two-decimal exception applies **only** to the two courier-wallet values. It
must not be generalized to order totals, discounts, payments, refunds, ledger
amounts or integration wire amounts. Phase 1 wire money remains strict
three-decimal text.

---

## 6A. Approved final closure addendum — review decisions and phone reveal (2026-11-27)

This owner-approved addendum supersedes the earlier blocked status for the two
items that were previously left without a decision vocabulary:

- A customer cancellation may open one review case, but opening or waiting for
  review never withdraws points.
- The only permitted final decisions are `KEEP_POINTS` and `REVERSE_POINTS`.
  Each decision must record the authorized actor, reason, evidence, decision
  time and immutable audit event, and must be idempotent per case.
- `KEEP_POINTS` closes the case without any ledger movement.
- `REVERSE_POINTS` may append one linked, append-only loyalty-ledger reversal
  for the reviewed order only. It posts no financial movement.
- Decision authority is **not** implied by the global `admin` role. The actor
  must be an admin with an administrative session **and** must be explicitly
  designated by the owner in `loyalty_review_decision_authorizations`. The
  migration seeds zero designations.
- The exact permission key is `admin.users.phone.reveal`. It is seeded with
  **zero grants**. No role, store role, admin or invitation path receives it
  automatically. SOFRA Admin may explicitly grant it only to a named active
  administrator, with a reason; grants are audited and revocable.
- Every reveal requires a server-side permission check and a specific
  operational reason. Reveal audits record actor, time, reason, target and
  masked phone only; the full number is never written to audit details.
- Phone numbers remain masked by default on owned API and UI surfaces. The
  login phone input remains an intentional credential identifier.

---

## 7. Pending owner decisions

These are the items the approved COD text explicitly leaves open. No answer is
invented here.

| # | Pending item | Owner answer | Phase 3 status |
|---:|---|---|---|
| 1 | Beneficiary account for courier transfers | **Pending** | Must not hard-code an account; implementation stays blocked |
| 2 | Method of proving the transfer and confirming receipt | **Pending** | No self-reported transfer may be treated as trusted settlement |
| 3 | Transfer and settlement cadence | **Pending** | No interval or schedule may be assumed |
| 4 | Handling cash shortages or differences | **Pending** | No posting, write-off or allocation rule may be assumed |

---

## 8. Current-code conflicts to resolve in Phase 3, not now

These are observations from read-only inspection. They are **not** fixed by this
document and do not reopen Phase 1 or Phase 2.

| Approved decision | Current-code condition | Required Phase 3 action |
|---|---|---|
| Loyalty requires receipt **and** payment confirmation | Original conflict resolved in OpenCode; Freebuff trust handoff unchanged | OpenCode earn gate is implemented; Freebuff still supplies the trusted payment fact |
| No loyalty reversal on refund | Original conflict resolved in OpenCode | `reverse_for_order` returns `0` once an earn entry exists; explicit review reversal is a separate owner-approved decision |
| 15-minute expiry | No payment expiry field/TTL found in current payment models/services | Add an approved expiry timestamp and state transition in Phase 3 |
| Provider-conflict guard | Current retry/create paths can start another pending intent with a new key | Add provider verification before any new intent |
| Courier wallet cap | No courier wallet balance/cap or `1.00 JOD` reactivation threshold found | Add derived trusted balance and cap enforcement |
| Delivery-campaign funding | Funding metadata and snapshotting were absent | OpenCode funding fields, validation, deterministic split and legacy fail-closed behavior are implemented; finance-ledger handoff remains Freebuff/finance-owned |
| Loyalty review final decision | Previously blocked; no decision vocabulary existed | `KEEP_POINTS` and `REVERSE_POINTS` now implemented with authorization, audit and idempotency gates |
| Phone reveal | Previously blocked; no approved key existed | `admin.users.phone.reveal` is seeded with zero grants and explicit reveal/grant/revoke gates |

---

## 9. Effect on closed phases

- **Phase 1 remains `PHASE 1 CLOSED`.** Its contract, HMAC, outbox, inbox and
  tests are not modified.
- **Phase 2 remains `Engineering Complete` + `Integration Tested with Mocks`
  only.** Its deny-by-default gates and disabled runtime stay untouched.
- This document converted the five previously pending decisions into approved
  planning inputs. On 2026-11-27 the OpenCode-owned subset was implemented and
  verified locally; the exact files, tests, classifications and residual owner
  actions are recorded in
  `OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md`.
- This document does not enable a gate, start a worker or receiver, contact a
  provider, apply a shared-database migration, post a financial entry, or
  authorize production activation.

---

## 10. Final status

**Approved:** the five decisions in §§1–5, the precision rules in §6 and the
final closure addendum in §6A.  
**Pending owner approval:** the four items in §7, plus all operational activation
items listed in the Phase 3 plan.  
**Implemented in OpenCode ownership:** loyalty award gating, no-withdrawal policy,
explicit `KEEP_POINTS`/`REVERSE_POINTS` review decisions with owner-designation
gating, delivery-campaign funding metadata/splitting, Admin Dashboard phone
masking, and the zero-grant `admin.users.phone.reveal` workflow.  
**Not authorized:** operational activation, real payment/refund, provider contact,
shared-database migration application, production secrets, finance-ledger posting,
or any change to the ownership split.
