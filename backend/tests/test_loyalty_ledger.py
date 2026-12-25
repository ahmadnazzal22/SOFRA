"""Direct loyalty-ledger tests on the disposable isolated PostgreSQL database.

Every monetary example uses ``Decimal`` with JOD's three-decimal precision. No
commercial policy is invented here: the tests assert the documented award gate
(delivered **and** trusted local payment confirmation), replay safety and the
append-only history already enforced by the schema.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from threading import Barrier

import pytest
from fastapi import HTTPException
from geoalchemy2.elements import WKTElement
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.authentication import AuthAuditLog
from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.identity import Role, User
from app.models.loyalty import (
    LoyaltyAccount,
    LoyaltyLedgerEntry,
    LoyaltyReviewCase,
    LoyaltyReviewDecision,
    LoyaltyReviewDecisionAuthorization,
    LoyaltyReviewEvent,
)
from app.models.orders import Order
from app.schemas.loyalty import LoyaltyReviewDecisionRequest
from app.services.loyalty.service import (
    decide_review,
    earn_for_order,
    open_admin_review_for_order,
    redeem_for_order,
    reverse_for_order,
)
from tests.ephemeral_postgres import ephemeral_test_database

ZERO = Decimal("0.000")
SUBTOTAL = Decimal("200.000")
DELIVERY_FEE = Decimal("2.000")


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    """A rolled-back session on the ephemeral ``sofra_test`` cluster."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _fixture(session: Session):
    row = session.execute(
        select(
            Branch,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
        )
        .join(BranchItem, BranchItem.branch_id == Branch.id)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            Branch.is_test_data.is_(True),
            Branch.test_data_retired.is_(False),
            Branch.test_service_status == "open",
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == Branch.id,
        )
        .order_by(Branch.id)
        .limit(1)
    ).one_or_none()
    assert row is not None, "the isolated test catalog must contain an open branch"
    return row[0], float(row[1]), float(row[2])


def _user(session: Session) -> User:
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="loyalty-ledger-test-only",
        role_id=None,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _admin(session: Session) -> User:
    role = session.scalar(select(Role).where(Role.key == "admin"))
    if role is None:
        role = Role(key="admin", name="Admin")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="loyalty-review-test-only",
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _authorize(session: Session, admin: User) -> None:
    session.add(
        LoyaltyReviewDecisionAuthorization(
            user_id=admin.id,
            created_by_user_id=admin.id,
            reason="Owner-designated loyalty reviewer for isolated tests",
        )
    )
    session.flush()


def _decision_request(
    decision: str, *, idempotency_key: str = "test-decision-001"
) -> LoyaltyReviewDecisionRequest:
    return LoyaltyReviewDecisionRequest(
        decision=decision,  # type: ignore[arg-type]
        reason="Owner-approved review decision with documented evidence",
        evidence={"source": "isolated_test", "ticket": "SOFRA-TEST-1"},
        idempotency_key=idempotency_key,
    )


def _order(
    session: Session,
    customer: User,
    branch: Branch,
    *,
    status: str,
    payment_status: str,
) -> Order:
    latitude = Decimal("31.9454000")
    longitude = Decimal("35.9284000")
    order = Order(
        customer_id=customer.id,
        branch_id=branch.id,
        store_id=branch.store_id,
        status=status,
        payment_status=payment_status,
        currency="JOD",
        subtotal=SUBTOTAL,
        delivery_fee=DELIVERY_FEE,
        total=SUBTOTAL + DELIVERY_FEE,
        promotion_discount=ZERO,
        delivery_discount=ZERO,
        loyalty_discount=ZERO,
        discount_total=ZERO,
        delivery_address="Loyalty ledger test address",
        latitude=latitude,
        longitude=longitude,
        delivery_location=WKTElement(f"POINT({longitude} {latitude})", srid=4326),
        delivery_fee_source="test_fixture",
        idempotency_key=f"loyalty:{uuid.uuid4()}",
        request_hash=uuid.uuid4().hex,
        is_test_order=True,
    )
    session.add(order)
    session.flush()
    return order


def _account(session: Session, customer_id: uuid.UUID) -> LoyaltyAccount:
    account = session.scalar(
        select(LoyaltyAccount).where(LoyaltyAccount.customer_id == customer_id)
    )
    assert account is not None
    return account


