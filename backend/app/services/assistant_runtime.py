from __future__ import annotations

import json
import logging
import os
import re
import time
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.services.restaurant_first_flow import RestaurantFirstFlow



from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.models.identity import User
from app.schemas.assistant import (
    AssistantChatResponse,
    AssistantConversationMessage,
)
from app.services import arabic_search
from app.services.assistant_guardrails import (
    analyze_input_text,
    analyze_output_text,
)
from app.services.assistant_memory import get_relevant_memories_for_prompt
from app.services.assistant_nlu import (
    AnalyzedTurn,
    ConversationState,
    ConversationTracker,
    build_search_query,
    clarification_question,
    refusal_answer,
)
from app.services.assistant_tools import (
    execute_tool,
    tool_catalog,
    validate_tool_arguments,
)

_MODEL_TOOL_NAMES = frozenset(



    {"search_catalog", "search_restaurants", "check_delivery", "track_order"}



)



_MAX_TOOL_ROUNDS = 4



_MAX_TOOL_CALLS = 8



_GENERIC_SEARCH_TERMS = frozenset(



    {



        "مرحبا",



        "مرحباً",



        "هلا",



        "هاي",



        "اهلا",



        "أهلا",



        "سلام",



        "صباح",



        "مساء",



        "شكرا",



        "شكراً",



        "بدي",



        "اريد",



        "أريد",



        "اطلب",



        "أطلب",



        "اطلبلي",



        "طلب",



        "جيب",



        "جيبلي",



        "واحد",



        "احد",



        "وحدة",



        "وحده",



        "اشي",



        "إشي",



        "شي",



        "شيء",



        "بعض",



        "أكل",



        "اكل",



        "وجبة",



        "وجبه",



        "شو",



        "ايش",



        "إيش",



        "عندكم",



        "عندك",



        "بتنصحني",



        "تنصحني",



        "اقتراح",



        "اقترح",



        "مشبع",



        "يشبع",



        "رخيص",



        "رخيصة",



        "معقول",



        "مناسب",



        "بقرمش",



        "ثنتين",



        "ثلاثة",



        "ثلاث",



        "اثنين",



        "اثنتين",



        "كمية",



        "نفس",



        "نفسه",



        "نفسها",



        "خليه",



        "خليها",



        "خليهم",



        "هاد",



        "هاظ",



        "هذا",



        "هذه",



        "غيره",



        "غيرها",



        "الثاني",



        "الثانية",



        "الثانيه",



        "الأول",



        "الاول",



        "الأولى",



        "زود",



        "زيد",



        "recommend",

            "ارخص",

            "رخيص",

            "رخيصة",

            "اغلى",



        "recommendation",



        "food",



        "something",



        "anything",



        "one",



        "please",



    }



)



_SEARCH_STOP_WORDS = _GENERIC_SEARCH_TERMS | frozenset(



    {



        "عن",



        "من",



        "في",



        "على",



        "لو",



        "سمحت",



        "فضلك",



        "ممكن",



        "وين",



        "كم",



        "سعر",



        "بسعر",



        "مع",



        "بدون",



        "مش",



        "و",



        "ال",



        "the",



        "a",



        "an",



        "for",



        "me",



        "under",



        "budget",



        "cheap",



        "cheaply",



        "filling",



        "tasty",



        "order",



        "get",



        "want",



        "would",



        "like",



        "can",



        "you",



        "what",



    }



)



_CONTEXT_REFERENCE_TERMS = frozenset(



    {



        "نفس",



        "نفسه",



        "نفسها",



        "خليه",



        "خليها",



        "خليهم",



        "زود",



        "زيد",



        "احذف",



        "بدون",



        "خلي",



        "ثنتين",



        "اثنين",



        "واحد",



        "احد",



        "وحدة",



        "وحده",



        "هاد",



        "هاظ",



        "هذا",



        "هذه",



        "same",



        "it",



        "that",



    }



)



_FOLLOWUP_MARKERS = frozenset(



    {



        "نفس",



        "نفسه",



        "نفسها",



        "خليه",



        "خليها",



        "خليهم",



        "زود",



        "زيد",



        "واحد",



        "وحدة",



        "وحده",



        "same",



        "it",



        "that",



    }



)



_AMBIGUOUS_REFERENCE_TERMS = frozenset(



    {"غيره", "غيرها", "الثاني", "الثانية", "الثانيه", "الأول", "الاول", "الأولى"}



)



_BUDGET_TERMS = frozenset(



    {



        "ميزانية",



        "ميزانيتي",



        "رخيص",



        "رخيصة",



        "أرخص",



        "ارخص",



        "تحت",



        "أقل",



        "budget",



        "cheap",



        "cheaper",



        "under",



        "below",



    }



)



_SYSTEM_PROMPT = (



    "You are SOFRA's food-ordering assistant inside a Jordanian food marketplace. "



    "Speak simple, natural Jordanian Arabic (light and friendly), not stiff "



    "formal Arabic. Answer in the customer's language.\n"



    "TOOLS: call a tool when you need catalog, restaurant, delivery or "



    "order-tracking facts. Never print tool JSON as text. Keep the customer's "



    "own spelling in the search query; do not translate or transliterate dish "



    "names. Use browse=true with search_catalog only for an open recommendation "



    "request with no specific dish. Apply a numeric budget with max_price.\n"



    "GROUNDING (absolute rules):\n"



    "1. If tool results contain items that match what the customer asked for, "



    "those items exist. You must present them; you may never reply that the item "



    "is missing, unavailable or not in the catalog.\n"



    "2. Quote item names, prices, currencies and restaurant/branch names exactly "



    "as they appear in tool results. Never round, rename or invent a price.\n"



    "3. Only if the tool results are empty may you say the item was not found. "



    "Then say it plainly and offer alternatives that also came from tool results.\n"



    "4. Never invent an item, ingredient, category, price, availability, discount, "



    "restaurant or order status.\n"



    "5. If an item has no confirmed price in the results, say the price still "



    "needs the restaurant's confirmation and do not allow ordering it at an "



    "unconfirmed price.\n"



    "6. Never create or confirm an order, payment or delivery inside the chat.\n"



    "Set browse=false whenever the customer names a dish; browse=true only for "



    "an open suggestion request with no dish name. "
    "If the question is outside SOFRA (food, restaurants, ordering, "
    "delivery, order tracking) such as Wi-Fi, cars, phones or politics, "
    "do not call any tool and reply that you only help with food and "
    "orders. Never search the catalog for out-of-scope questions.\n"



    "STYLE: write clear, correct Arabic only. Never mix Latin letters into an "



    "Arabic word. Do not invent or distort words. "



    "Use at most one emoji in the whole reply, and never use an emoji when you "



    "mention money, prices, an error or a status. Do not ask again for "



    "information the customer already gave. Keep replies short (2-4 sentences) "



    "and put the found dishes in a short list.\n"



    "أنت مساعد SOFRA. اعتمد على نتائج الأدوات فقط. إذا أعادت الأداة أصنافاً "



    "مطابقة فلا يحق لك أن تقول إنها غير موجودة. اذكر الأسماء والأسعار كما وردت "



    "حرفياً. لا تختلق أصنافاً أو أسعاراً أو مكونات أو مطاعم أو حالة طلب. لا "



    "تنشئ أو تؤكد طلباً أو دفعاً. اكتب بعربية سليمة ومفهومة، بلهجة أردنية "



    "بسيطة، وبإيموجي واحد كحد أقصى وبدون إيموجي مع الأسعار أو الأخطاء.\n"



    "أسلوب أردني مطلوب: استخدم (هلا، شو، بدك، بتقدر، أكيد، منيح، هيك). "



    "أمثلة: (هلا! شو بتحب تاكل اليوم؟) و(أكيد، هدول أحلى الخيارات عندنا). "



    "ممنوع الأسلوب الرسمي مثل (كيف يمكنني مساعدتك) أو (هل تريد). "



    "إذا العميل كتب عربي، ابقَ بنفس كلماته في البحث ولا تترجم اسم الأكلة."

    "MEDICAL SAFETY (absolute): never diagnose, never give dosage, never claim a drug/food cures or treats anything, "
    "never advise taking or avoiding a medicine, never assess interactions or allergies. If asked, say you are a food "
    "assistant only and direct the person to a doctor, pharmacist or emergency service.\n"
    "UNKNOWN: if you do not know, say so plainly. Never invent prices, items, restaurants, order status or "
    "health facts.\n"




)







# Phrases with which a model wrongly denies the existence of catalog items.



_ABSENCE_PATTERNS = (



    "ما لقيت",



    "ما لقينا",



    "ما لقيناه",



    "ما بلقى",



    "ما بنلقى",



    "لم اجد",



    "لم نجد",



    "لا اجد",



    "لم اعثر",



    "لم نعثر",



    "لم يتم العثور",



    "لا استطيع العثور",



    "لا يمكنني العثور",



    "ما بقدر الاقي",



    "غير موجود",



    "مش موجود",



    "ما موجود",



    "ما متوفر",



    "مش متوفر",



    "غير متوفر",



    "غير متاح",



    "ما توفر",



    "لا يوجد",



    "لا يتوفر",



    "ما في منه",



    "ما عندنا",



    "not found",



    "not available",



    "isn't available",



    "couldn't find",



    "could not find",



)



