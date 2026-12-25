"""Group 1 financial integrity on real PostgreSQL (ephemeral ``sofra_test``).

The standard finance fixture is in-memory SQLite, where ``SELECT ... FOR UPDATE``
and advisory locks are no-ops, so it cannot prove the concurrency fixes. This
module reuses the same sequential scenarios against a throwaway PostgreSQL
schema created inside the session's disposable cluster, and adds real
multi-session races for H-02, M-04, M-05 and M-06.

No shared database is contacted: the engine is derived from the ephemeral
cluster's ``TEST_DATABASE_URL`` (127.0.0.1, random port) and everything this
module creates lives in the ``finance_pg_test`` schema, dropped per test.
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.services.finance.policy import Conflict, CourierSplit
from app.services.finance.reports import FinanceReports
from app.services.finance.service import FinanceService
from tests.finance.conftest import (
    _FINANCE_TABLES,
    _PARENT_DDL,
    FinanceFixture,
)
from tests.finance.test_group1_integrity import *  # noqa: F401,F403

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)

# SQLite DDL adapted for PostgreSQL: real UUID parent keys (the finance FKs are
# Uuid columns), BYTEA instead of BLOB, TIMESTAMP instead of DATETIME and a real
# boolean default.
_PG_PARENT_DDL = (
    _PARENT_DDL.replace("CHAR(32)", "UUID")
    .replace("BLOB", "BYTEA")
    .replace("DATETIME", "TIMESTAMP")
    .replace("BOOLEAN NOT NULL DEFAULT 1", "BOOLEAN NOT NULL DEFAULT TRUE")
)

_SCHEMA = "finance_pg_test"


class PgFinanceFixture(FinanceFixture):
    """The shared fixture with PostgreSQL-valid literals."""

    def order(self, *, total="10.000", subtotal=None, customer_id=None, pair=None):
        customer_id = customer_id or self.user()
        store_id, branch_id = pair or self.store_and_branch()
        order_id = uuid.uuid4()
        subtotal_value = subtotal if subtotal is not None else total
        self.session.execute(
            text(
                "INSERT INTO orders (id, customer_id, branch_id, store_id, subtotal, "
                "total, currency, payment_status, is_test_order, idempotency_key, "
                "status) "
                "VALUES (:id, :customer, :branch, :store, :subtotal, :total, 'JOD', "
                "'unpaid', TRUE, :idem, 'delivered')"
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


@pytest.fixture(scope="module")
def _pg_engine(isolated_test_database):
    url = make_url(isolated_test_database.test_url)
    engine = create_engine(
        str(url),
        poolclass=NullPool,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={_SCHEMA},public",
        },
    )
    yield engine
    engine.dispose()


@pytest.fixture()
def finance_db(_pg_engine):
    """Fresh PostgreSQL schema per test, chart seeded, committing session."""
    with _pg_engine.begin() as connection:
        connection.execute(text(f'DROP SCHEMA IF EXISTS "{_SCHEMA}" CASCADE'))
        connection.execute(text(f'CREATE SCHEMA "{_SCHEMA}"'))
        for statement in _PG_PARENT_DDL.strip().split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement)
    from app.db.base import Base

    Base.metadata.create_all(_pg_engine, tables=_FINANCE_TABLES)
    factory = sessionmaker(
        bind=_pg_engine, autoflush=False, expire_on_commit=False
    )
    with factory() as session:
        service = FinanceService(session, actor="test.admin")
        service.seed_chart()
        session.commit()
        yield PgFinanceFixture(
            session=session,
            service=service,
            reports=FinanceReports(session),
            engine=_pg_engine,
            factory=factory,
            parent_ddl=_PG_PARENT_DDL,
            finance_tables=tuple(_FINANCE_TABLES),
        )


def _run_pair(workers: list) -> list[str]:
    """Run two workers after a barrier; return their outcomes."""
    barrier = threading.Barrier(len(workers))
    outcomes: list[str] = []
    guard = threading.Lock()

    def wrapper(worker) -> None:
        barrier.wait(timeout=30)
        outcome = worker()
        with guard:
            outcomes.append(outcome)

    threads = [threading.Thread(target=wrapper, args=(worker,)) for worker in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "a worker hung"
    return outcomes


# --------------------------------------------------------------------- H-02
def test_concurrent_overlapping_settlements_have_exactly_one_winner(
    finance_db: FinanceFixture,
) -> None:
    store_id, _ = finance_db.store_and_branch()
    finance_db.commit()

    def worker(key: str):
        def run() -> str:
            with finance_db.factory() as db:
                service = FinanceService(db, actor="test.admin")
                try:
                    service.create_settlement(
                        store_id=store_id,
                        starts_at=NOW - timedelta(hours=1),
                        ends_at=NOW + timedelta(hours=1),
                        idempotency_key=key,
                    )
                    db.commit()
                    return "created"
                except Conflict:
                    db.rollback()
                    return "conflict"

        return run

    outcomes = _run_pair([worker("race-a"), worker("race-b")])
    assert sorted(outcomes) == ["conflict", "created"]
    with finance_db.factory() as db:
        rows = db.scalar(
            text(
                "SELECT count(*) FROM finance_settlements WHERE store_id = :store"
            ),
            {"store": store_id},
        )
        assert rows == 1


def test_failed_settlement_creation_leaves_no_row(
    finance_db: FinanceFixture,
) -> None:
    store_id, _ = finance_db.store_and_branch()
    finance_db.commit()
    with finance_db.factory() as db:
        service = FinanceService(db, actor="test.admin")
        service.create_settlement(
            store_id=store_id,
            starts_at=NOW - timedelta(hours=1),
            ends_at=NOW,
            idempotency_key="rollback-settle",
        )
        db.rollback()
    with finance_db.factory() as db:
        count = db.scalar(
            text("SELECT count(*) FROM finance_settlements WHERE store_id = :store"),
            {"store": store_id},
        )
        assert count == 0
        # The same window is free again after the rollback.
        FinanceService(db, actor="test.admin").create_settlement(
            store_id=store_id,
            starts_at=NOW - timedelta(hours=1),
            ends_at=NOW,
            idempotency_key="rollback-settle",
        )
        db.commit()


# --------------------------------------------------------------------- M-04
def test_concurrent_courier_payouts_never_pay_an_earning_twice(
    finance_db: FinanceFixture,
) -> None:
    courier = finance_db.user()
    finance_db.commit()
    with finance_db.factory() as db:
        service = FinanceService(db, actor="test.admin")
        first = service.record_courier_earning(
            courier_id=courier,
            delivery_ref="race-1",
            fee_total=Decimal("2.000"),
            split=CourierSplit(courier_share=Decimal("1.000")),
            occurred_at=NOW,
        )
        second = service.record_courier_earning(
            courier_id=courier,
            delivery_ref="race-2",
            fee_total=Decimal("2.000"),
            split=CourierSplit(courier_share=Decimal("1.000")),
            occurred_at=NOW,
        )
        db.commit()
        first_id, second_id = first.id, second.id

    def worker(ids):
        def run() -> str:
            with finance_db.factory() as db:
                service = FinanceService(db, actor="test.admin")
                service.pay_courier_earnings(courier_id=courier, earning_ids=ids)
                db.commit()
                return "paid"

        return run

    assert _run_pair([worker([first_id]), worker([first_id, second_id])]) == [
        "paid",
        "paid",
    ]
    with finance_db.factory() as db:
        service = FinanceService(db, actor="test.admin")
        statuses = db.execute(
            text("SELECT status FROM finance_courier_earnings ORDER BY id")
        ).scalars().all()
        assert statuses == ["paid", "paid"]
        # Each earning id appears in exactly one payout journal key: a paid
        # earning can never be included in a second payout.
        keys = db.execute(
            text(
                "SELECT idempotency_key FROM finance_journal_entries "
                "WHERE source_type = 'courier_payout'"
            )
        ).scalars().all()
        all_ids = " ".join(keys)
        for earning_id in (first_id, second_id):
            assert all_ids.count(str(earning_id)) == 1
        # Exactly one unit was paid per earning: the payable liability is zero.
        assert service._ledger().balance("liability.courier_payable") == Decimal(
            "0.000"
        )


# --------------------------------------------------------------------- M-05
def _requested_refund(finance_db: FinanceFixture):
    order_id = finance_db.order(total="20.000")
    intent = finance_db.service.create_payment_intent(
        order_id=order_id, idempotency_key=f"pay-{order_id}", provider_code="paytabs"
    )
    finance_db.service.mark_payment_captured(intent.id, f"capture-{order_id}")
    refund = finance_db.service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("5.000"),
        reason="maker-checker",
        commission_policy="reverse",
        idempotency_key=f"refund-{intent.id}",
    )
    finance_db.commit()
    return refund


def test_actor_normalization_blocks_a_disguised_self_approval(
    finance_db: FinanceFixture,
) -> None:
    from app.services.finance.policy import AuthorizationError

    refund = _requested_refund(finance_db)
    disguised = FinanceService(finance_db.session, actor="  TEST.ADMIN ")
    with pytest.raises(AuthorizationError):
        disguised.approve_refund(refund.id)
    finance_db.session.rollback()


def test_concurrent_refund_approvals_have_exactly_one_winner(
    finance_db: FinanceFixture,
) -> None:
    refund = _requested_refund(finance_db)

    def worker(actor: str):
        def run() -> str:
            with finance_db.factory() as db:
                service = FinanceService(db, actor=actor)
                try:
                    service.approve_refund(refund.id)
                    db.commit()
                    return "approved"
                except Exception as exc:  # noqa: BLE001 - outcome is asserted
                    db.rollback()
                    return type(exc).__name__

        return run

    outcomes = _run_pair([worker("approver.one"), worker("approver.two")])
    assert sorted(outcomes) == ["InvalidState", "approved"]
    with finance_db.factory() as db:
        status = db.scalar(
            text("SELECT status FROM finance_refunds WHERE id = :id"),
            {"id": refund.id},
        )
        assert status == "approved"


# --------------------------------------------------------------------- M-06
def test_concurrent_duplicate_cod_collections_create_one_row(
    finance_db: FinanceFixture,
) -> None:
    courier = finance_db.user()
    order_id = finance_db.order(total="10.000")
    finance_db.commit()

    def worker():
        def run() -> str:
            with finance_db.factory() as db:
                service = FinanceService(db, actor="test.admin")
                row = service.record_cod_collection(
                    order_id=order_id,
                    courier_id=courier,
                    collected_amount=Decimal("4.000"),
                    collected_at=NOW,
                )
                db.commit()
                return str(row.id)

        return run

    ids = _run_pair([worker(), worker()])
    assert ids[0] == ids[1]
    with finance_db.factory() as db:
        rows = db.scalar(text("SELECT count(*) FROM finance_cod_collections"))
        assert rows == 1
        journals = db.scalar(
            text(
                "SELECT count(*) FROM finance_journal_entries "
                "WHERE source_type = 'cod_collection'"
            )
        )
        assert journals == 1


def test_cod_collection_rollback_leaves_no_row_or_journal(
    finance_db: FinanceFixture,
) -> None:
    courier = finance_db.user()
    order_id = finance_db.order(total="10.000")
    finance_db.commit()
    with finance_db.factory() as db:
        FinanceService(db, actor="test.admin").record_cod_collection(
            order_id=order_id,
            courier_id=courier,
            collected_amount=Decimal("4.000"),
            collected_at=NOW,
        )
        db.rollback()
    with finance_db.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM finance_cod_collections")) == 0
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM finance_journal_entries "
                    "WHERE source_type = 'cod_collection'"
                )
            )
            == 0
        )
        # Retry after rollback succeeds exactly once.
        FinanceService(db, actor="test.admin").record_cod_collection(
            order_id=order_id,
            courier_id=courier,
            collected_amount=Decimal("4.000"),
            collected_at=NOW,
        )
        db.commit()
