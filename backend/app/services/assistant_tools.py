from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.api.routes.catalog import list_public_branches, search_public_catalog
from app.models.finance import FinancePaymentIntent
from app.models.identity import User
from app.models.orders import Order
from app.schemas.assistant import (
    CheckDeliveryToolInput,
    CheckDeliveryToolOutput,
    CheckPaymentStatusToolInput,
    CreateOrderToolInput,
    GetLoyaltyAccountToolInput,
    ListBranchPromotionsToolInput,
    ListBranchPromotionsToolOutput,
    ListCustomerOrdersToolInput,
    ListCustomerOrdersToolOutput,
    PaymentStatusResult,
    SearchCatalogToolInput,
    SearchRestaurantsToolInput,
    SearchRestaurantsToolOutput,
    StartVisaPaymentToolInput,
    TrackOrderToolInput,
    VisaPaymentStartResult,
)
from app.schemas.catalog import CatalogSearchResponse
from app.schemas.loyalty import LoyaltyAccountResponse
from app.schemas.orders import OrderResponse
from app.services.finance.service import FinanceService
from app.services.loyalty import service as loyalty_service
from app.services.orders import (
    create_order,
    get_customer_order,
    get_store_order,
    list_customer_orders,
    quote_test_delivery,
    require_customer,
)
from app.services.payments import PaymentProviderError, PaymentProviderNotConfigured
from app.services.promotions import service as promotions_service

logger = logging.getLogger(__name__)
ToolHandler = Callable[[Session, BaseModel, User], BaseModel]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    handler: ToolHandler


def _search_catalog(
    session: Session, arguments: BaseModel, user: User
) -> CatalogSearchResponse:
    del user
    values = arguments.model_dump()

    def run(query: str | None) -> CatalogSearchResponse:
        return search_public_catalog(
            q=query,
            session=session,
            latitude=values["latitude"],
            longitude=values["longitude"],
            radius_m=values["radius_m"],
            limit=values["limit"],
            city=values["city"],
            district=values["district"],
            browse=values["browse"],
            max_price=values["max_price"],
            price_currency=values["price_currency"],
        )

    response = run(values["query"])
    query = values["query"]
    # A phrase such as "شاورما دجاج" can return nothing when the catalog stores
    # only the dish word. Retry with that word before reporting no match.
    if not response.results and isinstance(query, str) and len(query.split()) > 1:
        retry = run(query.split()[0])
        if retry.results:
            return retry
    return response


def _search_restaurants(
    session: Session, arguments: BaseModel, user: User
) -> SearchRestaurantsToolOutput:
    del user
    values = arguments.model_dump()
    branches = list_public_branches(
        session=session,
        offset=0,
        limit=values["limit"],
        city=values["city"],
        district=values["district"],
    )
    return SearchRestaurantsToolOutput(results=branches)


def _check_delivery(
    session: Session, arguments: BaseModel, user: User
) -> CheckDeliveryToolOutput:
    del user
    values = arguments.model_dump()
    return CheckDeliveryToolOutput.model_validate(
        quote_test_delivery(
            session,
            values["branch_id"],
            values["latitude"],
            values["longitude"],
        )
    )


def _create_order(
    session: Session, arguments: BaseModel, user: User
) -> OrderResponse:
    values = arguments.model_dump()
    return create_order(
        session,
        user,
        CreateOrderToolInput.model_validate(values).order,
        values["idempotency_key"],
    )


def _track_order(
    session: Session, arguments: BaseModel, user: User
) -> OrderResponse:
    values = arguments.model_dump()
    order_id = values["order_id"]
    if user.global_role is not None and user.global_role.key == "customer":
        # A customer can only read their own orders. A missing order must stay a
        # 404; falling through to the store lookup would answer 403 instead and
        # hide the real result from the customer.
        return get_customer_order(session, user, order_id)
    return get_store_order(session, user, order_id)


def _list_customer_orders(
    session: Session, arguments: BaseModel, user: User
) -> ListCustomerOrdersToolOutput:
    values = arguments.model_dump()
    orders = list_customer_orders(session, user, values["offset"], values["limit"])
    return ListCustomerOrdersToolOutput(orders=orders)


