"""Phase 4: assistant-facing offers and loyalty tools.

These tools exist so a conversational client can *read* the live offers for a
branch and the signed-in customer's own loyalty balance.  They must never let a
client invent a discount, choose another customer's balance, or mutate state.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.promotions import CustomerPromotionResponse
from app.services import assistant_tools

CUSTOMER_ID = uuid.uuid4()
BRANCH_ID = uuid.uuid4()


def _customer(user_id: uuid.UUID = CUSTOMER_ID):
    return SimpleNamespace(id=user_id, global_role=SimpleNamespace(key="customer"))


def _promotion() -> CustomerPromotionResponse:
    return CustomerPromotionResponse(
        id=uuid.uuid4(),
        store_id=None,
        name="خصم 10% على الطلب",
        description="عرض تجريبي",
        promotion_type="percent",
        applies_to="order",
        percent_off=Decimal("10"),
        amount_off=None,
        min_order_subtotal=Decimal("0"),
        ends_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
        auto_apply=False,
        requires_code=True,
        branch_ids=[],
        item_ids=[],
        category_ids=[],
    )


def test_offers_tool_is_registered_without_any_discount_input() -> None:
    schema = next(
        tool
        for tool in assistant_tools.tool_catalog()
        if tool["name"] == "list_branch_promotions"
    )

    properties = schema["input_schema"]["properties"]
    # Only a branch may be named: the client cannot pass a percent, amount or
    # a code that would be echoed back as an "approved" discount.
    assert set(properties) == {"branch_id"}


def test_loyalty_tool_takes_no_customer_identifier() -> None:
    schema = next(
        tool
        for tool in assistant_tools.tool_catalog()
        if tool["name"] == "get_loyalty_account"
    )

    assert schema["input_schema"]["properties"] == {}
    # Extra fields are forbidden, so a smuggled customer_id is rejected instead
    # of silently ignored.
    with pytest.raises(ValidationError):
        assistant_tools.validate_tool_arguments(
            "get_loyalty_account", {"customer_id": str(uuid.uuid4())}
        )


def test_offers_tool_returns_only_server_promotions_for_the_branch(monkeypatch) -> None:
    branch = SimpleNamespace(id=BRANCH_ID, store_id=uuid.uuid4())
    calls: dict[str, object] = {}

    def fake_branch_for_order(session, branch_id):
        calls["branch_id"] = branch_id
        calls["session"] = session
        return branch

    def fake_public_promotions(session, resolved_branch):
        calls["promotions_branch"] = resolved_branch
        return [_promotion()]

    monkeypatch.setattr(
        assistant_tools.promotions_service, "branch_for_order", fake_branch_for_order
    )
    monkeypatch.setattr(
        assistant_tools.promotions_service, "public_promotions", fake_public_promotions
    )

    result = assistant_tools.execute_tool(
        "session",
        "list_branch_promotions",
        {"branch_id": str(BRANCH_ID)},
        _customer(),
    )

    assert [promo.name for promo in result.promotions] == ["خصم 10% على الطلب"]
    assert calls == {
        "session": "session",
        "branch_id": BRANCH_ID,
        "promotions_branch": branch,
    }


def test_offers_tool_failure_never_leaks_internals(monkeypatch) -> None:
    def broken_branch_for_order(session, branch_id):
        del session, branch_id
        raise RuntimeError("connection to postgres://user:secret@host failed")

    monkeypatch.setattr(
        assistant_tools.promotions_service, "branch_for_order", broken_branch_for_order
    )

    with pytest.raises(HTTPException) as error:
        assistant_tools.execute_tool(
            "session",
            "list_branch_promotions",
            {"branch_id": str(uuid.uuid4())},
            _customer(),
        )

    assert error.value.status_code == 500
    assert "secret" not in str(error.value.detail)


def test_loyalty_tool_reads_the_authenticated_account_only(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_account_response(session, customer_id):
        seen["session"] = session
        seen["customer_id"] = customer_id
        return SimpleNamespace(points_balance=120)

    monkeypatch.setattr(
        assistant_tools.loyalty_service, "account_response", fake_account_response
    )

    result = assistant_tools.TOOL_DEFINITIONS["get_loyalty_account"].handler(
        "session",
        assistant_tools.validate_tool_arguments("get_loyalty_account", {}),
        _customer(),
    )

    assert result.points_balance == 120
    assert seen == {"session": "session", "customer_id": CUSTOMER_ID}


@pytest.mark.parametrize("role", ["admin", "store_owner", None])
def test_loyalty_tool_requires_a_customer_account(role) -> None:
    user = SimpleNamespace(
        id=uuid.uuid4(),
        global_role=SimpleNamespace(key=role) if role else None,
    )
    with pytest.raises(HTTPException) as error:
        assistant_tools.TOOL_DEFINITIONS["get_loyalty_account"].handler(
            SimpleNamespace(),
            assistant_tools.validate_tool_arguments("get_loyalty_account", {}),
            user,
        )
    assert error.value.status_code == 403


def test_unknown_discount_tool_cannot_be_invoked() -> None:
    for name in ("apply_coupon", "redeem_points", "set_discount"):
        with pytest.raises(HTTPException) as error:
            assistant_tools.execute_tool("session", name, {}, _customer())
        assert error.value.status_code == 404
