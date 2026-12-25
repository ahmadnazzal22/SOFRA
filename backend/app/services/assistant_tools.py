from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.api.routes.catalog import list_public_branches, search_public_catalog
from app.models.identity import User
from app.schemas.assistant import (
    CheckDeliveryToolInput,
    CheckDeliveryToolOutput,
    SearchCatalogToolInput,
    SearchRestaurantsToolInput,
    SearchRestaurantsToolOutput,
    TrackOrderToolInput,
)
from app.schemas.catalog import CatalogSearchResponse
from app.schemas.orders import OrderResponse
from app.services.orders import (
    get_customer_order,
    get_store_order,
    quote_test_delivery,
)

logger = logging.getLogger(__name__)
ToolHandler = Callable[[Session, BaseModel, User], BaseModel]

#: The only tools the model (and the generic execute route) may invoke.  Order
#: creation is a server-owned quote/confirmation workflow, never a tool.
READ_ONLY_TOOL_NAMES = frozenset(
    {"search_catalog", "search_restaurants", "check_delivery", "track_order"}
)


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
    return search_public_catalog(
        q=values["query"],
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
        open_now=values["open_now"],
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


def _track_order(
    session: Session, arguments: BaseModel, user: User
) -> OrderResponse:
    values = arguments.model_dump()
    order_id = values["order_id"]
    if user.global_role is not None and user.global_role.key == "customer":
        try:
            return get_customer_order(session, user, order_id)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return get_store_order(session, user, order_id)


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
            "List actual public branches, optionally filtered by city or district. "
            "Set open_now=true only when the customer asks for branches that are "
            "currently open."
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
        if definition.name in READ_ONLY_TOOL_NAMES
    ]


def execute_tool(
    session: Session,
    tool_name: str,
    arguments: dict[str, Any],
    user: User,
) -> BaseModel:
    definition = TOOL_DEFINITIONS.get(tool_name)
    if definition is None or tool_name not in READ_ONLY_TOOL_NAMES:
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
        logger.warning("Assistant tool rejected: %s", tool_name)
        raise
    except Exception:
        logger.exception("Assistant tool failed: %s", tool_name)
        raise HTTPException(
            status_code=500,
            detail="The assistant tool could not complete the request.",
        ) from None


def validate_tool_arguments(tool_name: str, arguments: dict[str, Any]) -> BaseModel:
    definition = TOOL_DEFINITIONS.get(tool_name)
    if definition is None or tool_name not in READ_ONLY_TOOL_NAMES:
        raise HTTPException(status_code=404, detail="Unknown assistant tool.")
    return definition.input_model.model_validate(arguments)