def _list_branch_promotions(
    session: Session, arguments: BaseModel, user: User
) -> ListBranchPromotionsToolOutput:
    """Live customer-visible campaigns for a branch.

    Read-only and branch-scoped: it returns exactly what SOFRA would show the
    customer on that branch, so the assistant can suggest real offers without
    ever inventing a discount.  Redeeming a code still happens through the
    server-calculated quote.
    """

    del user
    values = arguments.model_dump()
    branch = promotions_service.branch_for_order(session, values["branch_id"])
    return ListBranchPromotionsToolOutput(
        promotions=promotions_service.public_promotions(session, branch)
    )


def _get_loyalty_account(
    session: Session, arguments: BaseModel, user: User
) -> LoyaltyAccountResponse:
    """The customer's own loyalty balance and redemption rules.

    Reads only the authenticated user's account; there is no customer id
    parameter, so a tool call can never reveal another account.
    """

    del arguments
    require_customer(user)
    return loyalty_service.account_response(session, user.id)


def _start_visa_payment(
    session: Session, arguments: BaseModel, user: User
) -> dict[str, Any]:
    values = arguments.model_dump()
    order_id = values["order_id"]
    idempotency_key = values["idempotency_key"]
    order = session.get(Order, order_id)
    if order is None or order.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    service = FinanceService(session, actor=user.id.hex)
    try:
        intent, result = service.start_visa_payment(
            order_id=order.id,
            idempotency_key=idempotency_key,
            customer_id=user.id,
            metadata={"source": "assistant", "method": "visa"},
        )
    except PaymentProviderNotConfigured as exc:
        raise HTTPException(
            status_code=503, detail="Visa payments are not configured."
        ) from exc
    except PaymentProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    details = intent.metadata_json or {}
    return {
        "payment_intent_id": str(intent.id),
        "order_id": str(intent.order_id),
        "amount": str(intent.amount),
        "currency": intent.currency,
        "status": intent.status,
        "checkout_url": (
            result.checkout_url if result is not None else details.get("checkout_url")
        ),
        "provider_reference": intent.provider_reference,
    }


def _check_payment_status(
    session: Session, arguments: BaseModel, user: User
) -> dict[str, Any]:
    values = arguments.model_dump()
    intent_id = values["payment_intent_id"]
    intent = session.get(FinancePaymentIntent, intent_id)
    if intent is None:
        raise HTTPException(status_code=404, detail="Payment intent not found.")
    order = session.get(Order, intent.order_id)
    if order is None or order.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Payment intent not found.")
    return {
        "payment_intent_id": str(intent.id),
        "order_id": str(intent.order_id),
        "amount": str(intent.amount),
        "currency": intent.currency,
        "method": intent.method,
        "status": intent.status,
        "provider_code": intent.provider_code,
        "order_payment_status": order.payment_status,
        "checkout_url": (intent.metadata_json or {}).get("checkout_url"),
    }


