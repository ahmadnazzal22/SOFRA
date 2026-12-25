"""A deterministic stand-in for the assistant's tool-calling model layer.

SOFRA's runtime is provider-neutral: the model decides which tool to call and
the runtime validates, grounds, and executes it.  No local model runtime is
available on the simulation machine, so this adapter implements the same
``complete(messages, tools)`` contract with a small, transparent parser.  It is
deliberately allowed to be *sloppy* on reference turns so the runtime's
grounding and repair path is exercised instead of bypassed.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from app.services.assistant_nlu import normalize_text
from app.services.assistant_runtime import AssistantModelToolCall, AssistantModelTurn

from .models import TurnObservation

_ITEM_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("شاورما", ("شاورما", "شاورمه", "شاورمة", "shawarma")),
    ("برجر", ("برجر", "برغر", "برغر", "burger")),
    ("بيتزا", ("بيتزا", "بيتزه", "pizza")),
    ("دجاج", ("دجاج", "دجاجه", "chicken")),
    ("فلافل", ("فلافل", "falafel")),
    ("منسف", ("منسف", "mansaf")),
    ("كشري", ("كشري", "koshary")),
    ("سمك", ("سمك", "فيش", "fish")),
    ("حلويات", ("حلويات", "حلو", "دونات", "كيك", "donut", "cake")),
    ("مشاوي", ("مشاوي", "مشاوى", "grill")),
)

_CITY_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("الزرقاء", ("الزرقاء", "الزرقا", "زرقاء", "zarqa", "zerqa")),
    ("عمان", ("عمان", "عمّان", "amman")),
    ("إربد", ("اربد", "إربد", "irbid")),
)

_BUDGET_PATTERN = re.compile(
    r"(?:أقل\s+من|اقل\s+من|تحت|دون|ميزانيتي|ميزانية|بحدود)?\s*"
    r"(\d+(?:[.,]\d{1,3})?)\s*(?:دينار|دنانير|دينارا|jod|jd)",
    re.IGNORECASE,
)
_ORDER_ID_PATTERN = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_PRICE_QUESTION = ("بكم", "كم سعر", "كم السعر", "سعر", "price")
_COMPARE_TERMS = ("قارن", "الفرق", "أرخص", "ارخص", "compare")


class ReferenceToolCallingModel:
    """Deterministic function-calling model used only by the simulator."""

    def __init__(self, context: Any) -> None:
        self.context = context

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AssistantModelTurn:
        del tools
        last = messages[-1]
        if last.get("role") == "tool":
            return AssistantModelTurn(text=self._final_answer(messages))
        user_text = str(last.get("content") or "")
        return self._decide(user_text, messages)

    # ------------------------------------------------------------------
    # Tool selection
    # ------------------------------------------------------------------

    def _decide(
        self, user_text: str, messages: list[dict[str, Any]]
    ) -> AssistantModelTurn:
        normalized = normalize_text(user_text)
        sloppy = bool(self.context.scenario.sloppy_model and self.context.turn_index > 0)

        if _has(normalized, ("تتبع", "طلبي", "وين طلبي", "track")):
            return self._track(normalized)

        if _has(normalized, ("توصل", "توصيل", "دليفري", "delivery")):
            return self._delivery(normalized)

        if _has(normalized, ("مطعم", "مطاعم", "restaurant")):
            city = _city(normalized)
            arguments: dict[str, Any] = {"limit": 20}
            if city and not sloppy:
                arguments["city"] = city
            return self._call("search_restaurants", arguments)

        item = _item(user_text)
        budget = _budget(user_text)
        city = _city(normalized)
        price_question = _has(normalized, _PRICE_QUESTION)
        compare = _has(normalized, _COMPARE_TERMS)

        if compare and item is None:
            item = self._last_item(messages) or "بيتزا"

        if item is not None:
            arguments = {
                "query": "واحد" if sloppy and self._is_reference(normalized) else item,
                "browse": False,
                "limit": 20,
            }
            if city and not sloppy:
                arguments["city"] = city
            if budget is not None and not sloppy:
                arguments["max_price"] = budget
                arguments["price_currency"] = "JOD"
            return self._call("search_catalog", arguments)

        if _is_recommendation(normalized):
            arguments = {"browse": True, "limit": 20}
            if budget is not None and not sloppy:
                arguments["max_price"] = budget
                arguments["price_currency"] = "JOD"
            if city and not sloppy:
                arguments["city"] = city
            return self._call("search_catalog", arguments)

        if price_question:
            previous = self._last_item(messages)
            if previous:
                return self._call(
                    "search_catalog",
                    {
                        "query": "واحد" if sloppy else previous,
                        "browse": False,
                        "limit": 20,
                    },
                )

        return AssistantModelTurn(
            text="ممكن توضح أكثر: أي صنف أو مطعم بتقصد؟"
        )

    def _track(self, normalized: str) -> AssistantModelTurn:
        match = _ORDER_ID_PATTERN.search(normalized)
        if match is None:
            return AssistantModelTurn(text="أي طلب تود متابعة حالته؟ أعطني رقم الطلب.")
        return self._call("track_order", {"order_id": match.group(0)})

    def _delivery(self, normalized: str) -> AssistantModelTurn:
        branch_id = self.context.last_branch_id
        if not branch_id:
            city = _city(normalized)
            arguments: dict[str, Any] = {"limit": 10}
            if city:
                arguments["city"] = city
            return self._call("search_restaurants", arguments)
        return self._call(
            "check_delivery",
            {
                "branch_id": branch_id,
                "latitude": 32.07,
                "longitude": 36.09,
            },
        )

    def _call(self, name: str, arguments: dict[str, Any]) -> AssistantModelTurn:
        call = AssistantModelToolCall(
            call_id=f"call_{self.context.turn_index}_{len(self.context.requested_calls)}",
            name=name,
            arguments=arguments,
        )
        self.context.requested_calls.append(call)
        return AssistantModelTurn(tool_calls=[call])

    @staticmethod
    def _is_reference(normalized: str) -> bool:
        return _has(
            normalized,
            ("نفسه", "نفسها", "نفس", "هذا", "هاد", "هاظ", "خليه", "خليها", "وبكم"),
        )

    @staticmethod
    def _last_item(messages: list[dict[str, Any]]) -> str | None:
        for message in reversed(messages):
            if message.get("role") not in {"user", "assistant"}:
                continue
            item = _item(str(message.get("content") or ""))
            if item is not None:
                return item
        return None

    # ------------------------------------------------------------------
    # Answer generation
    # ------------------------------------------------------------------

    def _final_answer(self, messages: list[dict[str, Any]]) -> str:
        tool_messages: list[dict[str, Any]] = []
        for message in reversed(messages):
            if message.get("role") == "assistant":
                break
            if message.get("role") == "tool":
                tool_messages.append(message)
        tool_messages.reverse()

        parts: list[str] = []
        for message in tool_messages:
            raw = str(message.get("content") or "")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                parts.append("ما قدرت أقرأ نتيجة الأداة.")
                continue
            if not isinstance(data, dict):
                continue
            name = str(message.get("name") or "")
            if name == "search_catalog":
                parts.append(self._catalog_answer(data))
            elif name == "search_restaurants":
                parts.append(self._restaurants_answer(data))
            elif name == "check_delivery":
                parts.append(self._delivery_answer(data))
            elif name == "track_order":
                parts.append(self._track_answer(data))

        if not parts:
            return "ما لقيت معلومات كافية. ممكن توضح طلبك أكثر؟"
        return " ".join(part for part in parts if part)

    def _catalog_answer(self, data: dict[str, Any]) -> str:
        rows = [row for row in data.get("results") or [] if isinstance(row, dict)]
        if not rows:
            return "ما لقيت نتائج مطابقة. ممكن توسّع البحث أو تغيّر الصنف؟"

        rows = sorted(
            rows,
            key=lambda row: (
                not bool(row.get("is_available")),
                _decimal(row.get("price")),
            ),
        )
        available = [row for row in rows if row.get("is_available")]
        if not available:
            return "النتائج الموجودة كلها غير متوفرة حالياً."

        shown = available[:3]
        lines = [
            f"{row.get('item_name')} من {row.get('brand_name')} — "
            f"{row.get('price')} {row.get('currency', 'JOD')}"
            for row in shown
        ]
        answer = "لقيت لك: " + "، ".join(lines) + "."
        quantity = self.context.current_quantity
        if quantity and len(shown) == 1:
            price = _decimal(shown[0].get("price"))
            if price:
                answer += (
                    f" السعر لـ {quantity} تقريباً "
                    f"{price * quantity:.3f} دينار قبل رسوم التوصيل."
                )
        return answer

    @staticmethod
    def _restaurants_answer(data: dict[str, Any]) -> str:
        rows = [row for row in data.get("results") or [] if isinstance(row, dict)]
        if not rows:
            return "ما لقيت مطاعم مطابقة في هذه المنطقة."
        lines = []
        for row in rows[:3]:
            place = row.get("city") or ""
            district = row.get("district") or ""
            location = " - ".join(value for value in (place, district) if value)
            lines.append(f"{row.get('name')}" + (f" ({location})" if location else ""))
        return "المطاعم المتاحة: " + "، ".join(lines) + "."

    @staticmethod
    def _delivery_answer(data: dict[str, Any]) -> str:
        distance = data.get("distance_m")
        fee = data.get("delivery_fee")
        currency = data.get("currency", "JOD")
        if distance is None or fee is None:
            return "ما قدرت أفحص التوصيل لهذا الفرع."
        return (
            f"المسافة حوالي {round(float(distance))} متر، ورسوم التوصيل "
            f"{fee} {currency} (بيانات تجريبية)."
        )

    @staticmethod
    def _track_answer(data: dict[str, Any]) -> str:
        if data.get("error"):
            return "ما لقيت طلباً بهذا الرقم."
        status = data.get("status") or data.get("order_status")
        if status:
            return f"حالة الطلب: {status}."
        return "ما لقيت طلباً بهذا الرقم."


def _has(normalized: str, terms: tuple[str, ...]) -> bool:
    return any(term in normalized for term in terms)


def _item(text: str) -> str | None:
    normalized = normalize_text(text)
    for _canonical, terms in _ITEM_TERMS:
        for term in terms:
            if term in normalized:
                return term
    return None


def _city(normalized: str) -> str | None:
    for label, terms in _CITY_TERMS:
        if _has(normalized, terms):
            return label
    return None


def _budget(text: str) -> Decimal | None:
    translated = text.translate(
        str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
    )
    match = _BUDGET_PATTERN.search(translated)
    if match is None:
        return None
    return Decimal(match.group(1).replace(",", "."))


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("999999")


def is_observation_answer(text: str) -> bool:
    """Small helper used by tests to distinguish an answer from a tool turn."""

    return bool(text) and not text.lstrip().startswith("{")


def observation_from_turn(turn: TurnObservation) -> TurnObservation:
    """Identity helper that keeps the public import surface explicit."""

    return turn
