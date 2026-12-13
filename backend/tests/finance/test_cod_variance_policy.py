"""COD variance policy regression tests.

The policy chosen at reconciliation creation must be re-validated at approval
from the persisted source records. No approval may post an incorrect or second
journal when data changes, requests replay, or decisions race.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.db.base import Base
from app.models.finance import (
    FinanceCodReconciliation,
    FinanceJournalEntry,
    FinanceJournalLine,
)
from app.services.finance.policy import (
    AuthorizationError,
    Conflict,
    InvalidState,
)
from app.services.finance.service import FinanceService
from tests.finance.conftest import FinanceFixture


def _seed(
    finance_db: FinanceFixture,
    fixed_now,
    *,
    suffix: str,
    variance_policy: str = "post_on_approval",
    collected: str = "10.000",
    handed: str = "9.500",
    offset_hours: int = 0,
    session=None,
    service=None,
    user_factory=None,
    order_factory=None,
):
    session = session or finance_db.session
    service = service or finance_db.service
    user_factory = user_factory or finance_db.user
    order_factory = order_factory or finance_db.order
    courier = user_factory()
    base = fixed_now + timedelta(hours=offset_hours)
    collection = service.record_cod_collection(
        order_id=order_factory(total=collected),
        courier_id=courier,
        collected_amount=Decimal(collected),
        collected_at=base,
    )
    handover = service.record_handover(
        courier_id=courier,
        collection_ids=[collection.id],
        handed_amount=Decimal(handed),
        handed_at=base + timedelta(hours=1),
        idempotency_key=f"handover.{suffix}",
    )
    reconciliation = service.reconcile_cod(
        courier_id=courier,
        starts_at=base - timedelta(hours=1),
        ends_at=base + timedelta(hours=2),
        variance_policy=variance_policy,
        notes=f"COD policy test {suffix}",
        idempotency_key=f"reconciliation.{suffix}",
    )
    return service, courier, collection, handover, reconciliation


def _reconciliation_journals(session) -> list[FinanceJournalEntry]:
    return list(
        session.scalars(
            select(FinanceJournalEntry).where(
                FinanceJournalEntry.source_type == "cod_reconciliation"
            )
        )
    )


def _line_amount(session, journal_id: uuid.UUID, account: str) -> Decimal | None:
    return session.scalar(
        select(FinanceJournalLine.amount).where(
            FinanceJournalLine.transaction_id == journal_id,
            FinanceJournalLine.account_code == account,
        )
    )


def test_post_on_approval_posts_the_stored_policy(finance_db, fixed_now) -> None:
    service, _, _, _, reconciliation = _seed(finance_db, fixed_now, suffix="post")
    approver = FinanceService(finance_db.session, actor="test.approver")

    approver.approve_cod_reconciliation(reconciliation.id)

    journals = _reconciliation_journals(finance_db.session)
    assert reconciliation.status == "approved"
    assert reconciliation.variance_policy == "post_on_approval"
    assert reconciliation.journal_entry_id is not None
    assert len(journals) == 1
    assert _line_amount(finance_db.session, journals[0].id, "expense.cod_shortage") == (
        Decimal("0.500")
    )
    assert journals[0].metadata_json["variance_policy"] == "post_on_approval"
    assert service._ledger().balance("cash.korsera") == Decimal("9.500")
    assert service._ledger().balance("cash.courier") == Decimal("0.000")
    assert service._ledger().trial_balance().is_balanced


def test_investigate_only_posts_no_variance_journal(finance_db, fixed_now) -> None:
    service, _, _, _, reconciliation = _seed(
        finance_db, fixed_now, suffix="investigate", variance_policy="investigate_only"
    )
    approver = FinanceService(finance_db.session, actor="test.approver")

    approver.approve_cod_reconciliation(reconciliation.id)

    assert reconciliation.status == "approved"
    assert reconciliation.variance_policy == "investigate_only"
    assert reconciliation.journal_entry_id is None
    assert _reconciliation_journals(finance_db.session) == []
    assert service._ledger().balance("cash.courier") == Decimal("10.000")
    assert service._ledger().balance("expense.cod_shortage") == Decimal("0.000")
    assert service._ledger().trial_balance().is_balanced


def test_amount_change_after_creation_blocks_approval(finance_db, fixed_now) -> None:
    _, _, _, handover, reconciliation = _seed(finance_db, fixed_now, suffix="mutate")
    handover.handed_amount = Decimal("9.000")
    finance_db.session.flush()

    with pytest.raises(InvalidState):
        FinanceService(
            finance_db.session, actor="test.approver"
        ).approve_cod_reconciliation(reconciliation.id)
    assert _reconciliation_journals(finance_db.session) == []
    assert reconciliation.status == "pending"


def test_policy_change_after_creation_blocks_approval(finance_db, fixed_now) -> None:
    _, _, _, _, reconciliation = _seed(
        finance_db,
        fixed_now,
        suffix="policy-mutate",
        variance_policy="investigate_only",
    )
    reconciliation.variance_policy = "post_on_approval"
    finance_db.session.flush()

    with pytest.raises(InvalidState):
        FinanceService(
            finance_db.session, actor="test.approver"
        ).approve_cod_reconciliation(reconciliation.id)
    assert _reconciliation_journals(finance_db.session) == []


def test_approval_requires_authenticated_and_separate_actor(
    finance_db, fixed_now
) -> None:
    service, _, _, _, reconciliation = _seed(finance_db, fixed_now, suffix="actor")

    with pytest.raises(AuthorizationError):
        FinanceService(finance_db.session, actor="system").approve_cod_reconciliation(
            reconciliation.id
        )
    with pytest.raises(AuthorizationError):
        service.approve_cod_reconciliation(reconciliation.id)

    assert _reconciliation_journals(finance_db.session) == []
    assert reconciliation.status == "pending"


def test_replay_and_duplicate_approval_post_once(finance_db, fixed_now) -> None:
    service, _, _, handover, reconciliation = _seed(
        finance_db, fixed_now, suffix="replay"
    )
    replay_handover = service.record_handover(
        courier_id=handover.courier_id,
        collection_ids=[uuid.UUID(value) for value in handover.collection_ids_json],
        handed_amount=handover.handed_amount,
        handed_at=handover.handed_at,
        idempotency_key="handover.replay",
    )
    replay_reconciliation = service.reconcile_cod(
        courier_id=reconciliation.courier_id,
        starts_at=reconciliation.starts_at,
        ends_at=reconciliation.ends_at,
        variance_policy=reconciliation.variance_policy,
        idempotency_key="reconciliation.replay",
    )
    assert replay_handover.id == handover.id
    assert replay_reconciliation.id == reconciliation.id

    approver = FinanceService(finance_db.session, actor="test.approver")
    first = approver.approve_cod_reconciliation(reconciliation.id)
    second = approver.approve_cod_reconciliation(reconciliation.id)
    assert first.id == second.id == reconciliation.id
    assert len(_reconciliation_journals(finance_db.session)) == 1


def test_rejection_is_terminal_and_posts_no_journal(finance_db, fixed_now) -> None:
    service, _, _, _, reconciliation = _seed(
        finance_db, fixed_now, suffix="reject", variance_policy="investigate_only"
    )

    service.reject_cod_reconciliation(
        reconciliation.id, reason="shortage evidence missing", actor="test.reviewer"
    )

    assert reconciliation.status == "rejected"
    assert reconciliation.journal_entry_id is None
    assert _reconciliation_journals(finance_db.session) == []
    with pytest.raises(InvalidState):
        FinanceService(
            finance_db.session, actor="test.approver"
        ).approve_cod_reconciliation(reconciliation.id)


def test_cancellation_is_terminal_and_posts_no_journal(finance_db, fixed_now) -> None:
    service, _, _, _, reconciliation = _seed(
        finance_db, fixed_now, suffix="cancel", offset_hours=6
    )

    service.cancel_cod_reconciliation(
        reconciliation.id, reason="duplicate window entered", actor="test.reviewer"
    )

    assert reconciliation.status == "cancelled"
    assert reconciliation.journal_entry_id is None
    assert _reconciliation_journals(finance_db.session) == []
    with pytest.raises(InvalidState):
        FinanceService(
            finance_db.session, actor="test.approver"
        ).approve_cod_reconciliation(reconciliation.id)


def _file_factory(finance_db: FinanceFixture):
    handle, path = tempfile.mkstemp(prefix="cod-race-", suffix=".sqlite")
    os.close(handle)
    engine = create_engine(
        "sqlite:///" + Path(path).as_posix(),
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _shim(dbapi_connection, _record) -> None:
        dbapi_connection.create_function("AsEWKB", 1, lambda value: value)

    with engine.begin() as connection:
        for statement in finance_db.parent_ddl.strip().split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement)
    Base.metadata.create_all(engine, tables=finance_db.finance_tables)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        FinanceService(session, actor="test.admin").seed_chart()
        session.commit()
    return engine, factory, path


def test_concurrent_approval_posts_exactly_one_journal(finance_db, fixed_now) -> None:
    engine, factory, path = _file_factory(finance_db)
    try:
        with factory() as session:

            def file_user():
                value = uuid.uuid4()
                session.execute(
                    text("INSERT INTO users (id) VALUES (:id)"), {"id": value.hex}
                )
                session.flush()
                return value

            def file_order(*, total: str):
                customer = file_user()
                store_id, branch_id = uuid.uuid4(), uuid.uuid4()
                session.execute(
                    text("INSERT INTO stores (id) VALUES (:id)"), {"id": store_id.hex}
                )
                session.execute(
                    text("INSERT INTO branches (id, store_id) VALUES (:id, :store)"),
                    {"id": branch_id.hex, "store": store_id.hex},
                )
                order_id = uuid.uuid4()
                session.execute(
                    text(
                        "INSERT INTO orders (id, customer_id, branch_id, store_id, "
                        "total, currency, payment_status, "
                        "is_test_order, idempotency_key) "
                        "VALUES (:id, :customer, :branch, :store, :total, 'JOD', "
                        "'unpaid', 1, :idem)"
                    ),
                    {
                        "id": order_id.hex,
                        "customer": customer.hex,
                        "branch": branch_id.hex,
                        "store": store_id.hex,
                        "total": total,
                        "idem": f"race-{order_id}",
                    },
                )
                session.flush()
                return order_id

            _, _, _, _, reconciliation = _seed(
                finance_db,
                fixed_now,
                suffix="race",
                session=session,
                service=FinanceService(session, actor="test.admin"),
                user_factory=file_user,
                order_factory=file_order,
            )
            reconciliation_id = reconciliation.id
            session.commit()

        def approve_once(name: str) -> str:
            with factory() as session:
                try:
                    FinanceService(session, actor=name).approve_cod_reconciliation(
                        reconciliation_id, actor=name
                    )
                    session.commit()
                    return "ok"
                except (Conflict, IntegrityError, InvalidState, OperationalError):
                    session.rollback()
                    return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(approve_once, ["approver.a", "approver.b"]))

        with factory() as check:
            journals = _reconciliation_journals(check)
            count = check.scalar(
                select(func.count())
                .select_from(FinanceJournalEntry)
                .where(FinanceJournalEntry.source_type == "cod_reconciliation")
            )
            status = check.get(FinanceCodReconciliation, reconciliation_id).status
        assert outcomes
        assert count == 1 == len(journals)
        assert status == "approved"
    finally:
        engine.dispose()
        os.remove(path)
