"""Isolated integration foundation and default-disabled Phase 2 components.

Phase 1 owns the wire contract, HMAC, outbox and inbox. Phase 2 adds an
explicitly invoked receiver/worker boundary, key-management adapters, redacted
observability, transport failure containment and neutral financial gates.
Nothing here is imported by the production application, and no migration is
applied. No payment, refund, discount or loyalty operation is performed.
"""

from app.integration import (
    contract,
    financial_gates,
    inbox,
    key_management,
    models,
    observability,
    outbox,
    receiver,
    resilience,
    runtime_config,
    security,
    transport,
    worker,
)

__all__ = [
    "contract",
    "financial_gates",
    "inbox",
    "key_management",
    "models",
    "observability",
    "outbox",
    "receiver",
    "resilience",
    "runtime_config",
    "security",
    "transport",
    "worker",
]
