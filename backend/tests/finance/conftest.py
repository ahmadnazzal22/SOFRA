"""Fixtures for the ledger kernel tests.

These tests are pure: no engine, no session, no database. The parent
``tests/conftest.py`` only registers session fixtures that are never requested
here, so collection stays offline.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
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
    FinanceJournalLine,
    FinanceLedgerAudit,
    FinancePaymentAttempt,
    FinancePaymentIntent,
    FinancePaymentStatusEvent,
    FinancePeriod,
    FinanceRefund,
    FinanceSchedulerControl,
    FinanceSchedulerWorker,
    FinanceSettlement,
    FinanceSettlementLine,
    FinanceWebhookEvent,
)
from app.services.finance.ledger import (
    Account,
    AccountType,
    ChartOfAccounts,
    InMemoryLedgerStore,
    Ledger,
)
from app.services.finance.reports import FinanceReports
from app.services.finance.service import FinanceService
from app.services.payments import ProviderRefund

ACCOUNTS = (
    Account("cash", "Cash on hand", AccountType.ASSET),
    Account("bank.clearing", "Bank clearing", AccountType.ASSET),
    Account("psp.clearance", "Payment provider clearing", AccountType.ASSET),
    Account("merchant.payable", "Merchant payable", AccountType.LIABILITY),
    Account("platform.commission", "Platform commission", AccountType.REVENUE),
    Account("platform.fees", "Platform fee expense", AccountType.EXPENSE),
    Account("platform.equity", "Platform equity", AccountType.EQUITY),
)


@pytest.fixture()
def chart() -> ChartOfAccounts:
    return ChartOfAccounts.from_accounts(ACCOUNTS)


@pytest.fixture()
def store() -> InMemoryLedgerStore:
    return InMemoryLedgerStore()


@pytest.fixture()
def ledger(chart: ChartOfAccounts, store: InMemoryLedgerStore) -> Ledger:
    return Ledger(chart=chart, store=store, actor="test.actor")


# ---------------------------------------------------------------------------
# Isolated SQL fixtures for the persistent finance core. These deliberately use
# an in-memory SQLite database and a minimal parent schema: no shared database,
# container or migration is touched. The real migration remains Postgres-only.
# ---------------------------------------------------------------------------

_FINANCE_TABLES = [
    model.__table__
    for model in (
        FinanceChartAccount,
        FinanceJournalEntry,
        FinanceJournalLine,
        FinanceLedgerAudit,
        FinancePeriod,
        FinancePaymentIntent,
        FinancePaymentAttempt,
        FinancePaymentStatusEvent,
        FinanceWebhookEvent,
        FinanceRefund,
        FinanceSchedulerControl,
        FinanceSchedulerWorker,
        FinanceChargeback,
        FinanceCommissionRule,
        FinanceCommission,
        FinanceSettlement,
        FinanceSettlementLine,
        FinanceCodCollection,
        FinanceCashHandover,
        FinanceCodReconciliation,
        FinanceCourierEarning,
        FinanceDiscountAllocation,
        FinanceIncomeExpense,
        FinanceAuditLog,
    )
]

_PARENT_DDL = """
CREATE TABLE users (id CHAR(32) PRIMARY KEY, phone VARCHAR(40) NOT NULL DEFAULT 'x');
CREATE TABLE stores (id CHAR(32) PRIMARY KEY, name VARCHAR(100) NOT NULL DEFAULT 's');
CREATE TABLE branches (id CHAR(32) PRIMARY KEY, store_id CHAR(32) NOT NULL);
CREATE TABLE orders (
    id CHAR(32) PRIMARY KEY,
    customer_id CHAR(32) NOT NULL,
    branch_id CHAR(32) NOT NULL,
    store_id CHAR(32) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending',
    payment_status VARCHAR(16) NOT NULL DEFAULT 'unpaid',
    currency VARCHAR(3) NOT NULL DEFAULT 'JOD',
    subtotal NUMERIC(10,3) NOT NULL DEFAULT 0,
    delivery_fee NUMERIC(10,3) NOT NULL DEFAULT 0,
    total NUMERIC(10,3) NOT NULL DEFAULT 0,
    promotion_discount NUMERIC(10,3) NOT NULL DEFAULT 0,
    delivery_discount NUMERIC(10,3) NOT NULL DEFAULT 0,
    loyalty_discount NUMERIC(10,3) NOT NULL DEFAULT 0,
    discount_total NUMERIC(10,3) NOT NULL DEFAULT 0,
    loyalty_points_redeemed INTEGER NOT NULL DEFAULT 0,
    coupon_code VARCHAR(40),
    delivery_distance_m INTEGER,
    delivery_pricing_policy_id CHAR(32),
    delivery_fee_breakdown JSON,
    promotion_snapshot JSON,
    delivery_address VARCHAR(512),
    latitude NUMERIC(9,6),
    longitude NUMERIC(9,6),
    delivery_location BLOB,
    delivery_fee_source VARCHAR(40),
    is_test_order BOOLEAN NOT NULL DEFAULT 1,
    idempotency_key VARCHAR(80),
    request_hash VARCHAR(80),
    cancel_request_by VARCHAR(16),
    cancel_request_status VARCHAR(16),
    cancel_request_reason VARCHAR(512),
    cancel_request_created_at DATETIME,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


@dataclass
class FinanceFixture:
    session: Session
    service: FinanceService
    reports: FinanceReports
    engine: Any = None
    factory: Any = None
    parent_ddl: str = ""
    finance_tables: tuple = ()

    def commit(self) -> None:
        self.session.commit()

    def user(self) -> uuid.UUID:
        value = uuid.uuid4()
        self.session.execute(
            text("INSERT INTO users (id) VALUES (:id)"), {"id": value.hex}
        )
        self.session.flush()
        return value

    def store_and_branch(self) -> tuple[uuid.UUID, uuid.UUID]:
        store_id, branch_id = uuid.uuid4(), uuid.uuid4()
        self.session.execute(
            text("INSERT INTO stores (id) VALUES (:id)"), {"id": store_id.hex}
        )
        self.session.execute(
            text("INSERT INTO branches (id, store_id) VALUES (:id, :store)"),
            {"id": branch_id.hex, "store": store_id.hex},
        )
        self.session.flush()
        return store_id, branch_id

    def order(
        self,
        *,
        total: Decimal | str = Decimal("10.000"),
        subtotal: Decimal | str | None = None,
        customer_id: uuid.UUID | None = None,
        pair: tuple[uuid.UUID, uuid.UUID] | None = None,
    ) -> uuid.UUID:
        customer_id = customer_id or self.user()
        store_id, branch_id = pair or self.store_and_branch()
        order_id = uuid.uuid4()
        # A distinct subtotal lets tests prove commission basis is honoured
        # instead of silently billing the order total.
        subtotal_value = subtotal if subtotal is not None else total
        self.session.execute(
            text(
                "INSERT INTO orders (id, customer_id, branch_id, store_id, subtotal, "
                "total, currency, payment_status, is_test_order, idempotency_key) "
                "VALUES (:id, :customer, :branch, :store, :subtotal, :total, 'JOD', "
                "'unpaid', 1, :idem)"
            ),
            {
                "id": order_id.hex,
                "customer": customer_id.hex,
                "branch": branch_id.hex,
                "store": store_id.hex,
                "subtotal": str(subtotal_value),
                "total": str(total),
                "idem": f"test-{order_id}",
            },
        )
        self.session.flush()
        return order_id


@pytest.fixture()
def finance_db():
    """A fresh isolated database, chart seeded, with a committing session."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _register_geoalchemy_shim(dbapi_connection, _record) -> None:
        # The ORM Order mapping selects the Geometry column through AsEWKB.
        # The isolated fixture stores NULL geometry; the shim keeps the read
        # path identical without needing PostGIS in the test process.
        dbapi_connection.create_function("AsEWKB", 1, lambda value: value)

    with engine.begin() as connection:
        for statement in _PARENT_DDL.strip().split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement)
    Base.metadata.create_all(engine, tables=_FINANCE_TABLES)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        service = FinanceService(session, actor="test.admin")
        service.seed_chart()
        session.commit()
        yield FinanceFixture(
            session=session,
            service=service,
            reports=FinanceReports(session),
            engine=engine,
            factory=factory,
            parent_ddl=_PARENT_DDL,
            finance_tables=tuple(_FINANCE_TABLES),
        )
    engine.dispose()


class ScriptedRefundProvider:
    """A scripted PayTabs double for refund submission/verification tests.

    No network is touched: the provider records every request and answers with
    an explicit, inspectable :class:`ProviderRefund`.
    """

    provider_code = "paytabs"

    def __init__(self) -> None:
        self.status = "succeeded"
        self.error: BaseException | None = None
        self.calls: list[dict[str, Any]] = []
        self.queries: list[str] = []
        self.results: dict[str, ProviderRefund] = {}
        self.overrides: dict[str, Any] = {}
        self._sequence = 0

    def refund_intent(
        self,
        *,
        provider_reference: str,
        amount: Decimal,
        currency: str,
        reason: str = "",
        cart_id: str = "",
    ) -> ProviderRefund:
        self.calls.append(
            {
                "provider_reference": provider_reference,
                "amount": amount,
                "currency": currency,
                "reason": reason,
                "cart_id": cart_id,
            }
        )
        if self.error is not None:
            raise self.error
        self._sequence += 1
        reference = f"paytabs-refund-{self._sequence}"
        result = ProviderRefund(
            provider_reference=reference,
            status=self.status,
            amount=amount,
            currency=currency,
            original_reference=provider_reference,
            cart_id=cart_id,
            failure_code="paytabs_declined" if self.status == "failed" else "",
        )
        if self.overrides:
            result = replace(result, **self.overrides)
        self.results[reference] = result
        return result

    def get_refund(self, reference: str) -> ProviderRefund:
        self.queries.append(reference)
        if self.error is not None:
            raise self.error
        return self.results[reference]

    def restage(self, reference: str, **changes: Any) -> ProviderRefund:
        """Change what the provider will report for an already-submitted refund."""
        updated = replace(self.results[reference], **changes)
        self.results[reference] = updated
        return updated


@pytest.fixture()
def refund_provider(monkeypatch: pytest.MonkeyPatch) -> ScriptedRefundProvider:
    provider = ScriptedRefundProvider()
    monkeypatch.setattr(
        "app.services.finance.service.get_payment_provider", lambda: provider
    )
    return provider


@pytest.fixture()
def fixed_now() -> datetime:
    return datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
