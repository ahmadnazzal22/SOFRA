from __future__ import annotations

from app.services.arabic_search import expand_terms


def test_cookie_typo_finds_cookies() -> None:
    terms = expand_terms("الكوكز")
    assert "كوكيز" in terms or "الكوكيز" in terms


def test_drink_typo_finds_drinks() -> None:
    assert "مشروبات" in expand_terms("مشروبت")


def test_chocolate_typo_finds_chocolate() -> None:
    assert "شوكولاته" in expand_terms("شوكلت")


def test_donut_typo_finds_donuts() -> None:
    assert "دونات" in expand_terms("دونت")


def test_sandwich_typo_finds_sandwich() -> None:
    terms = expand_terms("ساندويتش")
    assert "ساندويش" in terms or "سندويش" in terms


def test_unrelated_word_is_not_expanded_to_cookies() -> None:
    terms = expand_terms("كوكو")
    assert "كوكيز" not in terms
    assert "الكوكيز" not in terms


def test_correct_spelling_still_matches() -> None:
    terms = expand_terms("الكوكيز")
    assert "الكوكيز" in terms
