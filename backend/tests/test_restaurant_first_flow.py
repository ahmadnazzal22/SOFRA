from __future__ import annotations

import pytest

from app.services.restaurant_first_flow import (
    FlowIntent,
    RestaurantFirstFlow,
)

RESTAURANTS = [
    {"id": "b1", "name": "مطاعم أبو وجيه"},
    {"id": "b2", "name": "مطاعم أخرى"},
]

# item name -> restaurant names that really offer it
ITEMS_OFFERED: dict[str, list[str]] = {
    "شاورما": ["مطاعم أبو وجيه"],
    "برغر": ["مطاعم أبو وجيه"],
}

MENUS = {
    "b1": {
        "categories": [
            {
                "name": "أطباق",
                "items": [
                    {"name": "شاورما", "price": "2.000", "is_available": True},
                    {"name": "بطاطا", "price": "1.000", "is_available": False},
                ],
            }
        ]
    },
    "b2": {
        "categories": [
            {
                "name": "أطباق",
                "items": [
                    {"name": "برغر", "price": "3.000", "is_available": True},
                ],
            }
        ]
    },
}


def find_item_restaurants(item: str) -> list[dict]:
    names = ITEMS_OFFERED.get(item, [])
    return [r for r in RESTAURANTS if r["name"] in names]


def get_menu(branch_id: str):
    return MENUS.get(branch_id)


def make_flow() -> RestaurantFirstFlow:
    return RestaurantFirstFlow(
        list_restaurants=lambda: list(RESTAURANTS),
        find_item_restaurants=find_item_restaurants,
        get_menu=get_menu,
    )


def test_generic_food_request_lists_restaurant_names_only() -> None:
    flow = make_flow()
    reply = flow.handle("شو بدي آكل؟")
    assert reply is not None
    assert reply.intent == FlowIntent.GENERIC_FOOD
    # All eligible restaurants are listed, names only.
    assert "مطاعم أبو وجيه" in reply.text
    assert "مطاعم أخرى" in reply.text
    # No items, no prices in a generic food request.
    assert "شاورما" not in reply.text
    assert "2.000" not in reply.text


def test_shawarma_request_lists_only_restaurants_offering_it() -> None:
    flow = make_flow()
    reply = flow.handle("بدي شاورما")
    assert reply is not None
    assert reply.intent == FlowIntent.ITEM
    assert "مطاعم أبو وجيه" in reply.text
    # Only the restaurant that really offers shawarma is listed.
    assert "مطاعم أخرى" not in reply.text


def test_burger_request_matching_restaurants_only() -> None:
    flow = make_flow()
    reply = flow.handle("بدي برغر")
    assert reply is not None
    assert "مطاعم أبو وجيه" in reply.text
    assert "مطاعم أخرى" not in reply.text


def test_restaurant_selection_shows_complete_menu_only() -> None:
    flow = make_flow()
    first = flow.handle("شو بدي آكل؟")
    assert first is not None
    second = flow.handle("مطاعم أبو وجيه")
    assert second is not None
    # The menu is for Abu Jawiyeh only.
    assert "بطاطا" in second.text
    assert "شاورما" in second.text
    # Items of other restaurants are not mixed in.
    assert "برغر" not in second.text
    # Prices are shown from the real menu data.
    assert "2.000" in second.text
    assert flow.selected_restaurant is not None
    assert flow.selected_restaurant["id"] == "b1"


def test_direct_restaurant_request_shows_menu_immediately() -> None:
    flow = make_flow()
    reply = flow.handle("بدي أطلب من مطاعم أبو وجيه")
    assert reply is not None
    assert "بطاطا" in reply.text
    assert "برغر" not in reply.text


def test_product_selection_after_menu_continues() -> None:
    flow = make_flow()
    flow.handle("شو بدي آكل؟")
    flow.handle("مطاعم أبو وجيه")
    reply = flow.handle("بدي شاورما")
    assert reply is not None
    # The selected restaurant's own item is confirmed with its real price.
    assert "شاورما" in reply.text
    assert "2.000" in reply.text


def test_unknown_restaurant_gives_clarification() -> None:
    flow = make_flow()
    reply = flow.handle("مطاعم غير موجود")
    assert reply is not None
    assert "غير موجود" in reply.text
    assert "منيو" not in reply.text


def test_unavailable_item_is_truthful() -> None:
    flow = make_flow()
    reply = flow.handle("بدي كنافة")
    assert reply is not None
    assert "كنافة" in reply.text
    assert "لا يوجد مطعم يقدم" in reply.text


def test_greeting_is_not_a_food_request() -> None:
    flow = make_flow()
    assert flow.handle("مرحبا") is None


def test_conversation_context_persists_across_messages() -> None:
    flow = make_flow()
    first = flow.handle("شو عندكم؟")
    assert first is not None
    second = flow.handle("مطاعم أبو وجيه")
    assert second is not None
    assert flow.selected_restaurant is not None
    third = flow.handle("بدي شاورما")
    assert third is not None
    assert "2.000" in third.text
