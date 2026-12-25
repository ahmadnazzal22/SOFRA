from app.api.routes.catalog import _expanded_search_terms, _search_terms


def test_search_terms_strips_diacritics() -> None:
    # Diacritized query terms should normalize to plain forms.
    assert "شاورما" in _expanded_search_terms("شاوَرْما")
    assert "برغر" in _expanded_search_terms("بُرْغر")


def test_expanded_search_terms_keeps_existing_synonyms() -> None:
    assert {"shawarma", "شاورما", "شاورمه"} <= set(_expanded_search_terms("shawarma"))
    assert {"برغر", "برجر"} <= set(_expanded_search_terms("burger"))


def test_expanded_search_terms_adds_jordanian_food_synonyms() -> None:
    assert "كباب" in _expanded_search_terms("kebab")
    assert "بروست" in _expanded_search_terms("broast")
    terms = _expanded_search_terms("maqluba")
    assert "مقلوبة" in terms or "مقلوبه" in terms


def test_search_terms_bounds_chat_text() -> None:
    assert _search_terms("بدي برجر، وبطاطا") == ["بدي", "برجر", "وبطاطا"]
    assert len(_search_terms("واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة")) == 8


def test_expanded_search_terms_normalizes_english_plurals() -> None:
    # Catalog rows are stored singular, so a plural query must still match.
    assert "dessert" in _expanded_search_terms("desserts")
    assert "cookie" in _expanded_search_terms("cookies")
    assert "cherry" in _expanded_search_terms("cherries")


def test_expanded_search_terms_keeps_short_and_double_s_terms() -> None:
    # Short terms and words ending in "ss" are not pluralized by guesswork.
    assert _expanded_search_terms("pie") == ["pie"]
    assert _expanded_search_terms("glass") == ["glass"]


def test_expanded_search_terms_never_stems_arabic() -> None:
    # Arabic morphology is never guessed at; the typed form is preserved.
    assert _expanded_search_terms("حلويات") == ["حلويات"]