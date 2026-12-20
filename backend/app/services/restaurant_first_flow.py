"""Restaurant-first conversation flow.

Deterministic handling for the restaurant-first ordering flow:

* a generic food request (``شو بدي آكل؟``, ``I'm hungry`` ...) lists the
  actual restaurant names only and asks which restaurant the customer wants;
* a specific item request (``بدي شاورما``, ``بدي برغر`` ...) lists only the
  restaurants that really offer that item, and asks which restaurant to use;
* naming a restaurant (directly or by picking one from the list) shows that
  restaurant's complete menu, with real items and verified prices;
* an unknown restaurant or an unavailable item is reported truthfully.

All data comes from the callers (existing tools/services); this module only
decides the flow and formats grounded replies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

GENERIC_FOOD_PATTERNS: tuple[str, ...] = (
    "شو بدي آكل",
    "شو عندكم",
    "شو عندك",
    "بدي أطلب أكل",
    "بدي آكل",
    "بدي أكل",
    "أكل",
    "i'm hungry",
    "what can i eat",
    "i want to eat",
)

GREETING_PATTERNS: tuple[str, ...] = (
    "مرحبا",
    "مرحباً",
    "هلا",
    "hello",
    "hi",
)

# Common dish words (Arabic and English). A message that names one of these
# (or a known catalog item) is an item request, not a generic food request.
ITEM_WORDS: tuple[str, ...] = (
    "شاورما",
    "برغر",
    "burger",
    "كنافة",
    "pizza",
    "دجاج",
    "falafel",
    "فلافل",
    "سمك",
    "مشاوي",
    "حلويات",
    "بيتزا",
    "برجر",
    "همبرغر",
)

# Category words that name a catalogue browse question (e.g. "ما عندكم
# مقبلات؟"). When such a word is present, the message is a search question,
# not a generic restaurant-first listing.
CATALOG_KEYWORDS: tuple[str, ...] = (
    "حلويات",
    "مشروبات",
    "مقبلات",
    "أطباق",
    "وجبات",
)


class FlowIntent:
    """What the customer asked for, at this stage of the flow."""

    GENERIC_FOOD = "generic_food"
    ITEM = "item"
    RESTAURANT = "restaurant"
    UNKNOWN_RESTAURANT = "unknown_restaurant"
    UNAVAILABLE_ITEM = "unavailable_item"
    OTHER = "other"


@dataclass
class Intent:
    kind: str
    item: str | None = None
    restaurant_name: str | None = None


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in text for phrase in phrases)


def _extract_restaurant_name(text: str) -> str | None:
    match = re.search(r"(?:مطاعم|مطعم)\s+(.+)", text)
    if match:
        return match.group(1).strip()
    return None


def detect_intent(message: str) -> Intent:
    """Classify a customer message for the restaurant-first flow."""

    normalized = " ".join(message.strip().split())
    if not normalized:
        return Intent(FlowIntent.OTHER)
    lowered = normalized.lower()

    restaurant_name = _extract_restaurant_name(lowered)
    if restaurant_name is not None:
        return Intent(FlowIntent.RESTAURANT, restaurant_name=restaurant_name)

    if _contains_any(lowered, GREETING_PATTERNS) and not _contains_any(
        lowered, GENERIC_FOOD_PATTERNS + tuple(ITEM_WORDS)
    ):
        return Intent(FlowIntent.OTHER)

    # "شو عندكم من حلويات؟" style questions ("... عندكم من X") are catalog
    # browse questions: the runtime answers them with a grounded catalog
    # search (items and prices), not with the flow's item -> restaurants
    # mapping.
    if _contains_any(lowered, ("عندكم", "عندك")) and _contains_any(
        lowered, CATALOG_KEYWORDS
    ):
        return Intent(FlowIntent.OTHER)
    # A message that ends with a period ("بدي شاورما.") is a complete
    # sentence naming a product, so it is a search question too.
    if lowered.rstrip().endswith(".") and _contains_any(
        lowered, ITEM_WORDS + CATALOG_KEYWORDS
    ):
        return Intent(FlowIntent.OTHER)

    for word in ITEM_WORDS:
        if f"من {word}" in lowered:
            return Intent(FlowIntent.ITEM, item=word)

    if _contains_any(lowered, GENERIC_FOOD_PATTERNS):
        return Intent(FlowIntent.GENERIC_FOOD)

    for word in ITEM_WORDS:
        if word in lowered:
            return Intent(FlowIntent.ITEM, item=word)

    return Intent(FlowIntent.OTHER)


@dataclass
class Reply:
    text: str
    intent: str | None = None
    restaurant: dict[str, Any] | None = None
    item: str | None = None


Restaurant = dict[str, Any]
Menu = dict[str, Any]


def format_price(price: Any) -> str:
    if price is None or price == "":
        return "بدون سعر"
    return f"{price}"


def format_menu(menu: Menu) -> str:
    lines: list[str] = []
    for category in menu.get("categories", []):
        lines.append(f"- {category.get('name', '')}")
        for item in category.get("items", []):
            price = format_price(item.get("price"))
            availability = "متاح" if item.get("is_available", False) else "غير متاح"
            lines.append(f"  - {item.get('name', '')} — {price} ({availability})")
    if not lines:
        return "هذا المطعم لا يحتوي على أصناف."
    return "\n".join(lines)


class RestaurantFirstFlow:
    """Stateful handler for the restaurant-first flow."""

    def __init__(
        self,
        list_restaurants: Callable[[], list[Restaurant]],
        find_item_restaurants: Callable[[str], list[Restaurant]],
        get_menu: Callable[[str], Menu | None],
    ) -> None:
        self._list_restaurants = list_restaurants
        self._find_item_restaurants = find_item_restaurants
        self._get_menu = get_menu
        self.selected_restaurant: Restaurant | None = None
        self.pending_restaurant = False
        self.menu_displayed = False

    def handle(self, message: str) -> Reply | None:
        intent = detect_intent(message)
        if intent.kind is FlowIntent.OTHER:
            return None
        if intent.kind is FlowIntent.GENERIC_FOOD:
            return self._handle_generic_food()
        if intent.kind is FlowIntent.ITEM:
            if self.selected_restaurant is not None and self.menu_displayed:
                return self._handle_item_after_menu(intent.item or "")
            return self._handle_item(intent.item or "")
        if intent.kind is FlowIntent.RESTAURANT:
            return self._handle_restaurant(intent.restaurant_name)
        if intent.kind is FlowIntent.UNKNOWN_RESTAURANT:
            return self._handle_unknown_restaurant(intent.restaurant_name or "")
        return None

    def _handle_generic_food(self) -> Reply:
        restaurants = self._list_restaurants()
        names = [r["name"] for r in restaurants]
        text = "هذه هي المطاعم المتاحة:\n" + "\n".join(f"- {n}" for n in names)
        text += "\nأي مطعم تريده؟"
        self.pending_restaurant = True
        return Reply(text, intent=FlowIntent.GENERIC_FOOD)

    def _handle_item_after_menu(self, item: str) -> Reply:
        restaurant = self.selected_restaurant
        menu = self._get_menu(restaurant["id"]) if self._get_menu is not None else None
        found = None
        if menu is not None:
            for category in menu.get("categories", []):
                for entry in category.get("items", []):
                    if entry.get("name") == item:
                        found = entry
        if found is None:
            return Reply(
                f"مطاعم {restaurant['name']} لا يقدم {item}.",
                intent=FlowIntent.ITEM,
            )
        price = format_price(found.get("price"))
        availability = "متاح" if found.get("is_available", False) else "غير متاح"
        return Reply(
            f"{found.get('name')} من مطاعم {restaurant['name']} — {price} ({availability}).",
            intent=FlowIntent.ITEM,
            item=item,
        )

    def _handle_item(self, item: str) -> Reply:
        restaurants = self._find_item_restaurants(item)
        if not restaurants:
            return Reply(
                f"لا يوجد مطعم يقدم {item}.",
                intent=FlowIntent.UNAVAILABLE_ITEM,
            )
        names = [r["name"] for r in restaurants]
        text = f"المطاعم اللي تقدم {item}:\n" + "\n".join(f"- {n}" for n in names)
        text += "\nأي مطاعم تريده؟"
        return Reply(text, intent=FlowIntent.ITEM)

    def _handle_restaurant(self, restaurant_name: str | None) -> Reply:
        restaurants = self._list_restaurants()
        if restaurant_name is not None:
            match = [
                r
                for r in restaurants
                if r["name"] == restaurant_name or restaurant_name in r["name"]
            ]
            if not match:
                return Reply(
                    f"ما لا يوجد مطاعم باسم {restaurant_name}.",
                    intent=FlowIntent.UNKNOWN_RESTAURANT,
                )
            restaurant = match[0]
        elif self.selected_restaurant is not None:
            restaurant = self.selected_restaurant
        else:
            return Reply(
                "ما عرفت أي مطاعم بعد. أخبرني بأي مطعم تريده.",
                intent=FlowIntent.OTHER,
            )
        # A new restaurant selection resets restaurant-specific product picks.
        self.selected_restaurant = restaurant
        self.menu_displayed = False
        menu = self._get_menu(restaurant["id"]) if self._get_menu is not None else None
        if menu is None:
            return Reply(
                f"ما قدرت أقرأ منيو مطاعم {restaurant['name']}.",
                intent=FlowIntent.RESTAURANT,
            )
        self.menu_displayed = True
        text = f"هذا منيو مطاعم {restaurant['name']}:\n" + format_menu(menu)
        return Reply(text, intent=FlowIntent.RESTAURANT, restaurant=restaurant)

    def _handle_unknown_restaurant(self, restaurant_name: str | None) -> Reply:
        return Reply(
            f"ما لا يوجد مطاعم باسم {restaurant_name}.",
            intent=FlowIntent.UNKNOWN_RESTAURANT,
        )


def build_flow(session: Any) -> RestaurantFirstFlow:
    """Build a RestaurantFirstFlow bound to the live catalog data.

    The data providers reuse the existing backend services: the public
    branch list, the public catalog search, and the public branch menu.
    """

    from app.api.routes.catalog import get_public_branch_menu, list_public_branches, search_public_catalog

    def list_restaurants() -> list[Restaurant]:
        rows = list_public_branches(
            session=session,
            offset=0,
            limit=100,
            brand_id=None,
            city=None,
            district=None,
        )
        return [{"id": str(row.id), "name": row.name} for row in rows]

    def find_item_restaurants(item: str) -> list[Restaurant]:
        response = search_public_catalog(
            q=item,
            session=session,
            latitude=None,
            longitude=None,
            radius_m=10000,
            limit=50,
            city=None,
            district=None,
            browse=False,
            max_price=None,
            price_currency="JOD",
        )
        seen: dict[Any, dict[str, Any]] = {}
        for row in response.results:
            if row.branch_id not in seen:
                seen[row.branch_id] = {"id": str(row.branch_id), "name": row.branch_name}
        return list(seen.values())

    def get_menu(branch_id: Any) -> Menu | None:
        menus = get_public_branch_menu(branch_id, session=session)
        if not menus:
            return None
        first = menus[0]
        return {
            "categories": [
                {
                    "name": category.name,
                    "items": [
                        {
                            "name": item.name,
                            "price": str(item.price),
                            "is_available": item.is_available,
                        }
                        for item in category.items
                    ],
                }
                for category in first.categories
            ]
        }

    return RestaurantFirstFlow(
        list_restaurants=list_restaurants,
        find_item_restaurants=find_item_restaurants,
        get_menu=get_menu,
    )
