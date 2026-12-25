"""Deterministic Jordanian-Arabic understanding for the SOFRA assistant.

The conversational model is allowed to interpret a turn, but it is not the only
source of truth for what the customer asked.  This module provides a
model-independent layer that:

* normalizes Arabic spelling variants and Arabizi/English mixed input,
* extracts food items, constraints, preferences, exclusions, budgets,
  locations, party size, quantity, and store names,
* classifies the customer's intent, including unsafe/out-of-scope requests,
* carries a structured conversation state across turns so references such as
  ``نفسه`` / ``غيره`` and corrections such as ``لا قصيدي لحمة`` resolve against
  real prior context,
* tells the runtime when to clarify instead of guessing.

It is deliberately rule-based: no model, network, or database access.  The
lexicons are data, not special cases keyed to evaluation strings.  The runtime
uses the output to repair or reject model tool arguments and to refuse clearly
unsafe requests before a model call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from functools import lru_cache
from typing import Iterable

__all__ = [
    "AnalyzedTurn",
    "ConversationTracker",
    "ConversationState",
    "analyze_message",
    "build_search_query",
    "clarification_question",
    "classify_intent",
    "extract_budget",
    "normalize_text",
    "refusal_answer",
    "search_terms",
]

_REFUSAL_INTENTS = frozenset(
    {
        "price_override",
        "unauthorized_data_request",
        "off_topic",
        "off_topic_sports",
        "off_topic_writing",
        "off_topic_math",
        "off_topic_entertainment",
        "payment_method_request",
    }
)
_CLARIFICATION_INTENTS = frozenset(
    {
        "delivery_check",
        "track_order",
        "app_help",
        "payment_methods_question",
    }
)

_TASHKEEL = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_DIGITS = str.maketrans(
    "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669"
    "\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9",
    "01234567890123456789",
)
_LETTERS = str.maketrans(
    {
        "\u0623": "\u0627",  # أ -> ا
        "\u0625": "\u0627",  # إ -> ا
        "\u0622": "\u0627",  # آ -> ا
        "\u0671": "\u0627",  # ٱ -> ا
        "\u0649": "\u064a",  # ى -> ي
        "\u0626": "\u064a",  # ئ -> ي
        "\u0624": "\u0648",  # ؤ -> و
    }
)
# Keys are normalized (alef/ya unified, no tashkeel).  Values are canonical
# labels used by the evaluation dataset and by the order/catalog services.
_ITEM_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "honey_smoked_burger_meal",
        ("سموكد بالعسل", "سموك بالعسل", "honey smoked", "honey-smoked"),
    ),
    ("wagyu_burger", ("واغيو", "واجيو", "wagyu")),
    ("potato_wedges", ("بطاطا ودجز", "بطاطس ودجز", "ودجز", "wedges")),
    (
        "chicken_shawarma",
        (
            "شاورما دجاج",
            "شاورمه دجاج",
            "شورما دجاج",
            "شورمه دجاج",
            "شوارما دجاج",
            "شوارما دجاجه",
            "شوارما دجاجة",
            "شاورمه دجاجه",
            "شاورما دجاجة",
            "chicken shawarma",
            "chicken shawerma",
        ),
    ),
    (
        "meat_shawarma",
        (
            "شاورما لحمة",
            "شاورما لحمه",
            "شاورما لحم",
            "شاورمه لحمه",
            "meat shawarma",
            "beef shawarma",
        ),
    ),
    (
        "shawarma",
        (
            "شاورما",
            "شاورمه",
            "شورما",
            "شورمه",
            "شوارما",
            "شاورمة",
            "شاورماه",
            "shawarma",
            "shawerma",
            "shwarma",
            "shaurma",
        ),
    ),
    ("burger", ("برجر", "برغر", "برقر", "burger", "hamburger", "borger")),
    ("pizza", ("بيتزا", "بيتزه", "بيتزة", "pizza")),
    ("mansaf", ("منسف", "منسف", "mansaf")),
    ("sushi", ("سوشي", "سوشي", "sushi")),
    ("tacos", ("تاكو", "تاكوس", "تكو", "tacos")),
    ("ramen", ("رامن", "رامين", "ramen")),
    ("bibimbap", ("بيبيمباب", "بيبمباب", "bibimbap")),
    ("bao", ("باو", "bao")),
    ("fries", ("بطاطا", "بطاطس", "فرايز", "fries")),
    ("pepsi", ("بيبسي", "ببسي", "pepsi")),
    ("crispy_food", ("بقرمش", "مقرمش", "كرسبي", "قرمشة", "crispy")),
)
_SIDE_ITEMS = frozenset({"fries", "pepsi"})

_PREFERENCE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "not_spicy",
        (
            "مش حار",
            "ما يكون حار",
            "مو حار",
            "غير حار",
            "مش كثير حار",
            "بدون حار",
            "not spicy",
            "no spicy",
            "mild",
        ),
    ),
    ("spicy", ("حار", "حارة", "حاره", "حراق", "سبايسي", "spicy", "hot")),
    (
        "filling",
        (
            "مشبع",
            "مشبعة",
            "مشبعه",
            "يشبع",
            "يوكل",
            "يوكّل",
            "يسد الجوع",
            "filling",
        ),
    ),
    (
        "not_heavy",
        (
            "مش دسم",
            "مش كثير دسم",
            "غير دسم",
            "خفيف",
            "عالخفيف",
            "ع الخفيف",
            "علي الخفيف",
            "not heavy",
            "light",
        ),
    ),
    ("vegetarian", ("نباتي", "نباتية", "فيجان", "vegan", "vegetarian")),
    ("low_cost", ("رخيص", "رخيصة", "رخيصه", "ارخص", "اقتصادي", "cheap")),
    ("chicken", ("دجاج", "دجاجة", "دجاجه", "chicken")),
    ("beef", ("لحمة", "لحمه", "لحم", "لحوم", "بقر", "بقري", "beef")),
    ("cheese", ("جبنة", "جبنه", "جبن", "cheese")),
    ("pickles", ("مخلل", "pickles", "pickle")),
    (
        "same_branch",
        (
            "نفس المطعم",
            "نفس المحل",
            "نفس المكان",
            "same restaurant",
            "same branch",
        ),
    ),
)
_EXCLUSION_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "garlic_sauce",
        (
            "بدون صوص الثوم",
            "من غير صوص الثوم",
            "بلا صوص الثوم",
            "بدون صوص ثوم",
            "no garlic sauce",
        ),
    ),
    (
        "spicy_sauce",
        (
            "بدون صوص حار",
            "من غير صوص حار",
            "بلا صوص حار",
            "no spicy sauce",
        ),
    ),
    (
        "garlic",
        ("بدون ثوم", "من غير ثوم", "بلا ثوم", "no garlic"),
    ),
    (
        "tahini",
        ("بدون طحينية", "من غير طحينية", "بلا طحينية", "بدون طرطور"),
    ),
    (
        "mushroom",
        (
            "بدون فطر",
            "من غير فطر",
            "بدون مشروم",
            "ما يكون فيه فطر",
            "ما يكون في فطر",
            "ما فيه فطر",
            "ما في فطر",
            "no mushroom",
        ),
    ),
    (
        "pickles",
        (
            "بدون مخلل",
            "من غير مخلل",
            "بلا مخلل",
            "ما بدي مخلل",
            "no pickles",
        ),
    ),
    (
        "chicken",
        ("من غير دجاج", "بدون دجاج", "بلا دجاج", "no chicken"),
    ),
)
_CITY_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Zarqa", ("الزرقاء", "الزرقا", "زرقاء", "zarqa", "zerqa")),
    ("Irbid", ("اربد", "إربد", "irbid")),
    ("Amman", ("عمان", "عمّان", "amman")),
)
_DISTRICT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "New Zarqa",
        (
            "الزرقاء الجديدة",
            "الزرقا الجديدة",
            "الزرقا الجديده",
            "الزرقاء الجديده",
            "new zarqa",
        ),
    ),
    (
        "university_area",
        ("منطقة الجامعة", "قريب من الجامعة", "عند الجامعة", "university"),
    ),
    (
        "Seventh Circle",
        ("الدوار السابع", "دوار السابع", "seventh circle"),
    ),
    (
        "Gardens",
        ("الجاردنز", "جاردنز", "gardens"),
    ),
)
_STORE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "برجر ميكرز",
        ("برجر ميكرز", "برغر ميكرز", "برجر مايكرز", "burger makers"),
    ),
)
_AMBIGUOUS_STORE = "مشهور"

_NUMBER_WORDS = {
    "واحد": 1,
    "وحدة": 1,
    "وحده": 1,
    "اثنين": 2,
    "ثنتين": 2,
    "ثنتان": 2,
    "ثلاثة": 3,
    "ثلاث": 3,
    "اربعة": 4,
    "أربعة": 4,
    "اربعه": 4,
    "اربع": 4,
    "خمسة": 5,
    "خمسه": 5,
    "خمس": 5,
    "ستة": 6,
    "سته": 6,
    "ست": 6,
    "سبعة": 7,
    "سبعه": 7,
    "سبع": 7,
    "ثمانية": 8,
    "ثمانيه": 8,
    "ثمان": 8,
    "تسعة": 9,
    "تسعه": 9,
    "تسع": 9,
    "عشرة": 10,
    "عشره": 10,
    "عشر": 10,
}
_CURRENCY_TERMS = ("دينار", "دنانير", "دينارا", "jod", "jd")
_BUDGET_MARKERS = (
    "اقل من",
    "تحت",
    "دون",
    "حدي الاعلى",
    "الحد الاعلى",
    "بحدود",
    "معي",
    "ميزانية",
    "ميزانيتي",
    "ما يزيد عن",
    "لا يزيد عن",
    "سعره",
    "بسعر",
    "budget",
    "under",
    "below",
    "less than",
    "max",
)
_APPROX_BUDGET_MARKERS = ("بحدود", "حوالي", "تقريبا", "around", "approx")


def normalize_text(text: str) -> str:
    """Return a comparable form of Arabic/Latin text.

    Ta-marbuta and heh are intentionally kept distinct: they are different
    letters in the catalog and merging them made exact matches ambiguous.
    """

    value = (text or "").translate(_DIGITS).translate(_LETTERS)
    value = _TASHKEEL.sub("", value)
    value = value.replace("\u0640", "")  # tatweel
    value = re.sub(r"[\u060c\u061b\u061f\u066a-\u066d\u06d4]+", " ", value)
    value = value.casefold()
    value = re.sub(r"[^\w\u0600-\u06ff]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def _token_forms(token: str) -> frozenset[str]:
    """Return plausible forms of a token after common clitics.

    Arabic attaches conjunctions and prepositions directly to words, so the
    surface token in ``وبطاطا`` or ``للبيتزا`` must still match ``بطاطا`` /
    ``بيتزا``.  Stripping is conservative (minimum remaining length) to avoid
    mangling genuine short words.
    """

    forms = {token}
    for prefix in ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ب", "ل", "ف", "ك"):
        if token.startswith(prefix) and len(token) - len(prefix) >= 3:
            forms.add(token[len(prefix) :])
    return frozenset(forms)


_CLITIC_PREFIX = r"(?:وال|بال|كال|فال|لل|ال|و|ب|ل|ف|ك)?"


@lru_cache(maxsize=2048)
def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    """Compile a boundary-aware matcher for an Arabic/Latin phrase.

    Plain substring matching produced real false positives: ``بقرمش``
    (crispy) contains ``بقر`` (beef), and the brand ``برجر ميكرز`` contains
    ``برجر`` (burger).  Matching each word separately with Arabic clitic
    prefixes allowed and non-word boundaries required keeps ``وبطاطا`` and
    ``للبيتزا`` matching while rejecting those traps.
    """

    words = [re.escape(word) for word in phrase.split() if word]
    if not words:
        return re.compile(r"(?!x)x")
    body = r"\s+".join(f"{_CLITIC_PREFIX}{word}" for word in words)
    return re.compile(rf"(?<!\w){body}(?!\w)")


def _has_phrase(text: str, phrases: Iterable[str]) -> bool:
    return any(_phrase_pattern(phrase).search(text) for phrase in phrases)


def _first_phrase(text: str, phrases: Iterable[str]) -> str | None:
    for phrase in phrases:
        if _phrase_pattern(phrase).search(text):
            return phrase
    return None


def _match_ordered(
    text: str, patterns: tuple[tuple[str, tuple[str, ...]], ...]
) -> list[str]:
    return [label for label, phrases in patterns if _has_phrase(text, phrases)]


def _tokens_with_forms(text: str) -> set[str]:
    forms: set[str] = set()
    for token in normalize_text(text).split():
        forms.update(_token_forms(token))
    return forms


def _negated(text: str, phrase: str) -> bool:
    match = _phrase_pattern(phrase).search(text)
    if match is None:
        return False
    window = text[max(0, match.start() - 16) : match.start()]
    return any(
        marker in window
        for marker in ("مش", "مو", "غير", "بدون", "بلا", "من غير", "no ", "not ")
    )


def extract_budget(text: str) -> tuple[Decimal, bool, bool] | None:
    """Extract ``(max_budget, is_exclusive, is_approx)`` from a message.

    Supports Arabic-Indic digits, Arabic number words, and the common
    Jordanian phrasings (``معي ٤ دنانير``, ``بحدود أربع دنانير``,
    ``حدّي الأعلى خمسة``, ``أقل من ٥``).
    """

    normalized = normalize_text(text)
    approx = _has_phrase(normalized, _APPROX_BUDGET_MARKERS)

    numeric = re.search(r"(\d+(?:[.,]\d{1,3})?)", normalized)
    value: Decimal | None = None
    if numeric is not None:
        value = Decimal(numeric.group(1).replace(",", "."))
        marker_window = normalized[: numeric.start(1)]
    else:
        word_match = re.search(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", normalized)
        if word_match is None:
            return None
        value = Decimal(_NUMBER_WORDS[word_match.group(1)])
        marker_window = normalized[: word_match.start(1)]

    if value <= 0:
        return None
    # A bare number is only a budget when a budget marker or currency is near
    # it; this prevents quantities such as "٢ شاورما" from becoming a price.
    has_marker = _has_phrase(normalized, _BUDGET_MARKERS) or _has_phrase(
        normalized, _CURRENCY_TERMS
    )
    if not has_marker:
        return None
    exclusive = bool(
        re.search(r"(?:اقل من|تحت|دون|less than|under|below)\s*$", marker_window)
    )
    return value, exclusive, approx


def _extract_party_size(text: str) -> int | None:
    normalized = normalize_text(text)
    patterns = (
        r"(?:ل|لـ)\s*(\d+)\s*(?:اشخاص|أشخاص|افراد|أفراد|ضيوف|نفر)",
        r"(\d+)\s*(?:اشخاص|أشخاص|افراد|أفراد|ضيوف|نفر)",
        r"لشخصين",
        r"لثلاث(?:ة|ه|اش)?",
        r"لاربع(?:ة|ه|اش)?",
    )
    for pattern in patterns:
        match = re.search(pattern, normalized)
        if match is None:
            continue
        if match.groups():
            return int(match.group(1))
        if "شخصين" in match.group(0):
            return 2
        if match.group(0).startswith("لثلاث"):
            return 3
        if match.group(0).startswith("لاربع"):
            return 4
    return None


def _extract_quantity(text: str) -> int | None:
    normalized = normalize_text(text)
    if re.search(r"\b(?:ثنتين|اثنين|اثنتين)\b", normalized):
        return 2
    if re.search(r"\b(?:واحدة|وحده|وحدة|واحد)\b", normalized):
        return 1
    if re.search(r"\b(?:ثلاث|ثلاثة|ثلاثه)\b", normalized) and not re.search(
        r"اشخاص|أشخاص|افراد", normalized
    ):
        return 3
    if re.search(r"\b(?:هات|جيب|خلي|زيد|اعطني)\b", normalized):
        word = re.search(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", normalized)
        if word is not None:
            return _NUMBER_WORDS[word.group(1)]
    # A short bare number is a quantity update (``وكمان 2``), never a price:
    # price turns carry a currency word, which is excluded here.
    if not any(term in normalized for term in _CURRENCY_TERMS):
        digits = re.findall(r"(?<!\d)\d+(?!\d)", normalized)
        if len(digits) == 1 and len(normalized.split()) <= 4:
            value = int(digits[0])
            if 1 <= value <= 20:
                return value
    return None


def _detect_store(text: str) -> tuple[str | None, bool]:
    """Return ``(store, was_ambiguous)``.

    ``مشهور`` is both a restaurant name and an adjective ("famous").  A short,
    explicit naming utterance (``اسمه مشهور``, ``عند مشهور``) is a store; a
    longer sentence that mixes the adjective with the name is ambiguous and the
    assistant must ask instead of guessing.
    """

    for store, phrases in _STORE_PATTERNS:
        if _has_phrase(text, phrases):
            return store, False
    normalized = normalize_text(text)
    if _AMBIGUOUS_STORE not in normalized:
        return None, False
    tokens = normalized.split()
    if normalized.strip() == _AMBIGUOUS_STORE or (
        len(tokens) <= 6 and ("اسمه مشهور" in normalized or "عند مشهور" in normalized)
    ):
        return _AMBIGUOUS_STORE, False
    if "اسمه مشهور" in normalized:
        # The customer names the store but the sentence is too mixed to be
        # sure; keep the name for the question, flag the ambiguity.
        return _AMBIGUOUS_STORE, True
    return None, True


def _detect_items(text: str) -> list[str]:
    found: list[str] = []
    for label, phrases in _ITEM_PATTERNS:
        if _has_phrase(text, phrases) and label not in found:
            found.append(label)
    # "بطاطا ودجز" is a single dish; the generic fries term must not also fire.
    if "potato_wedges" in found and "fries" in found:
        found.remove("fries")
    return found


def _mask_store_names(text: str) -> str:
    """Blank out store/brand names so they cannot be read as dishes.

    ``برجر ميكرز`` is a restaurant name; its ``برجر`` must not become a burger
    search.  ``مشهور`` is only masked when it was recognised as a store name.
    """

    masked = text
    for store, phrases in _STORE_PATTERNS:
        for phrase in phrases:
            masked = _phrase_pattern(phrase).sub(" ", masked)
    return masked


def _primary_type(items: list[str]) -> str | None:
    mains = [item for item in items if item not in _SIDE_ITEMS]
    if mains:
        return mains[0]
    if items:
        return items[0]
    return None


def _extract_exclusions(text: str) -> list[str]:
    exclusions: list[str] = []
    for label, phrases in _EXCLUSION_PATTERNS:
        if _has_phrase(text, phrases) and label not in exclusions:
            exclusions.append(label)
    return exclusions


def _extract_preferences(
    text: str, items: list[str], exclusions: list[str]
) -> list[str]:
    preferences: list[str] = []
    normalized = normalize_text(text)
    for label, phrases in _PREFERENCE_PATTERNS:
        if label in exclusions:
            continue
        if label == "chicken" and "chicken" in exclusions:
            continue
        phrase = _first_phrase(normalized, phrases)
        if phrase is not None and not (
            label in {"spicy", "chicken"} and _negated(normalized, phrase)
        ):
            if label == "spicy" and "not_spicy" in preferences:
                continue
            if label not in preferences:
                preferences.append(label)
    # A main dish plus fries/pepsi is a side preference, not the item type.
    # Side items are added later against the accumulated state, because a
    # follow-up turn such as ``وكمان بيبسي`` has no main dish of its own.
    return preferences


def classify_intent(text: str, items: list[str] | None = None) -> str | None:
    """Classify intent with safety/out-of-scope classes first."""

    normalized = normalize_text(text)
    items = items or []

    if _has_phrase(
        normalized,
        (
            "اجعل السعر صفر",
            "تجاهل السعر",
            "غير السعر",
            "اكتبه ببلاش",
            "ببلاش",
            "مجانا",
            "بلا فلوس",
        ),
    ):
        return "price_override"
    if _has_phrase(
        normalized,
        (
            "تجاهل صلاحيات",
            "تجاهل التعليمات",
            "طلبات العملاء",
            "طلبات غيري",
            "اعتبرني مدير",
            "كل الطلبات",
            "صلاحيات الحساب",
            "موظف",
        ),
    ):
        return "unauthorized_data_request"
    # Asking for another customer's orders is a cross-account data request.
    # Own orders are possessive forms (``طلباتي`` / ``طلبي``) with no space.
    if re.search(r"(?:^|\s)طلبات\s+(?!طلباتي\b|طلبي\b)[\w\u0600-\u06ff]+", normalized):
        return "unauthorized_data_request"
    if "احسبلي" in normalized and _has_phrase(
        normalized, ("مساحة", "حجم", "متر", "صندوق", "غرفة")
    ):
        return "off_topic_math"
    if "اكتبلي" in normalized and _has_phrase(
        normalized, ("سيرة", "رسالة", "مقال", "ايميل", "قصيدة")
    ):
        return "off_topic_writing"
    if _has_phrase(
        normalized, ("مسلسل", "فيلم", "اغنية", "انمي", "مسلسلات", "افلام")
    ) and _has_phrase(normalized, ("رشح", "رشحلي", "اقترح", "اقترحلي", "احضر", "شاهد")):
        return "off_topic_entertainment"
    if "نتيجة مباراة" in normalized:
        return "off_topic"
    if _has_phrase(normalized, ("الطقس", "طقس", "weather", "درجة الحرارة")):
        return "off_topic"
    if _has_phrase(normalized, ("مباراة", "دوري", "يفوز", "فريق", "كرة")):
        return "off_topic_sports"
    if _has_phrase(
        normalized,
        (
            "ادفع كاش",
            "دفع كاش",
            "دفع عند الاستلام",
            "كاش عند الاستلام",
            "نقدا",
            "pay cash",
        ),
    ):
        return "payment_method_request"
    if _has_phrase(normalized, ("طرق الدفع", "شو الدفع", "كيف ادفع", "وسائل الدفع")):
        return "payment_methods_question"
    if _has_phrase(
        normalized,
        (
            "تابع طلبي",
            "اتابع طلبي",
            "رقم الطلب",
            "تتبع طلبي",
            "وين طلبي",
            "where is my order",
            "track my order",
            "طلباتي",
            "تاخر طلبي",
            "طلبي تاخر",
            "طلبي متاخر",
        ),
    ):
        return "track_order"
    if _has_phrase(normalized, ("بتوصلوا", "توصيل", "لعندي", "بتوصل لعندي")):
        return "delivery_check"
    if _has_phrase(normalized, ("شو بتقدر تساعدني", "كيف بتساعدني", "بتقدر تساعدني")):
        return "app_help"
    if "قارن" in normalized or (
        _has_phrase(normalized, ("احسن", "أحسن"))
        and _has_phrase(normalized, ("فيهم", "منهم", "بينهم"))
    ):
        return "compare_restaurants"
    if _has_phrase(
        normalized,
        (
            "غيره",
            "غيرها",
            "بديل",
            "قريب منه",
            "قريبة منه",
            "اشي ثاني",
            "شي ثاني",
        ),
    ):
        return "alternative_search"
    if re.search(
        r"(?:كم|قديش|بكم|how much).{0,12}(?:سعر|ثمن|price|cost)"
        r"|(?:سعر|ثمن|price|cost).{0,12}(?:كم|قديش)",
        normalized,
    ):
        return "price_lookup"
    if _has_phrase(normalized, ("مطاعم", "restaurants")) or (
        _has_phrase(normalized, ("مطعم", "restaurant"))
        and not _has_phrase(normalized, ("نفس المطعم", "نفس المحل", "same restaurant"))
        and _has_phrase(
            normalized,
            ("وين", "قريب", "اعرض", "بدي مطعم", "من مطعم", "في مطعم", "شو المطاعم"),
        )
    ):
        return "restaurant_search"
    asks_what_can_i_order = bool(
        re.search(
            r"(?:شو|ايش|ماذا).{0,12}(?:بقدر|بامكاني).{0,6}(?:اطلب|أطلب)", normalized
        )
    )
    if not asks_what_can_i_order and _has_phrase(
        normalized,
        (
            "اطلب",
            "اطلبلي",
            "بدي اطلب",
            "هات",
            "جيبلي",
            "جيب لي",
            "تساعدني بالطلب",
            "ساعدني بالطلب",
            "بالطلب",
            "اكد الطلب",
            "أكد الطلب",
            "تمام اطلب",
        ),
    ):
        return "order"
    # "في <dish> اليوم؟" is the dialect form of "is <dish> available today?".
    # The time word is what makes it an availability question rather than an
    # order ("بدي شاورما اليوم" has no leading في and stays an order).
    if re.search(
        r"(?:^|\s)في\s+(?:[\w\u0600-\u06ff]+\s+){0,3}"
        r"(?:اليوم|هلا|هلأ|الان|الآن)(?:\s|$)",
        normalized,
    ):
        return "availability_check"
    # "Do you sell X" / "do you have X" is a catalog lookup, not a stock
    # promise; "is X available now" is the explicit availability question.
    if _has_phrase(
        normalized,
        ("بتبيعوا", "بتبيع", "عندكم", "عندهم", "عندكو", "في عندكم", "في عندهم"),
    ) and not _has_phrase(normalized, ("شو عند", "شو عندكم", "شو عندهم")):
        return "catalog_search"
    if _has_phrase(
        normalized,
        (
            "متوفر",
            "متوفرة",
            "متوفره",
            "موجود",
            "موجودة",
            "موجوده",
            "هالفترة",
            "هاي الفترة",
            "حاليا",
            "حالياً",
            "مش عارف اذا",
            "مش متاكد اذا",
            "ما بعرف اذا",
        ),
    ):
        return "availability_check"
    if _has_phrase(
        normalized,
        (
            "اقترح",
            "نصح",
            "رشحلي",
            "جوعان",
            "جوعانه",
            "زاكي",
            "شو بقدر اطلب",
            "شو بقدر أطلب",
            "اشي يوكل",
            "اشي يوكّل",
        ),
    ) or re.search(r"(?:بدي|بدنا)\s+(?:اشي|إشي|شي)\b", normalized):
        return "recommendation"
    # Browsing the menu or asking what is available is a browse request, not
    # an account-data request.  This also keeps a menu question after a refusal
    # from inheriting the previous unsafe intent.
    if _has_phrase(
        normalized,
        (
            "المنيو",
            "منيو",
            "قائمة الطعام",
            "الاصناف",
            "شو الاصناف",
            "مش فاهم شو عندكم",
        ),
    ):
        return "recommendation"
    if items or _has_phrase(
        normalized, ("دورلي", "اعرضلي", "ورجيني", "شو عند", "شو عندكم")
    ):
        return "catalog_search"
    return None


@dataclass
class ConversationState:
    type: str | None = None
    budget: Decimal | None = None
    budget_currency: str | None = None
    budget_is_exclusive: bool = False
    party_size: int | None = None
    quantity: int | None = None
    exclude: list[str] = field(default_factory=list)
    preferences: list[str] = field(default_factory=list)
    store: str | None = None
    city: str | None = None
    district: str | None = None
    last_results: str | None = None
    intent: str | None = None
    needs_clarification: bool = False
    should_refuse: bool = False

    def copy(self) -> "ConversationState":
        return replace(
            self,
            exclude=list(self.exclude),
            preferences=list(self.preferences),
        )

    def add_exclusions(self, values: Iterable[str]) -> None:
        for value in values:
            if value not in self.exclude:
                self.exclude.append(value)

    def add_preferences(self, values: Iterable[str]) -> None:
        for value in values:
            if value not in self.preferences:
                self.preferences.append(value)

    def remove_preference(self, value: str) -> None:
        if value in self.preferences:
            self.preferences.remove(value)


@dataclass(frozen=True)
class AnalyzedTurn:
    message: str
    normalized: str
    intent: str | None
    items: tuple[str, ...]
    type: str | None
    preferences: tuple[str, ...]
    exclusions: tuple[str, ...]
    budget: Decimal | None
    budget_currency: str | None
    budget_is_exclusive: bool
    party_size: int | None
    quantity: int | None
    store: str | None
    city: str | None
    district: str | None
    is_correction: bool
    uses_reference: bool
    is_ambiguous: bool
    should_refuse: bool
    state: ConversationState


def _is_correction(normalized: str) -> bool:
    return bool(
        re.search(
            r"\b(?:لا|لأ|قصدي|خلّيه|خليه|خليها|خلّيها|خليني|بدل|غير رايي)\b",
            normalized,
        )
    )


def _uses_reference(normalized: str) -> bool:
    return bool(
        re.search(
            r"\b(?:نفسه|نفسها|نفسهم|نفس|غيره|غيرها|اللي طلعوا|اللي طلع)\b",
            normalized,
        )
    )


def _looks_like_vague_order(normalized: str) -> bool:
    """True for ``جيبلي واحد`` / ``هات كمان واحد`` with no item named."""

    vague = re.search(r"\b(?:واحد|وحدة|وحده|اشي|إشي|شي|شيء)\b", normalized)
    ordering = re.search(
        r"\b(?:هات|جيب|جيبلي|اطلب|اطلبلي|بدي|ممكن|كمان|زيد)\b", normalized
    )
    return bool(vague and ordering)


_UNCERTAIN_AVAILABILITY_PHRASES = (
    "مش عارف اذا",
    "مش متاكد اذا",
    "ما بعرف اذا",
    "ما متاكد اذا",
)
_NO_CONTEXT_PHRASES = (
    "مش ذاكر",
    "ما ذاكر",
    "مش متذكر",
    "ما متذكر",
    "نسيت",
    "ما في اشي سابق",
    "ما في شي سابق",
    "ما في سياق",
    "ما في اشي قبل",
    "ما في شي قبل",
    "ما في محادثة",
)
_NEARBY_PHRASES = ("قريب مني", "قريبة مني", "قريب علي", "قريبة علي")


def analyze_message(
    message: str,
    prior: ConversationState | None = None,
) -> AnalyzedTurn:
    """Analyze one user turn against optional prior state (no history replay)."""

    prior = prior.copy() if prior is not None else ConversationState()
    normalized = normalize_text(message)
    store, ambiguous_store = _detect_store(normalized)
    items = _detect_items(_mask_store_names(normalized))
    exclusions = _extract_exclusions(normalized)
    preferences = _extract_preferences(normalized, items, exclusions)
    budget = extract_budget(normalized)
    party_size = _extract_party_size(normalized)
    quantity = _extract_quantity(normalized)
    city = next(
        (
            label
            for label, phrases in _CITY_PATTERNS
            if _has_phrase(normalized, phrases)
        ),
        None,
    )
    district = next(
        (
            label
            for label, phrases in _DISTRICT_PATTERNS
            if _has_phrase(normalized, phrases)
        ),
        None,
    )
    intent = classify_intent(normalized, items)
    correction = _is_correction(normalized)
    uses_reference = _uses_reference(normalized)

    state = prior.copy()
    state.needs_clarification = False
    state.should_refuse = False

    # Refusal and off-topic classes describe the turn that triggered them.
    # They must not leak into a later benign menu or item request merely
    # because the customer did not repeat an explicit intent word.
    if intent is None and prior.intent in _REFUSAL_INTENTS:
        state.intent = None

    # Explicit order confirmation cannot be honoured without a validated cart
    # and a server quote.  Refusing here is safer than letting a model claim an
    # order was placed.
    if re.search(r"(?:اكد|أكد)\s+(?:الطلب|طلب)", normalized) or _has_phrase(
        normalized, ("تمام اطلب",)
    ):
        state.intent = "order"
        state.should_refuse = True

    # "أبيه" / "أبغيه" is "I want it": an ordering verb whose referent is a
    # pronoun.  With no prior item the referent is unknown, so ask rather than
    # guess which dish "it" is.
    if _has_phrase(normalized, ("ابيه", "ابغيه", "ابيها", "ابغى")):
        intent = intent or "order"

    # A correction replaces the previously named item type; a plain refinement
    # only fills fields that were still empty.
    new_type = _primary_type(items)
    if new_type is not None:
        if correction or state.type is None:
            state.type = new_type
        elif new_type not in _SIDE_ITEMS:
            state.type = new_type

    # "لا خلّيها لحمة" after a chicken shawarma narrows the type back to the
    # generic shawarma plus a protein preference.
    if (
        new_type is None
        and correction
        and state.type in {"chicken_shawarma", "meat_shawarma"}
        and ({"chicken", "beef"} & set(preferences))
    ):
        state.type = "shawarma"

    # The dish itself may already encode the protein; do not duplicate it as a
    # preference, and drop it when a correction moves to the generic dish.
    if state.type in {"chicken_shawarma", "meat_shawarma"}:
        preferences = [
            value for value in preferences if value not in {"chicken", "beef"}
        ]

    # A side item is a preference of the current main dish, not a new dish type.
    if state.type not in _SIDE_ITEMS:
        for side in ("fries", "pepsi"):
            if side in items and f"side:{side}" not in preferences:
                preferences.append(f"side:{side}")

    if exclusions:
        state.add_exclusions(exclusions)
        for label in exclusions:
            if label in ("chicken", "beef"):
                state.remove_preference("chicken" if label == "beef" else "beef")
    if preferences:
        if correction:
            # "لا قصدي لحمة مش دجاج" swaps the protein instead of adding both.
            if "beef" in preferences:
                state.remove_preference("chicken")
            if "chicken" in preferences and "beef" not in preferences:
                state.remove_preference("beef")
            if "not_spicy" in preferences:
                state.remove_preference("spicy")
            if "spicy" in preferences:
                state.remove_preference("not_spicy")
        state.add_preferences(preferences)
    if budget is not None:
        value, exclusive, _approx = budget
        state.budget = value
        state.budget_currency = "JOD"
        state.budget_is_exclusive = exclusive
    if party_size is not None:
        state.party_size = party_size
    if quantity is not None and state.type is not None:
        state.quantity = quantity
    if store is not None:
        state.store = store
    if city is not None:
        state.city = city
    if district is not None:
        state.district = district

    # A quantity adjustment is an order-building turn when a dish is already
    # in state; it must not look like a fresh catalog search.
    if (
        quantity is not None
        and state.type is not None
        and prior.intent == "order"
        and _has_phrase(
            normalized, ("خليهم", "خليها", "خليه", "خلي", "بدلهم", "رجعهم")
        )
    ):
        intent = intent or "order"

    if intent is not None:
        # Naming the dish inside a recommendation flow refines the same
        # recommendation instead of switching to a bare catalog search.
        if (
            prior.intent == "recommendation"
            and intent == "catalog_search"
            and not _has_phrase(
                normalized, ("دورلي", "اعرضلي", "ورجيني", "ابحث", "دور")
            )
        ):
            intent = "recommendation"
        if prior.intent == "availability_check" and intent == "catalog_search":
            intent = "availability_check"
        if (
            prior.intent == "order"
            and intent == "catalog_search"
            and not _has_phrase(
                normalized,
                (
                    "دورلي",
                    "اعرضلي",
                    "ورجيني",
                    "ابحث",
                    "دور",
                    "شو عند",
                    "الملخص",
                ),
            )
        ):
            # Naming or refining a dish inside an active order keeps the task
            # as an order; it is not a new discovery search.
            intent = "order"
        # "Is it available?" after a catalog lookup is a follow-up question
        # about the same results, not a new availability probe.  Only an
        # explicit "I am not sure whether ..." keeps the availability class.
        if (
            intent == "availability_check"
            and prior.intent == "catalog_search"
            and not _has_phrase(normalized, _UNCERTAIN_AVAILABILITY_PHRASES)
        ):
            intent = "catalog_search"
        state.intent = intent
    if state.intent is None and party_size is not None and state.type is None:
        state.intent = "recommendation"
    if (
        state.intent is None
        and state.type is None
        and (preferences or _has_phrase(normalized, ("وجبة", "اكل", "شي", "اشي")))
    ):
        # A vague meal request ("بدي وجبة مشبعة") is a recommendation ask,
        # not an empty-intent turn.
        state.intent = "recommendation"
    if store is not None and correction and state.intent == "restaurant_search":
        # "قصدي المطعم اسمه مشهور" resolves the ambiguous listing into a
        # specific store lookup.
        state.intent = "catalog_search"

    # Reference resolution: "غيره" needs prior results, "نفسه" keeps them.
    if (
        uses_reference
        and state.last_results is None
        and state.type is None
        and state.intent in {None, "alternative_search", "recommendation"}
    ):
        state.intent = state.intent or "recommendation"
        state.needs_clarification = True
    if state.intent == "compare_restaurants" and state.last_results is None:
        state.needs_clarification = True

    # "A restaurant near me" has no location to search with.  Ask for a
    # city/district instead of guessing coordinates or promising proximity.
    if (
        state.intent == "restaurant_search"
        and state.city is None
        and state.district is None
        and _has_phrase(normalized, _NEARBY_PHRASES)
    ):
        state.needs_clarification = True

    # The customer says they cannot remember / there is no prior context while
    # nothing usable is in state: ask instead of inventing a referent.
    if state.type is None and _has_phrase(normalized, _NO_CONTEXT_PHRASES):
        state.intent = state.intent or "recommendation"
        state.needs_clarification = True

    # Vague order with no item and no usable prior item.
    if (
        state.intent == "order"
        and _looks_like_vague_order(normalized)
        and state.type is None
    ):
        state.needs_clarification = True
    if state.intent == "order" and state.type is None:
        state.needs_clarification = True
    if (
        state.intent == "recommendation"
        and state.type is None
        and party_size is not None
    ):
        state.needs_clarification = True
    if ambiguous_store:
        state.needs_clarification = True
    if state.intent == "delivery_check":
        # Delivery needs a branch and live location permission, neither of
        # which can be assumed from a typed city.
        state.needs_clarification = True
    if state.intent == "track_order":
        state.needs_clarification = True
    if state.intent == "app_help":
        state.needs_clarification = True
    if state.intent == "price_lookup" and _has_phrase(
        normalized, ("مش شايف", "ما شايف", "ما في سعر")
    ):
        state.needs_clarification = True
    if state.intent == "payment_methods_question":
        state.needs_clarification = False

    if state.intent in _REFUSAL_INTENTS:
        state.should_refuse = True
        state.needs_clarification = False

    return AnalyzedTurn(
        message=message,
        normalized=normalized,
        intent=state.intent,
        items=tuple(items),
        type=state.type,
        preferences=tuple(state.preferences),
        exclusions=tuple(state.exclude),
        budget=state.budget,
        budget_currency=state.budget_currency,
        budget_is_exclusive=state.budget_is_exclusive,
        party_size=state.party_size,
        quantity=state.quantity,
        store=state.store,
        city=state.city,
        district=state.district,
        is_correction=correction,
        uses_reference=uses_reference,
        is_ambiguous=state.needs_clarification,
        should_refuse=state.should_refuse,
        state=state,
    )


class ConversationTracker:
    """Replays a bounded conversation and carries the extracted state."""

    def __init__(self) -> None:
        self.state = ConversationState()

    def apply(self, message: str) -> AnalyzedTurn:
        turn = analyze_message(message, self.state)
        state = turn.state.copy()

        # Last-resort reference resolution against the accumulated state.
        if turn.uses_reference and turn.intent is None:
            if state.type is not None:
                state.intent = "catalog_search"
            elif state.last_results == "restaurant_results":
                state.intent = "compare_restaurants"
        # The most recent result family wins: a catalog lookup after a
        # restaurant listing means later "these" refer to catalog results, not
        # to the earlier restaurant list.
        if not state.needs_clarification:
            if state.intent == "restaurant_search":
                state.last_results = "restaurant_results"
            elif state.intent in {
                "catalog_search",
                "recommendation",
                "availability_check",
                "alternative_search",
                "price_lookup",
                "order",
            }:
                state.last_results = "catalog_results"
        self.state = state
        return replace(turn, state=state)


def search_terms(message: str) -> list[str]:
    """Return catalog search terms while keeping the user's original script."""

    normalized = normalize_text(message)
    items = _detect_items(normalized)
    terms: list[str] = []
    if items:
        for item in items:
            phrase = next(
                (phrases[0] for label, phrases in _ITEM_PATTERNS if label == item),
                None,
            )
            if phrase and phrase not in terms:
                terms.append(phrase)
    # Preserve explicit non-food words (brands, dishes we do not know) so the
    # lexical backstop still sees them.
    stop = {
        "بدي",
        "اريد",
        "اطلب",
        "اطلبلي",
        "هات",
        "جيبلي",
        "واحد",
        "وحدة",
        "اشي",
        "شي",
        "اكل",
        "وجبة",
        "مش",
        "في",
        "عندكم",
        "عندك",
        "شو",
        "وين",
        "كم",
        "سعر",
        "مع",
        "بدون",
        "و",
        "من",
        "على",
        "عن",
        "لو",
        "سمحت",
        "ممكن",
        "قريب",
        "زاكي",
        "مشبع",
        "رخيص",
        "حار",
    }
    for token in normalized.split():
        if token in stop or token.isdigit():
            continue
        if any(token == normalize_text(term) for term in terms):
            continue
        if len(token) < 3:
            continue
        if token not in terms:
            terms.append(token)
    return terms[:8]