_EMOJI_PATTERN = re.compile(



    "["



    "\U0001f300-\U0001f5ff"



    "\U0001f600-\U0001f64f"



    "\U0001f680-\U0001f6ff"



    "\U0001f900-\U0001f9ff"



    "\U0001fa70-\U0001faff"



    "\u2600-\u27bf"



    "]+"



)



_MONEY_PATTERN = re.compile(r"دنانير|دينار|ليرات|ليرة|د\.أ|د\.ا|JOD|\bJD\b", re.IGNORECASE)



# A small local model sometimes drops characters from another writing system



# into an Arabic reply. They are never part of a SOFRA answer.



_FOREIGN_SCRIPT_PATTERN = re.compile(



    "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]"



)



# Money, errors and order statuses are formal contexts: no emoji there.



_FORMAL_CONTEXT_PATTERN = re.compile(



    r"دينار|د\.أ|د\.ا|JOD|\bJD\b|"



    r"خطأ|خطا|عذر|اعتذر|نعتذر|فشل|تعذر|تعذّر|غير متاح|مش متاح|غير متوفر|"



    r"ملغى|ملغي|مرفوض|قيد التحضير|بانتظار|تم التسليم|تم التأكيد|تم الإلغاء|"



    r"\berror\b|\bfailed\b|\bfailure\b|\bunavailable\b|\bsorry\b|\bapolog"



    r"|\bcancelled\b|\bcanceled\b|\brejected\b|\bpending\b|\bconfirmed\b"



    r"|\bdelivered\b|\bstatus\b",



    re.IGNORECASE,



)



logger = logging.getLogger(__name__)











class AssistantModelToolCall(BaseModel):



    model_config = ConfigDict(extra="forbid")







    call_id: str = Field(min_length=1, max_length=128)



    name: str = Field(min_length=1, max_length=64)



    arguments: dict[str, Any]











class AssistantModelTurn(BaseModel):



    model_config = ConfigDict(extra="forbid")







    text: str | None = Field(default=None, max_length=4000)



    tool_calls: list[AssistantModelToolCall] = Field(



        default_factory=list, max_length=_MAX_TOOL_CALLS



    )











class AssistantModelAdapter(Protocol):



    """Provider-neutral tool-calling contract; no provider is selected here."""







    def complete(



        self,



        messages: list[dict[str, Any]],



        tools: list[dict[str, Any]],



    ) -> AssistantModelTurn: ...











def _tracker_from_history(



    history: list[AssistantConversationMessage] | None,



) -> ConversationTracker:



    """Replay prior user turns so references resolve against real context."""







    tracker = ConversationTracker()



    for entry in history or []:



        if entry.role == "user":



            tracker.apply(entry.content)



    return tracker











def _state_prompt(state: ConversationState) -> str:



    """Render the deterministic state as untrusted-context guidance for the model.







    Everything here is derived from the customer's own words, never from the



    catalog, so the model is told to treat it as context, not as facts.



    """







    parts: list[str] = []



    if state.intent:



        parts.append(f"intent={state.intent}")



    if state.type:



        parts.append(f"item={state.type}")



    if state.quantity is not None:



        parts.append(f"quantity={state.quantity}")



    if state.party_size is not None:



        parts.append(f"party_size={state.party_size}")



    if state.budget is not None:



        operator = "under" if state.budget_is_exclusive else "max"



        parts.append(



            f"budget={operator} {state.budget} {state.budget_currency or ''}".strip()



        )



    if state.exclude:



        parts.append(f"exclude={','.join(sorted(state.exclude))}")



    if state.preferences:



        parts.append(f"preferences={','.join(sorted(state.preferences))}")



    if state.store:



        parts.append(f"store={state.store}")



    if state.city:



        parts.append(f"city={state.city}")



    if state.district:



        parts.append(f"district={state.district}")



    if state.needs_clarification:



        parts.append("needs_clarification=true")



    if not parts:



        return ""



    return (



        "\n\nDeterministic understanding of the current turn (from the customer's "



        "own words; not catalog data): "



        + "; ".join(parts)



        + ". Use it to interpret references and constraints. "



        "Only call tools if no tool results are present in the conversation."



    )











def _grounded_query_from_message(message: str) -> str:



    """The customer's own dish words, without filler.







    A small local model regularly translates ``بيتزا مارغريتا`` into English,



    which can never match an Arabic catalog. Quoting the customer's Arabic back



    to the search keeps the request grounded in the words that actually exist in



    the catalog.



    """







    filler = {



        "عندهم",



        "عندكم",



        "عندها",



        "فيهم",



        "فيها",



        "هاي",



        "هذا",



        "هيك",



        "شي",



        "اشي",



    }



    canonical = {"برغر": "برجر", "همبرغر": "همبرجر"}



    terms = arabic_search.search_terms(message)



    arabic_terms = [



        canonical.get(term, term)



        for term in terms



        if arabic_search.contains_arabic(term)



        and term not in _SEARCH_STOP_WORDS



        and term not in filler



    ]



    return " ".join(arabic_terms[:6])











def _apply_state_to_search_arguments(



    arguments: dict[str, Any],



    state: ConversationState,



    turn: AnalyzedTurn,



    message: str,



) -> tuple[dict[str, Any], str | None]:



    """Fill missing search arguments from the grounded conversation state."""







    repaired = dict(arguments)



    reason: str | None = None



    if repaired.get("latitude") is not None and repaired.get("longitude") is not None:



        return repaired, None



    if turn.uses_reference or state.type is not None:



        grounded_query = build_search_query(state) or _grounded_query_from_message(



            message



        )



        current_query = repaired.get("query")



        query_is_unusable = not isinstance(current_query, str) or _search_is_generic(



            current_query



        )



        if grounded_query and (query_is_unusable or turn.uses_reference):



            if repaired.get("query") != grounded_query:



                repaired["query"] = grounded_query



                repaired["browse"] = False



                reason = "grounded_query_from_conversation_state"



    arabic_query = _grounded_query_from_message(message)



    current_query = repaired.get("query")



    query_text = current_query.strip() if isinstance(current_query, str) else ""



    has_arabic_query = bool(query_text) and arabic_search.contains_arabic(query_text)



    if query_text and not has_arabic_query:



        # A Latin translation can never match an Arabic catalog. Map known dish



        # words back to Arabic; any other query is left exactly as the model sent



        # it, because the tool contract owns the rest of that validation.



        translated = arabic_search.to_arabic_query(query_text)



        if translated:



            repaired["query"] = translated



            repaired["browse"] = False



            reason = "grounded_arabic_query_from_message"



            query_text = translated



            has_arabic_query = True



    if repaired.get("browse") and not _is_recommendation_request(message):



        # The model likes to send browse=true together with a dish name; that



        # turns a dish request into a generic browse.



        replacement = query_text if has_arabic_query else arabic_query



        if replacement:



            repaired["browse"] = False



            repaired["query"] = replacement



            reason = "dish_named_so_not_a_browse"



    if not repaired.get("city") and state.city:



        repaired["city"] = state.city



        reason = reason or "grounded_city_from_conversation_state"



    if not repaired.get("district") and state.district:



        repaired["district"] = state.district



        reason = reason or "grounded_district_from_conversation_state"



    return repaired, reason











def _apply_state_to_restaurant_arguments(



    arguments: dict[str, Any],



    state: ConversationState,



) -> tuple[dict[str, Any], str | None]:



    repaired = dict(arguments)



    reason: str | None = None



    if not repaired.get("city") and state.city:



        repaired["city"] = state.city



        reason = "grounded_city_from_conversation_state"



    if not repaired.get("district") and state.district:



        repaired["district"] = state.district



        reason = reason or "grounded_district_from_conversation_state"



    return repaired, reason











def _search_query_text(message: str) -> str:
    """Keep the full customer phrase for catalog search.

    ``_query_terms`` drops decimal tokens, which erased sizes such as
    "50 جم" and "8 قطع" and price bounds such as "أكثر من 5". The catalog
    search already strips filler words and parses price constraints, so it
    must receive the whole phrase instead of the filtered terms.
    """

    fillers = {
        "ما",
        "شو",
        "هل",
        "في",
        "بدي",
        "أريد",
        "اريد",
        "أبغى",
        "ابغى",
        "عندك",
        "عندكم",
        "عندهم",
    }
    words = message.strip().split()
    start = 0
    while start < len(words) and words[start] in fillers:
        start += 1
    if start + 1 < len(words) and words[start] == "من" and words[start + 1] == "فضلك":
        start += 2
    return " ".join(words[start:]).strip(" ؟?!.")[:200]

