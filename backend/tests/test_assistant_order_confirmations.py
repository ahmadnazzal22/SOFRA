from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.assistant import AssistantOrderConfirmation
from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.identity import Role, User
from app.schemas.assistant import AssistantOrderConfirmRequest
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.services.assistant_confirmations import (
    ConfirmationConsumed,
    ConfirmationExpired,
    ConfirmationMismatch,
    ConfirmationNotFound,
    confirm_order,
    create_confirmation,
)
from app.services.assistant_conversations import create_conversation


def _available_fixture(session):
    row = session.execute(
        select(
            Branch,
            BranchItem,
            Item,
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
            Branch.delivery_policy_source == "test_fixture",
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == Branch.id,
        )
        .order_by(Branch.id, Item.id)
        .limit(1)
    ).one_or_none()
    assert row is not None
    return row


def _customer(session) -> User:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    assert role is not None
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="confirmation-test-only",
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _payload(branch, item, latitude, longitude, quantity=2):
    return OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=quantity)],
        delivery_address="Assistant confirmation test address",
        latitude=latitude,
        longitude=longitude,
    )


def test_quote_token_is_server_owned_single_use_and_idempotent(db_session) -> None:
    branch, branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer = _customer(db_session)
    conversation = create_conversation(db_session, customer)
    payload = _payload(branch, item, latitude, longitude)

    issued = create_confirmation(
        db_session, customer, payload, conversation_id=conversation.id
    )
    stored = db_session.scalar(
        select(AssistantOrderConfirmation).where(
            AssistantOrderConfirmation.user_id == customer.id
        )
    )
    assert stored is not None
    assert stored.token_hash != issued.token
    assert stored.request_hash
    assert stored.total == issued.quote.total

    order = confirm_order(
        db_session,
        customer,
        payload,
        token=issued.token,
        idempotency_key="assistant:confirm:1",
    )
    assert order.total == issued.quote.total
    assert order.items[0].quantity == 2
    assert stored.consumed_at is not None
    assert stored.order_id == order.id

    replay = confirm_order(
        db_session,
        customer,
        payload,
        token=issued.token,
        idempotency_key="assistant:confirm:1",
    )
    assert replay.id == order.id

    with pytest.raises(ConfirmationConsumed):
        confirm_order(
            db_session,
            customer,
            payload,
            token=issued.token,
            idempotency_key="assistant:confirm:2",
        )


def test_confirm_payload_with_token_field_matches_the_quoted_cart(
    db_session,
) -> None:
    branch, _, item, latitude, longitude = _available_fixture(db_session)
    customer = _customer(db_session)
    payload = _payload(branch, item, latitude, longitude)
    issued = create_confirmation(db_session, customer, payload)
    confirm_body = AssistantOrderConfirmRequest(
        **payload.model_dump(),
        confirmation_token=issued.token,
    )

    order = confirm_order(
        db_session,
        customer,
        confirm_body,
        token=confirm_body.confirmation_token,
        idempotency_key="assistant:token-field",
    )

    assert order.total == issued.quote.total


def test_expired_and_mismatched_tokens_are_rejected(db_session) -> None:
    branch, _, item, latitude, longitude = _available_fixture(db_session)
    customer = _customer(db_session)
    payload = _payload(branch, item, latitude, longitude)

    expired = create_confirmation(db_session, customer, payload)
    row = db_session.scalar(
        select(AssistantOrderConfirmation).where(
            AssistantOrderConfirmation.user_id == customer.id
        )
    )
    assert row is not None
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.flush()
    with pytest.raises(ConfirmationExpired):
        confirm_order(
            db_session,
            customer,
            payload,
            token=expired.token,
            idempotency_key="assistant:expired",
        )

    mismatched = create_confirmation(db_session, customer, payload)
    changed = payload.model_copy(update={
        "items": [OrderItemCreateRequest(item_id=item.id, quantity=3)]
    })
    with pytest.raises(ConfirmationMismatch):
        confirm_order(
            db_session,
            customer,
            changed,
            token=mismatched.token,
            idempotency_key="assistant:mismatch",
        )


def test_confirmation_is_scoped_to_the_authenticated_customer(db_session) -> None:
    branch, _, item, latitude, longitude = _available_fixture(db_session)
    owner = _customer(db_session)
    intruder = _customer(db_session)
    payload = _payload(branch, item, latitude, longitude)
    issued = create_confirmation(db_session, owner, payload)

    with pytest.raises(ConfirmationNotFound):
        confirm_order(
            db_session,
            intruder,
            payload,
            token=issued.token,
            idempotency_key="assistant:intruder",
        )


def test_changed_price_invalidates_quote_and_leaves_token_usable(db_session) -> None:
    branch, branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer = _customer(db_session)
    payload = _payload(branch, item, latitude, longitude)
    issued = create_confirmation(db_session, customer, payload)

    branch_item.price = branch_item.price + 1
    db_session.flush()
    with pytest.raises(HTTPException) as error:
        confirm_order(
            db_session,
            customer,
            payload,
            token=issued.token,
            idempotency_key="assistant:price-change",
        )
    assert error.value.status_code == 409

    row = db_session.scalar(
        select(AssistantOrderConfirmation).where(
            AssistantOrderConfirmation.user_id == customer.id
        )
    )
    assert row is not None
    assert row.consumed_at is None
