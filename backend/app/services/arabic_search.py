"""Arabic-aware catalog search normalization.

The catalog is written by restaurant staff, so the same dish appears with many
spellings: ``شاورما`` / ``شورما`` / ``شاورمه``, ``برغر`` / ``برجر`` /
``همبرغر``, ``مارجريتا`` / ``مارغريتا``. A literal ``ILIKE`` only ever matches
one of them, which is why customers were told the catalog had no shawarma while
35 shawarma rows existed.

This module provides one normalization used by both sides of the comparison
(SQL expression and query terms) plus food-word spelling families. It never
invents catalog data: it only widens what counts as the same word.
"""

from __future__ import annotations

import re
import unicodedata

# Letters that are orthographic variants of one another in practice.
_LETTER_TRANSLATION = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ئ": "ي",
        "ؤ": "و",
        "ة": "ه",
        "ﻻ": "لا",
    }
)
_DIGIT_TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TASHKEEL = re.compile(r"[\u064b-\u065f\u0670\u06d6-\u06ed]")
_TATWEEL = "\u0640"
_TOKEN = re.compile(r"[\w\u0600-\u06ff]+", re.UNICODE)
_LOOSE_DROP = re.compile(r"[اوي]")

# Postgres-side normalization (``translate`` + ``regexp_replace``). Keep these in
# sync with the Python helpers below; ``_SEARCH_FROM``/``_SEARCH_TO`` are passed
# to ``str.translate`` and to SQL ``translate`` respectively.
SEARCH_TRANSLATE_FROM = "أإآٱىئؤة"
SEARCH_TRANSLATE_TO = "ااااييوه"
TASHKEEL_SQL_PATTERN = r"[\u064b-\u065f\u0670\u06d6-\u06ed]"

# Spelling families for food words common in Jordanian menus. Every member is
# used as an additional OR term, so any of them finds all the others.
_SPELLING_FAMILIES: tuple[tuple[str, ...], ...] = (
    ("شاورما", "شورما", "شاورمه", "شورمه", "شاورمہ", "شاورمة", "شورمة", "شوورما"),
    ("برغر", "برجر", "همبرغر", "همبرجر", "هامبرغر", "هامبرجر", "برغرز", "برجرز"),
    ("بيتزا", "بيتزه", "بيزا", "بيتزا", "بيتزة"),
    ("مارغريتا", "مارجريتا", "مارغريته", "مارجريته", "مارقريتا", "مرغريتا"),
    ("بطاطا", "بطاطس", "بطاط", "بطاطه", "بطاطسا"),
    ("فلافل", "فلافيل", "فلفل"),
    ("حمص", "حموس", "حمصه"),
    ("كباب", "كبوبه", "كبابا"),
    ("بروست", "بروستد", "برستد", "برست", "بروستيد"),
    ("منسف", "منسفه", "مناسف"),
    ("مقلوبه", "مقلوبة", "مقلوبا"),
    ("دجاج", "جاج", "دجاجه", "دجاجة", "دجاجا"),
    ("لحمه", "لحم", "لحوم", "لحمة"),
    ("سمك", "اسماك", "أسماك", "سمكه"),
    ("شوربه", "شوربة", "شربه", "شوربا", "حساء"),
    ("سلطه", "سلطة", "سلطات"),
    ("حلويات", "حلويات", "حلوى", "حلو", "ديزرت", "dessert"),
    ("كيك", "كيكه", "كيكة", "تشيزكيك", "cheesecake", "cake"),
    ("قهوه", "قهوة", "كوفي", "coffee", "coffe"),
    ("عصير", "عصائر", "عصاير", "juice"),
    ("مياه", "ماء", "ميه", "ماءه", "water"),
    ("بيبسي", "كولا", "كوكا", "pepsi", "cola", "coke"),
    ("فطاير", "فطائر", "مناقيش", "منقوشه", "منقوشة", "manakish"),
    ("شاورما", "شاورمة", "ساندويش شاورما"),
    ("كوكيز", "كوكز", "كوكيس", "كوكي", "الكوكيز", "الكوكز", "cookies", "cookie"),
    ("مشروبات", "مشروبت", "مشروب", "المشروبات", "drinks", "drink"),
    ("شوكولاتة", "شوكولاته", "شوكلت", "شوكولا", "chocolate"),
    ("دونات", "دونت", "دوناتس", "دوناتز", "donut", "donuts", "doughnut"),
    ("ساندويش", "ساندويتش", "ساندوش", "سندويش", "سندويتش", "sandwich"),
    ("سوق", "السوق", "سوبر ماركت", "ماركت", "ماركتات", "بقاله", "بقالة", "supermarket", "market", "grocery"),
)

# English catalogue words customers type in Latin script.
_ENGLISH_SYNONYMS: dict[str, tuple[str, ...]] = {
    "shawarma": ("شاورما", "شورما", "شاورمه"),
    "shawerma": ("شاورما", "شورما", "شاورمه"),
    "shawrma": ("شاورما", "شورما", "شاورمه"),
    "shwarma": ("شاورما", "شورما", "شاورمه"),
    "burger": ("برغر", "برجر", "همبرغر"),
    "burgers": ("برغر", "برجر", "همبرغر"),
    "hamburger": ("برغر", "برجر", "همبرغر"),
    "pizza": ("بيتزا", "بيتزه"),
    "margherita": ("مارجريتا", "مارغريتا"),
    "margarita": ("مارجريتا", "مارغريتا"),
    "fries": ("بطاطا", "بطاطس"),
    "chips": ("بطاطا", "بطاطس"),
    "mansaf": ("منسف",),
    "falafel": ("فلافل",),
    "hummus": ("حمص",),
    "chicken": ("دجاج", "جاج"),
    "beef": ("لحم", "لحمه"),
    "kebab": ("كباب",),
    "kabab": ("كباب",),
    "kabob": ("كباب",),
    "broast": ("بروست", "بروستد"),
    "broasted": ("بروست", "بروستد"),
    "maqluba": ("مقلوبه", "مقلوبة"),
    "maqlooba": ("مقلوبه", "مقلوبة"),
    "dessert": ("حلويات", "حلو"),
    "coffee": ("قهوه", "قهوة"),
    "juice": ("عصير", "عصائر"),
    "water": ("مياه", "ماء"),
    "cola": ("كولا", "بيبسي"),
    "pepsi": ("بيبسي", "كولا"),
    "salad": ("سلطه", "سلطة"),
    "soup": ("شوربه", "شوربة"),
}