def _order_entries(session: Session, order_id: uuid.UUID) -> list[LoyaltyLedgerEntry]:
    return list(
        session.scalars(
            select(LoyaltyLedgerEntry)
            .where(LoyaltyLedgerEntry.order_id == order_id)
            .order_by(LoyaltyLedgerEntry.created_at, LoyaltyLedgerEntry.id)
        )
    )


def _customer_entries(
    session: Session, customer_id: uuid.UUID
) -> list[LoyaltyLedgerEntry]:
    return list(
        session.scalars(
            select(LoyaltyLedgerEntry)
            .join(LoyaltyAccount, LoyaltyLedgerEntry.account_id == LoyaltyAccount.id)
            .where(LoyaltyAccount.customer_id == customer_id)
            .order_by(LoyaltyLedgerEntry.created_at, LoyaltyLedgerEntry.id)
        )
    )


def test_award_requires_delivery_and_trusted_payment(db_session: Session) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)

    paid_not_received = _order(
        db_session, customer, branch, status="pending", payment_status="paid"
    )
    assert earn_for_order(db_session, paid_not_received) is None

    received_unpaid = _order(
        db_session, customer, branch, status="delivered", payment_status="unpaid"
    )
    assert earn_for_order(db_session, received_unpaid) is None
    assert _customer_entries(db_session, customer.id) == []

    received_unpaid.payment_status = "paid"
    db_session.commit()

    entries = _customer_entries(db_session, customer.id)
    assert len(entries) == 1
    assert entries[0].order_id == received_unpaid.id
    assert entries[0].entry_type == "earn"
    assert entries[0].points == 200
    assert entries[0].balance_after == 200
    assert received_unpaid.currency == "JOD"
    assert received_unpaid.subtotal == SUBTOTAL


def test_confirmation_before_delivery_awards_once_on_receipt(
    db_session: Session,
) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    order = _order(
        db_session, customer, branch, status="pending", payment_status="paid"
    )
    db_session.flush()
    assert _order_entries(db_session, order.id) == []

    order.status = "delivered"
    db_session.flush()
    first = earn_for_order(db_session, order)
    assert first is not None

    replay = earn_for_order(db_session, order)
    assert replay is not None
    assert replay.id == first.id
    # A replayed confirmation event cannot create a second movement.
    order.payment_status = "paid"
    db_session.flush()
    db_session.commit()
    assert len(_order_entries(db_session, order.id)) == 1


def test_confirmation_after_delivery_awards_once_without_duplicate_event(
    db_session: Session,
) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    order = _order(
        db_session, customer, branch, status="delivered", payment_status="unpaid"
    )
    assert earn_for_order(db_session, order) is None

    order.payment_status = "paid"
    db_session.commit()
    entries = _order_entries(db_session, order.id)
    assert len(entries) == 1

    replay = earn_for_order(db_session, order)
    assert replay is not None
    assert replay.id == entries[0].id
    assert len(_order_entries(db_session, order.id)) == 1


def test_redemption_is_idempotent_and_cannot_overspend(db_session: Session) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    earned = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, earned)

    spent_order = _order(
        db_session, customer, branch, status="accepted", payment_status="unpaid"
    )
    first = redeem_for_order(
        db_session,
        customer,
        order_id=spent_order.id,
        requested_points=200,
        subtotal_after_promotions=SUBTOTAL,
        currency="JOD",
    )
    assert first == (200, Decimal("1.000"))

    replay = redeem_for_order(
        db_session,
        customer,
        order_id=spent_order.id,
        requested_points=200,
        subtotal_after_promotions=SUBTOTAL,
        currency="JOD",
    )
    assert replay == first
    assert len(_order_entries(db_session, spent_order.id)) == 1

    db_session.expire_all()
    assert _account(db_session, customer.id).points_balance == 0

    another = _order(
        db_session, customer, branch, status="accepted", payment_status="unpaid"
    )
    with pytest.raises(HTTPException) as caught:
        redeem_for_order(
            db_session,
            customer,
            order_id=another.id,
            requested_points=200,
            subtotal_after_promotions=SUBTOTAL,
            currency="JOD",
        )
    assert caught.value.status_code == 409
    assert _order_entries(db_session, another.id) == []
    assert _account(db_session, customer.id).points_balance == 0


