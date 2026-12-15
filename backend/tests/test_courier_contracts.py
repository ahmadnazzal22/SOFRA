"""Courier offers, explicit availability and COD cash custody contracts.

Every test runs on the disposable ``sofra_test`` database. No migration is
applied here: the models and the additive migration are verified separately.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.courier import (
    CourierCashSettlement,
    CourierCodDestination,
    CourierOffer,
    CourierProfile,
)
from app.models.delivery import OrderDelivery
from app.models.finance import FinanceCodCollection
from app.models.identity import User
from app.models.orders import Order
from app.scripts.seed_global_roles import seed_global_roles
from app.services import courier_ops
from app.services import delivery_tracking as tracking
from app.services.finance.service import FinanceService
from app.services.money import quantize_money
from tests.test_delivery_tracking import (
    _fixture,
    _order,
    _ready_order,
    _role,
    _store_member,
    _user,
)


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"
        seed_global_roles(session)
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture(autouse=True)
def active_cod_destination(db_session: Session) -> dict:
    """Every settlement test starts with one operator-supplied destination.

    No real beneficiary data is seeded: the reference is an opaque test handle
    and the fixture is rolled back with the test transaction.
    """
    admin = _user(db_session, _role(db_session, "admin"))
    row = courier_ops.register_destination(
        db_session,
        admin,
        label="Operator test destination",
        destination_ref="OPAQUE-TEST-DESTINATION-1",
    )
    return courier_ops.activate_destination(db_session, admin, row["id"])


def _context(session: Session):
    branch, item, latitude, longitude = _fixture(session)
    customer = _user(session, _role(session, "customer"))
    staff = _store_member(session, branch.store_id)
    courier = _user(session, _role(session, "courier"))
    return branch, item, latitude, longitude, customer, staff, courier


def _ready(session: Session, branch, item, customer, staff, latitude, longitude):
    order = _order(
        session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(session, order, staff)
    return order


def _mark_cod(session: Session, order, key: str | None = None):
    return FinanceService(session, actor="courier-contracts").create_payment_intent(
        order_id=order.id,
        idempotency_key=key or f"cod:{uuid.uuid4()}",
        method="cod",
    )


def _collect_direct(
    session: Session, order, courier: User, amount: Decimal
) -> FinanceCodCollection:
    """Insert a historical collection without posting a journal.

    Wallet arithmetic and the offer gate are what these tests exercise; the
    journal posting path has its own coverage in the finance suite.
    """
    row = FinanceCodCollection(
        order_id=order.id,
        courier_id=courier.id,
        expected_amount=amount,
        collected_amount=amount,
        currency="JOD",
        status="collected",
        collected_at=datetime.now(timezone.utc),
    )
    session.add(row)
    session.flush()
    return row


# --------------------------------------------------------------------------
# Offers
# --------------------------------------------------------------------------


def test_assignment_creates_one_explicit_offer_and_accepts_it(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )

    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offers = courier_ops.list_offers(db_session, courier)
    assert len(offers) == 1
    offer = offers[0]
    assert offer["status"] == "pending"
    assert offer["delivery_address"] == order.delivery_address
    assert "customer" not in {key.split("_")[0] for key in offer}

    accepted = tracking.accept_offer(db_session, courier, offer["id"])
    assert accepted.state == "assigned"
    assert accepted.courier.id == courier.id

    stored = db_session.get(CourierOffer, offer["id"])
    assert stored is not None
    assert stored.status == "accepted"
    assert stored.responded_at is not None
    assert stored.accepted_delivery_id is not None

    # Retried acceptance is idempotent and does not create another row.
    again = tracking.accept_offer(db_session, courier, offer["id"])
    assert again.state == "assigned"
    assert (
        db_session.scalar(
            select(CourierOffer).where(CourierOffer.order_id == order.id)
        ).id
        == stored.id
    )


def test_other_courier_cannot_accept_an_offer_they_cannot_see(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    other = _user(db_session, _role(db_session, "courier"))
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]

    with pytest.raises(HTTPException) as denied:
        tracking.accept_offer(db_session, other, offer["id"])
    assert denied.value.status_code == 404

    with pytest.raises(HTTPException) as wrong_order:
        tracking.accept_delivery(db_session, other, order.id)
    assert wrong_order.value.status_code == 403


def test_reassignment_closes_the_previous_live_offer(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    replacement = _user(db_session, _role(db_session, "courier"))
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    first = courier_ops.list_offers(db_session, courier)[0]

    tracking.assign_courier(db_session, staff, order.id, replacement.id)
    assert courier_ops.list_offers(db_session, courier) == []
    second = courier_ops.list_offers(db_session, replacement)[0]
    assert second["id"] != first["id"]

    # The old offer can never be accepted after reassignment.
    with pytest.raises(HTTPException) as stale:
        tracking.accept_offer(db_session, courier, first["id"])
    assert stale.value.status_code == 409

    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(
                CourierOffer(
                    order_id=order.id,
                    courier_id=courier.id,
                    created_by_user_id=staff.id,
                    status="pending",
                )
            )
            db_session.flush()


def test_cancelling_the_order_closes_live_offers(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]

    from app.services.delivery_state import cancel_delivery_for_order

    cancel_delivery_for_order(db_session, order.id)
    stored = db_session.get(CourierOffer, offer["id"])
    assert stored is not None
    assert stored.status == "cancelled"
    assert stored.cancelled_at is not None
    with pytest.raises(HTTPException) as gone:
        tracking.accept_offer(db_session, courier, offer["id"])
    assert gone.value.status_code == 409


# --------------------------------------------------------------------------
# Availability
# --------------------------------------------------------------------------


def test_new_profiles_default_offline_and_offline_blocks_new_offers(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    # Simulate an account created without an explicit availability decision.
    profile = db_session.get(CourierProfile, courier.id)
    assert profile is not None
    profile.availability = "offline"
    db_session.flush()

    with pytest.raises(HTTPException) as blocked:
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert blocked.value.status_code == 409
    assert blocked.value.headers["X-Sofra-Reason"] == "courier_offline"
    assert db_session.scalar(select(OrderDelivery)) is None

    snapshot = courier_ops.set_availability(db_session, courier, "online")
    assert snapshot["status"] == "online"
    assert snapshot["receiving_offers"] is True

    tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert len(courier_ops.list_offers(db_session, courier)) == 1


def test_offline_courier_cannot_accept_a_pending_offer(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]

    courier_ops.set_availability(db_session, courier, "offline")
    with pytest.raises(HTTPException) as blocked:
        tracking.accept_offer(db_session, courier, offer["id"])
    assert blocked.value.status_code == 409
    assert "offline" in str(blocked.value.detail)

    courier_ops.set_availability(db_session, courier, "online")
    tracking.accept_offer(db_session, courier, offer["id"])
    accepted = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert accepted is not None
    assert accepted.accepted_by_user_id == courier.id


def test_going_offline_never_cancels_an_active_task(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    tracking.accept_offer(db_session, courier, offer["id"])
    tracking.pickup_order(db_session, courier, order.id)

    courier_ops.set_availability(db_session, courier, "offline")
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None
    assert delivery.state == "picked_up"
    assert delivery.cancelled_at is None
    listed = tracking.list_courier_deliveries(db_session, courier)
    assert [row.order_id for row in listed] == [order.id]

    # And no new offer can be issued while offline.
    second = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    with pytest.raises(HTTPException) as blocked:
        tracking.assign_courier(db_session, staff, second.id, courier.id)
    assert blocked.value.status_code == 409


def test_suspended_courier_is_rejected_even_when_online(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    courier.status = "suspended"
    db_session.flush()
    with pytest.raises(HTTPException) as blocked:
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert blocked.value.status_code == 422
    assert "not an active courier" in str(blocked.value.detail)


# --------------------------------------------------------------------------
# COD collection and custody
# --------------------------------------------------------------------------


def _delivered_cod_order(session: Session):
    branch, item, latitude, longitude, customer, staff, courier = _context(session)
    order = _ready(session, branch, item, customer, staff, latitude, longitude)
    FinanceService(session, actor="courier-contracts").seed_chart()
    _mark_cod(session, order)
    tracking.assign_courier(session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(session, courier)[0]
    tracking.accept_offer(session, courier, offer["id"])
    tracking.pickup_order(session, courier, order.id)
    tracking.complete_delivery(session, courier, order.id, None)
    return order, courier


def test_delivery_completion_is_not_collection(db_session: Session) -> None:
    order, courier = _delivered_cod_order(db_session)
    assert (
        db_session.scalar(
            select(FinanceCodCollection).where(
                FinanceCodCollection.order_id == order.id
            )
        )
        is None
    )
    due = courier_ops.list_due_cod(db_session, courier)
    assert [row["order_id"] for row in due] == [order.id]
    assert due[0]["collected"] is False
    assert courier_ops.wallet_balance(db_session, courier.id) == Decimal("0.000")


def test_due_cod_filters_before_limit_and_excludes_collected(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    FinanceService(db_session, actor="courier-contracts").seed_chart()
    cod = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    non_cod = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    collected = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    _mark_cod(db_session, cod)
    _mark_cod(db_session, collected)
    _collect_direct(db_session, collected, courier, collected.total)

    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            OrderDelivery(
                order_id=cod.id,
                courier_id=courier.id,
                assigned_by_user_id=staff.id,
                state="delivered",
                delivered_at=now,
            ),
            OrderDelivery(
                order_id=non_cod.id,
                courier_id=courier.id,
                assigned_by_user_id=staff.id,
                state="delivered",
                delivered_at=now + timedelta(hours=1),
            ),
            OrderDelivery(
                order_id=collected.id,
                courier_id=courier.id,
                assigned_by_user_id=staff.id,
                state="delivered",
                delivered_at=now + timedelta(hours=2),
            ),
        ]
    )
    db_session.flush()

    due = courier_ops.list_due_cod(db_session, courier, limit=1)
    assert [row["order_id"] for row in due] == [cod.id]
    assert all(row["collected"] is False for row in due)


def test_collection_requires_delivery_and_cod_method(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    tracking.accept_offer(db_session, courier, offer["id"])

    # Non-COD order: there is no cash to collect, regardless of delivery state.
    with pytest.raises(HTTPException) as not_cod:
        courier_ops.record_cod_collection(
            db_session,
            courier,
            order_id=order.id,
            amount=order.total,
        )
    assert not_cod.value.status_code == 409

    _mark_cod(db_session, order)
    with pytest.raises(HTTPException) as early:
        courier_ops.record_cod_collection(
            db_session,
            courier,
            order_id=order.id,
            amount=order.total,
        )
    assert early.value.status_code == 409
    assert early.value.headers["X-Sofra-Reason"] == "delivery_not_completed"


def test_collection_is_unique_and_uses_the_order_total(db_session: Session) -> None:
    order, courier = _delivered_cod_order(db_session)
    first = courier_ops.record_cod_collection(
        db_session, courier, order_id=order.id, amount=order.total
    )
    assert first["idempotent_replay"] is False
    replay = courier_ops.record_cod_collection(
        db_session, courier, order_id=order.id, amount=order.total
    )
    assert replay["id"] == first["id"]
    assert replay["idempotent_replay"] is True
    assert (
        len(
            db_session.scalars(
                select(FinanceCodCollection).where(
                    FinanceCodCollection.order_id == order.id
                )
            ).all()
        )
        == 1
    )
    assert courier_ops.wallet_balance(db_session, courier.id) == order.total
    stored_order = db_session.get(Order, order.id)
    assert stored_order is not None and stored_order.payment_status == "paid"

    # A replay is returned before amount validation; a first collection with a
    # different amount is refused on a separate delivered COD order.
    other_order, other_courier = _delivered_cod_order(db_session)
    mismatch = quantize_money(other_order.total + Decimal("0.001"), "JOD")
    with pytest.raises(HTTPException) as rejected:
        courier_ops.record_cod_collection(
            db_session,
            other_courier,
            order_id=other_order.id,
            amount=mismatch,
        )
    assert rejected.value.status_code == 422


def test_only_the_assigned_courier_may_record_cash(db_session: Session) -> None:
    order, courier = _delivered_cod_order(db_session)
    other = _user(db_session, _role(db_session, "courier"))
    with pytest.raises(HTTPException) as denied:
        courier_ops.record_cod_collection(
            db_session, other, order_id=order.id, amount=order.total
        )
    assert denied.value.status_code == 403


# --------------------------------------------------------------------------
# Wallet ceiling and authorized release
# --------------------------------------------------------------------------


def _blocked_courier(db_session: Session, amount: str):
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(
        db_session, branch, item, customer, staff, latitude, longitude
    )
    _collect_direct(db_session, order, courier, Decimal(amount))
    return courier


def test_wallet_ceiling_blocks_new_offers_but_not_accepted_tasks(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    first = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, first.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    tracking.accept_offer(db_session, courier, offer["id"])

    _collect_direct(db_session, first, courier, Decimal("50.000"))
    assert courier_ops.wallet_balance(db_session, courier.id) == Decimal("50.000")

    second = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    with pytest.raises(HTTPException) as blocked:
        tracking.assign_courier(db_session, staff, second.id, courier.id)
    assert blocked.value.status_code == 409
    assert blocked.value.headers["X-Sofra-Reason"] == "cod_wallet_limit"

    # The already accepted task is untouched by the block.
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == first.id)
    )
    assert delivery is not None and delivery.state == "assigned"
    assert delivery.cancelled_at is None

    snapshot = courier_ops.availability_snapshot(db_session, courier)
    assert snapshot["receiving_offers"] is False
    assert "cod_wallet_limit" in snapshot["blocked_reasons"]


def test_balance_above_the_ceiling_stays_blocked(db_session: Session) -> None:
    courier = _blocked_courier(db_session, "55.000")
    snapshot = courier_ops.availability_snapshot(db_session, courier)
    assert snapshot["wallet"]["balance"] == Decimal("55.000")
    assert snapshot["receiving_offers"] is False
    assert snapshot["wallet_blocked"] is False  # latched lazily on the next gate


def test_pending_settlement_does_not_release_the_block(db_session: Session) -> None:
    courier = _blocked_courier(db_session, "50.000")
    # Latch the block through the offer gate.
    branch, item, latitude, longitude, customer, staff = _context(db_session)[:6]
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    with pytest.raises(HTTPException):
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert db_session.get(CourierProfile, courier.id).wallet_blocked is True

    pending = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal("50.000"),
        transfer_reference="BANK-1",
        note=None,
        idempotency_key="settle:pending:1",
    )
    assert pending["status"] == "pending"
    assert pending["wallet_balance"] == Decimal("50.000")
    assert pending["wallet_blocked"] is True

    replay = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal("50.000"),
        transfer_reference="BANK-1",
        note=None,
        idempotency_key="settle:pending:1",
    )
    assert replay["id"] == pending["id"]
    assert replay["idempotent_replay"] is True


def _release_case(db_session: Session, settled: str) -> tuple[bool, Decimal]:
    courier = _blocked_courier(db_session, "50.000")
    branch, item, latitude, longitude, customer, staff = _context(db_session)[:6]
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    with pytest.raises(HTTPException):
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert db_session.get(CourierProfile, courier.id).wallet_blocked is True

    settlement = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal(settled),
        transfer_reference="BANK-2",
        note=None,
        idempotency_key=f"settle:{settled}",
    )
    assert settlement["wallet_blocked"] is True
    admin = _user(db_session, _role(db_session, "admin"))
    confirmed = courier_ops.confirm_settlement(db_session, admin, settlement["id"])
    return confirmed["wallet_blocked"], confirmed["wallet_balance"]


def test_confirmed_settlement_below_one_releases_the_block(
    db_session: Session,
) -> None:
    blocked, balance = _release_case(db_session, "50.000")
    assert balance == Decimal("0.000")
    assert blocked is False


def test_confirmed_settlement_leaving_exactly_one_keeps_the_block(
    db_session: Session,
) -> None:
    blocked, balance = _release_case(db_session, "49.000")
    assert balance == Decimal("1.000")
    assert blocked is True


def test_confirmed_settlement_leaving_more_than_one_keeps_the_block(
    db_session: Session,
) -> None:
    blocked, balance = _release_case(db_session, "48.750")
    assert balance == Decimal("1.250")
    assert blocked is True


def test_rejected_settlement_changes_nothing(db_session: Session) -> None:
    courier = _blocked_courier(db_session, "50.000")
    branch, item, latitude, longitude, customer, staff = _context(db_session)[:6]
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    with pytest.raises(HTTPException):
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    settlement = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal("50.000"),
        transfer_reference=None,
        note="cash",
        idempotency_key="settle:rejected",
    )
    admin = _user(db_session, _role(db_session, "admin"))
    rejected = courier_ops.reject_settlement(
        db_session, admin, settlement["id"], "unverified"
    )
    assert rejected["status"] == "rejected"
    assert rejected["wallet_balance"] == Decimal("50.000")
    assert rejected["wallet_blocked"] is True
    profile = db_session.get(CourierProfile, courier.id)
    assert profile is not None and profile.wallet_blocked is True


def test_zero_or_over_balance_settlement_is_refused(db_session: Session) -> None:
    courier = _blocked_courier(db_session, "50.000")
    for amount in (Decimal("0.000"), Decimal("50.001")):
        with pytest.raises(HTTPException) as refused:
            courier_ops.create_settlement(
                db_session,
                courier,
                amount=amount,
                transfer_reference=None,
                note=None,
                idempotency_key=f"settle:invalid:{amount}",
            )
        assert refused.value.status_code in {409, 422}


def test_courier_cannot_confirm_their_own_settlement(db_session: Session) -> None:
    courier = _blocked_courier(db_session, "50.000")
    settlement = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal("10.000"),
        transfer_reference=None,
        note=None,
        idempotency_key="settle:self",
    )
    with pytest.raises(HTTPException) as denied:
        courier_ops.confirm_settlement(db_session, courier, settlement["id"])
    assert denied.value.status_code == 403

    # An admin who created it personally cannot confirm it either.
    admin = _user(db_session, _role(db_session, "admin"))
    other_admin = _user(db_session, _role(db_session, "admin"))
    created = CourierCashSettlement(
        courier_id=courier.id,
        amount=Decimal("10.000"),
        currency="JOD",
        status="pending",
        idempotency_key="settle:admin-created",
        created_by_user_id=admin.id,
    )
    db_session.add(created)
    db_session.flush()
    with pytest.raises(HTTPException) as self_confirm:
        courier_ops.confirm_settlement(db_session, admin, created.id)
    assert self_confirm.value.status_code == 403
    # A different authorized admin can still process it.
    result = courier_ops.confirm_settlement(db_session, other_admin, created.id)
    assert result["status"] == "confirmed"


def test_wallet_snapshot_lists_collections_and_confirmed_settlements(
    db_session: Session,
) -> None:
    courier = _blocked_courier(db_session, "50.000")
    settlement = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal("20.000"),
        transfer_reference="REF-9",
        note=None,
        idempotency_key="settle:snapshot",
    )
    admin = _user(db_session, _role(db_session, "admin"))
    courier_ops.confirm_settlement(db_session, admin, settlement["id"])

    wallet = courier_ops.wallet_snapshot(db_session, courier)
    assert wallet["balance"] == Decimal("30.000")
    assert wallet["currency"] == "JOD"
    assert wallet["limit"] == Decimal("50.000")
    assert wallet["release_threshold"] == Decimal("1.000")
    kinds = {row["kind"] for row in wallet["transactions"]}
    assert kinds == {"cod_collection", "cash_settlement"}


def test_availability_requires_a_courier_account(db_session: Session) -> None:
    customer = _user(db_session, _role(db_session, "customer"))
    with pytest.raises(HTTPException) as denied:
        courier_ops.set_availability(db_session, customer, "online")
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as read_denied:
        courier_ops.availability_snapshot(db_session, customer)
    assert read_denied.value.status_code == 403


# --------------------------------------------------------------------------
# Destination custody and exact policy boundaries
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("amount", "blocked"),
    (("49.999", False), ("50.000", True), ("50.001", True)),
)
def test_wallet_ceiling_exact_boundaries(
    db_session: Session, amount: str, blocked: bool
) -> None:
    courier = _blocked_courier(db_session, amount)
    courier_ops.set_availability(db_session, courier, "online")
    assert courier_ops.wallet_balance(db_session, courier.id) == Decimal(amount)
    if blocked:
        with pytest.raises(HTTPException) as refused:
            courier_ops.assert_can_receive_offer(db_session, courier)
        assert refused.value.status_code == 409
        assert refused.value.headers["X-Sofra-Reason"] == "cod_wallet_limit"
    else:
        profile = courier_ops.assert_can_receive_offer(db_session, courier)
        assert profile.wallet_blocked is False


@pytest.mark.parametrize(
    ("settled", "released", "remaining"),
    (("49.000", False, "1.000"), ("49.001", True, "0.999")),
)
def test_release_threshold_exact_boundaries(
    db_session: Session, settled: str, released: bool, remaining: str
) -> None:
    courier = _blocked_courier(db_session, "50.000")
    courier_ops.set_availability(db_session, courier, "online")
    with pytest.raises(HTTPException):
        courier_ops.assert_can_receive_offer(db_session, courier)
    assert db_session.get(CourierProfile, courier.id).wallet_blocked is True

    settlement = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal(settled),
        transfer_reference=None,
        note=None,
        idempotency_key=f"boundary:settle:{settled}",
    )
    admin = _user(db_session, _role(db_session, "admin"))
    confirmed = courier_ops.confirm_settlement(db_session, admin, settlement["id"])
    assert confirmed["wallet_blocked"] is not released
    assert confirmed["wallet_balance"] == Decimal(remaining)


def test_destination_versions_are_history_and_settlement_is_snapshotted(
    db_session: Session, active_cod_destination: dict
) -> None:
    admin = _user(db_session, _role(db_session, "admin"))
    second = courier_ops.register_destination(
        db_session,
        admin,
        label="Operator destination v2",
        destination_ref="OPAQUE-TEST-DESTINATION-2",
    )
    activated = courier_ops.activate_destination(db_session, admin, second["id"])
    assert activated["version"] == 2
    assert activated["status"] == "active"

    history = courier_ops.list_destinations(db_session, admin)
    assert [(row["version"], row["status"]) for row in history] == [
        (2, "active"),
        (1, "retired"),
    ]
    old = db_session.get(CourierCodDestination, active_cod_destination["id"])
    assert old is not None and old.retired_at is not None

    courier = _blocked_courier(db_session, "10.000")
    settlement = courier_ops.create_settlement(
        db_session,
        courier,
        amount=Decimal("10.000"),
        transfer_reference=None,
        note=None,
        idempotency_key="settle:destination:v2",
    )
    assert settlement["destination_version_id"] == second["id"]
    assert settlement["destination_snapshot"]["version"] == 2
    assert settlement["destination_snapshot"]["destination_ref"] == (
        "OPAQUE-TEST-DESTINATION-2"
    )

    # Re-activating an older version never rewrites a declared settlement.
    courier_ops.activate_destination(db_session, admin, old.id)
    stored = db_session.get(CourierCashSettlement, settlement["id"])
    assert stored is not None
    assert stored.destination_snapshot["destination_ref"] == (
        "OPAQUE-TEST-DESTINATION-2"
    )


def test_settlement_refuses_when_no_destination_is_active(
    db_session: Session, active_cod_destination: dict
) -> None:
    row = db_session.get(CourierCodDestination, active_cod_destination["id"])
    assert row is not None
    row.status = "retired"
    db_session.flush()
    courier = _blocked_courier(db_session, "5.000")
    with pytest.raises(HTTPException) as refused:
        courier_ops.create_settlement(
            db_session,
            courier,
            amount=Decimal("5.000"),
            transfer_reference=None,
            note=None,
            idempotency_key="settle:no-destination",
        )
    assert refused.value.status_code == 409
    assert refused.value.headers["X-Sofra-Reason"] == "cod_destination_missing"


# --------------------------------------------------------------------------
# Reject / redistribution / expiry (94187-94189)
# --------------------------------------------------------------------------


def test_reject_offer_marks_rejected_and_is_idempotent(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]

    result = tracking.reject_offer(db_session, courier, offer["id"])
    assert result["status"] == "rejected"
    assert result["id"] == offer["id"]

    again = tracking.reject_offer(db_session, courier, offer["id"])
    assert again["status"] == "rejected"

    offers = courier_ops.list_offers(db_session, courier)
    assert offers == []
    row = db_session.get(CourierOffer, offer["id"])
    assert row is not None and row.status == "rejected" and row.responded_at is not None


def test_rejected_offer_cannot_be_accepted(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    tracking.reject_offer(db_session, courier, offer["id"])
    with pytest.raises(HTTPException) as exc:
        tracking.accept_offer(db_session, courier, offer["id"])
    assert exc.value.status_code == 409


def test_reject_redistributes_to_next_eligible_courier(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    courier2 = _user(db_session, _role(db_session, "courier"))
    courier_ops.set_availability(db_session, courier2, "online")
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]

    result = tracking.reject_offer(db_session, courier, offer["id"])
    assert result["status"] == "rejected"
    assert result.get("redistributed") is True
    assert str(courier2.id) == str(result.get("redistributed_courier_id"))

    offers2 = courier_ops.list_offers(db_session, courier2)
    assert len(offers2) == 1
    assert offers2[0]["order_id"] == order.id
    delivery = db_session.scalar(select(OrderDelivery).where(OrderDelivery.order_id == order.id))
    assert delivery is not None
    assert delivery.courier_id == courier2.id
    assert delivery.accepted_at is None


def test_expired_offer_is_marked_and_redistributed(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOFRA_OFFER_TTL_SECONDS", "1")
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    courier2 = _user(db_session, _role(db_session, "courier"))
    courier_ops.set_availability(db_session, courier2, "online")
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer_row = db_session.scalar(select(CourierOffer).where(CourierOffer.order_id == order.id))
    assert offer_row is not None
    offer_row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db_session.flush()

    redistributed = tracking.sweep_expired_offer_redistributions(db_session)
    assert redistributed >= 1
    old = db_session.get(CourierOffer, offer_row.id)
    assert old is not None and old.status == "expired"
    offers2 = courier_ops.list_offers(db_session, courier2)
    assert len(offers2) == 1
    assert offers2[0]["order_id"] == order.id


def test_reject_then_redistributed_courier_accepts_and_completes(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    courier2 = _user(db_session, _role(db_session, "courier"))
    courier_ops.set_availability(db_session, courier2, "online")
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    result = tracking.reject_offer(db_session, courier, offer["id"])
    assert result.get("redistributed") is True

    offers2 = courier_ops.list_offers(db_session, courier2)
    assert len(offers2) == 1
    accepted = tracking.accept_offer(db_session, courier2, offers2[0]["id"])
    assert accepted.state == "assigned"
    picked = tracking.pickup_order(db_session, courier2, order.id)
    assert picked.state == "picked_up"
    completed = tracking.complete_delivery(db_session, courier2, order.id, 'delivered')
    assert completed.state == "delivered"
    refreshed = db_session.get(Order, order.id)
    assert refreshed is not None and refreshed.status == "delivered"


def test_no_duplicate_pending_offer_after_redistribution(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    courier2 = _user(db_session, _role(db_session, "courier"))
    courier_ops.set_availability(db_session, courier2, "online")
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    tracking.reject_offer(db_session, courier, offer["id"])
    pending = db_session.scalars(select(CourierOffer)
        .where(CourierOffer.order_id == order.id, CourierOffer.status == "pending")).all()
    assert len(pending) == 1
    assert pending[0].courier_id == courier2.id


def test_expiry_with_no_other_eligible_courier_leaves_no_active_offer(db_session: Session,
    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOFRA_OFFER_TTL_SECONDS", "1")
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer_row = db_session.scalar(select(CourierOffer).where(CourierOffer.order_id == order.id))
    assert offer_row is not None
    offer_row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db_session.flush()
    redistributed = tracking.sweep_expired_offer_redistributions(db_session)
    assert redistributed == 0
    old = db_session.get(CourierOffer, offer_row.id)
    assert old is not None and old.status == "expired"
    pending = db_session.scalars(select(CourierOffer)
        .where(CourierOffer.order_id == order.id, CourierOffer.status == "pending")).all()
    assert pending == []


def test_only_one_courier_can_accept_same_order_after_competing_offers(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    courier2 = _user(db_session, _role(db_session, "courier"))
    courier_ops.set_availability(db_session, courier2, "online")
    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    # reassign to courier2 before acceptance (admin/store action) - creates new offer and cancels old
    tracking.assign_courier(db_session, staff, order.id, courier2.id)
    offers2 = courier_ops.list_offers(db_session, courier2)
    assert len(offers2) == 1
    accepted = tracking.accept_offer(db_session, courier2, offers2[0]["id"])
    assert accepted.courier is not None and str(accepted.courier.id) == str(courier2.id)
    # old courier cannot accept stale offer
    with pytest.raises(HTTPException) as exc:
        tracking.accept_offer(db_session, courier, offer["id"])
    assert exc.value.status_code in (404, 409)


def test_redistribution_policy_prefers_least_recently_assigned_then_user_id(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, courier = _context(db_session)
    courier2 = _user(db_session, _role(db_session, "courier"))
    courier3 = _user(db_session, _role(db_session, "courier"))
    courier_ops.set_availability(db_session, courier2, "online")
    courier_ops.set_availability(db_session, courier3, "online")

    # give courier2 a recent assignment on another order so courier3 (never assigned) is preferred
    other_order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, other_order.id, courier2.id)

    order = _ready(db_session, branch, item, customer, staff, latitude, longitude)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    offer = courier_ops.list_offers(db_session, courier)[0]
    result = tracking.reject_offer(db_session, courier, offer["id"])

    assert result.get("redistributed") is True
    # courier3 never assigned => should be chosen before courier2
    assert str(result.get("redistributed_courier_id")) == str(courier3.id)