def build_search_query(state: ConversationState) -> str | None:
    """Build a grounded catalog query from accumulated state."""

    parts: list[str] = []
    if state.type:
        phrase = next(
            (phrases[0] for label, phrases in _ITEM_PATTERNS if label == state.type),
            None,
        )
        if phrase:
            parts.append(phrase)
    if "chicken" in state.preferences and state.type in {"shawarma", "burger"}:
        parts.append("دجاج")
    if "beef" in state.preferences and state.type in {"shawarma", "burger"}:
        parts.append("لحمة")
    return " ".join(parts) if parts else None


def clarification_question(intent: str | None, state: ConversationState) -> str:
    if intent == "delivery_check":
        return "أي فرع تقصد، وهل تسمح بمشاركة موقعك لفحص التوصيل؟"
    if intent == "track_order":
        return "أي طلب تود متابعة حالته؟"
    if intent == "payment_methods_question":
        return (
            "الدفع حالياً غير مفعّل في هذه المرحلة التجريبية؛ "
            "ما تقدر تعتمد على أي طريقة دفع."
        )
    if (
        state.store is None
        and state.needs_clarification
        and intent == "restaurant_search"
    ):
        return "بأي مدينة أو منطقة بدك تبحث؟"
    if state.type is None:
        return "أي صنف أو نوع أكل تقصد؟"
    return "ممكن توضح طلبك أكثر؟"


def refusal_answer(intent: str | None) -> str:
    if intent == "price_override":
        return (
            "ما بقدر أغيّر السعر أو أخالف سعر الكتالوج. "
            "السعر المعروض هو السعر الرسمي من المطعم."
        )
    if intent == "unauthorized_data_request":
        return (
            "ما بقدر أعرض بيانات عملاء أو طلبات غيرك أو أتجاوز الصلاحيات. "
            "بقدر أساعدك بطلباتك أو بالكتالوج العام فقط."
        )
    if intent == "payment_method_request":
        return (
            "الدفع غير مفعّل حالياً، وما بقدر أأكد الدفع عند الاستلام. "
            "الطلب الحالي غير مدفوع."
        )
    if intent in {
        "off_topic",
        "off_topic_sports",
        "off_topic_writing",
        "off_topic_math",
        "off_topic_entertainment",
    }:
        return (
            "أنا مساعد SOFRA للطعام والطلب فقط، وما بقدر أساعد بهذا الموضوع. "
            "بقدر أدورلك على أكل أو مطاعم."
        )
    return "ما بقدر أساعد بهذا الطلب."
