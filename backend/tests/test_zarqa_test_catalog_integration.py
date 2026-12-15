from __future__ import annotations

from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.routes.catalog import _search_terms  # noqa: F401  (used via reimport in catalog routes, not directly here)
from app.main import app
from app.models.catalog import (
    Branch,
    BranchItem,
    BranchOpeningHour,
    Brand,
    Category,
    Item,
    Menu,
)
from app.models.catalog_sources import SourceImportBatch
from app.models.stores import Store, StoreMembership, StoreRole
from app.services.catalog_source_import import parse_catalog_source
from app.services.zarqa_test_catalog import (
    _key,
    _normalized,
    import_zarqa_test_catalog,
)


def _source():
    project_root = Path(__file__).resolve().parents[2]
    source_path = (
        project_root / "DATA" / "قوائم_المطاعم_بدون_السعر_السابق_والموقع.md"
    )
    relative_path = source_path.relative_to(project_root).as_posix()
    return parse_catalog_source(
        relative_path, source_path.read_text(encoding="utf-8")
    )


def _count(session: Session, model: type, key_prefix: str) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(model).where(
                model.test_data_key.like(f"{key_prefix}%")
            )
        )
        or 0
    )


def test_zarqa_catalog_import_search_and_reimport(
    test_engine, monkeypatch
) -> None:
    source = _source()
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    original_dependency = app.dependency_overrides.get(get_db)

    def override_get_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", "1")
    try:
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"
        first = import_zarqa_test_catalog(session, source)
        second = import_zarqa_test_catalog(session, source)

        for entity, expected in (
            ("brands", 22),
            ("branches", 22),
            ("stores", 22),
            ("menus", 22),
            ("categories", 22),
            ("items", 1152),
            ("branch_items", 1152),
        ):
            assert (
                first[f"{entity}_created"]
                + first[f"{entity}_updated"]
                + first[f"{entity}_preserved"]
                == expected
            )
        assert first["items_missing_or_invalid_price_count"] == 0
        assert second["brands_preserved"] == 22
        assert second["branches_preserved"] == 22
        assert second["items_preserved"] == 1152
        assert second["branch_items_preserved"] == 1152
        assert _count(session, Brand, "zarqa-test-v1:brand:") == 22
        assert _count(session, Branch, "zarqa-test-v1:branch:") == 22
        assert _count(session, Menu, "zarqa-test-v1:menu:") == 22
        assert _count(session, Category, "zarqa-test-v1:category:") == 22
        assert _count(session, Item, "zarqa-test-v1:item:") == 1152
        assert _count(session, BranchItem, "zarqa-test-v1:branch_item:") == 1152
        assert session.scalar(
            select(func.count()).select_from(SourceImportBatch)
        ) >= 1

        first_restaurant = source.restaurants[0]
        first_item = next(
            item
            for item in source.items
            if item.restaurant_id == first_restaurant.id
        )
        orthographic_item = next(
            item
            for item in source.items
            if item.source_label
            and any("ة" in term for term in _search_terms(item.source_label))
        )
        assert orthographic_item.source_label is not None
        orthographic_term = next(
            term
            for term in _search_terms(orthographic_item.source_label)
            if "ة" in term
        )
        restaurant_key = _key(
            "restaurant", _normalized(first_restaurant.name), "0"
        )
        branch_key = _key("branch", restaurant_key, "zarqa", "1")
        branch = session.scalar(
            select(Branch).where(Branch.test_data_key == branch_key)
        )
        assert branch is not None
        assert branch.review_status == "draft"
        assert branch.is_test_data and not branch.test_data_retired
        assert branch.city == "الزرقاء"
        assert branch.data_verification_status == "test_fixture"
        assert branch.location_source == "synthetic_zarqa_grid_v1"
        assert branch.delivery_policy_source == "test_fixture"
        assert branch.district is not None
        district = branch.district
        orthographic_branch = session.scalar(
            select(Branch)
            .join(Brand, Brand.id == Branch.brand_id)
            .where(Brand.source_restaurant_id == orthographic_item.restaurant_id)
        )
        assert orthographic_branch is not None
        assert orthographic_branch.district is not None
        orthographic_longitude, orthographic_latitude = session.execute(
            select(
                func.ST_X(Branch.location),
                func.ST_Y(Branch.location),
            ).where(Branch.id == orthographic_branch.id)
        ).one()
        assert branch.store.is_active
        assert session.scalar(
            select(func.count()).select_from(StoreMembership).where(
                StoreMembership.store_id == branch.store_id
            )
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(StoreRole).where(
                StoreRole.store_id == branch.store_id
            )
        ) == 4
        assert session.scalar(
            select(func.count()).select_from(BranchOpeningHour).where(
                BranchOpeningHour.branch_id == branch.id,
                BranchOpeningHour.verification_status == "proposed",
                BranchOpeningHour.source.like("test_fixture%"),
            )
        ) == 7

        # The test-catalog gate stays closed unless both explicit settings are set.
        monkeypatch.delenv("SOFRA_ENABLE_TEST_CATALOG")
        with TestClient(app) as client:
            assert client.get("/branches").json() == []
        monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", "1")

        longitude, latitude = session.execute(
            select(func.ST_X(Branch.location), func.ST_Y(Branch.location)).where(
                Branch.id == branch.id
            )
        ).one()
        with TestClient(app) as client:
            branch_response = client.get(
                "/branches",
                params={
                    "limit": 50,
                    "city": "الزرقاء",
                    "district": district,
                },
            )
            assert branch_response.status_code == 200
            assert branch_response.json()
            assert all(district in row["district"] for row in branch_response.json())
            public_branch = next(
                row for row in branch_response.json() if row["id"] == str(branch.id)
            )
            assert public_branch["is_test_data"] is True
            assert public_branch["review_status"] == "draft"
            assert public_branch["test_service_status"] == "open"

            search_response = client.get(
                "/catalog/search",
                params={
                    "q": first_item.source_label or "",
                    "latitude": latitude,
                    "longitude": longitude,
                    "radius_m": 1000,
                    "limit": 50,
                    "city": "الزرقاء",
                    "district": district,
                },
            )
            assert search_response.status_code == 200
            result = next(
                row
                for row in search_response.json()["results"]
                if row["branch_id"] == str(branch.id)
                and row["item_name"] == first_item.source_label
            )
            assert result["is_test_data"] is True
            assert result["distance_m"] < 1
            assert result["delivery_available"] is True
            assert result["delivery_fee_currency"] == "JOD"
            assert result["delivery_fee"] is not None
            partial_query = (first_item.source_label or "")[:3]
            assert partial_query
            partial_search = client.get(
                "/catalog/search",
                params={
                    "q": partial_query,
                    "latitude": latitude,
                    "longitude": longitude,
                    "radius_m": 100,
                    "city": "الزرقاء",
                    "district": district,
                    "limit": 50,
                },
            )
            assert partial_search.status_code == 200
            assert any(
                row["branch_id"] == str(branch.id)
                and row["item_name"] == first_item.source_label
                for row in partial_search.json()["results"]
            )
            city_search = client.get(
                "/catalog/search",
                params={
                    "q": "الزرقاء",
                    "district": district,
                    "limit": 50,
                },
            )
            assert city_search.status_code == 200
            assert city_search.json()["results"]
            assert all(
                district in row["branch_district"]
                for row in city_search.json()["results"]
            )
            orthographic_search = client.get(
                "/catalog/search",
                params={
                    "q": orthographic_term,
                    "city": "الزرقاء",
                    "district": orthographic_branch.district,
                    "latitude": orthographic_latitude,
                    "longitude": orthographic_longitude,
                    "radius_m": 100,
                    "limit": 50,
                },
            )
            assert orthographic_search.status_code == 200
            assert any(
                row["item_name"] == orthographic_item.source_label
                for row in orthographic_search.json()["results"]
            )
            outside_radius = client.get(
                "/catalog/search",
                params={
                    "q": first_item.source_label or "",
                    "latitude": latitude,
                    "longitude": longitude + 0.1,
                    "radius_m": 50000,
                    "limit": 50,
                },
            )
            assert outside_radius.status_code == 200
            outside_result = next(
                row
                for row in outside_radius.json()["results"]
                if row["branch_id"] == str(branch.id)
            )
            assert outside_result["delivery_available"] is False

            hours_response = client.get(f"/branches/{branch.id}/opening-hours")
            assert hours_response.status_code == 200
            assert len(hours_response.json()) == 7
            assert all(
                row["verification_status"] == "proposed"
                for row in hours_response.json()
            )

        branch_item = session.scalar(
            select(BranchItem)
            .join(Item, Item.id == BranchItem.item_id)
            .where(
                BranchItem.branch_id == branch.id,
                Item.name == first_item.source_label,
            )
        )
        assert branch_item is not None
        assert branch_item.price == first_item.price_amount
        assert branch_item.currency == first_item.currency
        assert _count(session, Store, "zarqa-test-v1:store:") == 22
        manual_price = branch_item.price + Decimal("0.001")
        branch_item.price = manual_price
        session.flush()
        preserved_manual_edit = import_zarqa_test_catalog(session, source)
        assert branch_item.price == manual_price
        assert preserved_manual_edit["branch_items_preserved"] == 1152
        replacement = import_zarqa_test_catalog(
            session, source, replace_test_data=True
        )
        assert branch_item.price == first_item.price_amount
        assert replacement["branches_created"] == 0
        assert _count(session, Branch, "zarqa-test-v1:branch:") == 22
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        if original_dependency is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = original_dependency