TOOL_DEFINITIONS: dict[str, ToolDefinition] = {
    "search_catalog": ToolDefinition(
        name="search_catalog",
        description=(
            "Search actual public catalog items, branch prices and availability. "
            "Preserve the user's original script and spelling in query. "
            "Supports Arabic and common English food names, optional city/district, "
            "budget filtering in the selected catalog currency (default JOD), "
            "and coordinates. "
            "Set browse=true only for a recommendation/discovery request without "
            "a specific item."
        ),
        input_model=SearchCatalogToolInput,
        output_model=CatalogSearchResponse,
        handler=_search_catalog,
    ),
    "search_restaurants": ToolDefinition(
        name="search_restaurants",
        description=(
            "List actual public branches, optionally filtered by city or district."
        ),
        input_model=SearchRestaurantsToolInput,
        output_model=SearchRestaurantsToolOutput,
        handler=_search_restaurants,
    ),
    "check_delivery": ToolDefinition(
        name="check_delivery",
        description=(
            "Check distance and test-fixture delivery fee for a test branch in "
            "sofra_test; never returns a real-world fee."
        ),
        input_model=CheckDeliveryToolInput,
        output_model=CheckDeliveryToolOutput,
        handler=_check_delivery,
    ),
    "create_order": ToolDefinition(
        name="create_order",
        description=(
            "Create an unpaid, idempotent test order using server-side prices; "
            "requires an authenticated customer."
        ),
        input_model=CreateOrderToolInput,
        output_model=OrderResponse,
        handler=_create_order,
    ),
    "track_order": ToolDefinition(
        name="track_order",
        description=(
            "Read an order only for its customer or a store member with "
            "orders.manage permission."
        ),
        input_model=TrackOrderToolInput,
        output_model=OrderResponse,
        handler=_track_order,
    ),
    "list_customer_orders": ToolDefinition(
        name="list_customer_orders",
        description=(
            "List the authenticated customer's own orders, newest first. No "
            "customer id is accepted; there is no way to list another "
            "customer's orders through this tool."
        ),
        input_model=ListCustomerOrdersToolInput,
        output_model=ListCustomerOrdersToolOutput,
        handler=_list_customer_orders,
    ),
    "list_branch_promotions": ToolDefinition(
        name="list_branch_promotions",
        description=(
            "List the live customer-visible offers and coupon campaigns for one "
            "branch, exactly as SOFRA exposes them. Use this before promising a "
            "discount; never invent an offer."
        ),
        input_model=ListBranchPromotionsToolInput,
        output_model=ListBranchPromotionsToolOutput,
        handler=_list_branch_promotions,
    ),
    "get_loyalty_account": ToolDefinition(
        name="get_loyalty_account",
        description=(
            "Read the authenticated customer's own loyalty points balance, tier "
            "and redemption rules. No customer id is accepted."
        ),
        input_model=GetLoyaltyAccountToolInput,
        output_model=LoyaltyAccountResponse,
        handler=_get_loyalty_account,
    ),
    "start_visa_payment": ToolDefinition(
        name="start_visa_payment",
        description=(
            "Start a Visa payment for a confirmed SOFRA order. Returns a hosted "
            "checkout URL. Payment is NOT confirmed until SOFRA receives the "
            "provider's signed webhook."
        ),
        input_model=StartVisaPaymentToolInput,
        output_model=VisaPaymentStartResult,
        handler=_start_visa_payment,
    ),
    "check_payment_status": ToolDefinition(
        name="check_payment_status",
        description=(
            "Read the real payment status of a SOFRA payment intent for the "
            "owning customer."
        ),
        input_model=CheckPaymentStatusToolInput,
        output_model=PaymentStatusResult,
        handler=_check_payment_status,
    ),
}


def tool_catalog() -> list[dict[str, Any]]:
    return [
        {
            "name": definition.name,
            "description": definition.description,
            "input_schema": definition.input_model.model_json_schema(),
            "output_schema": definition.output_model.model_json_schema(),
        }
        for definition in TOOL_DEFINITIONS.values()
    ]


def execute_tool(
    session: Session,
    tool_name: str,
    arguments: dict[str, Any],
    user: User,
) -> BaseModel:
    definition = TOOL_DEFINITIONS.get(tool_name)
    if definition is None:
        raise HTTPException(status_code=404, detail="Unknown assistant tool.")
    try:
        validated_arguments = validate_tool_arguments(tool_name, arguments)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="Assistant tool arguments are invalid.",
        ) from exc

    try:
        result = definition.handler(session, validated_arguments, user)
        if not isinstance(result, definition.output_model):
            result = definition.output_model.model_validate(result)
        else:
            result = definition.output_model.model_validate(
                result.model_dump()
            )
        return result
    except HTTPException:
        # Log the registry-defined name, not the caller-supplied string: the
        # latter is attacker-controlled and could inject log records.
        logger.warning("Assistant tool rejected: %s", definition.name)
        raise
    except Exception:
        logger.exception("Assistant tool failed: %s", definition.name)
        raise HTTPException(
            status_code=500,
            detail="The assistant tool could not complete the request.",
        ) from None


def validate_tool_arguments(tool_name: str, arguments: dict[str, Any]) -> BaseModel:
    definition = TOOL_DEFINITIONS.get(tool_name)
    if definition is None:
        raise HTTPException(status_code=404, detail="Unknown assistant tool.")
    return definition.input_model.model_validate(arguments)
