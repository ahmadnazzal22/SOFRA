from sqlalchemy.orm import configure_mappers

from app.db.base import Base
from app.models.catalog import (
    Branch,
    BranchItem,
    BranchOpeningHour,
    Brand,
    Category,
    Item,
    Menu,
)
from app.models.stores import Store


def test_catalog_models_register_all_phase_d_tables() -> None:
    expected_tables = {
        "brands",
        "branches",
        "branch_opening_hours",
        "menus",
        "categories",
        "items",
        "branch_items",
    }
    assert expected_tables <= set(Base.metadata.tables)


def test_branch_location_is_a_postgis_point() -> None:
    location = Branch.__table__.c.location.type
    assert location.geometry_type == "POINT"
    assert location.srid == 4326
    assert "ix_branches_location_gist" in {
        index.name for index in Branch.__table__.indexes
    }


def test_item_price_and_branch_access_scope_are_explicit() -> None:
    assert BranchItem.__table__.c.price.type.precision == 10
    assert BranchItem.__table__.c.price.type.scale == 3
    assert BranchItem.__table__.c.is_available.nullable is False
    assert Store.__table__.c.is_active.nullable is False
    assert Branch.__table__.c.is_test_data.nullable is False
    assert Branch.__table__.c.test_data_retired.nullable is False
    assert Branch.__table__.c.delivery_fee.nullable is True
    assert Branch.__table__.c.city.nullable is True
    assert all(
        foreign_key.ondelete == "RESTRICT"
        for table in (
            Branch.__table__,
            BranchItem.__table__,
            BranchOpeningHour.__table__,
            Category.__table__,
            Item.__table__,
            Menu.__table__,
        )
        for foreign_key in table.foreign_keys
    )


def test_models_are_imported_and_declared() -> None:
    configure_mappers()
    assert all(
        model.__tablename__ in Base.metadata.tables
        for model in (
            Brand,
            Branch,
            BranchOpeningHour,
            Menu,
            Category,
            Item,
            BranchItem,
        )
    )
