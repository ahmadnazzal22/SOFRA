# Ledger kernel

An append-only, idempotent, double-entry ledger as a **library**. It records
financial facts; it does not decide prices, promotions or delivery fees.

## 1. Invariants

Each of these is enforced in code and covered by a test.

| # | Invariant | Enforcement |
| --- | --- | --- |
| I1 | Money is `Decimal` only | every amount passes `money.decimal_value`, which rejects `float`/`bool` |
| I2 | No sub-minor precision | `money.to_minor_units` raises instead of rounding (JOD = 3 dp) |
| I3 | Every journal balances | `JournalTransaction` sums debit and credit lines and refuses inequality |
| I4 | Every journal has ≥ 2 lines | `EmptyJournal` |
| I5 | Amounts are strictly positive | direction is carried by `EntrySide`, never by sign |
| I6 | Accounts must exist | `ChartOfAccounts.get` raises `UnknownAccount` |
| I7 | One currency per journal | account currency must equal journal currency |
| I8 | Posted records never change | frozen dataclasses, deep-frozen metadata, no store mutation API |
| I9 | A retry books once | unique idempotency key bound permanently to one payload |
| I10 | A correction is a new record | reversals are linked transactions, originals untouched |
| I11 | Reversal is capped | cannot exceed the open amount, per account and in total |
| I12 | Reversal cannot be reversed | `ReversalOfReversal`; post a new transaction instead |
| I13 | Trial balance nets to zero | recomputed on read; `LedgerIntegrityError` if not |
| I14 | Every accepted write is audited | one immutable audit event per posting/reversal |
| I15 | Timestamps are timezone-aware | naive datetimes are refused, stored as UTC |

## 2. Public API

```python
from app.services.finance.ledger import (
    Account, AccountType, ChartOfAccounts, Ledger, credit, debit,
)

chart = ChartOfAccounts.from_accounts([
    Account("psp.clearance", "PSP clearing", AccountType.ASSET),
    Account("merchant.payable", "Merchant payable", AccountType.LIABILITY),
])
ledger = Ledger(chart=chart, actor="payments.worker")

capture = ledger.post(
    reference="payment:pi_123",
    idempotency_key="payment:pi_123:capture",
    postings=[
        debit("psp.clearance", "10.000"),
        credit("merchant.payable", "10.000"),
    ],
)

ledger.reverse(
    capture.id,
    idempotency_key="refund:rf_9",
    reason="customer refund",
    # omit postings to reverse whatever is still open
)
```

| Method | Behaviour |
| --- | --- |
| `post(...)` | validates, binds the key, appends, audits, returns the transaction |
| `reverse(id, *, idempotency_key, reason, postings=None)` | linked mirror; full or partial |
| `balance(code, as_of=None)` | balance on the account's normal side |
| `raw_balance(code, as_of=None)` | debit-positive balance |
| `trial_balance(as_of=None)` | per-account totals, proven to net to zero |
| `statement(code, as_of=None)` | ordered movements with a running balance |
| `outstanding(id)` / `reversed_total(id)` / `is_reversed(id)` | reversal state, derived from records |
| `transactions()` / `audit_trail()` | immutable tuples in append order |
| `get(id)` | raise `TransactionNotFound` rather than return `None` |

## 3. Idempotency semantics

The key is **global and permanent**. `Ledger.post` compares a fingerprint of:

- currency, reference;
- each line as `(account, side, minor units, memo)`, order-insensitive;
- metadata (sorted key/value pairs);
- `reversal_of` and `reason`.

`occurred_at` is deliberately excluded: a retry may be re-stamped with a new
clock, and the key binds *intent*, not timing. Everything else must match
exactly, otherwise `IdempotencyConflict` is raised — a changed amount under the
same key is a caller bug, never a silent overwrite.

Validation runs **before** the idempotency lookup. A malformed retry fails
loudly instead of being swallowed by a matching key.

## 4. Reversal semantics

- The original transaction is never edited; its cancelled state is derived from
  the reversal rows that reference it (`reversal_of`).
- A reversal's postings use the **opposite side** of the original: a cancelled
  debit becomes a credit of the same magnitude.
- `postings=None` reverses everything still open, aggregated per
  `(account, original side)`.
- An explicit posting list reverses part of it. Each line must mirror an account
  and side that exist on the original and must not exceed that account's open
  amount, so cumulative partial refunds cannot over-run the capture.
- Reversal references are derived (`reversal:<original reference>`, truncated to
  128 chars) so the audit trail is readable without a join.
- Reversing a reversal is refused: to undo a reversal, post a new transaction
  against the original.

## 5. Concurrency

The in-memory store appends under a single process. The SQL design
(`ledger-schema.md`) makes the same guarantees with:

1. a unique index on `idempotency_key` as the arbiter of duplicate posting;
2. `SELECT ... FOR UPDATE` on the original transaction row before computing what
   remains open, so two concurrent partial refunds cannot both pass the cap;
3. a deferred constraint trigger that re-checks balance after all lines of a
   transaction are inserted.

No implementation relies on `SELECT`-then-`INSERT` without a uniqueness
constraint behind it.

## 6. Failure modes (all typed, all tested)

`LedgerError` is the base. Notable refusals: `UnbalancedJournal`, `EmptyJournal`,
`NonPositivePosting`, `UnknownAccount`, `AccountCurrencyMismatch`,
`MissingIdempotencyKey`, `IdempotencyConflict`, `OverReversal`,
`ReversalDirectionError`, `ReversalOfReversal`, `AlreadyReversed`,
`TransactionNotFound`, `LedgerIntegrityError`.

`MoneyError` from the shared foundation propagates unchanged, so callers see one
class of money error across pricing and ledger code.

## 7. Deliberately absent

- no HTTP routes, no permissions, no dependency wiring;
- no order, promotion, loyalty or delivery reference;
- no payment provider calls;
- no database session, migration or DDL execution;
- no command-center or accounting dashboard UI.

Those are separate, reviewed stages. The kernel is usable today only by direct
construction in tests and future service code.
