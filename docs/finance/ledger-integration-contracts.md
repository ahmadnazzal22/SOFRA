# Ledger integration contracts

How the later financial stages are expected to call the kernel. **Proposals
pending owner approval**, except the parts that are already enforced by code.

## 1. Boundary

```
pricing / checkout / promotions        (other owner)
        │  already-computed amounts
        ▼
payments · refunds · settlements · commissions   (Freebuff)
        │  balanced postings + idempotency key
        ▼
            ledger kernel  ──►  append-only entries + audit
```

Rules:

- The kernel **never** reads orders, carts, promotions or delivery policies. It
  receives amounts and account codes.
- The caller is responsible for computing and quantising amounts; the kernel
  refuses anything that is not an exact multiple of the currency's minor unit.
- The caller must not "adjust" a ledger figure. A wrong posting is corrected by a
  reversal plus a new transaction, both auditable.
- No caller may reuse an idempotency key for a different payload.

## 2. Idempotency key conventions

Keys are global and permanent. Recommended shapes:

| Operation | Key |
| --- | --- |
| capture | `payment:{payment_intent_id}:capture` |
| refund (full or partial) | `refund:{refund_id}:post` |
| reversal of a capture | `reversal:{capture_key}` |
| commission accrual | `commission:{order_id}:accrue` |
| commission reversal | `commission:{order_id}:reverse` |
| settlement close | `settlement:{period}:{merchant_id}:close` |
| payout | `payout:{payout_id}:post` |
| manual adjustment | `adjustment:{request_id}` |

A retry must reuse the exact key. On `IdempotencyConflict`, the correct response
is to investigate, never to mutate the payload and retry.

## 3. Account namespace

| Prefix | Meaning | Type |
| --- | --- | --- |
| `psp.*` | money held at a payment provider, per provider | asset |
| `cash.*` | physical cash / drawer | asset |
| `bank.*` | bank clearing and settlement accounts | asset |
| `merchant.payable.*` | amount owed to a merchant, per merchant | liability |
| `merchant.receivable.*` | amount a merchant owes (negative payable) | asset |
| `platform.commission` | platform commission revenue | revenue |
| `platform.fees` | provider and platform fees | expense |
| `platform.equity` | opening balances and owner capital | equity |
| `tax.*` | VAT and withholding liabilities | liability |

Codes are validated as `lower.case.segments` and normalised to lower case, so
casing alone cannot create a second account. Per-merchant accounts are created in
the chart by the caller (or seeded by an admin action), not by the ledger.

## 4. Journal templates (proposal)

Amounts illustrative, all `Decimal`, all in JOD.

**Capture of 10.000 with 1.000 commission**

```
DR psp.clearance            10.000
CR merchant.payable.M0001    9.000
CR platform.commission       1.000
```

**Refund of 4.000 (partial), commission proportionally returned**

```
DR merchant.payable.M0001    3.600
DR platform.commission       0.400
CR psp.clearance             4.000
```

or, when the commission is not refunded, the refund is posted as a reversal of
the capture's merchant/PSP lines only, leaving commission recognised — an
accounting decision that needs owner approval before implementation.

**Settlement close for a period**

```
DR merchant.payable.M0001    X
CR bank.clearing.M0001       X
```

**Payout to the merchant's bank**

```
DR bank.clearing.M0001       X
CR cash.bank                 X
```

**Commission accrual (if recognised before capture)**

```
DR merchant.payable.M0001    X
CR platform.commission       X
```

These are contracts for later stages. **None are implemented here**, and no
template creates an order or promotion coupling.

## 5. Reversal usage

- A refund is recorded as a reversal linked to the capture, fully or partially.
  `Ledger.reverse(..., postings=...)` is the partial form and is capped at what
  remains open.
- The original capture stays visible forever; the refund appears as its own
  transaction with `reversal_of` set.
- `is_reversed`, `outstanding` and `reversed_total` answer "how much is still
  refundable" without scanning application tables.
- Cancellations before capture produce no ledger entry at all: nothing moved.

## 6. Error handling contract

| Kernel error | Caller action |
| --- | --- |
| `IdempotencyConflict` | stop; alert; the key is bound to different intent |
| `UnbalancedJournal` | programming bug; refuse to retry blindly |
| `UnknownAccount` | create/seed the account, then retry with the **same** key |
| `OverReversal` | recompute the open amount; the request exceeded it |
| `MoneyError` | fix the amount; never coerce it with `float()` |
| `LedgerIntegrityError` | page an operator; do not report figures |

Transactions are expected to be posted inside the caller's database transaction,
so a failed post rolls back the business change with it.

## 7. What integration must not do

- Must not read or write `ledger_entries` directly; only through `Ledger`.
- Must not delete or "void" a posted transaction.
- Must not reuse one idempotency key across currencies or merchants.
- Must not let a client supply amounts, account codes or keys: those are derived
  server-side from the authenticated operation.
- Must not add promotion, loyalty or delivery fields to ledger tables.

## 8. Deferred pieces

| Piece | Blocked on |
| --- | --- |
| SQL store implementation | unified schema review + approval to create a migration |
| Payment provider wiring | an approved provider and credentials (none approved) |
| Settlement periods and commission rates | owner's commercial rules |
| Refund policy (commission returned or kept) | owner's accounting decision |
| Financial Command Center | final stage, by instruction |