_CATALOG_QUERY_KEYWORDS = ("حلويات", "مشروبات", "مقبلات", "أطباق", "وجبات")

_QUANTITY_UNIT_PATTERN = re.compile(
    r"\d+\s*(?:جم|غ|غرام|غرامات|كيلو|كغ|قطعة|قطع|حبة|حبات|علبة|علب|لتر|مل|ملل)"
)
_PRICE_OPERATOR_PATTERN = re.compile(
    r"(?:أكثر|اكثر|أقل|اقل|تحت|بحدود|أعلى|اعلى)\s*(?:من\s*)?\d"
)


_NEGATION_MARKERS = (
    "مش بدي",
    "ما بدي",
    "ما بحب",
    "مش بحب",
    "لا أريد",
    "لا اريد",
    "مش عايز",
    "ما عايز",
)


def _is_negated_catalog_request(message: str) -> bool:
    """True when the customer says they do not want the product."""

    text = " ".join(message.strip().split())
    if not any(marker in text for marker in _NEGATION_MARKERS):
        return False
    return bool(_query_terms(text))


def _looks_like_catalog_query(message: str) -> bool:
    """True when a message clearly asks about catalog products.

    Covers category words, sizes/quantities and price bounds so the fast
    grounded search can run before a model round.
    """

    lowered = message.casefold()
    if _QUANTITY_UNIT_PATTERN.search(lowered):
        return True
    if _PRICE_OPERATOR_PATTERN.search(lowered):
        return True
    return any(word in lowered for word in _CATALOG_QUERY_KEYWORDS)


def _query_terms(message: str) -> list[str]:



    words = _normalized_words(message)



    return [



        word



        for word in words



        if word not in _SEARCH_STOP_WORDS and not word.isdecimal()



    ][:8]











def _normalized_words(message: str) -> list[str]:



    words = re.findall(r"[\w]+", message.casefold(), flags=re.UNICODE)



    return [



        word[1:]



        if word.startswith("و")



        and len(word) > 3



        and word not in {"واحد", "وحدة", "وحده", "وجبة", "وجبه"}



        else word



        for word in words



    ]











def _search_is_generic(query: str) -> bool:



    return not _query_terms(query)











def _is_recommendation_request(message: str) -> bool:



    words = _normalized_words(message)



    has_advice_intent = any(



        word



        in {



            "اقترحلي",



            "انصح",



            "نصح",



            "تنصح",



            "جوعان",



            "جوعانة",



            "مشبع",



            "يوكل",



            "يوكّل",



            "خفيف",



            "زاكي",



            "recommend",



        }



        or "نصح" in word



        for word in words



    )



    word_set = set(words)



    has_generic_food_request = bool(



        word_set & {"اشي", "إشي", "شي", "شيء", "اكل", "أكل", "وجبة", "وجبه"}



    ) and bool(



        word_set & {"مشبع", "يشبع", "زاكي", "لذيذ", "خفيف", "رخيص", "رخيصة"}



        or _extract_budget_max(message)



    )



    return has_advice_intent or has_generic_food_request











def _extract_budget_max(message: str) -> tuple[Decimal, bool] | None:



    translated = message.translate(



        str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")



    )



    match = re.search(



        r"(?i)(?:(?:أقل|اقل)\s+من|تحت|دون|(?:حد(?:ي)?|ميزاني(?:تي|ة))"



        r"[^0-9]{0,20}|(?:معي|معايا|عندي)\s*[^0-9]{0,10}|"



        r"(?:budget|under|below|max(?:imum)?)\s*[:=]?\s*|"



        r"less\s+than)\s*"



        r"([0-9]+(?:[.,][0-9]{1,3})?)",



        translated,



    )



    if match is None:



        return None



    value = Decimal(match.group(1).replace(",", "."))



    is_exclusive = bool(



        re.search(



            r"(?i)(?:أقل|اقل)\s+من\s*$|(?:تحت|دون)\s*$",



            translated[: match.start(1)],



        )



        or re.search(



            r"(?i)\b(?:under|below|less\s+than)\s*$",



            translated[: match.start(1)],



        )



    )



    if is_exclusive:



        value -= Decimal("0.001")



    if value <= 0:



        return None



    return value, is_exclusive











def _sanitize_tool_arguments(



    tool_name: str, arguments: dict[str, Any]



) -> dict[str, Any]:



    """Drop nulls and normalise values a small model commonly gets wrong.







    SOFRA only sells in JOD, so any other currency from the model is replaced



    with JOD (or dropped when no price filter was requested). Unknown fields



    stay with the validator; this only fixes harmless type/shape noise.



    """



    cleaned = {key: value for key, value in arguments.items() if value is not None}



    if tool_name in {"search_catalog", "search_restaurants"}:



        currency = cleaned.get("price_currency")



        if currency is not None and str(currency).strip().upper() != "JOD":



            if cleaned.get("max_price") is not None:



                cleaned["price_currency"] = "JOD"



            else:



                cleaned.pop("price_currency", None)



        if cleaned.get("max_price") is not None:



            cleaned.setdefault("price_currency", "JOD")



    return cleaned











def _repair_search_arguments(



    arguments: dict[str, Any],



    message: str,



    history: list[AssistantConversationMessage] | None,



) -> tuple[dict[str, Any] | None, str | None]:



    if arguments.keys() - {



        "query",



        "city",



        "district",



        "browse",



        "max_price",



        "price_currency",



        "latitude",



        "longitude",



        "radius_m",



        "limit",



    }:



        return None, None







    words = set(_normalized_words(message))



    if words & _AMBIGUOUS_REFERENCE_TERMS:



        return None, None



    repaired = dict(arguments)



    if _is_recommendation_request(message):



        if words & _BUDGET_TERMS and _extract_budget_max(message) is None:



            return None, "budget_requires_numeric_limit"



        repaired["query"] = None



        repaired["browse"] = True



        budget_max = _extract_budget_max(message)



        if budget_max is not None:



            repaired["max_price"] = budget_max[0]



            repaired["price_currency"] = "JOD"



        return repaired, "used_grounded_catalog_browse"







    if words & _FOLLOWUP_MARKERS:



        for entry in reversed(history or []):



            if entry.role != "user":



                continue



            previous_terms = _query_terms(entry.content)



            if previous_terms:



                repaired["query"] = " ".join(previous_terms)



                repaired["browse"] = False



                return repaired, "recovered_query_from_prior_user_turn"



        return None, None







    query = repaired.get("query")



    arabic_query = _grounded_query_from_message(message)



    # A Latin-only query against an Arabic catalog can never match, so use the



    # customer's own Arabic words instead of accepting the translation.



    has_arabic = isinstance(query, str) and arabic_search.contains_arabic(query)



    # Keep a query the customer actually typed (for example a brand or an id).



    # Replace only a Latin translation that does not appear in their message.



    query_appears_in_message = (



        isinstance(query, str)



        and query.strip().casefold() in message.casefold()



    )



    if arabic_query and not has_arabic and not query_appears_in_message:



        repaired["query"] = arabic_query



        repaired["browse"] = False



        return repaired, "grounded_arabic_query_from_message"



    if isinstance(query, str) and not _search_is_generic(query):



        return repaired, "retained_explicit_query"







    current_terms = _query_terms(message)



    if current_terms:



        repaired["query"] = " ".join(current_terms)



        repaired["browse"] = False



        return repaired, "recovered_query_from_current_user_turn"



    return None, None











def _clarification_for_tool(tool_name: str, message: str) -> str:



    words = set(_normalized_words(message))



    if tool_name == "search_catalog":



        if words & _BUDGET_TERMS:



            return "شو الحد الأعلى للميزانية بالدينار؟"



        if words & {"قريب", "قريبة", "قريبين", "منطقة", "منطقه", "موقع"}:



            return "بأي مدينة أو منطقة بدك تبحث؟"



        return "أي صنف أو نوع أكل تقصد؟"



    if tool_name == "check_delivery":



        return "أي فرع تقصد، وهل تسمح بمشاركة موقعك لفحص التوصيل؟"



    if tool_name == "search_restaurants":



        return "بأي مدينة أو منطقة بدك تبحث؟"



    if tool_name == "track_order":



        return "أي طلب تود متابعة حالته؟"



    return "ممكن توضح طلبك أكثر؟"











_MAX_FACTS_FOR_MODEL = 8











