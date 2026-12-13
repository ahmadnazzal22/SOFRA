# Freebuff financial domain

Owner: **Freebuff**. Payments, financial infrastructure, accounting, ledgers,
settlements, refunds, commissions and KORSERA.

Not in this domain: promotions, discounts, loyalty points, delivery fee policy,
customer Flutter checkout, partner admin dashboards. Those belong to OpenCode and
nothing here imports them.

## Status

| Item | State |
| --- | --- |
| Ledger kernel (library) | implemented, unit-tested, **not wired** |
| SQL schema | proposed in `ledger-schema.md`, **no migration added** |
| Database | **not touched**; nothing applied |
| API routes / permissions | none added |
| Financial Command Center | deferred to the final stage, by instruction |
| Payment provider integration | not started; `payments.py` remains fail-closed |

## Documents

| File | Purpose |
| --- | --- |
| `ledger-kernel.md` | design, invariants, public API, failure modes |
| `ledger-schema.md` | proposed PostgreSQL DDL, triggers, indexes, sequencing |
| `ledger-integration-contracts.md` | how payments, refunds, settlements and commissions call the kernel |

## Code

```
backend/app/services/finance/__init__.py
backend/app/services/finance/ledger/__init__.py     public surface
backend/app/services/finance/ledger/types.py        EntrySide, AccountType
backend/app/services/finance/ledger/errors.py       typed refusals
backend/app/services/finance/ledger/frozen.py       deep-immutability helpers
backend/app/services/finance/ledger/accounts.py     Account, ChartOfAccounts
backend/app/services/finance/ledger/entries.py      Posting, JournalTransaction
backend/app/services/finance/ledger/audit.py        LedgerAuditEvent
backend/app/services/finance/ledger/store.py        LedgerStore, InMemoryLedgerStore
backend/app/services/finance/ledger/reports.py      TrialBalance, StatementLine
backend/app/services/finance/ledger/service.py      Ledger
backend/tests/finance/                              isolated unit tests
```

## Shared monetary foundation

`backend/app/services/money.py` is **preserved unchanged** (SHA-256 prefix
`2658395286894f31`, 125 lines) and remains the single source of exact money
arithmetic for the platform. The ledger imports it rather than re-implementing it:

- `decimal_value` rejects `float` and `bool`;
- `to_minor_units` refuses sub-minor precision instead of rounding;
- `quantize_money` / `zero_money` use `ROUND_HALF_UP` and JOD's 3-decimal exponent.

`backend/tests/finance/test_ledger_money.py` asserts the identity of those
functions, so a future copy-paste fork of the money rules fails a test.

## Verification

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -q tests/finance -p no:warnings
./.venv/Scripts/python.exe -m ruff check app/services/finance tests/finance
```

These tests are pure: no engine, no session, no database, no network.
