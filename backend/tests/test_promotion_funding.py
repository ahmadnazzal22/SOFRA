"""Delivery-campaign funding persistence and fail-closed old-campaign tests.

All examples run on the disposable isolated PostgreSQL cluster. No funder is
inferred from the creator, legacy unfunded campaigns are never rewritten, and
no financial ledger posting is attempted here.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.identity import Role, User
from app.models.promotions import Promotion, PromotionRedemption
from app.schemas.promotions import (
    PromotionCreateRequest,
    PromotionStatusRequest,
    PromotionUpdateRequest,
)
from app.services.promotions.engine import (
    PromotionContext,
    PromotionDefinition,
    evaluate_promotions,
)
from app.services.promotions.service import (
    create_promotion,
    evaluate_for_order,
    promotion_snapshot,
    set_promotion_status,
    update_promotion,
)
from tests.test_loyalty_ledger import _fixture, _order, _user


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


def _admin(session: Session) -> User:
    role = session.scalar(select(Role).where(Role.key == "admin"))
    if role is None:
        role = Role(key="admin", name="Admin")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="funding-test-only",
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _legacy_delivery(session: Session, status: str = "draft") -> Promotion:
    promotion = Promotion(
        name="Legacy unfunded delivery",
        promotion_type="free_delivery",
        applies_to="delivery",
        status=status,
    )
    session.add(promotion)
    session.flush()
    return promotion


def test_delivery_create_requires_explicit_funding(db_session: Session) -> None:
    with pytest.raises(ValidationError, match="explicit funder"):
        PromotionCreateRequest(
            name="Unfunded delivery",
            promotion_type="free_delivery",
            applies_to="delivery",
        )
    with pytest.raises(ValidationError, match="Only delivery discount promotions"):
        PromotionCreateRequest(
            name="Funded order discount",
            promotion_type="percent",
            applies_to="order",
            percent_off=Decimal("10"),
            funding_source="SOFRA",
            sofra_funding_percent=Decimal("100"),
            restaurant_funding_percent=Decimal("0"),
        )
    with pytest.raises(ValidationError, match="two positive"):
        PromotionCreateRequest(
            name="Zero restaurant share",
            promotion_type="free_delivery",
            applies_to="delivery",
            funding_source="Shared",
            sofra_funding_percent=Decimal("100"),
            restaurant_funding_percent=Decimal("0"),
        )

    admin = _admin(db_session)
    created = create_promotion(
        db_session,
        admin,
        None,
        PromotionCreateRequest(
            name="Funded delivery",
            promotion_type="delivery_percent",
            applies_to="delivery",
            percent_off=Decimal("50"),
            funding_source="Shared",
            sofra_funding_percent=Decimal("25"),
            restaurant_funding_percent=Decimal("75"),
        ),
    )
    assert created.funding_source == "Shared"
    assert created.sofra_funding_percent == Decimal("25.00")
    assert created.restaurant_funding_percent == Decimal("75.00")


def test_legacy_unfunded_delivery_is_not_activated_or_evaluated(
    db_session: Session,
) -> None:
    admin = _admin(db_session)
    legacy = _legacy_delivery(db_session)

    with pytest.raises(HTTPException) as caught:
        set_promotion_status(
            db_session,
            admin,
            legacy.id,
            PromotionStatusRequest(status="active"),
        )
    assert caught.value.status_code == 422

    # The legacy row remains unfunded; no backfill was applied.
    db_session.refresh(legacy)
    assert legacy.funding_source is None
    assert legacy.sofra_funding_percent is None
    assert legacy.restaurant_funding_percent is None

    legacy.status = "active"
    db_session.flush()
    branch, _, _ = _fixture(db_session)
    customer = _user(db_session)
    evaluation = evaluate_for_order(
        db_session,
        customer=customer,
        branch=branch,
        lines=(),
        subtotal=Decimal("10"),
        delivery_fee=Decimal("1"),
    )
    assert evaluation.delivery_discount == Decimal("0.000")
    assert any(
        row.promotion_id == legacy.id and "explicit SOFRA" in row.reason
        for row in evaluation.rejected
    )


def test_funding_cannot_change_after_redemption(db_session: Session) -> None:
    admin = _admin(db_session)
    created = create_promotion(
        db_session,
        admin,
        None,
        PromotionCreateRequest(
            name="Redeemed delivery",
            promotion_type="free_delivery",
            applies_to="delivery",
            funding_source="Restaurant",
            sofra_funding_percent=Decimal("0"),
            restaurant_funding_percent=Decimal("100"),
        ),
    )
    branch, _, _ = _fixture(db_session)
    order = _order(
        db_session,
        admin,
        branch,
        status="accepted",
        payment_status="unpaid",
    )
    db_session.add(
        PromotionRedemption(
            promotion_id=created.id,
            order_id=order.id,
            customer_id=admin.id,
            discount_amount=Decimal("0"),
            delivery_discount=Decimal("1"),
            status="applied",
            snapshot={"funding": {"source": "Restaurant"}},
        )
    )
    db_session.flush()

    with pytest.raises(HTTPException) as caught:
        update_promotion(
            db_session,
            admin,
            created.id,
            PromotionUpdateRequest(
                version=created.version,
                funding_source="SOFRA",
                sofra_funding_percent=Decimal("100"),
                restaurant_funding_percent=Decimal("0"),
            ),
        )
    assert caught.value.status_code == 409
    assert "cannot change after" in caught.value.detail


def test_order_snapshot_records_funding_totals(db_session: Session) -> None:
    promotion = PromotionDefinition(
        id=uuid.uuid4(),
        name="Funded delivery",
        promotion_type="free_delivery",
        applies_to="delivery",
        funding_source="Shared",
        sofra_funding_percent=Decimal("50"),
        restaurant_funding_percent=Decimal("50"),
    )
    context = PromotionContext(
        now=datetime.now(timezone.utc),
        store_id=uuid.uuid4(),
        branch_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        currency="JOD",
        subtotal=Decimal("5"),
        delivery_fee=Decimal("0.001"),
        lines=(),
    )
    snapshot = promotion_snapshot(evaluate_promotions([promotion], context))
    funding = snapshot["delivery_funding"]
    assert funding is not None
    assert funding["currency"] == "JOD"
    assert funding["total_fils"] == 1
    assert funding["sofra_fils"] == 1
    assert funding["restaurant_fils"] == 0
    assert snapshot["applied"][0]["funding"]["source"] == "Shared"