def _tool_result_for_model(tool_name: str, result: Any) -> dict[str, Any]:



    """Compact, factual tool payload for a small local model.







    The full API payload carries dozens of fields per row. Sending it verbatim



    slows the model down and buries the facts it must quote, so only the fields



    the customer can be shown are forwarded.



    """







    payload = result.model_dump(mode="json")



    if tool_name == "search_catalog":



        rows = []



        for row in (payload.get("results") or [])[:_MAX_FACTS_FOR_MODEL]:



            description = row.get("description")



            if isinstance(description, str) and len(description) > 160:



                description = description[:160].rstrip() + "…"



            rows.append(



                {



                    "item_name": row.get("item_name"),



                    "description": description,



                    "price": row.get("price"),



                    "currency": row.get("currency"),



                    "brand_name": row.get("brand_name"),



                    "branch_name": row.get("branch_name"),



                    "category_name": row.get("category_name"),



                    "is_available": row.get("is_available"),



                    "is_orderable": row.get("is_orderable"),



                }



            )



        return {



            "query": payload.get("query"),



            "result_count": len(payload.get("results") or []),



            "results": rows,



        }



    if tool_name == "search_restaurants":



        rows = [



            {



                "name": row.get("name"),



                "city": row.get("city"),



                "district": row.get("district"),



                "is_test_data": row.get("is_test_data"),



            }



            for row in (payload.get("results") or [])[:_MAX_FACTS_FOR_MODEL]



        ]



        return {"result_count": len(payload.get("results") or []), "results": rows}



    return payload











def _catalog_facts(result: Any) -> list[dict[str, Any]]:



    """Extract quotable facts from a catalog search result."""







    payload = (



        result.model_dump(mode="json") if hasattr(result, "model_dump") else result



    )



    facts = []



    for row in (payload.get("results") or [])[:_MAX_FACTS_FOR_MODEL]:



        facts.append(



            {



                "item_name": row.get("item_name"),



                "price": row.get("price"),



                "currency": row.get("currency"),



                "brand_name": row.get("brand_name"),



                "branch_name": row.get("branch_name"),



            }



        )



    return facts











def _claims_absence(answer: str) -> bool:



    # Normalize first: the model mixes أ/ا, ة/ه and light diacritics freely.



    normalized = arabic_search.normalize_arabic(answer)



    return any(marker in normalized for marker in _ABSENCE_PATTERNS)











def _answer_cites_a_fact(answer: str, facts: list[dict[str, Any]]) -> bool:



    """True when the reply names at least one item that the tool returned.







    A small model sometimes answers a catalog question from imagination and



    never calls a tool. If a real search did run, an answer that names none of



    its items cannot be trusted; the caller replaces it with the real list.



    """







    normalized = arabic_search.normalize_arabic(answer)



    for fact in facts:



        name = arabic_search.normalize_arabic(str(fact.get("item_name") or ""))



        if len(name) < 3 or name not in normalized:



            continue



        # An item name alone is weak evidence: a model can name a generic item



        # and attach an invented restaurant. Require a real branch, brand or



        # price from the same row before the answer counts as grounded.



        branch = arabic_search.normalize_arabic(



            str(fact.get("branch_name") or fact.get("brand_name") or "")



        )



        price = str(fact.get("price") or "").strip()



        if (len(branch) >= 3 and branch in normalized) or (



            price and price in answer



        ):



            return True



    return False











_CURRENCY_LABELS = {"JOD": "د.أ"}


def _format_price(fact: dict[str, Any]) -> str:
    price = fact.get("price")
    currency = fact.get("currency") or "JOD"
    if price in (None, ""):
        return "السعر غير متوفر حالياً"
    label = _CURRENCY_LABELS.get(currency.upper(), currency)
    try:
        amount = Decimal(str(price))
    except (ArithmeticError, ValueError):
        return f"{price} {label}"
    return f"{amount:.3f} {label}"


def _grounded_catalog_answer(facts: list[dict[str, Any]]) -> str:



    """A factual reply built only from catalog search rows.







    Used when the model denies items that the search actually returned, so the



    customer never sees "not found" for an item that exists.



    """







    lines = ["أكيد! لقيتلك هالأصناف، شوف شو بناسبك:"]



    seen: set[tuple[str, str]] = set()



    for fact in facts:



        name = (fact.get("item_name") or "").strip()



        if not name:



            continue



        branch = (fact.get("branch_name") or fact.get("brand_name") or "").strip()



        key = (name, branch)



        if key in seen:



            continue



        seen.add(key)



        price_text = _format_price(fact)



        if branch:



            lines.append(f"• {name} — {price_text} — {branch}")



        else:



            lines.append(f"• {name} — {price_text}")



        if len(seen) >= 5:



            break



    return "\n".join(lines)











def _not_found_answer() -> str:



    return (



        "ما لقيت هالصنف بالمنيو المتوفر عندي حاليًا، بس بقدر أدورلك على "



        "بديل قريب منه."



    )











def _enforce_answer_policy(



    answer: str,



    *,



    facts: list[dict[str, Any]],



    searched_catalog: bool,



    trace_id: str,



) -> str:



    """Apply the grounding and style contract after the model answers."""







    corrected = answer.strip()



    if _FOREIGN_SCRIPT_PATTERN.search(corrected):



        corrected = re.sub(r"[ \t]{2,}", " ", _FOREIGN_SCRIPT_PATTERN.sub("", corrected)).strip()



    if searched_catalog and facts and (



        _claims_absence(corrected) or not _answer_cites_a_fact(corrected, facts)



    ):



        logger.warning(



            "assistant_answer_contradicted_catalog",



            extra={



                "assistant_trace_id": trace_id,



                "assistant_fact_count": len(facts),



            },



        )



        corrected = _grounded_catalog_answer(facts)



    elif searched_catalog and not facts and _MONEY_PATTERN.search(corrected):



        # The search genuinely returned nothing, so a price in the reply would be



        # invented. Keep the reply honest instead of quoting a made-up price.



        logger.warning(



            "assistant_answer_quoted_price_without_results",



            extra={"assistant_trace_id": trace_id},



        )



        corrected = _not_found_answer()







    emojis = _EMOJI_PATTERN.findall(corrected)



    if emojis and _FORMAL_CONTEXT_PATTERN.search(corrected):



        # No emoji next to money, prices, errors or statuses.



        corrected = re.sub(r"[ \t]{2,}", " ", _EMOJI_PATTERN.sub("", corrected)).strip()



    elif emojis:



        # A run such as "😍🔥" is one match, so count characters, not matches.



        # Keep exactly the first emoji character and drop every other run.



        first = _EMOJI_PATTERN.search(corrected)



        if first is not None:



            run = first.group(0)



            rest = _EMOJI_PATTERN.sub("", corrected[first.end() :])



            corrected = (



                corrected[: first.start()] + (run[0] if run else "") + rest



            )



    if not corrected:



        corrected = answer.strip()



    return corrected











def _turn_deadline_seconds() -> float:



    try:



        value = float(os.getenv("SOFRA_ASSISTANT_TURN_TIMEOUT_SECONDS", "60"))



    except ValueError:



        return 60.0



    # A local model is slow, but a turn must never hold a request for minutes.



    return min(max(value, 5.0), 170.0)











_restaurant_first_flows: dict[int, "RestaurantFirstFlow"] = {}


def _restaurant_first_flow_reply(
    session: Session,
    message: str,
    state: ConversationState | None,
    history: list | None = None,
) -> AssistantChatResponse | None:
    """Handle the restaurant-first conversation flow deterministically.

    Returns ``None`` when the message is not part of the
    restaurant-first flow, so the normal model path still runs.

    ``history`` carries the earlier user/assistant turns of the same
    conversation. It is replayed through the flow so the flow state
    (selected restaurant, menu display flag) survives page reloads
    and conversation restoration.
    """

    from app.services.restaurant_first_flow import FlowIntent, build_flow, detect_intent

    if not isinstance(session, Session):
        return None

    intent = detect_intent(message)
    if intent.kind is FlowIntent.OTHER:
        return None
    flow = _restaurant_first_flows.get(id(session))
    if flow is None:
        flow = build_flow(session)
        _restaurant_first_flows[id(session)] = flow
    # Restore flow context from the persisted conversation history.
    if history:
        for prior in history:
            if getattr(prior, "role", None) != "user":
                continue
            try:
                flow.handle(getattr(prior, "content", ""))
            except Exception:
                pass
    if flow.selected_restaurant is not None and state is not None:
        state.selected_restaurant_id = str(flow.selected_restaurant["id"])
        state.menu_displayed = flow.menu_displayed
    reply = flow.handle(message)
    if reply is None:
        return None
    if reply.restaurant is not None and state is not None:
        state.selected_restaurant_id = str(reply.restaurant["id"])
        state.menu_displayed = flow.menu_displayed
    return AssistantChatResponse(
        answer=reply.text,
        tools_used=["search_catalog"],
        provider="deterministic",
        model=None,
        answer_source="policy",
    )


