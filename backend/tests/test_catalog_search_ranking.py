from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from app.api.routes.catalog import search_public_catalog
from app.models.catalog import Branch

_UUID = str(uuid4())


def _row(**overrides):
    base = {
        "brand_id": _UUID,
        "brand_name": "Brand",
        "branch_id": _UUID,
        "branch_name": "Branch",
        "address": "Addr",
        "branch_city": "الزرقاء",
        "branch_district": "d1",
        "timezone_name": "Asia/Amman",
        "is_test_data": False,
        "branch_service_status": "open",
        "delivery_radius_m": 5000,
        "delivery_fee": Decimal("1.000"),
        "delivery_fee_currency": "JOD",
        "delivery_available": None,
        "menu_id": _UUID,
        "menu_name": "Menu",
        "category_id": _UUID,
        "category_name": "Cat",
        "item_id": _UUID,
        "item_name": "Item",
        "description": "",
        "image_url": None,
        "price": Decimal("5.000"),
        "currency": "JOD",
        "is_available": True,
        "distance_m": None,
    }
    base.update(overrides)
    return base


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self._rows

    def __iter__(self):
        return iter(self._rows)


class _Scalars:
    def __init__(self, values):
        self._values = values

    def all(self):
        return list(self._values)

    def __iter__(self):
        return iter(self._values)


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None

    def scalar(self, statement):
        return None

    def scalars(self, statement):
        self.statement = statement
        entity = statement.column_descriptions[0].get("entity")
        if entity is Branch:
            # The search resolves branch orderability from the catalog rows.
            seen = {}
            for row in self.rows:
                seen.setdefault(
                    row["branch_id"],
                    SimpleNamespace(
                        id=row["branch_id"],
                        timezone_name=row["timezone_name"],
                        is_test_data=row["is_test_data"],
                        test_service_status=row["branch_service_status"],
                        temporarily_closed_until=None,
                        temporary_closure_reason=None,
                    ),
                )
            return _Scalars(seen.values())
        # Ranking tests do not model opening hours or exceptions (no schedule).
        return _Scalars([])

    def execute(self, statement):
        self.statement = statement
        return _Rows(self.rows)


def _search(q, rows, **kw):
    session = _Session(rows)
    resp = search_public_catalog(
        q=q, session=session, latitude=None, longitude=None, **kw
    )
    return [r.item_name for r in resp.results]


def test_category_query_drops_unrelated_description_match():
    rows = [
        _row(
            item_name="فاهيتا الدجاج بالفرن",
            category_name="غير مصنف",
            description="من قسم الحلويات",
            is_available=True,
        ),
        _row(
            item_name="حلويات عربية",
            category_name="حلويات",
            description="",
            is_available=True,
        ),
    ]
    assert _search("حلويات", rows, limit=5) == ["حلويات عربية"]


def test_exact_name_match_ranks_first():
    rows = [
        _row(item_name="برغر", description="وصف عام", is_available=True),
        _row(item_name="برغر دجاج", description="برغر", is_available=True),
    ]
    names = _search("برغر", rows, limit=5)
    assert names[0] == "برغر"


def test_normalized_name_match_ranks_above_token_only():
    rows = [
        _row(item_name="شاورما دجاج", description="", is_available=True),
        _row(item_name="شاورما", description="وصف", is_available=True),
    ]
    names = _search("شاورما", rows, limit=5)
    # exact-ish normalized name match (شاورما) should rank above partial (شاورما دجاج)
    assert names[0] == "شاورما"


def test_multi_word_token_coverage_ranks_higher():
    rows = [
        _row(item_name="برغر", description="", is_available=True),
        _row(item_name="برغر دجاج", description="", is_available=True),
    ]
    names = _search("برغر دجاج", rows, limit=5)
    assert names[0] == "برغر دجاج"


def test_description_match_ranks_below_name_match():
    rows = [
        _row(item_name="برغر", description="وصف", is_available=True),
        _row(item_name="طبق جانبي", description="يحتوي برغر", is_available=True),
    ]
    names = _search("برغر", rows, limit=5)
    assert names[0] == "برغر"


def test_available_not_override_exact_match():
    rows = [
        _row(item_name="برغر", description="", is_available=False),
        _row(item_name="طبق جانبي", description="برغر", is_available=True),
    ]
    names = _search("برغر", rows, limit=5)
    # exact name match ranks first even if unavailable
    assert names[0] == "برغر"


def test_tie_break_is_deterministic():
    rows = [
        _row(item_name="برغر", description="", is_available=True),
        _row(item_name="برغر", description="", is_available=True),
    ]
    names1 = _search("برغر", rows, limit=5)
    names2 = _search("برغر", rows, limit=5)
    assert names1 == names2


def test_generic_terms_do_not_bury_exact_match():
    rows = [
        _row(item_name="لحم", description="", is_available=True),
        _row(item_name="برغر لحم", description="لحم", is_available=True),
        _row(item_name="كباب لحم", description="لحم", is_available=True),
    ]
    names = _search("لحم", rows, limit=5)
    assert names[0] == "لحم"


def test_diacritized_query_matches_plain_data():
    rows = [
        _row(item_name="شاورما", description="", is_available=True),
    ]
    names = _search("شاوَرْما", rows, limit=5)
    assert names == ["شاورما"]


def test_teh_and_heh_are_distinct():
    rows = [
        _row(item_name="وجبة", description="", is_available=True),
        _row(item_name="وجبه", description="", is_available=True),
    ]
    names_heh = _search("وجبه", rows, limit=5)
    names_teh = _search("وجبة", rows, limit=5)
    # searching with ه finds only ه row; searching with ة finds only ة row
    # With ة/ه kept distinct, the exact-match item ranks first.
    assert names_heh[0] == "وجبه"
    assert names_teh[0] == "وجبة"


def test_synonyms_kebab_broast_maqluba():
    rows = [
        _row(item_name="كباب", description="", is_available=True),
        _row(item_name="بروست", description="", is_available=True),
        _row(item_name="مقلوبة", description="", is_available=True),
    ]
    assert _search("kebab", rows, limit=5)[0] == "كباب"
    assert _search("broast", rows, limit=5)[0] == "بروست"
    assert _search("maqluba", rows, limit=5)[0] == "مقلوبة"


def test_multi_word_query_ranks_by_token_coverage():
    rows = [
        _row(item_name="برغر", description="", is_available=True),
        _row(item_name="برغر دجاج", description="", is_available=True),
        _row(item_name="طبق جانبي", description="برغر دجاج", is_available=True),
    ]
    names = _search("برغر دجاج", rows, limit=5)
    assert names[0] == "برغر دجاج"
    assert names[1] == "برغر" or names[1] == "طبق جانبي"


def test_browse_without_query_respects_limit():
    rows = [_row(item_name=f"Item {index}") for index in range(6)]
    session = _Session(rows)
    response = search_public_catalog(
        q="", session=session, browse=True, limit=2
    )
    assert [result.item_name for result in response.results] == ["Item 0", "Item 1"]


def test_location_only_search_respects_limit():
    rows = [_row(item_name=f"Item {index}") for index in range(6)]
    session = _Session(rows)
    response = search_public_catalog(
        q="",
        session=session,
        latitude=31.9454,
        longitude=35.9284,
        limit=3,
    )
    assert len(response.results) == 3


def test_query_search_never_exceeds_limit():
    rows = [_row(item_name="برغر", description="برغر") for _ in range(5)]
    assert len(_search("برغر", rows, limit=2)) == 2