def test_cancel_before_award_reverses_pre_award_benefit_once(
    db_session: Session,
) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    earned = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, earned)

    cancelled = _order(
        db_session, customer, branch, status="accepted", payment_status="unpaid"
    )
    redeem_for_order(
        db_session,
        customer,
        order_id=cancelled.id,
        requested_points=200,
        subtotal_after_promotions=SUBTOTAL,
        currency="JOD",
    )
    cancelled.status = "cancelled"
    db_session.flush()

    assert reverse_for_order(
        db_session, cancelled, reason="cancelled before award"
    ) == 1
    db_session.expire_all()
    assert _account(db_session, customer.id).points_balance == 200
    assert reverse_for_order(
        db_session, cancelled, reason="cancelled before award retry"
    ) == 0
    db_session.expire_all()
    assert _account(db_session, customer.id).points_balance == 200

    entries = _order_entries(db_session, cancelled.id)
    by_type = {entry.entry_type: entry for entry in entries}
    assert set(by_type) == {"redeem", "reverse"}
    assert by_type["reverse"].source_entry_id == by_type["redeem"].id
    assert by_type["reverse"].points == 200
    assert by_type["reverse"].order_id == cancelled.id


def test_partial_and_full_refund_preserve_earned_points(db_session: Session) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    order = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, order)

    # A partial refund leaves the trusted order state paid; no movement follows.
    assert reverse_for_order(db_session, order, reason="partial refund") == 0
    assert [entry.entry_type for entry in _order_entries(db_session, order.id)] == [
        "earn"
    ]
    assert _account(db_session, customer.id).points_balance == 200

    # A full refund changes the local projection, but the award is preserved.
    order.payment_status = "refunded"
    db_session.flush()
    replay = earn_for_order(db_session, order)
    assert replay is not None
    assert reverse_for_order(db_session, order, reason="full refund") == 0
    db_session.expire_all()
    entries = _order_entries(db_session, order.id)
    assert len(entries) == 1
    assert entries[0].entry_type == "earn"
    assert _account(db_session, customer.id).points_balance == 200


def test_ledger_is_linked_source_aware_and_append_only(db_session: Session) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    order = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, order)
    entry = _order_entries(db_session, order.id)[0]

    assert entry.order_id == order.id
    assert entry.idempotency_key == f"order:{order.id}:earn"
    assert entry.reason == f"Order {order.id} received and paid."
    assert entry.balance_after == 200

    with pytest.raises(SQLAlchemyError):
        with db_session.begin_nested():
            db_session.execute(
                text("UPDATE loyalty_ledger_entries SET points = 999 WHERE id = :id"),
                {"id": entry.id},
            )
    with pytest.raises(SQLAlchemyError):
        with db_session.begin_nested():
            db_session.execute(
                text("DELETE FROM loyalty_ledger_entries WHERE id = :id"),
                {"id": entry.id},
            )

    db_session.expire_all()
    entries = _order_entries(db_session, order.id)
    assert len(entries) == 1
    assert entries[0].points == 200
    assert entries[0].balance_after == 200
    assert _account(db_session, customer.id).points_balance == 200


