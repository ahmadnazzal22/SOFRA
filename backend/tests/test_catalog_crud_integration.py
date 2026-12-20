"""PostgreSQL-backed catalog CRUD, price, opening-hours, and scope checks."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, time, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.catalog import (
    create_branch,
    create_brand,
    create_category,
    create_item,
    create_menu,
    create_opening_hour,
    get_managed_menu_catalog,
    get_public_branch_menu,
    review_branch,
    review_brand,
    search_public_catalog,
    set_branch_item_price,
    update_category,
    update_item,
    update_menu,
    update_opening_hour,
)
from app.models.identity import Role, User
from app.schemas.catalog import (
    BranchCreateRequest,
    BranchItemUpdateRequest,
    BranchReviewRequest,
    BrandCreateRequest,
    BrandReviewRequest,
    CategoryCreateRequest,
    CategoryUpdateRequest,
    ItemCreateRequest,
    ItemUpdateRequest,
    MenuCreateRequest,
    MenuUpdateRequest,
    OpeningHourCreateRequest,
    OpeningHourUpdateRequest,
)
from app.services.password import hash_password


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


def _user(session: Session, role_key: str) -> User:
    role = session.scalar(select(Role).where(Role.key == role_key))
    if role is None:
        role = Role(key=role_key, name=role_key.title())
        session.add(role)
        session.flush()
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _brand_and_branch(session: Session, admin: User, suffix: str):
    brand = create_brand(
        BrandCreateRequest(name=f"Integration Brand {suffix}"), admin, session
    )
    branch = create_branch(
        brand.id,
        BranchCreateRequest(
            name=f"Integration Branch {suffix}",
            timezone_name="Asia/Amman",
            address="Test-only address",
            latitude=31.9539,
            longitude=35.9106,
        ),
        admin,
        session,
    )
    return brand, branch


def test_catalog_crud_price_availability_postgis_and_opening_hours(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    suffix = uuid.uuid4().hex[:8]
    brand, branch = _brand_and_branch(db_session, admin, suffix)

    hour = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=0, opens_at=time(9), closes_at=time(17)),
        admin,
        db_session,
    )
    assert hour.is_active
    assert hour.verification_status == "proposed"
    brand = review_brand(
        brand.id, BrandReviewRequest(review_status="approved"), admin, db_session
    )
    assert brand.is_active
    with pytest.raises(HTTPException) as unconfirmed_hours:
        review_branch(
            branch.id,
            BranchReviewRequest(review_status="approved"),
            admin,
            db_session,
        )
    assert unconfirmed_hours.value.status_code == 409
    hour = update_opening_hour(
        branch.id,
        hour.id,
        OpeningHourUpdateRequest(verification_status="confirmed"),
        admin,
        db_session,
    )
    assert hour.verification_status == "confirmed"
    reviewed_branch = review_branch(
        branch.id,
        BranchReviewRequest(review_status="approved"),
        admin,
        db_session,
    )
    assert reviewed_branch.is_active
    assert reviewed_branch.latitude == pytest.approx(31.9539)
    assert reviewed_branch.longitude == pytest.approx(35.9106)
    updated_hour = update_opening_hour(
        branch.id,
        hour.id,
        OpeningHourUpdateRequest(is_active=False),
        admin,
        db_session,
    )
    assert not updated_hour.is_active


def test_branch_approval_requires_approved_parent_brand(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    suffix = uuid.uuid4().hex[:8]
    brand, branch = _brand_and_branch(db_session, admin, suffix)
    hour = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=0, opens_at=time(9), closes_at=time(17)),
        admin,
        db_session,
    )
    update_opening_hour(
        branch.id,
        hour.id,
        OpeningHourUpdateRequest(verification_status="confirmed"),
        admin,
        db_session,
    )

    with pytest.raises(HTTPException) as unapproved_brand:
        review_branch(
            branch.id,
            BranchReviewRequest(review_status="approved"),
            admin,
            db_session,
        )
    assert unapproved_brand.value.status_code == 409
    assert "parent brand" in str(unapproved_brand.value.detail)

    review_brand(
        brand.id, BrandReviewRequest(review_status="approved"), admin, db_session
    )
    approved = review_branch(
        branch.id,
        BranchReviewRequest(review_status="approved"),
        admin,
        db_session,
    )
    assert approved.review_status == "approved"

    menu = create_menu(
        branch.id, MenuCreateRequest(name=f"Menu {suffix}"), admin, db_session
    )
    menu = update_menu(
        branch.id,
        menu.id,
        MenuUpdateRequest(name=f"Updated Menu {suffix}"),
        admin,
        db_session,
    )
    category = create_category(
        branch.id,
        menu.id,
        CategoryCreateRequest(name=f"Category {suffix}"),
        admin,
        db_session,
    )
    category = update_category(
        branch.id,
        category.id,
        CategoryUpdateRequest(name=f"Updated Category {suffix}"),
        admin,
        db_session,
    )
    item = create_item(
        branch.id,
        category.id,
        ItemCreateRequest(name=f"Unique Coffee Item {suffix}"),
        admin,
        db_session,
    )
    item = update_item(
        branch.id,
        item.id,
        ItemUpdateRequest(description="Current catalog description"),
        admin,
        db_session,
    )
    assert item.description == "Current catalog description"

    initial_price = set_branch_item_price(
        branch.id,
        item.id,
        BranchItemUpdateRequest(price=Decimal("3.500"), is_available=True),
        admin,
        db_session,
    )
    assert initial_price.price == Decimal("3.500")
    assert initial_price.is_available

    search = search_public_catalog(item.name, db_session, None, None, 10000, 20)
    # Public search is token/trigram based over the seeded catalog, so other
    # rows may match the same tokens; the new item itself must be found, and
    # the result page must not repeat a row.
    result_ids = [row.item_id for row in search.results]
    assert item.id in result_ids
    assert len(result_ids) == len(set(result_ids))

    nearby = search_public_catalog(None, db_session, 31.95391, 35.91061, 1000, 20)
    nearby_item = next(row for row in nearby.results if row.item_id == item.id)
    assert nearby.query == ""
    assert nearby_item.is_available
    assert nearby_item.distance_m is not None
    assert nearby_item.distance_m < 2
    with pytest.raises(HTTPException) as missing_nearby_location:
        search_public_catalog(None, db_session, None, None, 10000, 20)
    assert missing_nearby_location.value.status_code == 422

    updated_price = set_branch_item_price(
        branch.id,
        item.id,
        BranchItemUpdateRequest(price=Decimal("4.250"), is_available=False),
        admin,
        db_session,
    )
    assert updated_price.price == Decimal("4.250")
    assert not updated_price.is_available

    catalog = get_managed_menu_catalog(branch.id, menu.id, admin, db_session)
    managed_item = catalog.categories[0].items[0]
    assert managed_item.branch_item is not None
    assert managed_item.branch_item.price == Decimal("4.250")
    assert not managed_item.branch_item.is_available
    public_menu = get_public_branch_menu(branch.id, db_session)
    assert public_menu[0].categories[0].items[0].price == Decimal("4.250")
    assert not public_menu[0].categories[0].items[0].is_available


def test_catalog_mutations_reject_non_members_and_cross_branch_items(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    customer = _user(db_session, "customer")
    suffix = uuid.uuid4().hex[:8]
    _, branch_a = _brand_and_branch(db_session, admin, f"{suffix}A")
    _, branch_b = _brand_and_branch(db_session, admin, f"{suffix}B")
    menu_a = create_menu(
        branch_a.id, MenuCreateRequest(name=f"Menu {suffix}"), admin, db_session
    )

    with pytest.raises(HTTPException) as denied:
        create_menu(
            branch_a.id,
            MenuCreateRequest(name=f"Unauthorized {suffix}"),
            customer,
            db_session,
        )
    assert denied.value.status_code == 403

    with pytest.raises(HTTPException) as wrong_branch:
        create_category(
            branch_b.id,
            menu_a.id,
            CategoryCreateRequest(name=f"Wrong Branch {suffix}"),
            admin,
            db_session,
        )
    assert wrong_branch.value.status_code == 404

    category_a = create_category(
        branch_a.id,
        menu_a.id,
        CategoryCreateRequest(name=f"Category {suffix}"),
        admin,
        db_session,
    )
    item_a = create_item(
        branch_a.id,
        category_a.id,
        ItemCreateRequest(name=f"Item {suffix}"),
        admin,
        db_session,
    )
    with pytest.raises(HTTPException) as wrong_branch_price:
        set_branch_item_price(
            branch_b.id,
            item_a.id,
            BranchItemUpdateRequest(price=Decimal("1.000"), is_available=True),
            admin,
            db_session,
        )
    assert wrong_branch_price.value.status_code == 404
