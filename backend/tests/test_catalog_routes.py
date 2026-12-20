from decimal import Decimal

from sqlalchemy.dialects import postgresql

from app.api.routes.catalog import (
    _expanded_search_terms,
    _search_terms,
    search_public_catalog,
)
from app.main import app


def test_phase_d_catalog_routes_are_registered() -> None:
    paths = app.openapi()["paths"]
    expected = {
        "/admin/brands",
        "/admin/brands/{brand_id}",
        "/admin/brands/{brand_id}/review",
        "/admin/brands/{brand_id}/branches",
        "/admin/branches/{branch_id}/review",
        "/branches",
        "/catalog/search",
        "/branches/{branch_id}/menu",
        "/branches/{branch_id}/menus",
        "/branches/{branch_id}/menus/{menu_id}/catalog",
        "/branches/{branch_id}/items/{item_id}/price",
        "/branches/{branch_id}/opening-hours",
    }
    assert expected <= paths.keys()


def test_catalog_search_extracts_bounded_terms_from_chat_text() -> None:
    assert _search_terms("بدي برجر، وبطاطا") == ["بدي", "برجر", "وبطاطا"]
    assert len(_search_terms("واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة")) == 8
    assert {
        "shawarma",
        "شاورما",
        "شاورمه",
    } <= set(_expanded_search_terms("shawarma"))
    assert {"برغر", "برجر"} <= set(_expanded_search_terms("burger"))


def test_catalog_search_builds_scoped_postgis_query_without_database() -> None:
    class EmptyResult:
        def mappings(self) -> list[object]:
            return []

    class SessionStub:
        statement = None

        def scalar(self, statement):
            return None

        def execute(self, statement):
            self.statement = statement
            return EmptyResult()

    session = SessionStub()
    response = search_public_catalog(
        q="برجر_",
        session=session,
        latitude=32.07,
        longitude=36.09,
        radius_m=5000,
        limit=10,
    )
    compiled = session.statement.compile(dialect=postgresql.dialect())

    assert response.results == []
    assert "ST_DWithin" in str(compiled)
    assert "branch_items.is_available" in str(compiled)
    assert "branches.review_status" in str(compiled)
    assert any("\\_" in str(value) for value in compiled.params.values())


def test_catalog_browse_and_budget_filter_use_verified_catalog_fields() -> None:
    class EmptyResult:
        def mappings(self) -> list[object]:
            return []

    class SessionStub:
        statement = None

        def scalar(self, statement):
            return None

        def execute(self, statement):
            self.statement = statement
            return EmptyResult()

    session = SessionStub()
    response = search_public_catalog(
        q=None,
        session=session,
        latitude=None,
        longitude=None,
        radius_m=10000,
        limit=20,
        city="الزرقاء",
        district=None,
        browse=True,
        max_price=Decimal("5.000"),
        price_currency="JOD",
    )
    compiled = session.statement.compile(dialect=postgresql.dialect())

    assert response.query == ""
    assert response.results == []
    assert "branch_items.is_available" in str(compiled)
    assert "branch_items.price <=" in str(compiled)
    assert "branch_items.currency =" in str(compiled)
    assert Decimal("5.000") in compiled.params.values()
    assert "JOD" in compiled.params.values()
