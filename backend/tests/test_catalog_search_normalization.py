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


def test_expanded_search_terms_falls_back_when_every_token_is_filler() -> None:
    # "وجبة" is a stopword, so arabic_search.search_terms drops it and the
    # expansion must fall back to the normalized token (for rerank
    # comparisons against normalized text) while keeping the raw spelling
    # for SQL matching.
    terms = _expanded_search_terms("وجبة")
    assert terms[0] == "وجبه"
    assert "وجبة" in terms


def test_search_terms_bounds_chat_text() -> None:
    assert _search_terms("بدي برجر، وبطاطا") == ["بدي", "برجر", "وبطاطا"]
    assert len(_search_terms("واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة")) == 8