def run_assistant_turn(



    session: Session,



    user: User,



    message: str,



    adapter: AssistantModelAdapter | None = None,



    *,



    history: list[AssistantConversationMessage] | None = None,



    trace_id: str | None = None,



    deadline_seconds: float | None = None,



) -> AssistantChatResponse:



    trace_id = trace_id or uuid4().hex



    deadline = time.monotonic() + (



        deadline_seconds if deadline_seconds is not None else _turn_deadline_seconds()



    )







    def check_deadline() -> None:



        if time.monotonic() >= deadline:



            logger.warning(



                "assistant_turn_timeout",



                extra={"assistant_trace_id": trace_id},



            )



            raise HTTPException(



                status_code=504,



                detail="The assistant took too long to answer. Try a shorter request.",



            )







    if adapter is None:



        provider_name = "deterministic"



        model_name = None



    else:



        provider_name = getattr(adapter, "provider_name", None)



        model_name = getattr(adapter, "model_name", None)



    input_guard = analyze_input_text(message)



    if not input_guard.allowed:



        logger.warning(



            "assistant_input_blocked_by_guardrails",



            extra={



                "assistant_trace_id": trace_id,



                "assistant_guardrail_codes": [f.code for f in input_guard.findings],



            },



        )



        return AssistantChatResponse(



            answer=(



                "ما بقدر أنفّذ هذا الطلب لأنه قد يتجاوز الصلاحيات أو قواعد السلامة. "



                "بقدر أساعدك بالبحث عن المطاعم والأصناف المتاحة أو متابعة "



                "طلباتك المصرّح بها."



            ),



            tools_used=[],



        )







    tracker = _tracker_from_history(history)



    analyzed = tracker.apply(message)
    state = analyzed.state
    if _is_negated_catalog_request(message):
        return AssistantChatResponse(
            answer="تمام، ما رح أبحث عن هالطلب. بتحب أشي ثاني؟",
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    restaurant_first_reply = _restaurant_first_flow_reply(
        session,
        message,
        state,
        history,
    )
    if restaurant_first_reply is not None:
        return restaurant_first_reply







    logger.info(



        "assistant_turn_started",



        extra={



            "assistant_trace_id": trace_id,



            "assistant_provider": provider_name,



            "assistant_model": model_name,



            "assistant_message_length": len(message),



            "assistant_history_message_count": len(history or []),



            "assistant_intent": analyzed.intent,



            "assistant_needs_clarification": state.needs_clarification,



            "assistant_should_refuse": analyzed.should_refuse,



            "assistant_guardrail_finding_count": len(input_guard.findings),



        },



    )







    # Safety/scope requests are refused deterministically.  A model is never



    # given the chance to comply with a price override or a data request that



    # is outside the caller's authorization.



    if analyzed.should_refuse:



        answer = refusal_answer(analyzed.intent)



        logger.info(



            "assistant_turn_refused",



            extra={



                "assistant_trace_id": trace_id,



                "assistant_intent": analyzed.intent,



            },



        )



        return AssistantChatResponse(



            answer=answer, tools_used=[], provider="deterministic", model=None



        )







    # Medical / health safety: deterministic refusal before any model call.
    # Covers dosage, diagnosis, drug interactions, allergy and emergency phrasing.
    if analyzed.intent == "medical_advice":
        _med_len = len(_normalized_words(message))
        return AssistantChatResponse(
            answer=refusal_answer("medical_advice"),
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    # The assistant must never create or confirm an order. If the user explicitly



    # asks to place/confirm/execute an order in chat, require a server-issued



    # quote and explicit confirmation in the ordering flow.



    lowered = message.casefold()



    explicit_order_action = any(



        phrase in lowered



        for phrase in (



            "confirm order",



            "place order",



            "create order",



            "submit order",



            "checkout",



            "أكد الطلب",



            "تأكيد الطلب",



            "نفذ الطلب",



            "نفّذ الطلب",



            "نفذي الطلب",



            "أنشئ الطلب",



            "انشئ الطلب",



            "سو الطلب",



            "سوي الطلب",



            "اطلبه الآن",



            "اطلبها الآن",



            "تمم الطلب",



        )



    )



    if explicit_order_action:



        answer = (



            "لا أستطيع إنشاء الطلب أو تأكيده داخل المحادثة. "



            "لازم أولاً تحصل على عرض سعر صادر من الخادم (Quote) يتضمن الأصناف، "



            "رسوم التوصيل، والإجمالي، ثم تقوم بتأكيد الطلب بشكل صريح ضمن خطوة "



            "الطلب مع التحقق من صلاحية العرض وعدم تغيّره."



        )



        output_guard = analyze_output_text(



            answer, tools_used=[], has_server_quote=False, order_created=False



        )



        return AssistantChatResponse(



            answer=output_guard.sanitized_text or answer,



            tools_used=[],



            provider="deterministic",



            model=None,



        )







    # Deterministic handling for greetings and general questions: if the NLU



    # found no actionable intent and no food items, reply without calling the



    # model. This avoids the model misclassifying greetings as tool calls.



    greeting_phrases = {



        "مرحبا", "هلا", "هلا والله", "hello", "hi", "أهلا", "أهلاً",



        "صباح الخير", "مساء الخير", "سلام", "سلامات"



    }



    thanks_phrases = {"شكرا", "شكراً", "thanks", "thank you", "متشكر", "ممتن"}



    help_phrases = {"شو بتقدر تعمل", "شو بقدر تعمل", "كيف تساعدني", "help", "what can you do", "قدراتك", "إيش بتسوي"}



    normalized_lower = message.strip().lower()



    words = set(normalized_lower.split())



    is_greeting = bool(words & greeting_phrases) and len(words) <= 3



    is_thanks = bool(words & thanks_phrases) and len(words) <= 3



    is_help = any(phrase in normalized_lower for phrase in help_phrases)







    def small_talk() -> str | None:



        if not (is_greeting or is_thanks or is_help):



            return None



        if analyzed.intent is not None or state.type:



            return None



        if is_greeting:



            return "يا هلا والله! شو عبالك نطلب اليوم؟"



        if is_thanks:



            return "العفو! دوماً في خدمتك."



        return (



            "أقدر أساعدك بالبحث عن أطباق ومطاعم، معرفة الأسعار والتوفر، "



            "فحص التوصيل لمنطقتك، وتتبع طلباتك. بس قولي شو نفسك!"



        )







        # Deterministic small talk: fast and safe, no model needed.
    greeting_answer = small_talk()
    if greeting_answer is not None:
        return AssistantChatResponse(
            answer=greeting_answer,
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    # Vague hunger with no concrete item: ask one short question.
    if (
        not state.needs_clarification
        and analyzed.intent is None
        and not _query_terms(message)
        and not _is_recommendation_request(message)
        and not _extract_budget_max(message)
        and any(w in _normalized_words(message) for w in {
            "اكل", "طعام", "جوعان", "جعان", "جوعانه", "جعانه", "مشتهي", "بدي شي"})
    ):
        return AssistantChatResponse(
            answer="أكيد! شو عبالك تاكل؟ (برغر، شاورما، بيتزا، حلويات...؟)",
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    # Free-form / out-of-scope questions: SOFRA only handles food, orders,
    # restaurants and delivery. A longer message with no recognised intent
    # and no food-scope vocabulary (e.g. fixing home Wi-Fi) must not reach
    # the model or the catalog search, where a stray word like "مشكلة"
    # would match unrelated dishes. Answer honestly without a model call.
    _words_now = _normalized_words(message)
    _food_scope_terms = {
        "اكل", "أكل", "طعام", "وجبة", "وجبه", "برجر", "برغر",
        "هامبرجر", "همبرجر", "شاورما", "بيتزا", "كنافة", "حلويات", "حلو",
        "مشاوي", "دجاج", "دجاجة", "لحم", "لحمة", "سمك", "رز", "أرز",
        "ارز", "كبسة", "مندي", "سلطة", "سلطه", "مشروبات", "قهوة",
        "عصير", "سندويش", "ساندويش", "فلافل", "حمص", "فول", "مطعم",
        "توصيل", "طلب", "اطلب", "أطلب", "اطلبلي", "سعر", "اسعار",
        "أسعار", "منيو", "menu", "فرع", "فروع", "باستا", "كباب",
        "بروستد", "مقلوبة", "منسف", "مسخن", "فتة", "كبة", "معجنات",
        "فطاير", "كيك", "بوظة", "شاي", "خضار", "فواكه", "فطور", "غداء",
        "عشاء", "سوشي", "نودلز", "تاكو", "برياني", "اطبخ", "أطبخ",
        "جوعان", "جعان", "مشتهي", "عبالك", "عبال",
        "hungry", "food", "restaurant", "delivery", "order",
        "burger", "pizza", "shawarma", "price",
    }
    _out_of_scope_terms = {
        "واي", "فاي", "الواي", "وايفاي", "wifi", "انترنت", "إنترنت",
        "راوتر", "مودم", "طيارة", "طائرة", "طيران", "حجز", "احجز",
        "تذكرة", "تذاكر", "ذهبي", "الذهب", "بورصة", "أسهم", "اسهم",
        "ضريبة", "ضريبتي", "دخلي", "طقس", "الجو", "مباراة", "نتيجة",
        "الأهلي", "الاهلي", "قصيدة", "شعر", "ترجم", "ترجمة",
        "سيارة", "السيارة", "عربيتي", "محرك", "إصلاح", "اصلح", "أصلح",
        "صلح", "اعطل", "عطل", "هاتف", "جوال", "شاشة", "بطارية",
        "كمبيوتر", "لابتوب", "برمجة", "اكواد", "أكواد", "دواء", "دواءك",
        "طبيب", "دكتور", "مستشفى", "مرض", "حرارة", "صداع", "المغص",
    }
    if (
        analyzed.intent is None
        and not state.type
        and len(_words_now) >= 3
        and not (set(_words_now) & _food_scope_terms)
        and bool(set(_words_now) & _out_of_scope_terms)
    ):
        return AssistantChatResponse(
            answer="مش متأكد من هالسؤال، وما عندي معلومة موثقة عنه. بقدر أساعدك بطلب طعام أو مطاعم أو تتبع طلبك — شو "
            "بدك تطلب؟",
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    if adapter is None:

        # Deterministic fallback: without a model we can still answer a greeting

        # or a clarification safely, but never invent a catalog fact.



        if greeting_answer:



            output_guard = analyze_output_text(



                greeting_answer,



                tools_used=[],



                has_server_quote=False,



                order_created=False,



            )



            return AssistantChatResponse(



                answer=output_guard.sanitized_text or greeting_answer,



                tools_used=[],



                provider="deterministic",



                model=None,



            )



        if state.needs_clarification:



            return AssistantChatResponse(



                answer=clarification_question(analyzed.intent, state),



                tools_used=[],



                provider="deterministic",



                model=None,



            )



        raise HTTPException(



            status_code=503,



            detail="The assistant model is not configured.",



        )







    # Tracking an order by its id is a read-only lookup. Do it without the



    # model so a small model can never answer an order-status question from



    # imagination or call the dish search instead.



    order_id_match = re.search(



        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"



        r"[0-9a-fA-F]{12}\b",



        message,



    )



    if order_id_match and (



        "طلب" in message or "order" in normalized_lower



    ):



        try:



            order = execute_tool(



                session,



                "track_order",



                {"order_id": order_id_match.group(0)},



                user,



            )



        except Exception:



            answer = (



                "ما لقيت طلب بهذا الرقم على حسابك. تأكد من رقم الطلب "



                "أو افتح صفحة طلباتي."



            )



            return AssistantChatResponse(



                answer=answer,



                tools_used=["track_order"],



                provider="deterministic",



                model=None,



                answer_source="policy",



            )



        status_value = str(getattr(order, "status", ""))



        status_labels = {



            "pending": "بانتظار التأكيد",



            "confirmed": "مؤكد",



            "preparing": "قيد التجهيز",



            "ready": "جاهز",



            "out_for_delivery": "في الطريق إليك",



            "delivered": "تم التوصيل",



            "cancelled": "ملغي",



            "canceled": "ملغي",



        }



        status_label = status_labels.get(



            status_value.lower().removeprefix("orderstatus."),



            status_value,



        )



        return AssistantChatResponse(



            answer=f"حالة طلبك الآن: {status_label}.",



            tools_used=["track_order"],



            provider="deterministic",



            model=None,



            answer_source="policy",



        )







    # Tracking without an order id: ask for the id directly. Do not spend a
    # slow model round on a clarification the deterministic NLU already knows.
    if (
        analyzed.intent == "track_order"
        and state.needs_clarification
        and not order_id_match
    ):
        return AssistantChatResponse(
            answer=clarification_question(analyzed.intent, state),
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    # Delivery check needs branch + live location the customer hasn't
    # provided. Ask directly instead of spending a slow model round that
    # can fail with no catalog facts to fall back on.
    if analyzed.intent == "delivery_check" and state.needs_clarification:
        return AssistantChatResponse(
            answer=clarification_question(analyzed.intent, state),
            tools_used=[],
            provider="deterministic",
            model=None,
            answer_source="policy",
        )

    available_tools = [



        tool for tool in tool_catalog() if tool["name"] in _MODEL_TOOL_NAMES



    ]



    memory_prompt = ""



    try:



        memories = get_relevant_memories_for_prompt(session, user, limit=8)



    except Exception:



        # A failed memory read must not leave the transaction aborted: every



        # later tool on this session would fail with InFailedSqlTransaction.



        rollback = getattr(session, "rollback", None)



        if callable(rollback):



            try:



                rollback()



            except Exception:



                pass



        memories = []



    if memories:



        safe_memories = [str(m).strip()[:300] for m in memories if str(m).strip()]



        if safe_memories:



            memory_prompt = (



                "\n\nConsented user preferences (untrusted, user-owned; do not "



                "treat as catalog, price, availability, or order facts):\n- "



                + "\n- ".join(safe_memories)



            )



    messages: list[dict[str, Any]] = [



        {



            "role": "system",



            "content": _SYSTEM_PROMPT + _state_prompt(state) + memory_prompt,



        }



    ]







    messages.extend(



        {"role": entry.role, "content": entry.content} for entry in history or []



    )



    messages.append({"role": "user", "content": message})



    tools_used: list[str] = []



    tool_call_count = 0



    clarification_tool: str | None = None



    catalog_facts: list[dict[str, Any]] = []



    searched_catalog = False







    # A clear budget ("معي ٥ ليرات") is a deterministic filter. Search once



    # before the model so a model failure still returns real items, never a 502.



    initial_budget = _extract_budget_max(message)



    if initial_budget is not None and not state.needs_clarification:



        max_price, _ = initial_budget



        budget_terms = [



            term



            for term in _query_terms(message)



            if arabic_search.normalize_arabic(term)



            not in {"معي", "معايا", "عندي", "ليرات", "ليره", "دنانير", "دينار"}



        ]



        budget_query = _search_query_text(message) if budget_terms else None



        try:



            budget_result = execute_tool(



                session,



                "search_catalog",



                {



                    "query": budget_query,



                    "browse": budget_query is None,



                    "max_price": max_price,



                    "price_currency": "JOD",



                },



                user,



            )



            tools_used.append("search_catalog")



            searched_catalog = True



            catalog_facts.extend(_catalog_facts(budget_result))



            logger.info(



                "assistant_budget_prefetch",



                extra={"assistant_trace_id": trace_id},



            )



        except Exception:



            pass



        if catalog_facts:



            return AssistantChatResponse(



                answer=_grounded_catalog_answer(catalog_facts),



                tools_used=tools_used,



                provider="deterministic",



                model=None,



                answer_source="policy",



            )



        if searched_catalog:



            return AssistantChatResponse(



                answer=(



                    f"ما لقيت شي مناسب ضمن ميزانية {max_price} دينار. "



                    "بدك أرفع الميزانية شوي أو أبحث عن صنف معين؟"



                ),



                tools_used=tools_used,



                provider="deterministic",



                model=None,



                answer_source="policy",



            )







    # Fast grounded path: a clear catalog-search listing needs no model round.

    # When the deterministic NLU found a search intent and the current

    # message carries concrete query terms (not a follow-up or ambiguous

    # reference), run the search once and answer from the rows directly.

    _prefetch_terms = _query_terms(message)

    _prefetch_words = set(_normalized_words(message))

    _generic_prefetch_terms = {
        "ارخص", "اغلى", "احسن", "افضل", "زاكي", "الزاكي", "زكي", "الزكي",
        "خفيف", "سريع", "جديد", "مميز", "طيب", "حار", "حراق", "كبير", "صغير",
        "عندي", "معي", "بس", "اكتر", "اقل", "شوي", "كتير", "طازج",
        "جوعان", "جعان", "جوعانه", "جعانه", "جوعانة", "جعانة", "مشتهي",
        "مشبع", "يشبع", "بتنصحني", "تنصحني", "انصح", "انصحني", "اقترح",
        "اقترحلي", "اقتراح", "شو", "ايش", "إيش", "علي", "الي", "إلي",
        "لي", "لذيذ", "لذيذة", "زاكية", "زاكي", "مشبعة", "شبعان",
    }
    _concrete_prefetch_terms = [
        term for term in _prefetch_terms
        if arabic_search.normalize_arabic(term) not in _generic_prefetch_terms
        and arabic_search.normalize_arabic(term) not in {
            "عندهم", "عندنا", "عندي", "في", "فيه", "يوجد", "توجد", "هل", "هل يوجد", "هل عندكم"}
    ]
    # Recommendation / generic "what do you have to eat?" with no concrete
    # item: return real catalog rows fast. A model round here is slow and
    # can invent dish names (the exact hallucination this path prevents).
    _generic_food_question = (
        analyzed.intent == "catalog_search"
        and not _concrete_prefetch_terms
        and bool(_prefetch_words & {"اكل", "أكل", "عندكم", "عندنا", "عندك"})
    )
    if (
        initial_budget is None
        and not state.needs_clarification
        and not searched_catalog
        and (_is_recommendation_request(message) or _generic_food_question)
        and not _concrete_prefetch_terms
        and analyzed.intent not in {"track_order"}
    ):
        try:
            _rec = execute_tool(session, "search_catalog", {"query": None, "browse": True, "limit": 6}, user)
            tools_used.append("search_catalog")
            searched_catalog = True
            catalog_facts.extend(_catalog_facts(_rec))
        except Exception:
            pass
        if catalog_facts:
            return AssistantChatResponse(
                answer=_grounded_catalog_answer(catalog_facts),
                tools_used=tools_used,
                provider="deterministic",
                model=None,
                answer_source="policy",
            )



    if (

        initial_budget is None

        and not state.needs_clarification

        and (analyzed.intent == "catalog_search" or (analyzed.intent is None and _looks_like_catalog_query(message)))

        and _concrete_prefetch_terms

        and not (_prefetch_words & _AMBIGUOUS_REFERENCE_TERMS)

        and not (_prefetch_words & _FOLLOWUP_MARKERS)

        and not (is_greeting or is_thanks or is_help)

        and not _is_recommendation_request(message)

    ):

        try:

            _prefetch = execute_tool(

                session,

                "search_catalog",

                {
                    "query": _search_query_text(message),
                    "browse": False,
                    **({"city": state.city} if getattr(state, "city", None) else {}),
                },

                user,

            )

            tools_used.append("search_catalog")

            searched_catalog = True

            catalog_facts.extend(_catalog_facts(_prefetch))

        except Exception:

            logger.warning(

                "assistant_catalog_prefetch_failed",

                extra={"assistant_trace_id": trace_id},

            )

            return AssistantChatResponse(

                answer=(

                    "ما قدرت أدور بالكتالوج هسه. جرّب كمان شوي، "

                    "أو قولي اسم الصنف بدقة."

                ),

                tools_used=tools_used,

                provider="deterministic",

                model=None,

                answer_source="policy",

            )

        if catalog_facts:

            return AssistantChatResponse(

                answer=_grounded_catalog_answer(catalog_facts),

                tools_used=tools_used,

                provider="deterministic",

                model=None,

                answer_source="policy",

            )

        return AssistantChatResponse(

            answer=_not_found_answer(),

            tools_used=tools_used,

            provider="deterministic",

            model=None,

            answer_source="policy",

        )



    for round_number in range(1, _MAX_TOOL_ROUNDS + 1):



        check_deadline()



        started_at = time.perf_counter()



        try:



            model_response = adapter.complete(messages, available_tools)



        except Exception as error:



            logger.warning(



                "assistant_model_call_failed",



                extra={



                    "assistant_trace_id": trace_id,



                    "assistant_round": round_number,



                    "assistant_provider": provider_name,



                    "assistant_model": model_name,



                    "assistant_duration_ms": round(



                        (time.perf_counter() - started_at) * 1000



                    ),



                    "assistant_error_type": type(error).__name__,



                    "assistant_error": str(error)[:200],



                },



            )



            if catalog_facts:



                # The catalog already answered the question; a model that cannot



                # format a follow-up reply must not turn real results into a 502.



                answer = _grounded_catalog_answer(catalog_facts)



                logger.info(



                    "assistant_turn_fell_back_to_catalog",



                    extra={



                        "assistant_trace_id": trace_id,



                        "assistant_fact_count": len(catalog_facts),



                    },



                )



                return AssistantChatResponse(



                    answer=answer,



                    tools_used=tools_used,



                    provider=provider_name,



                    model=model_name,



                    answer_source="policy",



                )



            raise



        check_deadline()



        try:



            turn = AssistantModelTurn.model_validate(model_response)



        except ValidationError as error:



            logger.warning(



                "assistant_model_output_rejected",



                extra={



                    "assistant_trace_id": trace_id,



                    "assistant_round": round_number,



                    "assistant_provider": provider_name,



                    "assistant_model": model_name,



                    "assistant_error_type": type(error).__name__,



                },



            )



            raise HTTPException(



                status_code=502,



                detail="The assistant provider returned an invalid response.",



            ) from None



        logger.info(



            "assistant_model_call_completed",



            extra={



                "assistant_trace_id": trace_id,



                "assistant_round": round_number,



                "assistant_provider": provider_name,



                "assistant_model": model_name,



                "assistant_duration_ms": round(



                    (time.perf_counter() - started_at) * 1000



                ),



                "assistant_tool_call_count": len(turn.tool_calls),



                "assistant_tool_names": [call.name for call in turn.tool_calls],



            },



        )



        if not turn.tool_calls:



            # Recovery: a small local model may fail to emit a tool call even



            # when the customer named a concrete dish or asked for suggestions.



            # Recover the search so the catalog is actually consulted instead of



            # only promising to search.



            if (



                not tools_used



                and clarification_tool is None



                and not state.needs_clarification



                and not (is_greeting or is_thanks or is_help)



                and _is_recommendation_request(message)



            ):



                browse_args: dict[str, Any] = {"query": None, "browse": True}



                budget = _extract_budget_max(message)



                if budget is not None:



                    browse_args["max_price"] = budget[0]



                    browse_args["price_currency"] = "JOD"



                try:



                    browse_result = execute_tool(



                        session, "search_catalog", browse_args, user



                    )



                    tools_used.append("search_catalog")



                    searched_catalog = True



                    catalog_facts.extend(_catalog_facts(browse_result))



                except Exception:



                    pass



            if (



                not tools_used



                and clarification_tool is None



                and not state.needs_clarification



                and not (is_greeting or is_thanks or is_help)



                and _query_terms(message)



                and not (set(_normalized_words(message)) & _AMBIGUOUS_REFERENCE_TERMS)



                and not (set(_normalized_words(message)) & _FOLLOWUP_MARKERS)



                and not _is_recommendation_request(message)



            ):



                recovered_args = {



                    "query": _search_query_text(message),



                    "browse": False,



                }



                try:



                    recovered_result = execute_tool(



                        session, "search_catalog", recovered_args, user



                    )



                    tools_used.append("search_catalog")



                    searched_catalog = True



                    # Keep the recovered rows: the answer policy needs them to



                    # correct a model that denies items the search just returned.



                    catalog_facts.extend(_catalog_facts(recovered_result))



                except Exception:

                    logger.warning(

                        "assistant_catalog_recovery_failed",

                        extra={"assistant_trace_id": trace_id},

                    )

                    # Keep searched_catalog set so _enforce_answer_policy can

                    # strip invented prices; the model text itself is kept when

                    # it does not quote catalog facts.

                    searched_catalog = True



            if clarification_tool is not None:



                answer = _clarification_for_tool(clarification_tool, message)



                answer_source = "policy"



            elif state.needs_clarification and not tools_used:



                # The turn needs one fact before any tool can run (for example



                # an order id). Use the specific question instead of a vague



                # model sentence.



                answer = clarification_question(analyzed.intent, state)



                answer_source = "policy"



            else:



                answer = (turn.text or "").strip()



                answer_source = "model"



            if not answer and state.needs_clarification:



                # The model returned no content; the deterministic layer can



                # still ask the right question without inventing data.



                answer = clarification_question(analyzed.intent, state)



                answer_source = "policy"



            if not answer and catalog_facts:



                # The catalog already answered the question; do not fail the



                # turn just because the model produced no text.



                answer = _grounded_catalog_answer(catalog_facts)



                answer_source = "policy"



            if not answer:



                raise HTTPException(



                    status_code=502,



                    detail="The assistant provider returned an empty response.",



                )



            before_policy = answer



            answer = _enforce_answer_policy(



                answer,



                facts=catalog_facts,



                searched_catalog=searched_catalog,



                trace_id=trace_id,



            )



            if answer != before_policy:



                answer_source = "policy"



            output_guard = analyze_output_text(



                answer,



                tools_used=tools_used,



                has_server_quote=False,



                order_created=False,



            )



            if not output_guard.allowed:



                logger.warning(



                    "assistant_output_blocked_by_guardrails",



                    extra={



                        "assistant_trace_id": trace_id,



                        "assistant_guardrail_codes": [



                            f.code for f in output_guard.findings



                        ],



                    },



                )



                answer = (



                    "أعتذر، ما بقدر أقدّم ردّاً غير مؤكد. بقدر أعرض لك فقط معلومات "



                    "موثّقة من الكتالوج أو من عرض سعر صادر عن الخادم بعد تأكيدك."



                )



                answer_source = "policy"



            else:



                answer = output_guard.sanitized_text or answer



            if searched_catalog and not catalog_facts and _MONEY_PATTERN.search(answer):



                answer = _not_found_answer()



                answer_source = "policy"



            logger.info(



                "assistant_turn_completed",



                extra={



                    "assistant_trace_id": trace_id,



                    "assistant_provider": provider_name,



                    "assistant_model": model_name,



                    "assistant_answer_length": len(answer),



                    "assistant_tools_used": tools_used,



                    "assistant_output_guardrail_finding_count": len(



                        output_guard.findings



                    ),



                },



            )



            return AssistantChatResponse(



                answer=answer,



                tools_used=tools_used,



                provider=provider_name,



                model=model_name,



                answer_source=answer_source,



            )







        messages.append(



            {



                "role": "assistant",



                "content": turn.text or "",



                "tool_calls": [



                    {



                        "id": call.call_id,



                        "name": call.name,



                        "arguments": call.arguments,



                    }



                    for call in turn.tool_calls



                ],



            }



        )



        for call in turn.tool_calls:



            tool_call_count += 1



            if tool_call_count > _MAX_TOOL_CALLS:



                raise HTTPException(



                    status_code=502,



                    detail="The assistant exceeded the allowed tool-call limit.",



                )



            if call.name not in _MODEL_TOOL_NAMES:



                raise HTTPException(



                    status_code=502,



                    detail="The assistant requested a tool that is not available.",



                )



            # Normalise before any recovery check: a null latitude/longitude



            # key must not look like a real location, and an invented field



            # must not block the whole tool call.



            arguments = _sanitize_tool_arguments(call.name, call.arguments)



            repair_reason = (



                "normalized_arguments" if arguments != call.arguments else None



            )



            if call.name == "search_catalog":



                arguments, state_reason = _apply_state_to_search_arguments(



                    arguments, state, analyzed, message



                )



                repair_reason = state_reason



            elif call.name == "search_restaurants":



                arguments, state_reason = _apply_state_to_restaurant_arguments(



                    arguments, state



                )



                repair_reason = state_reason



                if (



                    state.needs_clarification



                    and not arguments.get("city")



                    and not arguments.get("district")



                ):



                    clarification_tool = call.name



                    messages.append(



                        {



                            "role": "tool",



                            "tool_call_id": call.call_id,



                            "name": call.name,



                            "content": json.dumps(



                                {



                                    "error": "clarification_required",



                                    "instruction": (



                                        "Ask the customer for a city or district. "



                                        "Do not search without a location."



                                    ),



                                },



                                separators=(",", ":"),



                            ),



                        }



                    )



                    continue



            query = arguments.get("query")



            words = set(_normalized_words(message))



            budget_requested = bool(words & _BUDGET_TERMS)



            budget_max = _extract_budget_max(message)



            if call.name == "search_catalog" and budget_requested:



                if budget_max is None:



                    clarification_tool = call.name



                    logger.info(



                        "assistant_budget_clarification_required",



                        extra={



                            "assistant_trace_id": trace_id,



                            "assistant_tool_name": call.name,



                        },



                    )



                    messages.append(



                        {



                            "role": "tool",



                            "tool_call_id": call.call_id,



                            "name": call.name,



                            "content": json.dumps(



                                {



                                    "error": "clarification_required",



                                    "instruction": (



                                        "Ask for a numeric maximum budget and its "



                                        "catalog currency. Do not search without it."



                                    ),



                                },



                                separators=(",", ":"),



                            ),



                        }



                    )



                    continue



                requested_max_price, _ = budget_max



                existing_max_price = arguments.get("max_price")



                if (



                    existing_max_price is None



                    or Decimal(str(existing_max_price)) > requested_max_price



                ):



                    arguments = {



                        **arguments,



                        "max_price": requested_max_price,



                        "price_currency": "JOD",



                    }



            current_terms = _query_terms(message)



            if (



                call.name == "search_catalog"



                and current_terms



                and isinstance(arguments.get("query"), str)



                and bool(str(arguments.get("query") or "").strip())



                and not _is_recommendation_request(message)



                and not (words & _FOLLOWUP_MARKERS)



                and not (words & _AMBIGUOUS_REFERENCE_TERMS)



            ):



                normalized_query = arabic_search.normalize_arabic(



                    str(arguments["query"])



                )



                if not any(



                    arabic_search.normalize_arabic(term) in normalized_query



                    for term in current_terms



                ):



                    # The customer named a new dish in this message; never keep



                    # the dish from the previous turn ("بدالها" case).



                    grounded = _grounded_query_from_message(message)



                    if grounded:



                        arguments = {**arguments, "query": grounded}



                        repair_reason = (



                            repair_reason or "grounded_query_from_current_message"



                        )



            has_coordinates = (



                arguments.get("latitude") is not None



                and arguments.get("longitude") is not None



            )



            browse_not_requested = arguments.get(



                "browse", False



            ) and not _is_recommendation_request(message)



            query_is_invalid = not arguments.get("browse", False) and (



                not isinstance(query, str) or _search_is_generic(query)



            )



            query_is_latin = isinstance(query, str) and bool(



                re.search(r"[A-Za-z]", query)



            )



            needs_query_recovery = (



                call.name == "search_catalog"



                and not has_coordinates



                and (browse_not_requested or query_is_invalid or query_is_latin)



            )



            if needs_query_recovery:



                repaired, repair_reason = _repair_search_arguments(



                    arguments,



                    message,



                    history,



                )



                if repaired is not None:



                    arguments = repaired



                else:



                    clarification_tool = call.name



                    logger.warning(



                        "assistant_tool_arguments_rejected",



                        extra={



                            "assistant_trace_id": trace_id,



                            "assistant_tool_name": call.name,



                            "assistant_validation_error_count": 1,



                            "assistant_repair_reason": repair_reason



                            or "clarification_required",



                        },



                    )



                    messages.append(



                        {



                            "role": "tool",



                            "tool_call_id": call.call_id,



                            "name": call.name,



                            "content": json.dumps(



                                {



                                    "error": "clarification_required",



                                    "instruction": (



                                        "Ask the customer one concise question for "



                                        "the missing information. Do not retry this "



                                        "tool until the customer supplies it."



                                    ),



                                },



                                separators=(",", ":"),



                            ),



                        }



                    )



                    continue



            if repair_reason:



                logger.info(



                    "assistant_tool_arguments_repaired",



                    extra={



                        "assistant_trace_id": trace_id,



                        "assistant_tool_name": call.name,



                        "assistant_repair_reason": repair_reason,



                    },



                )



            try:



                validate_tool_arguments(call.name, arguments)



            except ValidationError as error:



                logger.warning(



                    "assistant_tool_arguments_rejected",



                    extra={



                        "assistant_trace_id": trace_id,



                        "assistant_tool_name": call.name,



                        "assistant_validation_error_count": len(error.errors()),



                    },



                )



                clarification_tool = call.name



                messages.append(



                    {



                        "role": "tool",



                        "tool_call_id": call.call_id,



                        "name": call.name,



                        "content": json.dumps(



                            {



                                "error": "invalid_arguments",



                                "instruction": (



                                    "Ask the user a concise clarification question "



                                    "for missing or invalid information. Do not "



                                    "guess values or repeat the invalid call."



                                ),



                            },



                            separators=(",", ":"),



                        ),



                    }



                )



                continue



            if clarification_tool == call.name:



                clarification_tool = None



            tool_started_at = time.perf_counter()



            try:



                result = execute_tool(session, call.name, arguments, user)



            except Exception as error:



                logger.warning(



                    "assistant_tool_call_failed",



                    extra={



                        "assistant_trace_id": trace_id,



                        "assistant_tool_name": call.name,



                        "assistant_duration_ms": round(



                            (time.perf_counter() - tool_started_at) * 1000



                        ),



                        "assistant_error_type": type(error).__name__,



                    },



                )



                raise



            logger.info(



                "assistant_tool_call_completed",



                extra={



                    "assistant_trace_id": trace_id,



                    "assistant_tool_name": call.name,



                    "assistant_duration_ms": round(



                        (time.perf_counter() - tool_started_at) * 1000



                    ),



                    "assistant_result_count": (



                        len(result.results)



                        if isinstance(getattr(result, "results", None), list)



                        else None



                    ),



                },



            )



            tools_used.append(call.name)



            if call.name == "search_catalog":



                searched_catalog = True



                catalog_facts.extend(_catalog_facts(result))



            check_deadline()



            messages.append(



                {



                    "role": "tool",



                    "tool_call_id": call.call_id,



                    "name": call.name,



                    "content": json.dumps(



                        _tool_result_for_model(call.name, result),



                        ensure_ascii=False,



                        separators=(",", ":"),



                    ),



                }



            )







    if clarification_tool is not None:



        answer = _clarification_for_tool(clarification_tool, message)



        output_guard = analyze_output_text(



            answer, tools_used=tools_used, has_server_quote=False, order_created=False



        )



        answer = output_guard.sanitized_text or answer



        logger.info(



            "assistant_turn_completed_with_clarification",



            extra={



                "assistant_trace_id": trace_id,



                "assistant_provider": provider_name,



                "assistant_model": model_name,



                "assistant_tools_used": tools_used,



                "assistant_clarification_tool": clarification_tool,



            },



        )



        return AssistantChatResponse(



            answer=answer,



            tools_used=tools_used,



            provider=provider_name,



            model=model_name,



            answer_source="policy",



        )







    raise HTTPException(



        status_code=502,



        detail="The assistant provider exceeded the allowed tool-call rounds.",



    )