# Words that carry no catalog meaning on their own.
STOP_WORDS = frozenset(
    {
        "بدي",
        "بدنا",
        "اريد",
        "أريد",
        "ابغى",
        "أبغى",
        "عندكم",
        "عندك",
        "ما",
        "شو",
        "ايش",
        "إيش",
        "من",
        "في",
        "على",
        "عن",
        "مع",
        "من",
        "الى",
        "إلى",
        "و",
        "او",
        "أو",
        "هل",
        "في",
        "شي",
        "اشي",
        "إشي",
        "اكل",
        "أكل",
        "وجبه",
        "وجبة",
        "مطعم",
        "مطاعم",
        "طلب",
        "طلبي",
        "زيد",
        "كمان",
        "بس",
        "لو",
        "سمحت",
        "سمحتي",
        "فضلك",
        "ممكن",
        "منيح",
        "زاكي",
        "لذيذ",
        "خفيف",
        "مشبع",
        "رخيص",
        "دينار",
        "دنانير",
        "سعر",
        "كم",
        "وين",
        "the",
        "a",
        "an",
        "i",
        "want",
        "would",
        "like",
        "please",
        "some",
        "food",
        "order",
        "get",
    }
)


def normalize_arabic(value: str) -> str:
    """Unify Arabic orthography and Latin case for comparison."""

    text = unicodedata.normalize("NFKC", value or "")
    text = text.translate(_DIGIT_TRANSLATION).translate(_LETTER_TRANSLATION)
    text = _TASHKEEL.sub("", text)
    text = text.replace(_TATWEEL, "")
    # Arabic punctuation (comma, semicolon, question mark, percent, dot) is
    # inside the Arabic block, so it must be removed before tokenizing.
    text = re.sub(r"[\u060c\u061b\u061f\u066a-\u066d\u06d4]+", " ", text)
    text = text.casefold()
    text = re.sub(r"[^\w\u0600-\u06ff]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def loose_form(token: str) -> str:
    """Drop optional long vowels and doubled letters (شاورما -> شورم)."""

    reduced = _LOOSE_DROP.sub("", token)
    if len(reduced) < 3:
        return token
    return re.sub(r"(.)\1+", r"\1", reduced)


def search_terms(query: str) -> list[str]:
    """Tokenize a query, dropping filler words but keeping dish names."""

    normalized = normalize_arabic(query)
    tokens = [token for token in _TOKEN.findall(normalized) if token]
    return [token for token in tokens if token not in STOP_WORDS]


def _family_members() -> dict[str, tuple[str, ...]]:
    members: dict[str, set[str]] = {}
    for family in _SPELLING_FAMILIES:
        normalized = {normalize_arabic(word) for word in family if word}
        for word in normalized:
            members.setdefault(word, set()).update(normalized)
    for word, variants in _ENGLISH_SYNONYMS.items():
        normalized_word = normalize_arabic(word)
        normalized_variants = {normalize_arabic(v) for v in variants}
        members.setdefault(normalized_word, set()).update(normalized_variants)
        for variant in normalized_variants:
            members.setdefault(variant, set()).update({normalized_word})
    return {key: tuple(sorted(values)) for key, values in members.items()}


_FAMILY_MEMBERS = _family_members()


def expand_terms(query: str, *, limit: int = 32) -> list[str]:
    """Return the normalized query tokens plus their spelling variants.

    The original token always comes first so relevance ranking can prefer an
    exact match over a spelling variant.
    """

    expanded: list[str] = []
    for token in search_terms(query):
        candidates: list[str] = [token]
        candidates.extend(_FAMILY_MEMBERS.get(token, ()))
        loose = loose_form(token)
        if loose != token:
            candidates.append(loose)
        for candidate in candidates:
            if candidate and candidate not in expanded:
                expanded.append(candidate)
    return expanded[:limit]


def contains_arabic(value: str) -> bool:
    return bool(re.search(r"[\u0600-\u06ff]", value or ""))


def to_arabic_query(query: str, *, limit: int = 8) -> str | None:
    """Rewrite a Latin dish query into the Arabic words used by the catalog.

    A small local model often answers ``pizza margherita`` for ``بيتزا
    مارغريتا``; that can never match an Arabic menu. Only known dish words are
    translated, and an unknown query returns ``None`` so the caller keeps the
    model's own text instead of guessing.
    """

    tokens = _TOKEN.findall(normalize_arabic(query))
    if not tokens:
        return None
    out: list[str] = []
    translated_any = False
    for token in tokens:
        if contains_arabic(token):
            out.append(token)
            continue
        variants = [v for v in _ENGLISH_SYNONYMS.get(token, ()) if v]
        if variants:
            out.append(variants[0])
            translated_any = True
    if not translated_any:
        return None
    return " ".join(out[:limit])
