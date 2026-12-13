from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.routes.catalog import (
    list_source_import_batches,
    list_source_import_items,
    list_source_import_menus,
    list_source_import_restaurants,
    search_public_catalog,
)
from app.models.catalog_sources import (
    SourceCatalogItem,
    SourceImportBatch,
    SourceMenu,
    SourceRestaurant,
)
from app.services.catalog_source_import import (
    parse_catalog_source,
    persist_catalog_source,
)

SOURCE_PATH = (
    Path(__file__).resolve().parents[2]
    / "DATA"
    / "قوائم_المطاعم_بدون_السعر_السابق_والموقع.md"
)


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _parsed_source():
    content = SOURCE_PATH.read_text(encoding="utf-8")
    return parse_catalog_source(
        SOURCE_PATH.relative_to(SOURCE_PATH.parents[1]).as_posix(), content
    )


def test_source_parser_preserves_all_records_and_provenance() -> None:
    source = _parsed_source()
    assert len(source.restaurants) == 22
    assert len(source.menus) == 22
    assert len(source.items) == 1152
    assert all(item.source_raw and item.source_record_sha256 for item in source.items)
    assert all(item.source_line <= item.source_end_line for item in source.items)
    assert sum(item.price_parse_status == "parsed" for item in source.items) == 1152
    assert sum(item.price_parse_status == "missing" for item in source.items) == 0
    assert len(source.unparsed_nonempty_lines) == 1
    assert source.source_content == SOURCE_PATH.read_text(encoding="utf-8")


def test_source_hour_proposals_are_marked_unconfirmed_and_include_overnight() -> None:
    source = _parsed_source()
    proposals = [
        restaurant
        for restaurant in source.restaurants
        if restaurant.hours_proposal is not None
    ]
    assert proposals
    assert all(len(restaurant.hours_proposal or ()) == 7 for restaurant in proposals)
    assert all(
        interval["confirmed"] is False
        for restaurant in proposals
        for interval in restaurant.hours_proposal or ()
    )
    assert any(
        interval["overnight"] is True
        for restaurant in proposals
        for interval in restaurant.hours_proposal or ()
    )
    assert all(
        "confirmed_hours_missing" in restaurant.review_flags
        and "branch_identity_missing" in restaurant.review_flags
        for restaurant in source.restaurants
    )


def test_source_import_is_idempotent_and_keeps_unpublished_records(
    db_session: Session,
) -> None:
    parsed = _parsed_source()
    source = parse_catalog_source(
        "tests/fixtures/source_import_test.md", parsed.source_content
    )
    db_session.add(
        SourceImportBatch(
            id=source.batch_id,
            source_id=source.source_id,
            source_path=source.source_path,
            source_sha256=source.source_sha256,
            source_content=source.source_content,
            parser_version="2",
            status="operator_review_state",
            restaurant_count=len(source.restaurants),
            menu_count=len(source.menus),
            item_count=len(source.items),
        )
    )
    db_session.flush()
    items_before = db_session.scalar(text("select count(*) from items"))
    first = persist_catalog_source(db_session, source)
    second = persist_catalog_source(db_session, source)

    assert first.inserted
    assert not second.inserted
    assert first.batch_id == second.batch_id == source.batch_id
    assert first.restaurant_count == 22
    assert first.menu_count == 22
    assert first.item_count == 1152
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SourceImportBatch)
            .where(SourceImportBatch.id == source.batch_id)
        )
        == 1
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SourceRestaurant)
            .where(SourceRestaurant.batch_id == source.batch_id)
        )
        == 22
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SourceMenu)
            .where(SourceMenu.batch_id == source.batch_id)
        )
        == 22
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SourceCatalogItem)
            .where(SourceCatalogItem.batch_id == source.batch_id)
        )
        == 1152
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SourceCatalogItem)
            .where(
                SourceCatalogItem.batch_id == source.batch_id,
                SourceCatalogItem.price_parse_status != "parsed",
            )
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SourceRestaurant)
            .where(
                SourceRestaurant.batch_id == source.batch_id,
                SourceRestaurant.review_status != "needs_review",
            )
        )
        == 0
    )

    stored_batch = db_session.get(SourceImportBatch, source.batch_id)
    assert stored_batch is not None
    assert stored_batch.status == "operator_review_state"
    assert stored_batch.source_content == source.source_content
    stored_item = db_session.scalar(
        select(SourceCatalogItem)
        .where(SourceCatalogItem.batch_id == source.batch_id)
        .order_by(SourceCatalogItem.source_line)
        .limit(1)
    )
    assert stored_item is not None
    assert stored_item.price_amount is not None
    assert stored_item.currency == "JOD"
    assert stored_item.review_status == "needs_review"
    assert stored_item.menu_id is not None
    stored_restaurant = db_session.scalar(
        select(SourceRestaurant)
        .where(SourceRestaurant.batch_id == source.batch_id)
        .order_by(SourceRestaurant.source_line)
        .limit(1)
    )
    assert stored_restaurant is not None
    assert "coordinates_missing" in stored_restaurant.review_flags

    batches = list_source_import_batches(object(), db_session)
    restaurants = list_source_import_restaurants(
        source.batch_id, object(), db_session, offset=0, limit=100
    )
    source_items = list_source_import_items(
        source.batch_id,
        object(),
        db_session,
        restaurant_id=restaurants[0].id,
        offset=0,
        limit=50,
    )
    source_menus = list_source_import_menus(
        source.batch_id,
        object(),
        db_session,
        restaurant_id=restaurants[0].id,
        offset=0,
        limit=100,
    )
    assert any(batch.id == source.batch_id for batch in batches)
    assert len(restaurants) == 22
    assert restaurants[0].review_flags
    assert source_items
    assert source_items[0].source_line > 0
    assert len(source_menus) == 1
    assert source_menus[0].source_line > 0

    search_result = search_public_catalog(
        q=source_items[0].source_label or "unmatched-source-item",
        session=db_session,
        latitude=None,
        longitude=None,
        radius_m=10000,
        limit=20,
    )
    # The disposable test catalog is seeded from the same source file, so a
    # label search legitimately matches already-published rows. What must hold
    # is that the staged import itself never publishes a catalog item.
    staged_published = db_session.scalar(
        text(
            "select count(*) from items i "
            "join source_catalog_items s on s.id = i.source_item_id "
            "where s.batch_id = :batch_id"
        ),
        {"batch_id": source.batch_id},
    )
    assert staged_published == 0
    assert db_session.scalar(text("select count(*) from items")) == items_before


def test_source_import_migration_is_additive_and_data_preserving() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "d20261111_source_staging.py"
    )
    source = migration_path.read_text(encoding="utf-8")
    assert 'down_revision = "d20261111catalog"' in source
    assert "Refusing to drop non-empty" in source
    assert "Refusing to remove opening-hours verification metadata" in source
    assert "DROP EXTENSION" not in source.upper()
