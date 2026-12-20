"""Financial operations service.

Every money movement is recorded in the append-only double-entry ledger inside
the same database transaction as the business record. No balance is stored as a
source of truth. Business policies are explicit arguments; missing policy fails
closed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import redact_text, redact_value
from app.models.finance import (
    FinanceAuditLog,
    FinanceCashHandover,
    FinanceChargeback,
    FinanceChartAccount,
    FinanceCodCollection,
    FinanceCodReconciliation,
    FinanceCommission,
    FinanceCommissionRule,
    FinanceCourierEarning,
    FinanceDiscountAllocation,
    FinanceIncomeExpense,
    FinanceJournalEntry,
    FinancePaymentAttempt,
    FinancePaymentIntent,
    FinancePaymentStatusEvent,
    FinancePeriod,
    FinanceRefund,
    FinanceSettlement,
    FinanceSettlementLine,
    FinanceWebhookEvent,
)
from app.models.identity import User
from app.models.orders import Order
from app.models.stores import StoreMembership, StoreRole
from app.services.authorization import AuthorizationDenied, require_admin
from app.services.finance.ledger.entries import Posting, credit, debit
from app.services.finance.ledger.errors import LedgerError
from app.services.finance.ledger.service import Ledger
from app.services.finance.persistence import SqlLedgerStore
from app.services.finance.policy import (
    ACCOUNT_TEMPLATE,
    AuthorizationError,
    CommissionPolicy,
    Conflict,
    CourierSplit,
    InvalidState,
    NotFound,
    PolicyRequired,
    validate_cod_variance_policy,
)
from app.services.finance.webhooks import (
    NormalizedWebhookEvent,
    WebhookAdapter,
    WebhookError,
    get_adapter,
    verify_raw_hmac,
)
from app.services.money import DEFAULT_CURRENCY, decimal_value, quantize_money
from app.services.payments import (
    PaymentIntent as ProviderPaymentIntent,
)
from app.services.payments import (
    PaymentIntentRequest as ProviderPaymentIntentRequest,
)
from app.services.payments import (
    PaymentProviderError,
    PaymentProviderNotConfigured,
    ProviderRefund,
    get_payment_provider,
)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _money(value: object) -> Decimal:
    return quantize_money(decimal_value(value, label="amount"))


def _money_text(value: object) -> str:
    return str(quantize_money(decimal_value(value, label="amount")))


PAYMENT_INTENT_TTL = timedelta(minutes=15)


def _supports_row_lock(session: Session) -> bool:
    """SQLite (used by fast unit fixtures) ignores FOR UPDATE; PostgreSQL does not."""
    return session.get_bind().dialect.name != "sqlite"


@dataclass(frozen=True)
class WebhookRetryBatchResult:
    """Bounded operator-driven retry outcome; never starts a background worker."""

    attempted: tuple[uuid.UUID, ...]
    processed: tuple[uuid.UUID, ...]
    failed: tuple[uuid.UUID, ...]
    skipped: tuple[uuid.UUID, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "attempted": [str(item) for item in self.attempted],
            "processed": [str(item) for item in self.processed],
            "failed": [str(item) for item in self.failed],
            "skipped": [str(item) for item in self.skipped],
            "counts": {
                "attempted": len(self.attempted),
                "processed": len(self.processed),
                "failed": len(self.failed),
                "skipped": len(self.skipped),
            },
        }


@dataclass(frozen=True)
class PaymentMaintenanceResult:
    """Bounded operator-driven payment maintenance outcome; no worker is started."""

    attempted: tuple[uuid.UUID, ...]
    changed: tuple[uuid.UUID, ...]
    skipped: tuple[uuid.UUID, ...]
    failed: tuple[uuid.UUID, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "attempted": [str(item) for item in self.attempted],
            "changed": [str(item) for item in self.changed],
            "skipped": [str(item) for item in self.skipped],
            "failed": [str(item) for item in self.failed],
            "counts": {
                "attempted": len(self.attempted),
                "changed": len(self.changed),
                "skipped": len(self.skipped),
                "failed": len(self.failed),
            },
        }


_SENSITIVE_DETAIL_KEY_MARKERS = (
    "SECRET",
    "KEY",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "AUTHORIZATION",
    "SIGNATURE",
    "EMAIL",
    "PHONE",
    "CARD",
)


class FinanceService:
    def __init__(self, session: Session, actor: str = "system") -> None:
        self.session = session
        self.actor = actor or "system"

    # ------------------------------------------------------------------ core
    def _store(self) -> SqlLedgerStore:
        return SqlLedgerStore(self.session)

    def _ledger(self) -> Ledger:
        store = self._store()
        return Ledger(chart=store.chart(), store=store, actor=self.actor)

    def _idempotent_row(self, model: type, key: str):
        return self.session.scalar(select(model).where(model.idempotency_key == key))

    def _flush_idempotent(self, row, model: type, key: str):
        """Flush a uniquely keyed row, returning the winner after a race."""
        try:
            self.session.flush()
        except IntegrityError:
            self.session.rollback()
            existing = self._idempotent_row(model, key)
            if existing is not None:
                return existing
            raise Conflict("Duplicate idempotency key.") from None
        return row

    @staticmethod
    def _cod_fingerprint(
        *,
        courier_id: uuid.UUID,
        starts_at: datetime,
        ends_at: datetime,
        variance_policy: str,
        expected_amount: Decimal,
        collected_amount: Decimal,
        handed_amount: Decimal,
        shortage: Decimal,
        overage: Decimal,
        collection_ids: list[str],
        handover_ids: list[str],
    ) -> str:
        payload = {
            "courier_id": str(courier_id),
            "starts_at": _aware(starts_at).isoformat(),
            "ends_at": _aware(ends_at).isoformat(),
            "variance_policy": variance_policy,
            "expected_amount": _money_text(expected_amount),
            "collected_amount": _money_text(collected_amount),
            "handed_amount": _money_text(handed_amount),
            "shortage": _money_text(shortage),
            "overage": _money_text(overage),
            "collection_ids": sorted(collection_ids),
            "handover_ids": sorted(handover_ids),
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _assert_period_open(self, occurred_at: datetime) -> None:
        moment = _aware(occurred_at)
        closed = self.session.scalar(
            select(FinancePeriod).where(
                FinancePeriod.status == "closed",
                FinancePeriod.starts_at <= moment,
                FinancePeriod.ends_at > moment,
            )
        )
        if closed is not None:
            raise InvalidState(
                f"Financial period {closed.name} is closed; post a documented "
                "correction in an open period instead."
            )

    def post_journal(
        self,
        *,
        reference: str,
        postings: Sequence[Posting],
        idempotency_key: str,
        source_type: str,
        source_id: str | uuid.UUID | None = None,
        occurred_at: datetime | None = None,
        reason: str | None = None,
        reversal_of: uuid.UUID | None = None,
        metadata: dict[str, str] | None = None,
    ) -> FinanceJournalEntry:
        moment = occurred_at or _now()
        if reversal_of is None:
            self._assert_period_open(moment)
        info = {
            "actor": self.actor,
            "source_type": source_type,
            "source_id": str(source_id) if source_id is not None else "",
            "currency": DEFAULT_CURRENCY,
            **(metadata or {}),
        }
        try:
            transaction = self._ledger().post(
                reference=reference,
                postings=postings,
                idempotency_key=idempotency_key,
                currency=DEFAULT_CURRENCY,
                occurred_at=_aware(moment),
                metadata=info,
            )
        except LedgerError as exc:
            raise InvalidState(str(exc)) from exc
        row = self.session.get(FinanceJournalEntry, transaction.id)
        assert row is not None
        self.audit(
            "journal.posted" if reversal_of is None else "journal.reversal",
            "journal_entry",
            str(row.id),
            detail={
                "reference": row.reference,
                "source_type": source_type,
                "total": str(transaction.total_debit),
            },
        )
        return row

    def reverse_journal(
        self,
        journal_id: uuid.UUID,
        *,
        idempotency_key: str,
        reason: str,
        postings: Sequence[Posting] | None = None,
    ) -> FinanceJournalEntry:
        try:
            transaction = self._ledger().reverse(
                journal_id,
                idempotency_key=idempotency_key,
                reason=reason,
                postings=postings,
            )
        except LedgerError as exc:
            raise InvalidState(str(exc)) from exc
        row = self.session.get(FinanceJournalEntry, transaction.id)
        assert row is not None
        self.audit(
            "journal.reversal",
            "journal_entry",
            str(row.id),
            detail={"original": str(journal_id), "reason": reason},
        )
        return row

    def seed_chart(self) -> list[FinanceChartAccount]:
        """Explicit admin action; never run automatically at startup."""
        created: list[FinanceChartAccount] = []
        for code, name, account_type in ACCOUNT_TEMPLATE:
            existing = self.session.scalar(
                select(FinanceChartAccount).where(FinanceChartAccount.code == code)
            )
            if existing is None:
                row = FinanceChartAccount(
                    code=code,
                    name=name,
                    account_type=account_type,
                    currency=DEFAULT_CURRENCY,
                )
                self.session.add(row)
                created.append(row)
        self.session.flush()
        self.audit(
            "chart.seeded",
            "chart",
            "template",
            detail={"created": str(len(created)), "actor": self.actor},
        )
        return created

    def create_account(
        self, code: str, name: str, account_type: str, currency: str = DEFAULT_CURRENCY
    ) -> FinanceChartAccount:
        if account_type not in {"asset", "liability", "equity", "revenue", "expense"}:
            raise PolicyRequired("Unknown account classification.")
        if self.session.scalar(
            select(FinanceChartAccount).where(FinanceChartAccount.code == code)
        ):
            raise Conflict(f"Account {code} already exists.")
        row = FinanceChartAccount(
            code=code, name=name, account_type=account_type, currency=currency
        )
        self.session.add(row)
        self.session.flush()
        self.audit("chart.account_created", "chart", code)
        return row

    @staticmethod
    def _safe_detail(detail: dict | None) -> dict:
        """Never persist a secret or personal identifier in audit metadata."""
        if not detail:
            return {}
        return {
            key: (
                "[REDACTED]"
                if any(
                    marker in str(key).upper()
                    for marker in _SENSITIVE_DETAIL_KEY_MARKERS
                )
                else redact_value(value)
            )
            for key, value in detail.items()
        }

    def audit(
        self,
        action: str,
        entity_type: str,
        entity_id: str,
        *,
        reason: str | None = None,
        detail: dict | None = None,
    ) -> None:
        self.session.add(
            FinanceAuditLog(
                action=action,
                entity_type=entity_type,
                entity_id=str(entity_id),
                actor=self.actor,
                reason=redact_text(reason) if reason else None,
                detail_json=self._safe_detail(detail),
            )
        )

    def periods(self) -> list[FinancePeriod]:
        return list(
            self.session.scalars(
                select(FinancePeriod).order_by(FinancePeriod.starts_at)
            )
        )

    def create_period(
        self, name: str, starts_at: datetime, ends_at: datetime
    ) -> FinancePeriod:
        if _aware(starts_at) >= _aware(ends_at):
            raise PolicyRequired("Period end must be after start.")
        if self.session.scalar(select(FinancePeriod).where(FinancePeriod.name == name)):
            raise Conflict(f"Period {name} already exists.")
        row = FinancePeriod(
            name=name, starts_at=_aware(starts_at), ends_at=_aware(ends_at)
        )
        self.session.add(row)
        self.session.flush()
        self.audit("period.created", "period", name)
        return row

    def close_period(self, period_id: uuid.UUID) -> FinancePeriod:
        period = self.session.get(FinancePeriod, period_id)
        if period is None:
            raise NotFound("Period not found.")
        if period.status == "closed":
            return period
        if self._ledger().trial_balance().difference != 0:
            raise InvalidState("Ledger is unbalanced; period cannot be closed.")
        period.status = "closed"
        period.closed_at = _now()
        period.closed_by = self.actor
        self.audit("period.closed", "period", period.name)
        return period

    # -------------------------------------------------------------- payments
    def _provider_code(self, requested: str | None = None) -> str:
        code = requested
        if code is None and os.getenv("SOFRA_ENVIRONMENT") == "test":
            code = "test"
        if not code:
            raise PolicyRequired(
                "No payment provider is configured. Payment intents fail closed "
                "until an approved provider is configured."
            )
        if code == "test" and os.getenv("SOFRA_ENVIRONMENT") != "test":
            raise PolicyRequired(
                "The test provider is only available in test environments."
            )
        return code

    @staticmethod
    def _provider_work_pending(intent: FinancePaymentIntent) -> bool:
        """Whether an intent still owns provider-side payment work."""
        details = dict(intent.metadata_json or {})
        provider_status = str(details.get("provider_status", "")).lower()
        if provider_status in {"failed", "declined", "cancelled", "expired"}:
            return False
        if intent.status in {"pending", "authorized"}:
            return True
        if intent.status == "expired":
            # Local expiry is not a provider verdict. An intent that was handed
            # to the provider still owns its transaction until it is verified as
            # settled or explicitly failed by an operator.
            return bool(details.get("provider_started") or intent.provider_reference)
        return False

    def _assert_no_pending_provider_intent(
        self, order_id: uuid.UUID, idempotency_key: str
    ) -> None:
        """Prevent a second hosted checkout for the same order.

        Retrying the *same* idempotency key is idempotent and stays allowed. A
        different key may only be used once no prior intent still owns provider
        work and no prior intent has already settled the order.
        """
        existing = self.session.scalars(
            select(FinancePaymentIntent).where(
                FinancePaymentIntent.order_id == order_id,
                FinancePaymentIntent.method == "online",
                FinancePaymentIntent.provider_code == "paytabs",
                FinancePaymentIntent.idempotency_key != idempotency_key,
            )
        )
        for row in existing:
            if row.status in {"captured", "refunded", "partially_refunded"}:
                raise Conflict("This order already has a settled payment.")
            if self._provider_work_pending(row):
                raise Conflict(
                    "An active PayTabs payment already exists for this order. "
                    "Reconcile or fail it before starting another checkout."
                )

    def create_payment_intent(
        self,
        *,
        order_id: uuid.UUID,
        idempotency_key: str,
        amount: Decimal | None = None,
        method: str = "online",
        provider_code: str | None = None,
        metadata: dict | None = None,
    ) -> FinancePaymentIntent:
        if method not in {"online", "cod"}:
            raise PolicyRequired("Payment method must be online or cod.")
        existing = self.session.scalar(
            select(FinancePaymentIntent).where(
                FinancePaymentIntent.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            if existing.order_id != order_id:
                raise Conflict("Idempotency key belongs to a different payment.")
            return existing
        order = self.session.get(Order, order_id)
        if order is None:
            raise NotFound("Order not found.")
        if method == "online" and order.status in {"cancelled", "rejected"}:
            # A cancelled or rejected order was never fulfilled and must not be
            # charged. Paying after delivery stays allowed (the approved
            # finance flows pay delivered orders), and repeated attempts stay
            # idempotent through the key and the payment status matrix.
            raise InvalidState(
                f"A {order.status} order cannot receive an online payment."
            )
        expected = quantize_money(order.total, order.currency)
        value = expected if amount is None else _money(amount)
        if value != expected:
            raise PolicyRequired("Payment amount must match the confirmed order total.")
        if order.currency != DEFAULT_CURRENCY:
            raise PolicyRequired("Only JOD payments are supported.")
        code = self._provider_code(provider_code) if method == "online" else "cod"
        if method == "online" and code == "paytabs":
            self._assert_no_pending_provider_intent(order.id, idempotency_key)
        row = FinancePaymentIntent(
            order_id=order.id,
            customer_id=order.customer_id,
            store_id=order.store_id,
            amount=value,
            currency=order.currency,
            method=method,
            status="pending",
            provider_code=code,
            idempotency_key=idempotency_key,
            metadata_json=metadata or {},
            expires_at=_now() + PAYMENT_INTENT_TTL,
        )
        # Two customers can retry the same key concurrently. The unique index
        # is the guard; a savepoint turns the loser's IntegrityError into an
        # idempotent reuse instead of rolling back unrelated request work.
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError:
            existing = self.session.scalar(
                select(FinancePaymentIntent).where(
                    FinancePaymentIntent.idempotency_key == idempotency_key
                )
            )
            if existing is None:
                raise Conflict("Duplicate idempotency key.") from None
            if existing.order_id != order_id:
                raise Conflict(
                    "Idempotency key belongs to a different payment."
                ) from None
            return existing
        self._status_event(row, None, "pending", "intent created")
        self.audit("payment.intent_created", "payment", str(row.id))
        return row

    def _guard_open_intents(self, order_id: uuid.UUID, code: str) -> None:
        """Fail closed when the order already has an unresolved provider intent.

        Resolution rules, in order:

        * provider reports the prior transaction captured -> settle it durably
          (the paid state must survive the HTTP rollback that follows) and
          refuse a new charge;
        * provider reports it failed/cancelled/expired -> record that locally
          and allow a fresh attempt;
        * provider reports it pending, or cannot be reached -> conflict;
        * no provider reference and no committed provider claim -> the prior
          attempt never left SOFRA, so it is superseded locally.
        """
        rows = list(
            self.session.scalars(
                select(FinancePaymentIntent).where(
                    FinancePaymentIntent.order_id == order_id,
                    FinancePaymentIntent.method == "online",
                    FinancePaymentIntent.status.in_({"pending", "authorized"}),
                    FinancePaymentIntent.provider_code == code,
                )
            )
        )
        if not rows:
            return
        for row in rows:
            if row.provider_reference:
                if code != "paytabs":
                    raise Conflict(
                        "A previous payment for this order is still unresolved."
                    )
                try:
                    verified = get_payment_provider().get_intent(
                        row.provider_reference
                    )
                except PaymentProviderNotConfigured as exc:
                    raise Conflict(
                        "A previous payment cannot be verified; no new payment "
                        "may start."
                    ) from exc
                except Exception as exc:
                    raise Conflict(
                        "A previous payment is unresolved at the provider; no "
                        "new payment may start."
                    ) from exc
                if verified.status == "captured":
                    self.reconcile_verified_payment(
                        row.id, verified.provider_reference
                    )
                    # The capture is an external fact already settled by the
                    # provider: commit it before the refusal, because the HTTP
                    # layer rolls the request back when we raise.
                    self.session.commit()
                    raise InvalidState("This order is already paid.")
                if verified.status in {"failed", "cancelled", "expired"}:
                    self.mark_payment_failed(row.id, f"provider_{verified.status}")
                    continue
                raise Conflict(
                    "A payment for this order is still in progress at the "
                    "provider; verify it before retrying."
                )
            details = dict(row.metadata_json or {})
            if details.get("provider_started"):
                raise Conflict(
                    "A previous payment attempt is unresolved; verify it before "
                    "retrying. No second checkout was created."
                )
            self._transition(row, "failed", "superseded before any provider call")

    def start_visa_payment(
        self,
        *,
        order_id: uuid.UUID,
        idempotency_key: str,
        customer_id: uuid.UUID | None = None,
        metadata: dict | None = None,
    ) -> tuple[FinancePaymentIntent, ProviderPaymentIntent | None]:
        """Canonical Visa/PayTabs start used by both HTTP and assistant tools.

        Returns ``(intent, provider_result)``. ``provider_result`` is ``None``
        when the same key was already claimed, so callers reuse the stored
        checkout URL instead of opening a second hosted checkout. A repeated
        start re-verifies an existing reference and settles a late provider
        capture; a synchronous provider PAID result is settled immediately.
        """
        intent = self.create_payment_intent(
            order_id=order_id,
            idempotency_key=idempotency_key,
            amount=None,
            method="online",
            provider_code="paytabs",
            metadata=metadata,
        )
        if customer_id is not None and intent.customer_id != customer_id:
            raise NotFound("Payment intent not found.")

        statement = select(FinancePaymentIntent).where(
            FinancePaymentIntent.id == intent.id
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update()
        locked = self.session.scalar(statement)
        if locked is None:
            raise NotFound("Payment intent not found.")
        details = dict(locked.metadata_json or {})
        if locked.provider_reference or details.get("provider_started"):
            # A repeated start must never open a second hosted checkout. If a
            # reference exists, re-verify it: a late provider PAID result is
            # durable settlement, while a provider outage only defers it.
            if locked.provider_reference and locked.status in {
                "pending",
                "authorized",
                "expired",
            }:
                try:
                    self.reconcile_verified_payment(
                        locked.id, locked.provider_reference
                    )
                except (
                    AuthorizationError,
                    PaymentProviderError,
                    PaymentProviderNotConfigured,
                ):
                    pass
            if not locked.provider_reference and details.get("provider_inflight"):
                # Another request owns the in-flight provider call. Release the
                # row lock (the claim is already committed) and wait briefly for
                # its result so the caller still receives the checkout URL
                # instead of a silent empty answer.
                intent_id = locked.id
                self.session.commit()
                locked = self._await_provider_reference(intent_id)
                if locked is None:
                    raise NotFound("Payment intent not found.")
                return locked, None
            self.session.flush()
            return locked, None

        # Claim the external call durably before making it. A provider timeout
        # therefore leaves a failed/pending intent that must be reconciled, not
        # a second charge on retry.
        details["provider_started"] = True
        details["provider_inflight"] = True
        locked.metadata_json = details
        self.session.commit()
        self.session.refresh(locked)

        try:
            provider = get_payment_provider()
            result = provider.create_intent(
                ProviderPaymentIntentRequest(
                    order_id=locked.order_id,
                    intent_id=locked.id,
                    amount=locked.amount,
                    currency=locked.currency,
                    idempotency_key=idempotency_key,
                    callback_url=os.getenv(
                        "PAYTABS_CALLBACK_URL",
                        "http://localhost:8000/finance/webhooks/paytabs",
                    ),
                    return_url=os.getenv(
                        "PAYTABS_RETURN_URL", "http://localhost:3000/payment/return"
                    ),
                )
            )
        except PaymentProviderNotConfigured:
            self._release_provider_claim(locked.id)
            raise
        except PaymentProviderError:
            self._release_provider_claim(locked.id)
            raise
        except Exception as exc:
            self._release_provider_claim(locked.id)
            raise PaymentProviderError(f"Payment provider error: {exc}") from exc
        if result.idempotency_key and result.idempotency_key != idempotency_key:
            self._release_provider_claim(locked.id)
            raise PaymentProviderError("Provider echoed a different idempotency key.")

        locked.provider_reference = result.provider_reference
        locked.metadata_json = {
            **dict(locked.metadata_json or {}),
            "checkout_url": result.checkout_url or "",
            "provider_status": result.status,
            "provider_inflight": False,
        }
        self.session.flush()
        self.session.commit()
        self.session.refresh(locked)
        self.audit(
            "payment.started",
            "payment",
            str(locked.id),
            detail={"provider": "paytabs", "status": result.status},
        )
        if result.status in {"captured", "succeeded", "paid"}:
            # Some hosted-checkout responses report a terminal capture directly.
            # Verify that result against the provider before posting, so the
            # paid state is durable even when no IPN is ever delivered.
            self.capture_payment_verified(locked.id, result.provider_reference)
            self.audit("payment.provider_paid_settled", "payment", str(locked.id))
        return locked, result

    def _release_provider_claim(self, intent_id: uuid.UUID) -> None:
        """Clear the in-flight marker durably after an ambiguous provider call.

        The claim was committed before the external call, so this runs in its
        own transaction: a failure must never leave the row permanently marked
        as in-flight, and must never erase the durable claim itself (which is
        what prevents a second charge on retry).
        """
        self.session.rollback()
        row = self.session.get(FinancePaymentIntent, intent_id)
        if row is None:
            return
        details = dict(row.metadata_json or {})
        details["provider_inflight"] = False
        details["provider_attempt_failed"] = True
        row.metadata_json = details
        self.session.commit()

    def _await_provider_reference(
        self, intent_id: uuid.UUID, timeout: float = 10.0
    ) -> FinancePaymentIntent | None:
        """Wait (bounded) for another request's in-flight provider result."""
        deadline = time.monotonic() + timeout
        while True:
            self.session.expire_all()
            row = self.session.get(FinancePaymentIntent, intent_id)
            if row is None:
                return None
            details = dict(row.metadata_json or {})
            if row.provider_reference or not details.get("provider_inflight"):
                return row
            if time.monotonic() >= deadline:
                return row
            time.sleep(0.05)

    def _status_event(
        self,
        intent: FinancePaymentIntent,
        old: str | None,
        new: str,
        reason: str | None,
    ) -> None:
        self.session.add(
            FinancePaymentStatusEvent(
                intent_id=intent.id,
                from_status=old,
                to_status=new,
                actor=self.actor,
                reason=reason,
            )
        )

    # Explicit payment status matrix. Self-transitions are retained so provider
    # webhook retries stay idempotent; all other moves must be named here.
    _ALLOWED_PAYMENT_TRANSITIONS: dict[str, frozenset[str]] = {
        "pending": frozenset(
            {"pending", "authorized", "captured", "failed", "expired"}
        ),
        "authorized": frozenset({"authorized", "captured", "failed", "expired"}),
        "failed": frozenset({"failed", "pending"}),
        # Expiry is a local policy marker, never a provider failure verdict. A
        # verified late capture or failure may still move the intent forward.
        "expired": frozenset({"expired", "captured", "failed"}),
        "captured": frozenset({"captured", "partially_refunded", "refunded"}),
        "partially_refunded": frozenset({"partially_refunded", "refunded"}),
        "refunded": frozenset({"refunded"}),
    }

    def _transition(
        self, intent: FinancePaymentIntent, new: str, reason: str | None = None
    ) -> None:
        old = intent.status
        if new not in self._ALLOWED_PAYMENT_TRANSITIONS.get(old, frozenset()):
            raise InvalidState(f"Invalid payment status transition: {old} -> {new}.")
        intent.status = new
        intent.updated_at = _now()
        self._status_event(intent, old, new, reason)

    # Refunds follow their own explicit state machine. ``processing`` may be
    # restored to ``approved`` only after the service proves that no provider
    # request left the process (PaymentProviderNotConfigured).
    _ALLOWED_REFUND_TRANSITIONS: dict[str, frozenset[str]] = {
        "requested": frozenset({"approved"}),
        "approved": frozenset({"processing", "failed"}),
        "processing": frozenset({"processing", "succeeded", "failed", "approved"}),
        "succeeded": frozenset({"succeeded"}),
        "failed": frozenset({"failed"}),
    }

    def _transition_refund(
        self, refund: FinanceRefund, new: str, reason: str | None = None
    ) -> None:
        old = refund.status
        if new not in self._ALLOWED_REFUND_TRANSITIONS.get(old, frozenset()):
            raise InvalidState(f"Invalid refund status transition: {old} -> {new}.")
        refund.status = new
        refund.updated_at = _now()
        self.audit(
            "refund.transitioned",
            "refund",
            str(refund.id),
            reason=reason or f"{old}->{new}",
        )

    def record_attempt(
        self,
        intent_id: uuid.UUID,
        *,
        status: str,
        provider_reference: str | None = None,
        failure_code: str | None = None,
        detail: dict | None = None,
    ) -> FinancePaymentAttempt:
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        row = FinancePaymentAttempt(
            intent_id=intent.id,
            status=status,
            provider_reference=provider_reference,
            failure_code=failure_code,
            detail_json=detail or {},
        )
        self.session.add(row)
        self.session.flush()
        return row

    def mark_payment_authorized(
        self, intent_id: uuid.UUID, provider_reference: str
    ) -> FinancePaymentIntent:
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.status in {"captured", "refunded", "partially_refunded"}:
            return intent
        intent.provider_reference = provider_reference
        self._transition(intent, "authorized", "provider authorized")
        return intent

    def mark_payment_captured(
        self, intent_id: uuid.UUID, provider_reference: str
    ) -> FinancePaymentIntent:
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.status in {"captured", "refunded", "partially_refunded"}:
            return intent  # duplicate webhook / retry: no second posting
        intent.provider_reference = provider_reference
        self.post_journal(
            reference=f"payment:{intent.id}",
            postings=[
                debit("cash.psp", intent.amount, "processor capture"),
                credit("liability.customer_advance", intent.amount, "customer advance"),
            ],
            idempotency_key=f"payment.capture:{intent.id}",
            source_type="payment",
            source_id=intent.id,
        )
        self._transition(intent, "captured", "provider captured")
        order = self.session.get(Order, intent.order_id)
        if order is not None:
            order.payment_status = "paid"
        self.audit("payment.captured", "payment", str(intent.id))
        return intent

    def _verified_provider_payment(
        self,
        intent: FinancePaymentIntent,
        provider_reference: str | None = None,
    ) -> ProviderPaymentIntent:
        """Query the configured provider and bind its answer to this intent.

        Client-supplied references are hints only. A capture is accepted only
        when the provider reports a captured transaction whose reference, cart,
        order, amount and currency all match the stored intent.
        """
        if intent.method != "online" or intent.provider_code != "paytabs":
            raise AuthorizationError(
                "This payment cannot be verified against a configured provider."
            )
        reference = provider_reference or intent.provider_reference
        if not reference:
            raise AuthorizationError("The payment has no provider reference to verify.")
        try:
            provider = get_payment_provider()
        except PaymentProviderNotConfigured as exc:
            raise AuthorizationError("No payment provider is configured.") from exc
        try:
            verified = provider.get_intent(reference)
        except Exception as exc:
            raise AuthorizationError("Payment provider verification failed.") from exc
        if verified.status not in {
            "captured",
            "pending",
            "failed",
            "cancelled",
            "expired",
        }:
            raise AuthorizationError("Payment provider returned an unknown status.")
        if verified.provider_reference != reference:
            raise AuthorizationError("Provider reference does not match the query.")
        if (
            intent.provider_reference
            and verified.provider_reference != intent.provider_reference
        ):
            raise AuthorizationError("Provider reference does not match this intent.")
        if not verified.cart_id or verified.cart_id != str(intent.id):
            raise AuthorizationError(
                "Provider cart does not match this payment intent."
            )
        if (
            not verified.currency
            or verified.currency.upper() != intent.currency.upper()
        ):
            raise AuthorizationError("Provider currency does not match this intent.")
        if verified.amount is None or _money(verified.amount) != intent.amount:
            raise AuthorizationError("Provider amount does not match this intent.")
        if (
            verified.order_reference
            and str(intent.order_id) not in verified.order_reference
        ):
            raise AuthorizationError("Provider order does not match this intent.")
        return verified

    def capture_payment_verified(
        self, intent_id: uuid.UUID, provider_reference: str | None = None
    ) -> FinancePaymentIntent:
        """Mark a payment captured only after a successful provider query."""
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.status in {"captured", "refunded", "partially_refunded"}:
            return intent  # replayed capture: no second posting
        verified = self._verified_provider_payment(intent, provider_reference)
        if verified.status != "captured":
            raise AuthorizationError("The provider has not captured this payment.")
        return self.mark_payment_captured(intent.id, verified.provider_reference)

    def reconcile_verified_payment(
        self,
        intent_id: uuid.UUID,
        provider_reference: str | None = None,
        *,
        signed_event: NormalizedWebhookEvent | None = None,
    ) -> FinancePaymentIntent:
        """Apply the provider's queried status to a signed webhook or request."""
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        verified = self._verified_provider_payment(intent, provider_reference)
        if signed_event is not None:
            if signed_event.payment_intent_id != intent.id:
                raise AuthorizationError("Webhook intent does not match the provider.")
            if signed_event.provider_reference != verified.provider_reference:
                raise AuthorizationError(
                    "Webhook reference does not match the provider."
                )
            if signed_event.cart_id and signed_event.cart_id != str(intent.id):
                raise AuthorizationError(
                    "Webhook cart does not match this payment intent."
                )
            if (
                signed_event.amount is not None
                and _money(signed_event.amount) != intent.amount
            ):
                raise AuthorizationError("Webhook amount does not match this intent.")
            if signed_event.currency and (
                signed_event.currency.upper() != intent.currency.upper()
            ):
                raise AuthorizationError("Webhook currency does not match this intent.")
        if verified.status == "captured":
            return self.mark_payment_captured(intent.id, verified.provider_reference)
        if intent.status in {"captured", "refunded", "partially_refunded"}:
            # A late failure/cancellation can never undo a settled capture.
            return intent
        if verified.status in {"failed", "cancelled", "expired"}:
            return self.mark_payment_failed(intent.id, f"provider_{verified.status}")
        return intent

    def mark_payment_failed(
        self, intent_id: uuid.UUID, failure_code: str
    ) -> FinancePaymentIntent:
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.status == "captured":
            raise InvalidState("A captured payment cannot be marked failed.")
        self.record_attempt(intent.id, status="failed", failure_code=failure_code)
        self._transition(intent, "failed", failure_code)
        return intent

    def retry_payment(self, intent_id: uuid.UUID) -> FinancePaymentAttempt:
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.status not in {"pending", "failed"}:
            raise InvalidState("Only pending or failed payments can be retried.")
        self._transition(intent, "pending", "retry")
        return self.record_attempt(intent.id, status="retry")

    def expire_stale_payment_intents(
        self, *, limit: int = 20, now: datetime | None = None
    ) -> PaymentMaintenanceResult:
        """Mark locally elapsed online intents expired (never provider-failed).

        Expiry is an operator-driven bounded sweep, not a background worker. A
        verified late provider capture still moves an expired intent to
        ``captured`` through the canonical reconciliation path.
        """
        if limit < 1 or limit > 100:
            raise ValueError("A payment maintenance batch must contain 1-100 rows.")
        current = _aware(now) if now is not None else _now()
        statement = (
            select(FinancePaymentIntent)
            .where(
                FinancePaymentIntent.method == "online",
                FinancePaymentIntent.status.in_({"pending", "authorized"}),
                FinancePaymentIntent.expires_at <= current,
            )
            .order_by(
                FinancePaymentIntent.expires_at.asc(), FinancePaymentIntent.id.asc()
            )
            .limit(limit)
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update(
                of=FinancePaymentIntent, skip_locked=True
            )
        rows = list(self.session.scalars(statement))
        attempted: list[uuid.UUID] = []
        changed: list[uuid.UUID] = []
        skipped: list[uuid.UUID] = []
        for row in rows:
            attempted.append(row.id)
            self._transition(row, "expired", "intent lifetime elapsed")
            self.record_attempt(
                row.id,
                status="expired",
                detail={"expires_at": _aware(row.expires_at).isoformat()},
            )
            self.audit("payment.expired", "payment", str(row.id))
            changed.append(row.id)
        return PaymentMaintenanceResult(
            tuple(attempted), tuple(changed), tuple(skipped), ()
        )

    def reconcile_provider_pending_intents(
        self, *, limit: int = 20, now: datetime | None = None
    ) -> PaymentMaintenanceResult:
        """Bounded, operator-driven provider sweep for due PayTabs intents.

        Only the configured provider is queried; the client never supplies the
        status. Provider outages fail closed for that row and do not prevent the
        rest of the batch from being checked.
        """
        if limit < 1 or limit > 100:
            raise ValueError("A payment maintenance batch must contain 1-100 rows.")
        current = _aware(now) if now is not None else _now()
        statement = (
            select(FinancePaymentIntent)
            .where(
                FinancePaymentIntent.method == "online",
                FinancePaymentIntent.provider_code == "paytabs",
                FinancePaymentIntent.status.in_({"pending", "authorized", "expired"}),
                FinancePaymentIntent.provider_reference.is_not(None),
                FinancePaymentIntent.provider_reference != "",
                or_(
                    FinancePaymentIntent.expires_at <= current,
                    FinancePaymentIntent.status == "expired",
                ),
            )
            .order_by(
                FinancePaymentIntent.expires_at.asc(), FinancePaymentIntent.id.asc()
            )
            .limit(limit)
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update(
                of=FinancePaymentIntent, skip_locked=True
            )
        rows = list(self.session.scalars(statement))
        attempted: list[uuid.UUID] = []
        changed: list[uuid.UUID] = []
        skipped: list[uuid.UUID] = []
        failed: list[uuid.UUID] = []
        for row in rows:
            attempted.append(row.id)
            before = row.status
            try:
                after = self.reconcile_verified_payment(
                    row.id, row.provider_reference
                )
            except (
                AuthorizationError,
                PaymentProviderError,
                PaymentProviderNotConfigured,
            ) as exc:
                failed.append(row.id)
                # Persist the error class only; provider/client strings may echo
                # headers or personal data and must never enter the audit log.
                self.audit(
                    "payment.reconciliation_failed",
                    "payment",
                    str(row.id),
                    reason=type(exc).__name__,
                )
                continue
            if after.status != before:
                changed.append(row.id)
                self.audit(
                    "payment.reconciled",
                    "payment",
                    str(row.id),
                    detail={"from": before, "to": after.status},
                )
            else:
                skipped.append(row.id)
        return PaymentMaintenanceResult(
            tuple(attempted), tuple(changed), tuple(skipped), tuple(failed)
        )

    @staticmethod
    def verify_webhook_signature(
        *, raw_body: bytes, header: str, secret: str, now: datetime | None = None
    ) -> bool:
        """Compatibility wrapper around the shared raw-byte HMAC verifier."""
        if not secret or not raw_body:
            return False
        try:
            verify_raw_hmac(
                secret=secret, raw_body=raw_body, signature_header=header, now=now
            )
        except WebhookError:
            return False
        return True

    def webhook_handler(self, provider_code: str) -> Callable[[Any], str | None]:
        """Return the one canonical handler used by receipt and retry paths."""

        def handler(event: Any) -> str:
            if provider_code == "test":
                self.reconcile_payment(
                    event.payment_intent_id,
                    event.provider_status,
                    event.provider_reference,
                )
            else:
                self.reconcile_verified_payment(
                    event.payment_intent_id,
                    event.provider_reference,
                    signed_event=event,
                )
            return "processed"

        return handler

    def handle_webhook(
        self,
        *,
        provider_code: str,
        event_id: str,
        raw_body: bytes,
        signature_header: str,
        secret: str,
        handler: Callable[[Any], str | None],
        adapter: WebhookAdapter | None = None,
    ) -> tuple[FinanceWebhookEvent, bool]:
        """Verify → bind → dedupe → order → apply. Returns (event, created)."""
        normalized: NormalizedWebhookEvent | None = None
        payload: Any
        if adapter is not None:
            adapter.verify(
                raw_body=raw_body, signature_header=signature_header, secret=secret
            )
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise WebhookError(400, "Webhook body is not valid JSON.") from None
            normalized = adapter.parse(
                payload, event_id=event_id, provider_code=provider_code
            )
            intent = self.session.get(
                FinancePaymentIntent, normalized.payment_intent_id
            )
            if intent is None:
                raise NotFound("Payment intent not found.")
            if intent.method != "cod" and intent.provider_code != provider_code:
                raise AuthorizationError(
                    "Webhook provider is not bound to this payment intent."
                )
        else:
            if not self.verify_webhook_signature(
                raw_body=raw_body, header=signature_header, secret=secret
            ):
                raise AuthorizationError("Invalid webhook signature.")
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise WebhookError(400, "Webhook body is not valid JSON.") from None

        payload_hash = hashlib.sha256(raw_body).hexdigest()
        existing = self.session.scalar(
            select(FinanceWebhookEvent).where(
                FinanceWebhookEvent.provider_code == provider_code,
                FinanceWebhookEvent.event_id == event_id,
            )
        )
        if existing is not None:
            return existing, False  # duplicate delivery: no side effects

        row = FinanceWebhookEvent(
            provider_code=provider_code,
            event_id=event_id,
            payment_intent_id=normalized.payment_intent_id if normalized else None,
            sequence=normalized.sequence if normalized else None,
            payload_hash=payload_hash,
            signature_verified=True,
            status="processing",
            received_at=_now(),
            raw_body=raw_body,
            signature_header=signature_header,
            attempts=1,
        )
        # Two valid deliveries of the same provider event can race. A savepoint
        # turns the unique-key winner into an idempotent replay instead of a 500.
        try:
            with self.session.begin_nested():
                self.session.add(row)
        except IntegrityError:
            existing = self.session.scalar(
                select(FinanceWebhookEvent).where(
                    FinanceWebhookEvent.provider_code == provider_code,
                    FinanceWebhookEvent.event_id == event_id,
                )
            )
            if existing is None:
                raise Conflict("Duplicate webhook event.") from None
            return existing, False

        if normalized is not None and self._is_stale_sequence(row, normalized):
            return row, True

        self._apply_webhook(row, normalized, payload, handler, provider_code)
        return row, True

    def _is_stale_sequence(
        self,
        row: FinanceWebhookEvent,
        normalized: NormalizedWebhookEvent,
        *,
        mark_stale: bool = True,
    ) -> bool:
        """Ignore an out-of-order event before any ledger side effect."""
        last_sequence = self.session.scalar(
            select(FinanceWebhookEvent.sequence)
            .where(
                FinanceWebhookEvent.provider_code == row.provider_code,
                FinanceWebhookEvent.payment_intent_id == normalized.payment_intent_id,
                FinanceWebhookEvent.status.in_({"processed", "ignored"}),
                FinanceWebhookEvent.sequence.is_not(None),
            )
            .order_by(FinanceWebhookEvent.sequence.desc())
            .limit(1)
        )
        if last_sequence is None or normalized.sequence > int(last_sequence):
            return False
        if not mark_stale:
            return True
        row.status = "ignored"
        row.error = "stale_sequence"
        row.processed_at = _now()
        self._audit_webhook(row, row.provider_code, normalized)
        return True

    def _record_webhook_failure(
        self,
        row: FinanceWebhookEvent,
        exc: BaseException,
        provider_code: str,
        *,
        normalized: NormalizedWebhookEvent | None = None,
        now: datetime | None = None,
    ) -> None:
        """Persist one bounded backoff step outside the application savepoint."""
        current = now or _now()
        row.status = "failed"
        row.error = type(exc).__name__
        # Provider/client error strings can echo headers or customer data. The
        # durable queue keeps a bounded, redacted diagnostic only.
        row.last_error = redact_text(str(exc))[:500]
        backoff = min(300 * (2 ** max(0, (row.attempts or 1) - 1)), 3600)
        row.next_attempt_at = current + timedelta(seconds=backoff)
        row.processed_at = current
        self._audit_webhook(row, provider_code, normalized)

    def _apply_webhook(
        self,
        row: FinanceWebhookEvent,
        normalized: NormalizedWebhookEvent | None,
        payload: Any,
        handler: Callable[[Any], str | None],
        provider_code: str,
        *,
        reraise: bool = True,
    ) -> bool:
        """Apply side effects atomically; persist failure outside the savepoint."""
        try:
            with self.session.begin_nested():
                result = handler(normalized if normalized is not None else payload)
                row.status = "processed" if result != "ignored" else "ignored"
                row.error = None
                row.last_error = None
                row.next_attempt_at = None
                row.processed_at = _now()
        except Exception as exc:
            # The savepoint rolled back every handler side effect, but the event
            # row inserted before it survives for an operator-driven retry.
            self._record_webhook_failure(
                row, exc, provider_code, normalized=normalized
            )
            if reraise:
                raise
            return False
        self._audit_webhook(row, provider_code, normalized)
        return True

    def _require_webhook_retry_owner(
        self, event: FinanceWebhookEvent, acting_user: User
    ) -> None:
        """Only a global admin or the active owner of this store may retry."""
        try:
            require_admin(acting_user)
            return
        except AuthorizationDenied:
            pass
        if event.payment_intent_id is None:
            raise AuthorizationError("Only scoped webhook events can be retried.")
        intent = self.session.get(FinancePaymentIntent, event.payment_intent_id)
        if intent is None:
            raise AuthorizationError("Only scoped webhook events can be retried.")
        order = self.session.get(Order, intent.order_id)
        if order is None:
            raise AuthorizationError("Only scoped webhook events can be retried.")
        owner_membership = self.session.scalar(
            select(StoreMembership.id)
            .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
            .where(
                StoreMembership.user_id == acting_user.id,
                StoreMembership.store_id == order.store_id,
                StoreMembership.status == "active",
                StoreRole.key == "owner",
                StoreRole.is_active.is_(True),
            )
        )
        if owner_membership is None:
            raise AuthorizationError("Only a store owner or global admin may retry.")

    def retry_webhook_event(
        self, event_id: uuid.UUID, *, acting_user: User
    ) -> FinanceWebhookEvent:
        """Re-verify and re-apply a failed webhook without replaying applied work."""
        statement = select(FinanceWebhookEvent).where(
            FinanceWebhookEvent.id == event_id
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update()
        row = self.session.scalar(statement)
        if row is None:
            raise NotFound("Webhook event not found.")
        self._retry_webhook_row(row, acting_user=acting_user)
        return row

    def _mark_superseded_webhook_retry(
        self, row: FinanceWebhookEvent, normalized: NormalizedWebhookEvent
    ) -> None:
        """Take a permanently stale failed row out of the retry queue."""
        row.status = "ignored"
        row.error = "stale_sequence"
        row.last_error = None
        row.next_attempt_at = None
        row.processed_at = _now()
        self._audit_webhook(row, row.provider_code, normalized)

    def _retry_webhook_row(
        self,
        row: FinanceWebhookEvent,
        *,
        acting_user: User,
        reraise: bool = True,
    ) -> bool:
        """Retry one locked event; owner errors propagate, failures back off."""
        self._require_webhook_retry_owner(row, acting_user)
        normalized: NormalizedWebhookEvent | None = None
        try:
            if row.status != "failed":
                raise Conflict("Only failed webhook events can be retried.")
            row.attempts = (row.attempts or 1) + 1
            row.next_attempt_at = None
            row.last_error = None
            if (
                not row.raw_body
                or not row.signature_header
                or not row.signature_verified
            ):
                raise Conflict(
                    "This webhook event has no retained signed body to retry."
                )

            adapter = get_adapter(row.provider_code)
            secret = adapter.resolve_secret()
            adapter.verify(
                raw_body=row.raw_body,
                signature_header=row.signature_header,
                secret=secret,
                now=row.received_at,
            )
            payload = json.loads(row.raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise WebhookError(400, "Webhook body is not valid JSON.")
            normalized = adapter.parse(
                payload,
                event_id=row.event_id,
                provider_code=row.provider_code,
                now=row.received_at,
            )

            intent = self.session.get(
                FinancePaymentIntent, normalized.payment_intent_id
            )
            if intent is None:
                raise NotFound("Payment intent not found.")
            if intent.method != "cod" and intent.provider_code != row.provider_code:
                raise AuthorizationError(
                    "Webhook provider is not bound to this payment intent."
                )
            if self._is_stale_sequence(row, normalized, mark_stale=False):
                self._mark_superseded_webhook_retry(row, normalized)
                raise Conflict("A later webhook event has already been applied.")

            if not self._apply_webhook(
                row,
                normalized,
                payload,
                self.webhook_handler(row.provider_code),
                row.provider_code,
                reraise=False,
            ):
                return False
            self.audit(
                "webhook.retry",
                "webhook",
                str(row.id),
                detail={
                    "provider": row.provider_code,
                    "status": row.status,
                    "attempts": row.attempts,
                },
            )
            return True
        except Exception as exc:
            if row.status == "failed":
                self._record_webhook_failure(
                    row, exc, row.provider_code, normalized=normalized
                )
            if reraise:
                raise
            return False

    def retry_due_webhook_events(
        self,
        *,
        acting_user: User,
        limit: int = 20,
        now: datetime | None = None,
    ) -> WebhookRetryBatchResult:
        """Operator-driven, bounded retry of due signed webhooks.

        There is no background worker. ``next_attempt_at IS NULL`` means
        immediately due, which is the legacy state of failed rows upgraded by
        ``i20261126whook``. PostgreSQL locks eligible rows with
        ``SKIP LOCKED`` so concurrent invocations cannot double-spend a retry.
        """
        if limit < 1 or limit > 100:
            raise ValueError("A retry batch must contain between 1 and 100 events.")
        current = _aware(now) if now is not None else _now()
        is_admin = True
        try:
            require_admin(acting_user)
        except AuthorizationDenied:
            is_admin = False

        due = (
            (FinanceWebhookEvent.status == "failed")
            & FinanceWebhookEvent.signature_verified.is_(True)
            & FinanceWebhookEvent.raw_body.is_not(None)
            & FinanceWebhookEvent.signature_header.is_not(None)
            & or_(
                FinanceWebhookEvent.next_attempt_at.is_(None),
                FinanceWebhookEvent.next_attempt_at <= current,
            )
        )
        statement = select(FinanceWebhookEvent).where(due)
        if not is_admin:
            owned_store_ids = (
                select(StoreMembership.store_id)
                .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
                .where(
                    StoreMembership.user_id == acting_user.id,
                    StoreMembership.status == "active",
                    StoreRole.key == "owner",
                    StoreRole.is_active.is_(True),
                )
            )
            if self.session.scalar(owned_store_ids.limit(1)) is None:
                raise AuthorizationError(
                    "Only a store owner or global admin may retry webhooks."
                )
            statement = (
                statement.join(
                    FinancePaymentIntent,
                    FinancePaymentIntent.id == FinanceWebhookEvent.payment_intent_id,
                )
                .join(Order, Order.id == FinancePaymentIntent.order_id)
                .where(Order.store_id.in_(owned_store_ids))
            )

        statement = (
            statement.order_by(
                FinanceWebhookEvent.next_attempt_at.asc().nullsfirst(),
                FinanceWebhookEvent.received_at.asc(),
                FinanceWebhookEvent.id.asc(),
            )
            .limit(limit)
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update(
                of=FinanceWebhookEvent, skip_locked=True
            )
        rows = list(self.session.scalars(statement))

        attempted: list[uuid.UUID] = []
        processed: list[uuid.UUID] = []
        failed: list[uuid.UUID] = []
        skipped: list[uuid.UUID] = []
        for row in rows:
            attempted.append(row.id)
            applied = self._retry_webhook_row(
                row, acting_user=acting_user, reraise=False
            )
            if applied:
                processed.append(row.id)
            elif row.status in {"processed", "ignored"}:
                skipped.append(row.id)
            else:
                failed.append(row.id)
        return WebhookRetryBatchResult(
            tuple(attempted), tuple(processed), tuple(failed), tuple(skipped)
        )

    def _audit_webhook(
        self,
        row: FinanceWebhookEvent,
        provider_code: str,
        normalized: NormalizedWebhookEvent | None,
    ) -> None:
        """Audit metadata only: never the event id, reference or raw payload."""
        self.audit(
            "webhook.processed",
            "webhook",
            f"intent:{str(normalized.payment_intent_id)[:8]}"
            if normalized
            else "webhook",
            detail={
                "provider": provider_code,
                "status": row.status,
                "sequence": normalized.sequence if normalized else None,
            },
        )

    def reconcile_payment(
        self, intent_id: uuid.UUID, provider_status: str, provider_reference: str
    ) -> FinancePaymentIntent:
        intent = self.session.get(FinancePaymentIntent, intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if provider_status in {"captured", "succeeded", "paid"}:
            return self.mark_payment_captured(intent.id, provider_reference)
        if provider_status in {"failed", "declined", "cancelled", "expired"}:
            if intent.status in {"captured", "refunded", "partially_refunded"}:
                return intent  # late reversal signal; never un-pay a capture
            return self.mark_payment_failed(intent.id, f"provider_{provider_status}")
        return intent

    # --------------------------------------------------------------- refunds
    def _refunded_total(
        self, intent_id: uuid.UUID, *, exclude_refund_id: uuid.UUID | None = None
    ) -> Decimal:
        """Sum every non-failed refund so pending refunds reserve capacity.

        Counting only settled refunds allowed several ``requested``/``approved``
        refunds to be stacked against one capture. Failed refunds are excluded so
        a failed attempt releases the capacity it reserved.
        """
        statement = select(FinanceRefund).where(
            FinanceRefund.payment_intent_id == intent_id,
            FinanceRefund.status.in_(
                {"requested", "approved", "processing", "succeeded"}
            ),
        )
        if exclude_refund_id is not None:
            statement = statement.where(FinanceRefund.id != exclude_refund_id)
        rows = self.session.scalars(statement)
        return sum((_money(row.amount) for row in rows), Decimal(0))

    def request_refund(
        self,
        *,
        payment_intent_id: uuid.UUID,
        amount: Decimal,
        reason: str,
        idempotency_key: str,
        commission_policy: str | None = None,
        requested_by: str | None = None,
    ) -> FinanceRefund:
        if commission_policy not in {"reverse", "keep"}:
            raise PolicyRequired("Refund commission policy must be reverse or keep.")
        def _same_request(row: FinanceRefund) -> bool:
            return (
                row.payment_intent_id == payment_intent_id
                and _money(row.amount) == _money(amount)
                and row.reason == reason
                and row.commission_policy == commission_policy
            )

        existing = self.session.scalar(
            select(FinanceRefund).where(
                FinanceRefund.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            if not _same_request(existing):
                raise Conflict(
                    "Idempotency key belongs to a different refund request."
                ) from None
            return existing
        intent = self.session.get(FinancePaymentIntent, payment_intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.status not in {"captured", "partially_refunded"}:
            raise InvalidState("Only captured payments can be refunded.")
        value = _money(amount)
        if value <= 0 or value + self._refunded_total(intent.id) > intent.amount:
            raise InvalidState("Refund exceeds the remaining refundable amount.")
        row = FinanceRefund(
            payment_intent_id=intent.id,
            order_id=intent.order_id,
            amount=value,
            currency=intent.currency,
            status="requested",
            reason=reason,
            commission_policy=commission_policy,
            requested_by=requested_by or self.actor,
            idempotency_key=idempotency_key,
        )
        # Two callers can retry the same key concurrently. The unique index is
        # the guard; a savepoint turns the loser's IntegrityError into either a
        # safe replay or an explicit conflict, never a second provider refund.
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError:
            replay = self.session.scalar(
                select(FinanceRefund).where(
                    FinanceRefund.idempotency_key == idempotency_key
                )
            )
            if replay is None or not _same_request(replay):
                raise Conflict(
                    "Idempotency key belongs to a different refund request."
                ) from None
            return replay
        self.audit("refund.requested", "refund", str(row.id), reason=reason)
        return row

    def approve_refund(self, refund_id: uuid.UUID) -> FinanceRefund:
        refund = self.session.get(FinanceRefund, refund_id)
        if refund is None:
            raise NotFound("Refund not found.")
        if refund.status != "requested":
            raise InvalidState("Only requested refunds can be approved.")
        self._transition_refund(refund, "approved", "operator approved the refund")
        refund.approved_by = self.actor
        refund.approved_at = _now()
        self.audit("refund.approved", "refund", str(refund.id))
        return refund

    def process_refund(
        self,
        refund_id: uuid.UUID,
        *,
        provider_reference: str | None = None,
        failure_code: str | None = None,
    ) -> FinanceRefund:
        """Record a pre-submission failure, or refuse an unverified success.

        This entry point predates provider-backed refunds. A caller-supplied
        ``provider_reference`` is *not* proof that PayTabs refunded anything, so
        it can no longer settle money. Settlement comes only from
        :meth:`submit_refund`, :meth:`reconcile_refund` or
        :meth:`resolve_ambiguous_refund`, all of which require a verified
        provider answer. ``failure_code`` is accepted only while the refund is
        still ``approved``: once submission has started, only the provider may
        declare a terminal failure.
        """
        refund = self.session.get(FinanceRefund, refund_id)
        if refund is None:
            raise NotFound("Refund not found.")
        if refund.status == "succeeded":
            return refund
        if failure_code:
            if refund.status == "processing":
                raise Conflict(
                    "A submitted refund cannot be failed locally; reconcile it "
                    "with the provider before recording an outcome."
                ) from None
            if refund.status != "approved":
                raise InvalidState("Refund must be approved before processing.")
            self._transition_refund(
                refund, "failed", f"operator failure: {failure_code}"
            )
            refund.failure_code = failure_code
            self.audit("refund.failed", "refund", str(refund.id), reason=failure_code)
            # Flush so a failed attempt immediately releases the capacity it
            # reserved, even on sessions configured with autoflush disabled.
            self.session.flush()
            return refund
        raise PolicyRequired(
            "A refund settles only from verified provider success. Use "
            "submit_refund() or reconcile_refund(); a caller-supplied provider "
            "reference is never accepted as proof of a refund."
        )

    def _lock_refund(self, refund_id: uuid.UUID) -> FinanceRefund:
        statement = select(FinanceRefund).where(FinanceRefund.id == refund_id)
        if _supports_row_lock(self.session):
            statement = statement.with_for_update()
        refund = self.session.scalar(statement)
        if refund is None:
            raise NotFound("Refund not found.")
        return refund

    def _refundable_intent(self, refund: FinanceRefund) -> FinancePaymentIntent:
        """Lock the original payment and prove it can be refunded at PayTabs."""
        statement = select(FinancePaymentIntent).where(
            FinancePaymentIntent.id == refund.payment_intent_id
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update()
        intent = self.session.scalar(statement)
        if intent is None:
            raise NotFound("Payment intent not found.")
        if intent.method != "online" or intent.provider_code != "paytabs":
            raise PolicyRequired(
                "Only payments collected by PayTabs can be refunded through the "
                "provider."
            )
        if intent.status not in {"captured", "partially_refunded"}:
            raise InvalidState("Only captured payments can be refunded.")
        if not intent.provider_reference:
            raise InvalidState(
                "The payment has no provider reference, so no refund can be "
                "submitted or verified."
            )
        return intent

    def _revert_unsubmitted_refund(self, refund_id: uuid.UUID) -> None:
        """Release a processing claim when no request could leave the process."""
        self.session.rollback()
        refund = self.session.get(FinanceRefund, refund_id)
        if refund is None:
            return
        if refund.status == "processing" and not refund.provider_reference:
            self._transition_refund(
                refund, "approved", "provider was not configured; no request sent"
            )
        self.session.commit()

    def _verify_provider_refund(
        self,
        refund: FinanceRefund,
        result: ProviderRefund,
        *,
        intent: FinancePaymentIntent,
    ) -> None:
        """Bind provider evidence to this exact local refund, or fail closed."""
        if not result.provider_reference:
            raise AuthorizationError("The provider returned no refund reference.")
        if result.provider_reference == intent.provider_reference:
            raise AuthorizationError(
                "The provider returned the original payment reference, not a refund."
            )
        if (
            result.original_reference
            and result.original_reference != intent.provider_reference
        ):
            raise AuthorizationError(
                "The provider refund belongs to a different payment."
            )
        # SOFRA sends cart_id = refund.id on every refund request. A response
        # without that binding cannot prove which local refund it belongs to.
        if not result.cart_id or result.cart_id != str(refund.id):
            raise AuthorizationError(
                "The provider refund does not identify this refund's cart."
            )
        if result.amount is not None and _money(result.amount) != _money(refund.amount):
            raise AuthorizationError("The provider refund amount does not match.")
        if result.currency and result.currency.upper() != refund.currency.upper():
            raise AuthorizationError("The provider refund currency does not match.")

    def _apply_provider_refund(
        self,
        refund: FinanceRefund,
        result: ProviderRefund,
        *,
        intent: FinancePaymentIntent,
    ) -> FinanceRefund:
        """Bind a provider answer to this refund, then settle or fail it.

        Binding is deliberately strict: a refund for another payment, another
        cart, another amount or another currency is refused. A pending answer
        leaves the refund in ``processing``; only a definitive provider success
        posts the refund journal.
        """
        self._verify_provider_refund(refund, result, intent=intent)
        if result.status == "succeeded":
            return self._settle_refund(refund)
        if result.status == "failed":
            self._transition_refund(
                refund, "failed", result.failure_code or "provider_refund_failed"
            )
            refund.failure_code = result.failure_code or "provider_refund_failed"
            self.audit(
                "refund.failed", "refund", str(refund.id), reason=refund.failure_code
            )
            return refund
        return refund  # pending: stays processing until verified

    def _settle_refund(self, refund: FinanceRefund) -> FinanceRefund:
        """Post the refund journal and commission reversal exactly once.

        Only reached from verified provider success. Idempotent for repeated
        callbacks and reconciliation: the status guard and the journal
        idempotency key both stop a second posting.
        """
        if refund.status == "succeeded":
            return refund
        intent = self.session.get(FinancePaymentIntent, refund.payment_intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        # Exclude this refund explicitly: once it is succeeded it would otherwise
        # count against itself and make a full refund look partial.
        refunded_before = self._refunded_total(
            refund.payment_intent_id, exclude_refund_id=refund.id
        )
        refund_journal = self.post_journal(
            reference=f"refund:{refund.id}",
            postings=[
                debit(
                    "liability.customer_advance", refund.amount, "refund to customer"
                ),
                credit("cash.psp", refund.amount, "processor refund"),
            ],
            idempotency_key=f"refund.settle:{refund.id}",
            source_type="refund",
            source_id=refund.id,
        )
        refund.journal_entry_id = refund_journal.id
        if refund.commission_policy == "reverse":
            commission = self.session.scalar(
                select(FinanceCommission).where(
                    FinanceCommission.order_id == refund.order_id
                )
            )
            if commission is not None and commission.journal_entry_id is not None:
                original = self.session.get(
                    FinanceJournalEntry, commission.journal_entry_id
                )
                if original is not None:
                    if commission.gross_amount <= 0:
                        raise InvalidState(
                            "Cannot reverse commission on a zero-value order."
                        )
                    ratio = refund.amount / commission.gross_amount
                    commission_part = quantize_money(
                        commission.commission_amount * ratio
                    )
                    # Rounding must never leave the reversal out of balance.
                    restaurant_part = quantize_money(refund.amount - commission_part)
                    reversal = self.reverse_journal(
                        original.id,
                        idempotency_key=f"refund.commission.reverse:{refund.id}",
                        reason=f"commission reversal for refund {refund.id}",
                        postings=[
                            credit("liability.customer_advance", refund.amount),
                            debit("revenue.commission", commission_part),
                            debit("liability.restaurant_payable", restaurant_part),
                        ],
                    )
                    if commission_part == commission.commission_amount:
                        commission.status = "reversed"
                    commission.reversal_journal_id = reversal.id
        self._transition_refund(refund, "succeeded", "verified provider success")
        settled_intent_status = (
            "refunded"
            if refund.amount + refunded_before == intent.amount
            else "partially_refunded"
        )
        # Record the real transition (captured or partially_refunded -> refunded).
        # Never fabricate a captured starting point for a partial refund.
        self._transition(
            intent, settled_intent_status, "refund settled from provider evidence"
        )
        order = self.session.get(Order, intent.order_id)
        if order is not None and intent.status == "refunded":
            order.payment_status = "refunded"
        self.audit("refund.succeeded", "refund", str(refund.id))
        return refund

    def submit_refund(self, refund_id: uuid.UUID) -> FinanceRefund:
        """Submit an approved refund to PayTabs and apply its answer.

        The ``processing`` state is committed *before* the external call, so a
        crash or timeout leaves a row that can never be submitted twice. An
        already-submitted refund is reconciled instead of resubmitted, and an
        unresolved submission without a provider reference fails closed.
        """
        refund = self._lock_refund(refund_id)
        if refund.status == "succeeded":
            return refund
        if refund.status == "failed":
            raise InvalidState(
                "A failed refund cannot be resubmitted; request a new refund."
            )
        if refund.provider_reference:
            # Never a second provider refund for the same local refund.
            return self.reconcile_refund(refund_id)
        if refund.status == "processing":
            raise Conflict(
                "A previous refund submission has no provider reference yet; its "
                "outcome must be resolved with PayTabs before retrying."
            )
        if refund.status != "approved":
            raise InvalidState("Refund must be approved before processing.")
        intent = self._refundable_intent(refund)
        refunded_before = self._refunded_total(
            refund.payment_intent_id, exclude_refund_id=refund.id
        )
        if refund.amount + refunded_before > intent.amount:
            raise InvalidState("Refund exceeds the remaining refundable amount.")
        refund_id_value = refund.id
        original_reference = intent.provider_reference
        amount = _money(refund.amount)
        currency = refund.currency
        reason = refund.reason
        self._transition_refund(
            refund, "processing", "provider refund request is durable"
        )
        self.session.commit()
        try:
            result = get_payment_provider().refund_intent(
                provider_reference=original_reference,
                amount=amount,
                currency=currency,
                reason=reason,
                cart_id=str(refund_id_value),
            )
        except PaymentProviderNotConfigured:
            # Nothing left the process, so the refund may be retried safely.
            self._revert_unsubmitted_refund(refund_id_value)
            raise
        except Exception as exc:
            # Ambiguous: the provider may have accepted the refund. Keep the
            # durable processing claim and never resubmit automatically. Only
            # the error class is recorded; provider text can echo secrets.
            self.audit(
                "refund.submission_ambiguous",
                "refund",
                str(refund_id_value),
                reason=type(exc).__name__,
            )
            self.session.commit()
            raise PaymentProviderError(
                "The PayTabs refund outcome is unknown; reconcile it before retrying."
            ) from exc
        refund = self._lock_refund(refund_id_value)
        refund.provider_reference = result.provider_reference
        self.audit(
            "refund.submitted",
            "refund",
            str(refund.id),
            detail={"provider": "paytabs", "provider_status": result.status},
        )
        # Persist the provider reference before binding/status checks: if the
        # answer turns out to belong to another payment or amount, the local row
        # must still remember that a provider refund exists (never resubmit).
        self.session.commit()
        refund = self._lock_refund(refund_id_value)
        intent = self.session.get(FinancePaymentIntent, refund.payment_intent_id)
        assert intent is not None
        settled = self._apply_provider_refund(refund, result, intent=intent)
        self.session.flush()
        return settled

    def reconcile_refund(self, refund_id: uuid.UUID) -> FinanceRefund:
        """Query PayTabs for one submitted refund and apply its verdict."""
        refund = self._lock_refund(refund_id)
        if refund.status in {"succeeded", "failed"}:
            return refund
        if refund.status != "processing":
            raise InvalidState("Only a submitted refund can be reconciled.")
        reference = refund.provider_reference
        if not reference:
            raise InvalidState(
                "The refund has no provider reference, so its submission outcome "
                "cannot be queried. Find the PayTabs transaction using the refund "
                "id as cart_id, then use the admin resolution endpoint."
            )
        intent = self.session.get(FinancePaymentIntent, refund.payment_intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        try:
            result = get_payment_provider().get_refund(reference)
        except PaymentProviderNotConfigured:
            raise
        except Exception as exc:
            raise PaymentProviderError("Refund verification failed.") from exc
        settled = self._apply_provider_refund(refund, result, intent=intent)
        self.audit(
            "refund.reconciled",
            "refund",
            str(refund.id),
            detail={"provider_status": result.status},
        )
        self.session.flush()
        return settled

    def resolve_ambiguous_refund(
        self, refund_id: uuid.UUID, *, provider_reference: str
    ) -> FinanceRefund:
        """Resolve a reference-less submission from verified provider evidence.

        The operator supplies only a PayTabs transaction reference to *query*.
        The reference is not trusted as evidence: PayTabs must return a refund
        whose cart, original payment, amount and currency bind to this local
        refund, and a definitive status is required before any journal is posted.
        """
        reference = provider_reference.strip()
        if not reference:
            raise InvalidState("A provider reference is required to resolve a refund.")
        refund = self._lock_refund(refund_id)
        if refund.status in {"succeeded", "failed"}:
            return refund
        if refund.status != "processing":
            raise InvalidState("Only a submitted refund can be resolved.")
        if refund.provider_reference:
            # The normal reconcile path already has a trustworthy query key.
            return self.reconcile_refund(refund_id)
        intent = self.session.get(FinancePaymentIntent, refund.payment_intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        try:
            result = get_payment_provider().get_refund(reference)
        except PaymentProviderNotConfigured:
            raise
        except Exception as exc:
            raise PaymentProviderError("Refund verification failed.") from exc
        # Validate before storing the operator-supplied key: a wrong reference
        # must not poison the row and prevent the operator from trying again.
        self._verify_provider_refund(refund, result, intent=intent)
        refund.provider_reference = reference
        self.audit(
            "refund.resolved",
            "refund",
            str(refund.id),
            detail={"provider_status": result.status},
        )
        settled = self._apply_provider_refund(refund, result, intent=intent)
        self.session.flush()
        return settled

    def reconcile_provider_pending_refunds(
        self, *, limit: int = 20
    ) -> PaymentMaintenanceResult:
        """Bounded, operator-driven sweep of submitted refunds awaiting PayTabs."""
        if limit < 1 or limit > 100:
            raise ValueError("A refund maintenance batch must contain 1-100 rows.")
        statement = (
            select(FinanceRefund)
            .join(
                FinancePaymentIntent,
                FinancePaymentIntent.id == FinanceRefund.payment_intent_id,
            )
            .where(
                FinanceRefund.status == "processing",
                FinanceRefund.provider_reference.is_not(None),
                FinanceRefund.provider_reference != "",
                FinancePaymentIntent.provider_code == "paytabs",
            )
            .order_by(FinanceRefund.created_at.asc(), FinanceRefund.id.asc())
            .limit(limit)
        )
        if _supports_row_lock(self.session):
            statement = statement.with_for_update(of=FinanceRefund, skip_locked=True)
        rows = list(self.session.scalars(statement))
        attempted: list[uuid.UUID] = []
        changed: list[uuid.UUID] = []
        skipped: list[uuid.UUID] = []
        failed: list[uuid.UUID] = []
        for row in rows:
            attempted.append(row.id)
            before = row.status
            try:
                after = self.reconcile_refund(row.id)
            except (
                AuthorizationError,
                InvalidState,
                PaymentProviderError,
                PaymentProviderNotConfigured,
            ) as exc:
                failed.append(row.id)
                self.audit(
                    "refund.reconciliation_failed",
                    "refund",
                    str(row.id),
                    reason=type(exc).__name__,
                )
                continue
            if after.status != before:
                changed.append(row.id)
            else:
                skipped.append(row.id)
        return PaymentMaintenanceResult(
            tuple(attempted), tuple(changed), tuple(skipped), tuple(failed)
        )

    def record_chargeback(
        self,
        *,
        payment_intent_id: uuid.UUID,
        provider_case_id: str,
        amount: Decimal,
        reason: str,
    ) -> FinanceChargeback:
        if self.session.scalar(
            select(FinanceChargeback).where(
                FinanceChargeback.provider_case_id == provider_case_id
            )
        ):
            raise Conflict("Chargeback case already recorded.")
        intent = self.session.get(FinancePaymentIntent, payment_intent_id)
        if intent is None:
            raise NotFound("Payment intent not found.")
        row = FinanceChargeback(
            payment_intent_id=intent.id,
            provider_case_id=provider_case_id,
            amount=_money(amount),
            currency=intent.currency,
            reason=reason,
        )
        self.session.add(row)
        self.session.flush()
        self.post_journal(
            reference=f"chargeback:{row.id}",
            postings=[
                debit("expense.gateway_fees", row.amount, "chargeback loss"),
                credit("cash.psp", row.amount, "processor debit"),
            ],
            idempotency_key=f"chargeback:{provider_case_id}",
            source_type="chargeback",
            source_id=row.id,
        )
        row.journal_entry_id = self._journal_by_key(f"chargeback:{provider_case_id}").id
        self.audit("chargeback.recorded", "chargeback", str(row.id))
        return row

    def _journal_by_key(self, key: str) -> FinanceJournalEntry:
        row = self.session.scalar(
            select(FinanceJournalEntry).where(
                FinanceJournalEntry.idempotency_key == key
            )
        )
        if row is None:
            raise NotFound("Journal entry not found.")
        return row

    # --------------------------------------------------- commissions / store
    def create_commission_rule(
        self,
        *,
        basis: str,
        rate: Decimal,
        note: str,
        store_id: uuid.UUID | None = None,
        branch_id: uuid.UUID | None = None,
        effective_from: datetime | None = None,
        effective_to: datetime | None = None,
    ) -> FinanceCommissionRule:
        policy = CommissionPolicy(basis=basis, rate=rate, note=note)
        if not note.strip():
            raise PolicyRequired("A commission rule requires an explicit note.")
        row = FinanceCommissionRule(
            store_id=store_id,
            branch_id=branch_id,
            basis=policy.basis,
            rate=policy.rate,
            note=note,
            effective_from=_aware(effective_from or _now()),
            effective_to=_aware(effective_to) if effective_to else None,
            created_by=self.actor,
        )
        self.session.add(row)
        self.session.flush()
        self.audit("commission.rule_created", "commission_rule", str(row.id))
        return row

    def _matching_rule(
        self, store_id: uuid.UUID, branch_id: uuid.UUID, moment: datetime
    ) -> FinanceCommissionRule:
        candidates = list(
            self.session.scalars(
                select(FinanceCommissionRule).where(
                    FinanceCommissionRule.is_active.is_(True),
                    FinanceCommissionRule.effective_from <= moment,
                )
            )
        )
        matching = [
            rule
            for rule in candidates
            if (rule.store_id is None or rule.store_id == store_id)
            and (rule.branch_id is None or rule.branch_id == branch_id)
            and (rule.effective_to is None or rule.effective_to > moment)
        ]
        if not matching:
            raise PolicyRequired(
                "No active commission rule applies; an authorized admin must "
                "define a rate before commission can be accrued."
            )
        # Most specific rule wins: branch, then store, then global.
        matching.sort(
            key=lambda r: (
                r.branch_id is not None,
                r.store_id is not None,
                r.effective_from,
            ),
            reverse=True,
        )
        return matching[0]

    def accrue_commission(
        self,
        order_id: uuid.UUID,
        *,
        gross_amount: Decimal | None = None,
        occurred_at: datetime | None = None,
        rule_id: uuid.UUID | None = None,
    ) -> FinanceCommission:
        existing = self.session.scalar(
            select(FinanceCommission).where(FinanceCommission.order_id == order_id)
        )
        if existing is not None:
            return existing  # one accrual per order: commission cannot double count
        order = self.session.get(Order, order_id)
        if order is None:
            raise NotFound("Order not found.")
        moment = _aware(occurred_at or _now())
        rule = (
            self.session.get(FinanceCommissionRule, rule_id)
            if rule_id is not None
            else self._matching_rule(order.store_id, order.branch_id, moment)
        )
        if rule is None or not rule.is_active:
            raise PolicyRequired("Commission rule is missing or inactive.")
        # Honour the rule's validated basis. ``item_subtotal`` excludes delivery
        # and uses the audited sum of order item line totals (Order.subtotal);
        # ``order_total`` keeps the historical behaviour. Never silently bill a
        # different base than the caller approved.
        if rule.basis == "item_subtotal":
            gross = (
                _money(gross_amount)
                if gross_amount is not None
                else quantize_money(order.subtotal, order.currency)
            )
        elif rule.basis == "order_total":
            gross = (
                _money(gross_amount)
                if gross_amount is not None
                else quantize_money(order.total, order.currency)
            )
        else:
            raise PolicyRequired("Commission rule has an unsupported basis.")
        commission = quantize_money(gross * rule.rate, order.currency)
        net = quantize_money(gross - commission, order.currency)
        row = FinanceCommission(
            order_id=order.id,
            rule_id=rule.id,
            store_id=order.store_id,
            branch_id=order.branch_id,
            gross_amount=gross,
            commission_amount=commission,
            restaurant_net=net,
            currency=order.currency,
        )
        self.session.add(row)
        self.session.flush()
        journal = self.post_journal(
            reference=f"commission:{row.id}",
            postings=[
                debit("liability.customer_advance", gross, "order gross"),
                credit("revenue.commission", commission, "KORSERA commission"),
                credit("liability.restaurant_payable", net, "restaurant net"),
            ],
            idempotency_key=f"commission.accrue:{order.id}",
            source_type="commission",
            source_id=row.id,
            occurred_at=moment,
        )
        row.journal_entry_id = journal.id
        self.audit("commission.accrued", "commission", str(row.id))
        return row

    def create_settlement(
        self,
        *,
        store_id: uuid.UUID,
        starts_at: datetime,
        ends_at: datetime,
        idempotency_key: str,
    ) -> FinanceSettlement:
        existing = self.session.scalar(
            select(FinanceSettlement).where(
                FinanceSettlement.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            return existing
        start, end = _aware(starts_at), _aware(ends_at)
        if start >= end:
            raise PolicyRequired("Settlement end must be after start.")
        orders = list(
            self.session.scalars(
                select(Order).where(
                    Order.store_id == store_id,
                    Order.created_at >= start,
                    Order.created_at < end,
                )
            )
        )
        order_ids = [order.id for order in orders]
        commissions = (
            list(
                self.session.scalars(
                    select(FinanceCommission).where(
                        FinanceCommission.store_id == store_id,
                        FinanceCommission.order_id.in_(order_ids),
                        FinanceCommission.status == "accrued",
                    )
                )
            )
            if order_ids
            else []
        )
        refunds = (
            list(
                self.session.scalars(
                    select(FinanceRefund).where(
                        FinanceRefund.order_id.in_(order_ids),
                        FinanceRefund.status == "succeeded",
                    )
                )
            )
            if order_ids
            else []
        )
        discounts = (
            list(
                self.session.scalars(
                    select(FinanceDiscountAllocation).where(
                        FinanceDiscountAllocation.order_id.in_(order_ids),
                        FinanceDiscountAllocation.borne_by == "restaurant",
                    )
                )
            )
            if order_ids
            else []
        )
        total_sales = sum(
            (
                quantize_money(order.total)
                for order in orders
                if order.payment_status in {"paid", "refunded"}
            ),
            Decimal(0),
        )
        total_commission = sum((c.commission_amount for c in commissions), Decimal(0))
        total_refunds = sum((r.amount for r in refunds), Decimal(0))
        total_discounts = sum((d.amount for d in discounts), Decimal(0))
        net = quantize_money(
            total_sales - total_commission - total_refunds - total_discounts
        )
        if net < 0:
            raise InvalidState(
                "Settlement net due is negative; manual review required."
            )
        row = FinanceSettlement(
            store_id=store_id,
            starts_at=start,
            ends_at=end,
            total_sales=total_sales,
            total_commission=total_commission,
            total_refunds=total_refunds,
            total_discounts_restaurant=total_discounts,
            net_due=net,
            idempotency_key=idempotency_key,
        )
        self.session.add(row)
        self.session.flush()
        # Sale lines must describe exactly the orders included in total_sales;
        # otherwise the header and its detail rows disagree whenever an unpaid
        # or failed order exists in the window.
        for order in orders:
            if order.payment_status not in {"paid", "refunded"}:
                continue
            self.session.add(
                FinanceSettlementLine(
                    settlement_id=row.id,
                    order_id=order.id,
                    kind="sale",
                    amount=quantize_money(order.total),
                    memo="order gross",
                )
            )
        for commission in commissions:
            self.session.add(
                FinanceSettlementLine(
                    settlement_id=row.id,
                    order_id=commission.order_id,
                    source_id=str(commission.id),
                    kind="commission",
                    amount=commission.commission_amount,
                    memo="KORSERA commission",
                )
            )
        for refund in refunds:
            self.session.add(
                FinanceSettlementLine(
                    settlement_id=row.id,
                    order_id=refund.order_id,
                    source_id=str(refund.id),
                    kind="refund",
                    amount=refund.amount,
                    memo="customer refund",
                )
            )
        for discount in discounts:
            self.session.add(
                FinanceSettlementLine(
                    settlement_id=row.id,
                    order_id=discount.order_id,
                    source_id=discount.id,
                    kind="discount_restaurant",
                    amount=discount.amount,
                    memo=f"discount borne by restaurant ({discount.source_type})",
                )
            )
        self.audit("settlement.created", "settlement", str(row.id))
        return row

    def approve_settlement(self, settlement_id: uuid.UUID) -> FinanceSettlement:
        row = self.session.get(FinanceSettlement, settlement_id)
        if row is None:
            raise NotFound("Settlement not found.")
        if row.status != "draft":
            raise InvalidState("Only draft settlements can be approved.")
        row.status = "approved"
        row.approved_by = self.actor
        row.approved_at = _now()
        self.audit("settlement.approved", "settlement", str(row.id))
        return row

    def pay_settlement(
        self, settlement_id: uuid.UUID, payout_reference: str
    ) -> FinanceSettlement:
        row = self.session.get(FinanceSettlement, settlement_id)
        if row is None:
            raise NotFound("Settlement not found.")
        if row.status == "paid":
            return row
        if row.status != "approved":
            raise InvalidState("Settlement must be approved before payout.")
        journal = self.post_journal(
            reference=f"settlement:{row.id}",
            postings=[
                debit("liability.restaurant_payable", row.net_due, "settlement payout"),
                credit("cash.korsera", row.net_due, "bank transfer"),
            ],
            idempotency_key=f"settlement.payout:{row.id}",
            source_type="settlement",
            source_id=row.id,
        )
        row.journal_entry_id = journal.id
        row.status = "paid"
        row.paid_at = _now()
        row.payout_reference = payout_reference
        self.audit("settlement.paid", "settlement", str(row.id))
        return row

    def fail_settlement(
        self, settlement_id: uuid.UUID, failure_reason: str
    ) -> FinanceSettlement:
        row = self.session.get(FinanceSettlement, settlement_id)
        if row is None:
            raise NotFound("Settlement not found.")
        if row.status != "approved":
            raise InvalidState("Only approved settlements can fail payout.")
        row.status = "failed"
        row.failure_reason = failure_reason
        self.audit(
            "settlement.failed", "settlement", str(row.id), reason=failure_reason
        )
        return row

    # ------------------------------------------------------------------- COD
    def record_cod_collection(
        self,
        *,
        order_id: uuid.UUID,
        courier_id: uuid.UUID,
        collected_amount: Decimal,
        collected_at: datetime,
    ) -> FinanceCodCollection:
        existing = self.session.scalar(
            select(FinanceCodCollection).where(
                FinanceCodCollection.order_id == order_id
            )
        )
        if existing is not None:
            return existing
        order = self.session.get(Order, order_id)
        if order is None:
            raise NotFound("Order not found.")
        expected = quantize_money(order.total, order.currency)
        value = _money(collected_amount)
        moment = _aware(collected_at)
        row = FinanceCodCollection(
            order_id=order.id,
            courier_id=courier_id,
            expected_amount=expected,
            collected_amount=value,
            collected_at=moment,
        )
        self.session.add(row)
        self.session.flush()
        journal = self.post_journal(
            reference=f"cod:{row.id}",
            postings=[
                debit("cash.courier", value, "cash collected by courier"),
                credit("liability.customer_advance", value, "customer COD advance"),
            ],
            idempotency_key=f"cod.collect:{order.id}",
            source_type="cod_collection",
            source_id=row.id,
            occurred_at=moment,
        )
        row.journal_entry_id = journal.id
        intent = self.session.scalar(
            select(FinancePaymentIntent).where(
                FinancePaymentIntent.order_id == order.id,
                FinancePaymentIntent.method == "cod",
            )
        )
        if intent is None:
            intent = self.create_payment_intent(
                order_id=order.id,
                idempotency_key=f"cod.intent:{order.id}",
                method="cod",
                amount=expected,
            )
        if intent.status != "captured":
            intent.provider_reference = f"cod:{row.id}"
            self._transition(intent, "captured", "COD collected")
            order.payment_status = "paid"
        self.audit("cod.collected", "cod_collection", str(row.id))
        return row

    def _validate_cod_snapshot(self, row: FinanceCodReconciliation) -> str:
        """Re-derive the reconciliation from persisted sources at decision time.

        The approval decision must never rely only on values captured at
        creation. If a collection, handover, amount, date or policy changed, the
        stored fingerprint no longer matches and the decision fails closed.
        """
        policy = validate_cod_variance_policy(row.variance_policy)
        try:
            collection_ids = [
                uuid.UUID(str(value)) for value in row.collection_ids_json
            ]
            handover_ids = [uuid.UUID(str(value)) for value in row.handover_ids_json]
        except (AttributeError, TypeError, ValueError) as exc:
            raise InvalidState("COD reconciliation source ids are invalid.") from exc
        if not collection_ids or not handover_ids:
            raise InvalidState("COD reconciliation has no source records.")

        collections = list(
            self.session.scalars(
                select(FinanceCodCollection).where(
                    FinanceCodCollection.id.in_(collection_ids)
                )
            )
        )
        handovers = list(
            self.session.scalars(
                select(FinanceCashHandover).where(
                    FinanceCashHandover.id.in_(handover_ids)
                )
            )
        )
        if len(collections) != len(collection_ids) or len(handovers) != len(
            handover_ids
        ):
            raise InvalidState("A COD source record changed after reconciliation.")

        window_collections = list(
            self.session.scalars(
                select(FinanceCodCollection).where(
                    FinanceCodCollection.courier_id == row.courier_id,
                    FinanceCodCollection.collected_at >= row.starts_at,
                    FinanceCodCollection.collected_at < row.ends_at,
                )
            )
        )
        window_handovers = list(
            self.session.scalars(
                select(FinanceCashHandover).where(
                    FinanceCashHandover.courier_id == row.courier_id,
                    FinanceCashHandover.handed_at >= row.starts_at,
                    FinanceCashHandover.handed_at < row.ends_at,
                )
            )
        )
        if {item.id for item in window_collections} != set(collection_ids):
            raise InvalidState("COD collections changed after reconciliation.")
        if {item.id for item in window_handovers} != set(handover_ids):
            raise InvalidState("COD handovers changed after reconciliation.")

        collected = sum((c.collected_amount for c in collections), Decimal(0))
        handed = sum((h.handed_amount for h in handovers), Decimal(0))
        expected = sum((h.expected_amount for h in handovers), Decimal(0))
        shortage = max(Decimal(0), quantize_money(expected - handed))
        overage = max(Decimal(0), quantize_money(handed - expected))
        source_values = {
            "expected_amount": expected,
            "collected_amount": collected,
            "handed_amount": handed,
            "shortage": shortage,
            "overage": overage,
        }
        for field, value in source_values.items():
            if _money_text(value) != _money_text(getattr(row, field)):
                raise InvalidState(
                    f"COD {field} changed after reconciliation creation."
                )

        # A reconciliation is balanced only when every collected amount is
        # covered by a handover. Otherwise approval postings debit handed+shortage
        # against collected+overage and cannot represent the real cash movement.
        if expected != collected:
            raise InvalidState(
                "COD handovers do not cover every collected amount; "
                "expected must equal collected."
            )

        fingerprint = self._cod_fingerprint(
            courier_id=row.courier_id,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            variance_policy=policy,
            expected_amount=expected,
            collected_amount=collected,
            handed_amount=handed,
            shortage=shortage,
            overage=overage,
            collection_ids=[str(value) for value in collection_ids],
            handover_ids=[str(value) for value in handover_ids],
        )
        if not hmac.compare_digest(fingerprint, str(row.source_fingerprint)):
            raise InvalidState("COD reconciliation policy or source data changed.")
        return policy

    def _locked_cod_reconciliation(
        self, reconciliation_id: uuid.UUID
    ) -> FinanceCodReconciliation:
        row = self.session.scalar(
            select(FinanceCodReconciliation)
            .where(FinanceCodReconciliation.id == reconciliation_id)
            .with_for_update()
        )
        if row is None:
            raise NotFound("COD reconciliation not found.")
        return row

    def _require_cod_actor(self, actor: str | None) -> str:
        if not actor or actor == "system":
            raise AuthorizationError(
                "COD decisions require an authenticated admin actor."
            )
        return actor

    def record_handover(
        self,
        *,
        courier_id: uuid.UUID,
        collection_ids: Iterable[uuid.UUID],
        handed_amount: Decimal,
        handed_at: datetime,
        idempotency_key: str,
    ) -> FinanceCashHandover:
        existing = self._idempotent_row(FinanceCashHandover, idempotency_key)
        if existing is not None:
            return existing
        ids = [uuid.UUID(str(value)) for value in collection_ids]
        if not ids:
            raise PolicyRequired("At least one COD collection is required.")
        if len(ids) != len(set(ids)):
            raise PolicyRequired("Duplicate COD collection ids are not allowed.")
        # Lock the collection rows so two concurrent handovers with different
        # idempotency keys cannot both claim the same cash.
        collections = list(
            self.session.scalars(
                select(FinanceCodCollection)
                .where(FinanceCodCollection.id.in_(ids))
                .with_for_update()
            )
        )
        if len(collections) != len(ids):
            raise NotFound("One or more COD collections were not found.")
        if any(item.courier_id != courier_id for item in collections):
            raise AuthorizationError("Collection belongs to a different courier.")
        requested_ids = set(ids)
        for handover in self.session.scalars(
            select(FinanceCashHandover).where(
                FinanceCashHandover.courier_id == courier_id
            )
        ):
            prior_ids = {
                uuid.UUID(str(value)) for value in (handover.collection_ids_json or [])
            }
            if requested_ids & prior_ids:
                raise Conflict("A COD collection was already assigned to a handover.")
        expected = sum((item.collected_amount for item in collections), Decimal(0))
        row = FinanceCashHandover(
            courier_id=courier_id,
            collection_ids_json=[str(value) for value in ids],
            expected_amount=expected,
            handed_amount=_money(handed_amount),
            handed_at=_aware(handed_at),
            idempotency_key=idempotency_key,
        )
        self.session.add(row)
        row = self._flush_idempotent(row, FinanceCashHandover, idempotency_key)
        self.audit("cod.handover_recorded", "cash_handover", str(row.id))
        return row

    def reconcile_cod(
        self,
        *,
        courier_id: uuid.UUID,
        starts_at: datetime,
        ends_at: datetime,
        variance_policy: str | None = None,
        notes: str | None = None,
        idempotency_key: str,
    ) -> FinanceCodReconciliation:
        policy = validate_cod_variance_policy(variance_policy)
        existing = self._idempotent_row(FinanceCodReconciliation, idempotency_key)
        if existing is not None:
            return existing
        start, end = _aware(starts_at), _aware(ends_at)
        if start >= end:
            raise InvalidState("COD reconciliation end must be after start.")
        overlap = self.session.scalar(
            select(FinanceCodReconciliation).where(
                FinanceCodReconciliation.courier_id == courier_id,
                FinanceCodReconciliation.status != "cancelled",
                FinanceCodReconciliation.starts_at < end,
                FinanceCodReconciliation.ends_at > start,
            )
        )
        if overlap is not None:
            raise Conflict("An overlapping COD reconciliation already exists.")
        collections = list(
            self.session.scalars(
                select(FinanceCodCollection)
                .where(
                    FinanceCodCollection.courier_id == courier_id,
                    FinanceCodCollection.collected_at >= start,
                    FinanceCodCollection.collected_at < end,
                )
                .order_by(FinanceCodCollection.collected_at, FinanceCodCollection.id)
            )
        )
        handovers = list(
            self.session.scalars(
                select(FinanceCashHandover)
                .where(
                    FinanceCashHandover.courier_id == courier_id,
                    FinanceCashHandover.handed_at >= start,
                    FinanceCashHandover.handed_at < end,
                )
                .order_by(FinanceCashHandover.handed_at, FinanceCashHandover.id)
            )
        )
        if not collections or not handovers:
            raise InvalidState(
                "COD reconciliation requires at least one collection and one handover."
            )
        collected = sum((c.collected_amount for c in collections), Decimal(0))
        handed = sum((h.handed_amount for h in handovers), Decimal(0))
        expected = sum((h.expected_amount for h in handovers), Decimal(0))
        shortage = max(Decimal(0), quantize_money(expected - handed))
        overage = max(Decimal(0), quantize_money(handed - expected))
        collection_ids = [str(value.id) for value in collections]
        handover_ids = [str(value.id) for value in handovers]
        fingerprint = self._cod_fingerprint(
            courier_id=courier_id,
            starts_at=start,
            ends_at=end,
            variance_policy=policy,
            expected_amount=expected,
            collected_amount=collected,
            handed_amount=handed,
            shortage=shortage,
            overage=overage,
            collection_ids=collection_ids,
            handover_ids=handover_ids,
        )
        row = FinanceCodReconciliation(
            courier_id=courier_id,
            starts_at=start,
            ends_at=end,
            expected_amount=expected,
            collected_amount=collected,
            handed_amount=handed,
            shortage=shortage,
            overage=overage,
            variance_policy=policy,
            notes=notes,
            status="pending",
            idempotency_key=idempotency_key,
            collection_ids_json=collection_ids,
            handover_ids_json=handover_ids,
            source_fingerprint=fingerprint,
            created_by=self.actor,
        )
        self.session.add(row)
        row = self._flush_idempotent(row, FinanceCodReconciliation, idempotency_key)
        self.audit(
            "cod.reconciliation_created",
            "cod_reconciliation",
            str(row.id),
            detail={"variance_policy": policy},
        )
        return row

    def approve_cod_reconciliation(
        self, reconciliation_id: uuid.UUID, *, actor: str | None = None
    ) -> FinanceCodReconciliation:
        approver = self._require_cod_actor(actor or self.actor)
        row = self._locked_cod_reconciliation(reconciliation_id)
        if row.status == "approved":
            return row
        if row.status != "pending":
            raise InvalidState("Reconciliation is not pending.")
        if row.created_by and row.created_by == approver:
            raise AuthorizationError(
                "COD reconciliation maker cannot also be the approver."
            )
        policy = self._validate_cod_snapshot(row)
        variance_posted = policy == "post_on_approval"
        if variance_posted:
            postings = [
                debit("cash.korsera", row.handed_amount, "cash received from courier"),
            ]
            if row.shortage:
                postings.append(
                    debit("expense.cod_shortage", row.shortage, "unexplained shortage")
                )
            postings.append(
                credit("cash.courier", row.collected_amount, "courier custody")
            )
            if row.overage:
                postings.append(
                    credit("revenue.cod_variance", row.overage, "cash overage")
                )
            try:
                journal = self.post_journal(
                    reference=f"cod.reconciliation:{row.id}",
                    postings=postings,
                    idempotency_key=f"cod.reconcile:{row.id}",
                    source_type="cod_reconciliation",
                    source_id=row.id,
                    metadata={"variance_policy": policy},
                )
            except IntegrityError:
                self.session.rollback()
                replay = self.session.get(FinanceCodReconciliation, reconciliation_id)
                if replay is not None and replay.status == "approved":
                    return replay
                raise Conflict("Concurrent COD approval changed the reconciliation.")
            row.journal_entry_id = journal.id
        row.status = "approved"
        row.approved_by = approver
        row.reviewed_by = approver
        row.reviewed_at = _now()
        self.audit(
            "cod.reconciliation_approved",
            "cod_reconciliation",
            str(row.id),
            detail={
                "shortage": str(row.shortage),
                "overage": str(row.overage),
                "variance_policy": policy,
                "variance_posted": str(variance_posted).lower(),
            },
        )
        return row

    def _decide_cod_reconciliation(
        self,
        reconciliation_id: uuid.UUID,
        *,
        status: str,
        reason: str,
        actor: str | None = None,
    ) -> FinanceCodReconciliation:
        reviewer = self._require_cod_actor(actor or self.actor)
        row = self._locked_cod_reconciliation(reconciliation_id)
        if row.status != "pending":
            raise InvalidState("Reconciliation is not pending.")
        # Reject/cancel never posts a journal; still verify the source snapshot so
        # a decision cannot be recorded against changed data.
        self._validate_cod_snapshot(row)
        row.status = status
        row.rejection_reason = reason
        row.reviewed_by = reviewer
        row.reviewed_at = _now()
        self.audit(
            f"cod.reconciliation_{status}",
            "cod_reconciliation",
            str(row.id),
            detail={"reason": reason},
        )
        return row

    def reject_cod_reconciliation(
        self,
        reconciliation_id: uuid.UUID,
        *,
        reason: str,
        actor: str | None = None,
    ) -> FinanceCodReconciliation:
        return self._decide_cod_reconciliation(
            reconciliation_id, status="rejected", reason=reason, actor=actor
        )

    def cancel_cod_reconciliation(
        self,
        reconciliation_id: uuid.UUID,
        *,
        reason: str,
        actor: str | None = None,
    ) -> FinanceCodReconciliation:
        return self._decide_cod_reconciliation(
            reconciliation_id, status="cancelled", reason=reason, actor=actor
        )

    # ------------------------------------------------------ courier earnings
    def record_courier_earning(
        self,
        *,
        courier_id: uuid.UUID,
        delivery_ref: str,
        fee_total: Decimal,
        split: CourierSplit,
        order_id: uuid.UUID | None = None,
        occurred_at: datetime | None = None,
    ) -> FinanceCourierEarning:
        existing = self.session.scalar(
            select(FinanceCourierEarning).where(
                FinanceCourierEarning.delivery_ref == delivery_ref
            )
        )
        if existing is not None:
            return existing
        fee = _money(fee_total)
        payout = quantize_money(
            split.courier_share + split.incentive - split.deduction, split.currency
        )
        if payout < 0:
            raise PolicyRequired("Courier payout cannot be negative.")
        platform = quantize_money(fee - split.courier_share + split.deduction)
        row = FinanceCourierEarning(
            courier_id=courier_id,
            order_id=order_id,
            delivery_ref=delivery_ref,
            fee_total=fee,
            courier_share=split.courier_share,
            platform_share=platform,
            incentive=split.incentive,
            deduction=split.deduction,
        )
        self.session.add(row)
        self.session.flush()
        journal = self.post_journal(
            reference=f"courier.earning:{row.id}",
            postings=[
                debit("expense.delivery", fee + split.incentive, "delivery fee"),
                credit("revenue.delivery", platform, "platform delivery share"),
                credit("liability.courier_payable", payout, "courier payable"),
            ],
            idempotency_key=f"courier.earning:{delivery_ref}",
            source_type="courier_earning",
            source_id=row.id,
            occurred_at=occurred_at or _now(),
        )
        row.journal_entry_id = journal.id
        self.audit("courier.earning_recorded", "courier_earning", str(row.id))
        return row

    def pay_courier_earnings(
        self, *, courier_id: uuid.UUID, earning_ids: Iterable[uuid.UUID]
    ) -> list[FinanceCourierEarning]:
        ids = [uuid.UUID(str(value)) for value in earning_ids]
        rows = list(
            self.session.scalars(
                select(FinanceCourierEarning).where(FinanceCourierEarning.id.in_(ids))
            )
        )
        if len(rows) != len(ids) or any(r.courier_id != courier_id for r in rows):
            raise AuthorizationError("Earnings do not belong to this courier.")
        unpaid = [r for r in rows if r.status == "accrued"]
        if not unpaid:
            return rows
        total = sum(
            (
                quantize_money(r.courier_share + r.incentive - r.deduction)
                for r in unpaid
            ),
            Decimal(0),
        )
        self.post_journal(
            reference=f"courier.payout:{courier_id}:{len(ids)}",
            postings=[
                debit("liability.courier_payable", total, "courier payout"),
                credit("cash.korsera", total, "cash paid"),
            ],
            idempotency_key=f"courier.payout:{'-'.join(str(i) for i in sorted(ids))}",
            source_type="courier_payout",
            source_id=str(courier_id),
        )
        for row in unpaid:
            row.status = "paid"
            self.audit("courier.paid", "courier_earning", str(row.id))
        return rows

    # -------------------------------------------------------------- discounts
    def allocate_discount(
        self,
        *,
        order_id: uuid.UUID,
        source_type: str,
        source_id: str,
        amount: Decimal,
        borne_by: str | None = None,
    ) -> FinanceDiscountAllocation:
        if borne_by not in {"customer", "restaurant", "platform"}:
            raise PolicyRequired(
                "Every discount must state who bears its cost: "
                "customer, restaurant or platform."
            )
        existing = self.session.scalar(
            select(FinanceDiscountAllocation).where(
                FinanceDiscountAllocation.order_id == order_id,
                FinanceDiscountAllocation.source_type == source_type,
                FinanceDiscountAllocation.source_id == source_id,
            )
        )
        if existing is not None:
            return existing
        row = FinanceDiscountAllocation(
            order_id=order_id,
            source_type=source_type,
            source_id=source_id,
            amount=_money(amount),
            borne_by=borne_by,
        )
        self.session.add(row)
        self.session.flush()
        if borne_by == "platform":
            journal = self.post_journal(
                reference=f"discount:{row.id}",
                postings=[
                    debit("expense.discount", row.amount, "sponsored discount"),
                    credit(
                        "liability.customer_advance", row.amount, "discount granted"
                    ),
                ],
                idempotency_key=f"discount.allocate:{row.id}",
                source_type="discount",
                source_id=row.id,
            )
            row.journal_entry_id = journal.id
        self.audit(
            "discount.allocated",
            "discount_allocation",
            str(row.id),
            detail={"borne_by": borne_by, "amount": str(row.amount)},
        )
        return row

    # -------------------------------------------------------- income/expense
    def create_income_expense(
        self,
        *,
        kind: str,
        category: str,
        description: str,
        amount: Decimal,
        funding: str,
        occurred_at: datetime,
        account_code: str | None = None,
        reference: str | None = None,
        attachment_ref: str | None = None,
        idempotency_key: str,
    ) -> FinanceIncomeExpense:
        if kind not in {"revenue", "expense"}:
            raise PolicyRequired("kind must be revenue or expense.")
        if funding not in {"cash", "payable", "receivable"}:
            raise PolicyRequired("funding must be cash, payable or receivable.")
        existing = self.session.scalar(
            select(FinanceIncomeExpense).where(
                FinanceIncomeExpense.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            return existing
        row = FinanceIncomeExpense(
            kind=kind,
            category=category,
            description=description,
            amount=_money(amount),
            funding=funding,
            account_code=account_code or "",
            occurred_at=_aware(occurred_at),
            reference=reference,
            attachment_ref=attachment_ref,
            idempotency_key=idempotency_key,
            created_by=self.actor,
        )
        if not row.account_code:
            raise PolicyRequired("An explicit ledger account is required.")
        if (
            self.session.scalar(
                select(FinanceChartAccount).where(
                    FinanceChartAccount.code == row.account_code
                )
            )
            is None
        ):
            raise NotFound("Unknown ledger account.")
        self.session.add(row)
        self.session.flush()
        self.audit("income_expense.created", "income_expense", str(row.id))
        return row

    def approve_income_expense(self, record_id: uuid.UUID) -> FinanceIncomeExpense:
        row = self.session.get(FinanceIncomeExpense, record_id)
        if row is None:
            raise NotFound("Income/expense record not found.")
        if row.status != "draft":
            raise InvalidState("Only drafts can be approved.")
        row.status = "approved"
        row.approved_by = self.actor
        row.approved_at = _now()
        self.audit("income_expense.approved", "income_expense", str(row.id))
        return row

    def post_income_expense(self, record_id: uuid.UUID) -> FinanceIncomeExpense:
        row = self.session.get(FinanceIncomeExpense, record_id)
        if row is None:
            raise NotFound("Income/expense record not found.")
        if row.status == "posted":
            return row
        if row.status != "approved":
            raise InvalidState("Record must be approved before posting.")
        if row.kind == "expense":
            other = (
                "liability.gateway_fees" if row.funding == "payable" else "cash.korsera"
            )
            postings = [
                debit(row.account_code, row.amount, row.category),
                credit(other, row.amount, row.funding),
            ]
        else:
            other = (
                "liability.customer_advance"
                if row.funding == "receivable"
                else "cash.korsera"
            )
            postings = [
                debit(other, row.amount, row.funding),
                credit(row.account_code, row.amount, row.category),
            ]
        journal = self.post_journal(
            reference=f"{row.kind}:{row.id}",
            postings=postings,
            idempotency_key=f"income_expense.post:{row.id}",
            source_type=row.kind,
            source_id=row.id,
            occurred_at=row.occurred_at,
        )
        row.journal_entry_id = journal.id
        row.status = "posted"
        self.audit("income_expense.posted", "income_expense", str(row.id))
        return row

    def reverse_income_expense(
        self, record_id: uuid.UUID, reason: str
    ) -> FinanceIncomeExpense:
        row = self.session.get(FinanceIncomeExpense, record_id)
        if row is None or row.journal_entry_id is None:
            raise NotFound("Posted record not found.")
        reversal = self.reverse_journal(
            row.journal_entry_id,
            idempotency_key=f"income_expense.reverse:{row.id}",
            reason=reason,
        )
        row.reversal_journal_id = reversal.id
        row.status = "reversed"
        self.audit(
            "income_expense.reversed", "income_expense", str(row.id), reason=reason
        )
        return row