def test_concurrent_confirmations_award_once() -> None:
    """Two sessions race on one order in their own disposable cluster."""
    # A dedicated cluster keeps committed setup rows out of every other test's
    # rolled-back view of the main suite database.
    with ephemeral_test_database() as isolated:
        engine = create_engine(isolated.test_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
        try:
            setup = Session(engine)
            try:
                assert setup.scalar(text("SELECT current_database()")) == "sofra_test"
                branch, _, _ = _fixture(setup)
                customer = _user(setup)
                order = _order(
                    setup,
                    customer,
                    branch,
                    status="delivered",
                    payment_status="unpaid",
                )
                setup.commit()
                customer_id = customer.id
                order_id = order.id
            finally:
                setup.close()

            # Advance the trusted state with Core SQL so no session carries a
            # pending loyalty flag; the workers then race on the same fact.
            confirm = Session(engine)
            try:
                confirm.execute(
                    text("UPDATE orders SET payment_status = 'paid' WHERE id = :id"),
                    {"id": order_id},
                )
                confirm.commit()
            finally:
                confirm.close()

            barrier = Barrier(2)
            errors: list[Exception] = []

            def worker() -> None:
                session = Session(engine)
                try:
                    barrier.wait(timeout=15)
                    current = session.get(Order, order_id)
                    assert current is not None
                    earn_for_order(session, current)
                    session.commit()
                except Exception as exc:  # collected and asserted below
                    errors.append(exc)
                    session.rollback()
                finally:
                    session.close()

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker) for _ in range(2)]
                for future in futures:
                    future.result()

            assert errors == []

            verify = Session(engine)
            try:
                entries = list(
                    verify.scalars(
                        select(LoyaltyLedgerEntry).where(
                            LoyaltyLedgerEntry.order_id == order_id
                        )
                    )
                )
                assert len(entries) == 1
                account = verify.scalar(
                    select(LoyaltyAccount).where(
                        LoyaltyAccount.customer_id == customer_id
                    )
                )
                assert account is not None
                assert account.points_balance == 200
            finally:
                verify.close()
        finally:
            engine.dispose()


def test_admin_review_case_is_pending_idempotent_and_append_only(
    db_session: Session,
) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    order = _order(
        db_session, customer, branch, status="accepted", payment_status="unpaid"
    )
    order.status = "cancelled"
    db_session.flush()

    first = open_admin_review_for_order(
        db_session,
        order,
        reason="عميل غير راضٍ",
        actor_user_id=customer.id,
        source="customer_cancellation_after_acceptance",
    )
    replay = open_admin_review_for_order(
        db_session,
        order,
        reason="a different later text",
        actor_user_id=customer.id,
        source="retry",
    )
    assert replay.id == first.id
    assert first.status == "pending"
    assert first.original_reason == "عميل غير راضٍ"
    assert first.evidence["review_permission_status"] == "not_approved"
    assert first.evidence["points_withdrawal"] == "not_applied"

    cases = list(
        db_session.scalars(
            select(LoyaltyReviewCase).where(LoyaltyReviewCase.order_id == order.id)
        )
    )
    events = list(
        db_session.scalars(
            select(LoyaltyReviewEvent).where(LoyaltyReviewEvent.case_id == first.id)
        )
    )
    assert len(cases) == 1
    assert len(events) == 1
    assert events[0].event_type == "opened"
    assert events[0].idempotency_key == f"loyalty-review-open:{order.id}"
    assert _order_entries(db_session, order.id) == []

    with pytest.raises(SQLAlchemyError):
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "UPDATE loyalty_review_cases SET status = 'approved' "
                    "WHERE id = :id"
                ),
                {"id": first.id},
            )
    with pytest.raises(SQLAlchemyError):
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "DELETE FROM loyalty_review_events WHERE id = :id"
                ),
                {"id": events[0].id},
            )


def test_open_review_preserves_awarded_points_without_withdrawal(
    db_session: Session,
) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    order = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, order)
    order.status = "cancelled"
    db_session.flush()

    case = open_admin_review_for_order(
        db_session, order, reason="unjustified cancellation"
    )
    assert case.status == "pending"

    assert reverse_for_order(db_session, order, reason="review pending") == 0
    db_session.expire_all()
    entries = _order_entries(db_session, order.id)
    assert [entry.entry_type for entry in entries] == ["earn"]
    assert _account(db_session, customer.id).points_balance == 200


def _earned_review_case(db_session: Session):
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    admin = _admin(db_session)
    _authorize(db_session, admin)
    order = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn = earn_for_order(db_session, order)
    assert earn is not None
    order.status = "cancelled"
    db_session.flush()
    case = open_admin_review_for_order(
        db_session, order, reason="cancellation awaiting owner-defined review"
    )
    db_session.flush()
    return customer, admin, order, case, earn


