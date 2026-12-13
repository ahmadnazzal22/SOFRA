"""Freebuff financial domain.

This package is owned by Freebuff and covers payments, financial infrastructure,
accounting, ledgers, settlements, refunds and commissions. It deliberately does
**not** import promotions, loyalty, delivery pricing or checkout modules: those
belong to another owner, and the financial core must stay usable without them.

The first module is the ledger kernel (:mod:`app.services.finance.ledger`). It is
a pure library: no routes, no permissions, no database session, no scheduled
jobs. Wiring into the API is a separate, reviewed step.
"""

from __future__ import annotations
