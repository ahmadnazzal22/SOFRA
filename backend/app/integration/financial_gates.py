"""Neutral, disabled gates for the five unapproved financial policies.

This module deliberately exposes no financial operation. It only records
whether a caller has explicitly approved a decision. The default is deny:
there is no environment variable, settings file or payload field that can
enable a decision here. It never imports an order, loyalty, discount, payment,
refund, ledger or provider module.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.integration.contract import IntegrationEnvelope


class FinancialDecision(str, Enum):
    """The five owner decisions that remain pending after Phase 1."""

    COD_COLLECTION_REFUND = "cod_collection_refund"
    PAYMENT_EXPIRY_LATE_WEBHOOK = "payment_expiry_late_webhook"
    PROVIDER_STATE_CONFLICT = "provider_state_conflict"
    LOYALTY_REVERSAL = "loyalty_reversal"
    DELIVERY_DISCOUNT_ACCOUNTING = "delivery_discount_accounting"


class FinancialDecisionPending(RuntimeError):
    """Raised when a decision-dependent action is attempted before approval."""


@dataclass(frozen=True)
class DecisionContext:
    """Minimal, non-financial context for a policy check.

    Amounts, provider credentials and payloads are intentionally absent.
    """

    decision: FinancialDecision
    event_id: str | None = None
    correlation_id: str | None = None
    source: str | None = None


@dataclass(frozen=True)
class GateResult:
    decision: FinancialDecision
    allowed: bool
    reason: str


# Documentation-only map; it does not authorize or execute anything.
AFFECTED_COMPONENTS: dict[FinancialDecision, tuple[str, ...]] = {
    FinancialDecision.COD_COLLECTION_REFUND: (
        "webhook receiver: refund events",
        "inbox worker: refund retries",
        "Freebuff COD collection/refund ledger boundary",
        "OpenCode order total: read-only boundary",
    ),
    FinancialDecision.PAYMENT_EXPIRY_LATE_WEBHOOK: (
        "webhook receiver: payment intent/capture/failure events",
        "outbox worker: expiry and late-success retry timing",
        "Freebuff payment state machine boundary",
    ),
    FinancialDecision.PROVIDER_STATE_CONFLICT: (
        "webhook receiver: reconciliation and payment events",
        "inbox worker: conflict quarantine and replay",
        "Freebuff provider/PayTabs intent-creation boundary",
    ),
    FinancialDecision.LOYALTY_REVERSAL: (
        "webhook receiver: order/refund events",
        "inbox worker: decision-gated handler boundary",
        "OpenCode loyalty ledger boundary",
    ),
    FinancialDecision.DELIVERY_DISCOUNT_ACCOUNTING: (
        "webhook receiver: due-revision/refund events",
        "inbox worker: decision-gated handler boundary",
        "OpenCode discount boundary / Freebuff finance ledger boundary",
    ),
}

# Event types are wire identifiers only; a match does not imply an effect.
AFFECTED_EVENT_TYPES: dict[FinancialDecision, tuple[str, ...]] = {
    FinancialDecision.COD_COLLECTION_REFUND: (
        "refund.succeeded",
        "refund.failed",
    ),
    FinancialDecision.PAYMENT_EXPIRY_LATE_WEBHOOK: (
        "payment.intent.created",
        "payment.captured",
        "payment.failed",
    ),
    FinancialDecision.PROVIDER_STATE_CONFLICT: (
        "payment.intent.created",
        "payment.failed",
        "reconciliation.discrepancy",
    ),
    FinancialDecision.LOYALTY_REVERSAL: (
        "order.status_changed",
        "refund.succeeded",
        "refund.failed",
    ),
    FinancialDecision.DELIVERY_DISCOUNT_ACCOUNTING: (
        "order.due_revised",
        "refund.succeeded",
    ),
}


def decisions_for_event(event_type: str) -> tuple[FinancialDecision, ...]:
    """Return the decisions whose future handlers must stay gated."""
    return tuple(
        decision
        for decision, event_types in AFFECTED_EVENT_TYPES.items()
        if event_type in event_types
    )


class FinancialGate:
    """An explicit deny-by-default authorization flag, not a policy engine."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        approved: Iterable[FinancialDecision] = (),
    ) -> None:
        self._enabled = bool(enabled)
        self._approved = frozenset(FinancialDecision(item) for item in approved)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def approved(self) -> frozenset[FinancialDecision]:
        return self._approved

    def __repr__(self) -> str:
        return (
            f"FinancialGate(enabled={self._enabled}, "
            f"approved_count={len(self._approved)})"
        )

    def check(self, context: DecisionContext) -> GateResult:
        if not self._enabled:
            return GateResult(context.decision, False, "phase2_financial_gate_disabled")
        if context.decision not in self._approved:
            return GateResult(context.decision, False, "owner_approval_pending")
        return GateResult(context.decision, True, "owner_approved")

    def require(self, context: DecisionContext) -> None:
        result = self.check(context)
        if not result.allowed:
            raise FinancialDecisionPending(
                f"{context.decision.value}: {result.reason}"
            )


Handler = Callable[[IntegrationEnvelope], dict[str, Any]]


def gated_handler(handler: Handler, gate: FinancialGate) -> Handler:
    """Wrap a future decision-dependent handler with the neutral gate.

    Phase 2 keeps the record-only handler by default. This helper exists so a
    later handler that would touch money or loyalty cannot be installed without
    first passing the owner-approved gate.
    """

    def wrapped(envelope: IntegrationEnvelope) -> dict[str, Any]:
        for decision in decisions_for_event(envelope.event_type):
            gate.require(
                DecisionContext(
                    decision=decision,
                    event_id=envelope.event_id,
                    correlation_id=envelope.correlation_id,
                    source=envelope.source,
                )
            )
        return handler(envelope)

    return wrapped
