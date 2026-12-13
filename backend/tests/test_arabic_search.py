"""Regression tests for Arabic-tolerant catalog search.

Two production defects are pinned here:

* dish spelling variants (شورما / شاورما / شاورمه, مارغريتا / مارجريتا,
  همبرغر / برغر / برجر) never matched the catalog, so customers were told the
  catalog had no shawarma while the rows existed;
* the conversation UI asks ``search_catalog`` for 12 dishes, but the tool
  schema rejected anything above 5 with a 422, so every real search failed.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.assistant import SearchCatalogToolInput
from app.services.arabic_search import (
    contains_arabic,
    expand_terms,
    normalize_arabic,
    search_terms,
    to_arabic_query,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("أحمد", "احمد"),
        ("إيطاليانو", "ايطاليانو"),
        ("آيس كريم", "ايس كريم"),
        ("شاورمه", "شاورمه"),
        ("شَاوَرْمَا", "شاورما"),
        ("بيتزٰا", "بيتزا"),
        ("شـــاورما", "شاورما"),
        ("وجبة، سعر؟", "وجبه سعر"),
        ("  برغر   ميكرز ", "برغر ميكرز"),
    ],
)
def test_normalize_arabic_unifies_orthography(raw: str, expected: str) -> None:
    assert normalize_arabic(raw) == expected


def test_normalize_arabic_keeps_latin_lowercase() -> None:
    assert normalize_arabic("Chicken Burger") == "chicken burger"


@pytest.mark.parametrize(
    ("query", "variant"),
    [
        ("شورما", "شاورما"),
        ("شاورما", "شورما"),
        ("شاورمه", "شاورما"),
        ("مارغريتا", "مارجريتا"),
        ("مارجريتا", "مارغريتا"),
        ("همبرغر", "برغر"),
        ("همبرغر", "برجر"),
        ("شاورما", "شاورمه"),
    ],
)
def test_expand_terms_covers_food_spelling_families(query: str, variant: str) -> None:
    assert variant in expand_terms(query)


@pytest.mark.parametrize(
    ("query", "variant"),
    [
        ("burger", "برغر"),
        ("shawarma", "شاورما"),
        ("pizza", "بيتزا"),
        ("margherita", "مارجريتا"),
    ],
)
def test_expand_terms_maps_english_requests(query: str, variant: str) -> None:
    assert variant in expand_terms(query)


def test_expand_terms_keeps_the_customer_token_first() -> None:
    assert expand_terms("شورما")[0] == "شورما"


def test_search_terms_drop_filler_words_but_keep_the_dish() -> None:
    assert search_terms("بدي شورما من فضلك") == ["شورما"]
    assert search_terms("بدي أكل خفيف") == []


def test_contains_arabic_detects_script() -> None:
    assert contains_arabic("شورما") is True
    assert contains_arabic("shawarma") is False


def test_to_arabic_query_maps_english_dish_words() -> None:
    assert to_arabic_query("pizza margherita") == "بيتزا مارجريتا"
    assert to_arabic_query("burger") == "برغر"
    assert to_arabic_query("shawarma") == "شاورما"


def test_to_arabic_query_leaves_unknown_queries_alone() -> None:
    assert to_arabic_query("private-tool-argument-marker") is None
    assert to_arabic_query("شاورما") is None


def test_catalog_tool_accepts_the_page_size_the_conversation_ui_sends() -> None:
    payload = SearchCatalogToolInput(query="شورما", limit=12)
    assert payload.limit == 12


def test_catalog_tool_still_rejects_an_out_of_range_page_size() -> None:
    with pytest.raises(ValidationError):
        SearchCatalogToolInput(query="شورما", limit=13)