def test_keep_points_decision_closes_case_without_reversal(db_session: Session) -> None:
    customer, admin, order, case, earn = _earned_review_case(db_session)
    before = _account(db_session, customer.id).points_balance

    decision = decide_review(
        db_session, admin, case.id, _decision_request("KEEP_POINTS")
    )

    assert decision.decision == "KEEP_POINTS"
    assert decision.reversal_entry_id is None
    db_session.expire_all()
    assert db_session.get(LoyaltyReviewCase, case.id).status == "keep_points"
    assert _account(db_session, customer.id).points_balance == before == 200
    assert [entry.entry_type for entry in _order_entries(db_session, order.id)] == [
        "earn"
    ]
    audit = db_session.scalars(
        select(AuthAuditLog).where(
            AuthAuditLog.event_type == "loyalty.admin_review_decision_recorded",
            AuthAuditLog.subject_user_id == customer.id,
        )
    ).all()
    assert len(audit) == 1
    assert audit[0].details["decision"] == "KEEP_POINTS"
    assert audit[0].details["reversal_entry_id"] is None
    del earn


def test_reverse_points_decision_posts_one_linked_reversal(db_session: Session) -> None:
    customer, admin, order, case, earn = _earned_review_case(db_session)

    decision = decide_review(
        db_session, admin, case.id, _decision_request("REVERSE_POINTS")
    )

    assert decision.decision == "REVERSE_POINTS"
    assert decision.reversal_entry_id is not None
    db_session.expire_all()
    entries = _order_entries(db_session, order.id)
    by_type = {entry.entry_type: entry for entry in entries}
    assert set(by_type) == {"earn", "reverse"}
    reversal = by_type["reverse"]
    assert reversal.points == -earn.points
    assert reversal.source_entry_id == earn.id
    assert reversal.order_id == order.id
    assert reversal.id == decision.reversal_entry_id
    assert _account(db_session, customer.id).points_balance == 0
    assert db_session.get(LoyaltyReviewCase, case.id).status == "reversed_points"

    events = list(
        db_session.scalars(
            select(LoyaltyReviewEvent).where(LoyaltyReviewEvent.case_id == case.id)
        )
    )
    assert sorted(event.event_type for event in events) == ["opened", "reverse_points"]
    audit = db_session.scalars(
        select(AuthAuditLog).where(
            AuthAuditLog.event_type == "loyalty.points_reversed",
            AuthAuditLog.subject_user_id == customer.id,
        )
    ).all()
    assert len(audit) == 1
    assert audit[0].details["reversal_entry_id"] == str(reversal.id)
    assert audit[0].details["source_entry_id"] == str(earn.id)


def test_review_decision_replay_and_conflicting_decision_are_safe(
    db_session: Session,
) -> None:
    _, admin, _, case, _ = _earned_review_case(db_session)
    first = decide_review(
        db_session,
        admin,
        case.id,
        _decision_request("REVERSE_POINTS", idempotency_key="decision-first-1"),
    )
    replay = decide_review(
        db_session,
        admin,
        case.id,
        _decision_request("REVERSE_POINTS", idempotency_key="decision-replay-1"),
    )
    assert replay.id == first.id
    assert replay.reversal_entry_id == first.reversal_entry_id

    with pytest.raises(HTTPException) as conflict:
        decide_review(
            db_session,
            admin,
            case.id,
            _decision_request("KEEP_POINTS", idempotency_key="decision-conflict-1"),
        )
    assert conflict.value.status_code == 409

    decisions = list(
        db_session.scalars(
            select(LoyaltyReviewDecision).where(
                LoyaltyReviewDecision.case_id == case.id
            )
        )
    )
    reversals = [
        entry
        for entry in _order_entries(db_session, case.order_id)
        if entry.entry_type == "reverse"
    ]
    assert len(decisions) == 1
    assert len(reversals) == 1


def test_unauthorized_admin_cannot_decide_review(db_session: Session) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    admin = _admin(db_session)
    order = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, order)
    order.status = "cancelled"
    db_session.flush()
    case = open_admin_review_for_order(db_session, order, reason="unjustified")

    with pytest.raises(HTTPException) as denied:
        decide_review(db_session, admin, case.id, _decision_request("REVERSE_POINTS"))
    assert denied.value.status_code == 403

    with pytest.raises(HTTPException) as customer_denied:
        decide_review(
            db_session, customer, case.id, _decision_request("REVERSE_POINTS")
        )
    assert customer_denied.value.status_code == 403

    assert [entry.entry_type for entry in _order_entries(db_session, order.id)] == [
        "earn"
    ]
    assert db_session.get(LoyaltyReviewCase, case.id).status == "pending"


