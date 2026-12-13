"""Read-only audit of refunds that are already marked ``succeeded``.

The legacy refund path could mark a refund successful from a caller-supplied
reference. ``submit_refund``/``reconcile_refund`` now require verified provider
evidence, but rows created before that change still claim success. This module
inspects those rows and classifies them; it never updates, deletes or re-settles
anything.

What can be proven offline, and what cannot
-------------------------------------------
A refund is only *fully* confirmed by querying PayTabs. The schema never stored
the provider cart id on the refund row, so a historical row cannot prove that a
PayTabs refund belongs to it without a live query. This audit therefore reports
two things separately:

* the local classification (below), from the stored reference, amount, currency,
  payment state and journal entries;
* ``provider_query_required`` — true for every ``verified`` finding, meaning the
  operator should confirm it with PayTabs (``GET`` only, no money moved) before
  treating it as settled.

Classifications, in precedence order:

``missing_provider_evidence``
    No usable provider reference, a non-PayTabs payment, or a payment that has
    no sale reference to bind the refund to.
``reference_mismatch``
    The refund reference equals the original sale reference, or two refunds
    share one provider reference.
``amount_currency_mismatch``
    Currency differs from the payment, the amount is invalid, or refunded money
    exceeds the captured amount.
``ledger_inconsistency``
    Missing/duplicate/unbalanced refund journal, journal source mismatch,
    journal amount different from the refund, or a payment/order status that
    contradicts the refund.
``requires_manual_review``
    Locally consistent except for missing operator approval metadata.
``verified``
    Locally consistent and complete.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.finance import (
    FinanceJournalEntry,
    FinanceJournalLine,
    FinancePaymentIntent,
    FinanceRefund,
)
from app.models.orders import Order

VERIFIED = "verified"
MISSING_PROVIDER_EVIDENCE = "missing_provider_evidence"
REFERENCE_MISMATCH = "reference_mismatch"
AMOUNT_CURRENCY_MISMATCH = "amount_currency_mismatch"
LEDGER_INCONSISTENCY = "ledger_inconsistency"
REQUIRES_MANUAL_REVIEW = "requires_manual_review"

CLASSIFICATIONS = (
    VERIFIED,
    MISSING_PROVIDER_EVIDENCE,
    REFERENCE_MISMATCH,
    AMOUNT_CURRENCY_MISMATCH,
    LEDGER_INCONSISTENCY,
    REQUIRES_MANUAL_REVIEW,
)

_EVIDENCE_ISSUES = {
    "no_provider_reference",
    "intent_not_paytabs",
    "intent_missing_provider_reference",
}
_REFERENCE_ISSUES = {
    "refund_reference_equals_sale_reference",
    "duplicate_refund_reference",
}
_AMOUNT_ISSUES = {
    "invalid_amount",
    "currency_mismatch",
    "amount_exceeds_payment",
}
_LEDGER_ISSUES = {
    "journal_missing",
    "journal_source_mismatch",
    "journal_unbalanced",
    "journal_amount_mismatch",
    "duplicate_refund_journals",
    "intent_status_inconsistent",
    "order_payment_status_inconsistent",
}
_APPROVAL_ISSUES = {"missing_approval"}


def _as_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value if value is not None else "0"))


@dataclass(frozen=True)
class RefundFinding:
    refund_id: uuid.UUID
    payment_intent_id: uuid.UUID
    order_id: uuid.UUID
    amount: Decimal
    currency: str
    created_at: datetime | None
    provider_reference: str | None
    provider_code: str | None
    classification: str
    issues: tuple[str, ...]
    provider_query_required: bool
    journal_entry_id: uuid.UUID | None
    journal_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "refund_id": str(self.refund_id),
            "payment_intent_id": str(self.payment_intent_id),
            "order_id": str(self.order_id),
            "amount": str(self.amount),
            "currency": self.currency,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "provider_reference": self.provider_reference,
            "provider_code": self.provider_code,
            "classification": self.classification,
            "issues": list(self.issues),
            "provider_query_required": self.provider_query_required,
            "journal_entry_id": (
                str(self.journal_entry_id) if self.journal_entry_id else None
            ),
            "journal_count": self.journal_count,
        }


@dataclass(frozen=True)
class RefundAuditReport:
    total: int
    counts: dict[str, int]
    findings: tuple[RefundFinding, ...]
    # False when the run was scoped (a limit or a cutoff), because a scoped run
    # cannot prove there is no other inconsistency outside the window.
    complete: bool = True

    @property
    def ok(self) -> bool:
        return self.counts.get(VERIFIED, 0) == self.total

    @property
    def conclusive(self) -> bool:
        """An audit is only a pass when rows were actually examined.

        An empty result means "nothing to audit", which is not evidence that
        legacy refunds are healthy. The CLI exits non-zero for it.
        """
        return self.total > 0 and self.ok and self.complete

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "complete": self.complete,
            "conclusive": self.conclusive,
            "counts": dict(self.counts),
            "findings": [finding.as_dict() for finding in self.findings],
        }


def _classify(issues: set[str]) -> str:
    if issues & _EVIDENCE_ISSUES:
        return MISSING_PROVIDER_EVIDENCE
    if issues & _REFERENCE_ISSUES:
        return REFERENCE_MISMATCH
    if issues & _AMOUNT_ISSUES:
        return AMOUNT_CURRENCY_MISMATCH
    if issues & _LEDGER_ISSUES:
        return LEDGER_INCONSISTENCY
    if issues & _APPROVAL_ISSUES:
        return REQUIRES_MANUAL_REVIEW
    return VERIFIED


def _journal_problems(
    session: Session, refund: FinanceRefund, intent: FinancePaymentIntent
) -> tuple[set[str], uuid.UUID | None, int]:
    """Inspect the refund journal: existence, uniqueness, balance and amount."""
    issues: set[str] = set()
    by_source = list(
        session.scalars(
            select(FinanceJournalEntry).where(
                FinanceJournalEntry.source_type == "refund",
                FinanceJournalEntry.source_id == str(refund.id),
            )
        )
    )
    by_key = session.scalar(
        select(FinanceJournalEntry).where(
            FinanceJournalEntry.idempotency_key == f"refund.settle:{refund.id}"
        )
    )
    journals: dict[uuid.UUID, FinanceJournalEntry] = {
        entry.id: entry for entry in by_source
    }
    if by_key is not None:
        journals[by_key.id] = by_key
    count = len(journals)

    if refund.journal_entry_id is None:
        issues.add("journal_missing")
    elif refund.journal_entry_id not in journals:
        issues.add("journal_source_mismatch")

    if count == 0:
        issues.add("journal_missing")
    elif count > 1:
        issues.add("duplicate_refund_journals")

    for entry in journals.values():
        if entry.source_type != "refund" or entry.source_id != str(refund.id):
            issues.add("journal_source_mismatch")
        lines = list(
            session.scalars(
                select(FinanceJournalLine).where(
                    FinanceJournalLine.transaction_id == entry.id
                )
            )
        )
        if not lines:
            issues.add("journal_unbalanced")
            continue
        debit = sum(
            (_as_decimal(line.amount) for line in lines if line.side == "debit"),
            Decimal(0),
        )
        credit = sum(
            (_as_decimal(line.amount) for line in lines if line.side == "credit"),
            Decimal(0),
        )
        if debit != credit or debit == 0:
            issues.add("journal_unbalanced")
        if entry.currency.upper() != refund.currency.upper():
            issues.add("journal_source_mismatch")
        advance_debit = sum(
            (
                _as_decimal(line.amount)
                for line in lines
                if line.side == "debit"
                and line.account_code == "liability.customer_advance"
            ),
            Decimal(0),
        )
        if advance_debit != _as_decimal(refund.amount):
            issues.add("journal_amount_mismatch")

    if intent.currency.upper() != refund.currency.upper():
        issues.add("currency_mismatch")
    return issues, (refund.journal_entry_id), count


def audit_succeeded_refunds(
    session: Session,
    *,
    limit: int | None = None,
    created_before: datetime | None = None,
) -> RefundAuditReport:
    """Classify every ``succeeded`` refund. Strictly read-only (no flush/commit)."""
    statement = select(FinanceRefund).where(FinanceRefund.status == "succeeded")
    if created_before is not None:
        statement = statement.where(FinanceRefund.created_at < created_before)
    statement = statement.order_by(
        FinanceRefund.created_at.asc(), FinanceRefund.id.asc()
    )
    if limit is not None:
        statement = statement.limit(limit)
    refunds = list(session.scalars(statement))
    complete = limit is None and created_before is None
    if not refunds:
        return RefundAuditReport(total=0, counts={}, findings=(), complete=complete)

    intents: dict[uuid.UUID, FinancePaymentIntent | None] = {}
    # Only the payment status is needed from the order: selecting the column
    # keeps the audit readable on a plain SQLite snapshot, whose engine has no
    # PostGIS ``AsEWKB`` function for the order geometry columns.
    orders: dict[uuid.UUID, str | None] = {}
    for refund in refunds:
        if refund.payment_intent_id not in intents:
            intents[refund.payment_intent_id] = session.get(
                FinancePaymentIntent, refund.payment_intent_id
            )
        if refund.order_id not in orders:
            orders[refund.order_id] = session.scalar(
                select(Order.payment_status).where(Order.id == refund.order_id)
            )

    reference_counts: Counter[str] = Counter(
        refund.provider_reference.strip()
        for refund in refunds
        if refund.provider_reference and refund.provider_reference.strip()
    )
    refunded_by_intent: dict[uuid.UUID, Decimal] = {}
    for refund in refunds:
        refunded_by_intent[refund.payment_intent_id] = refunded_by_intent.get(
            refund.payment_intent_id, Decimal(0)
        ) + _as_decimal(refund.amount)

    findings: list[RefundFinding] = []
    for refund in refunds:
        issues: set[str] = set()
        intent = intents.get(refund.payment_intent_id)
        order_status = orders.get(refund.order_id)
        amount = _as_decimal(refund.amount)
        reference = (refund.provider_reference or "").strip()

        if not reference:
            issues.add("no_provider_reference")
        if intent is None:
            issues.add("intent_missing_provider_reference")
        else:
            if (intent.provider_code or "").lower() != "paytabs":
                issues.add("intent_not_paytabs")
            if not (intent.provider_reference or "").strip():
                issues.add("intent_missing_provider_reference")
            elif reference and reference == intent.provider_reference.strip():
                issues.add("refund_reference_equals_sale_reference")
        if reference and reference_counts[reference] > 1:
            issues.add("duplicate_refund_reference")

        if amount <= 0:
            issues.add("invalid_amount")
        if intent is not None:
            if intent.currency.upper() != refund.currency.upper():
                issues.add("currency_mismatch")
            refunded_total = refunded_by_intent[refund.payment_intent_id]
            if refunded_total > _as_decimal(intent.amount):
                issues.add("amount_exceeds_payment")

        if intent is not None:
            journal_issues, journal_entry_id, journal_count = _journal_problems(
                session, refund, intent
            )
        else:
            journal_issues, journal_entry_id, journal_count = (
                {"journal_missing"},
                None,
                0,
            )
        issues |= journal_issues

        if intent is not None:
            full = refunded_by_intent[refund.payment_intent_id] >= _as_decimal(
                intent.amount
            )
            if full:
                if intent.status != "refunded":
                    issues.add("intent_status_inconsistent")
                if order_status is not None and order_status != "refunded":
                    issues.add("order_payment_status_inconsistent")
            elif intent.status not in {"refunded", "partially_refunded"}:
                issues.add("intent_status_inconsistent")

        if refund.approved_by is None or refund.approved_at is None:
            issues.add("missing_approval")

        classification = _classify(issues)
        findings.append(
            RefundFinding(
                refund_id=refund.id,
                payment_intent_id=refund.payment_intent_id,
                order_id=refund.order_id,
                amount=amount,
                currency=refund.currency,
                created_at=refund.created_at,
                provider_reference=reference or None,
                provider_code=(intent.provider_code if intent is not None else None),
                classification=classification,
                issues=tuple(sorted(issues)),
                provider_query_required=classification == VERIFIED,
                journal_entry_id=journal_entry_id,
                journal_count=journal_count,
            )
        )

    counts = {name: 0 for name in CLASSIFICATIONS}
    for finding in findings:
        counts[finding.classification] = counts.get(finding.classification, 0) + 1
    return RefundAuditReport(
        total=len(findings),
        counts=counts,
        findings=tuple(findings),
        complete=complete,
    )


def summarize(report: RefundAuditReport) -> Iterable[str]:
    """Human-readable one-line-per-class summary for the CLI."""
    yield f"refunds audited: {report.total}"
    for name in CLASSIFICATIONS:
        yield f"  {name}: {report.counts.get(name, 0)}"


__all__ = [
    "AMOUNT_CURRENCY_MISMATCH",
    "CLASSIFICATIONS",
    "LEDGER_INCONSISTENCY",
    "MISSING_PROVIDER_EVIDENCE",
    "REFERENCE_MISMATCH",
    "REQUIRES_MANUAL_REVIEW",
    "RefundAuditReport",
    "RefundFinding",
    "VERIFIED",
    "audit_succeeded_refunds",
    "summarize",
]