def test_reversal_only_touches_the_reviewed_order(db_session: Session) -> None:
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    admin = _admin(db_session)
    _authorize(db_session, admin)
    reviewed = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    other = _order(
        db_session, customer, branch, status="delivered", payment_status="paid"
    )
    earn_for_order(db_session, reviewed)
    other_earn = earn_for_order(db_session, other)
    assert other_earn is not None
    reviewed.status = "cancelled"
    db_session.flush()
    case = open_admin_review_for_order(db_session, reviewed, reason="reviewed order")

    decide_review(db_session, admin, case.id, _decision_request("REVERSE_POINTS"))

    reviewed_entries = _order_entries(db_session, reviewed.id)
    other_entries = _order_entries(db_session, other.id)
    assert {entry.entry_type for entry in reviewed_entries} == {"earn", "reverse"}
    assert [entry.entry_type for entry in other_entries] == ["earn"]
    assert other_entries[0].points == other_earn.points
    assert _account(db_session, customer.id).points_balance == other_earn.points


def test_financial_refund_replay_does_not_change_awarded_loyalty(
    db_session: Session,
) -> None:
    customer, _, order, _, _ = _earned_review_case(db_session)
    before = _account(db_session, customer.id).points_balance

    assert reverse_for_order(db_session, order, reason="financial refund") == 0

    db_session.expire_all()
    assert [entry.entry_type for entry in _order_entries(db_session, order.id)] == [
        "earn"
    ]
    assert _account(db_session, customer.id).points_balance == before


def test_concurrent_decisions_post_exactly_one_reversal() -> None:
    with ephemeral_test_database() as isolated:
        engine = create_engine(isolated.test_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
        try:
            setup = Session(engine)
            try:
                assert setup.scalar(text("SELECT current_database()")) == "sofra_test"
                branch, _, _ = _fixture(setup)
                customer = _user(setup)
                admin = _admin(setup)
                _authorize(setup, admin)
                order = _order(
                    setup,
                    customer,
                    branch,
                    status="delivered",
                    payment_status="paid",
                )
                earn_for_order(setup, order)
                order.status = "cancelled"
                setup.flush()
                case = open_admin_review_for_order(
                    setup, order, reason="concurrent decision test"
                )
                setup.commit()
                case_id = case.id
                admin_id = admin.id
                customer_id = customer.id
                order_id = order.id
            finally:
                setup.close()

            barrier = Barrier(2)
            errors: list[Exception] = []

            def worker() -> None:
                session = Session(engine)
                try:
                    actor = session.get(User, admin_id)
                    assert actor is not None
                    barrier.wait(timeout=15)
                    decide_review(
                        session,
                        actor,
                        case_id,
                        _decision_request(
                            "REVERSE_POINTS", idempotency_key="concurrent-decision"
                        ),
                    )
                    session.commit()
                except Exception as exc:
                    errors.append(exc)
                    session.rollback()
                finally:
                    session.close()

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker) for _ in range(2)]
                for future in futures:
                    future.result()

            verify = Session(engine)
            try:
                decisions = list(
                    verify.scalars(
                        select(LoyaltyReviewDecision).where(
                            LoyaltyReviewDecision.case_id == case_id
                        )
                    )
                )
                reversals = list(
                    verify.scalars(
                        select(LoyaltyLedgerEntry).where(
                            LoyaltyLedgerEntry.order_id == order_id,
                            LoyaltyLedgerEntry.entry_type == "reverse",
                        )
                    )
                )
                account = verify.scalar(
                    select(LoyaltyAccount).where(
                        LoyaltyAccount.customer_id == customer_id
                    )
                )
                assert len(decisions) == 1
                assert len(reversals) == 1
                assert account is not None
                assert account.points_balance == 0
                assert errors == []
            finally:
                verify.close()
        finally:
            engine.dispose()


def test_review_decision_payload_rejects_unknown_vocabulary() -> None:
    with pytest.raises(ValidationError):
        _decision_request("DELETE_POINTS")
