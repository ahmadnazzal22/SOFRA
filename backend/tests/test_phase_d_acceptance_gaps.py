"""Phase D final acceptance gaps.

Focus areas:

* item availability (`is_available`) is independent from branch orderability
  (`is_orderable`) in search, public menu, branch status and order validation;
* opening-hours priority, boundaries, overnight intervals and timezones;
* brand membership isolation, shared stores, transfers and deactivation;
* migration/downgrade protections and deterministic response ordering.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

import app.api.routes.catalog as catalog_routes
from app.api.routes.catalog import (
    create_branch,
    create_brand,
    create_brand_membership,
    create_category,
    create_item,
    create_menu,
    create_opening_hour,
    create_opening_hour_exception,
    create_store_branch,
    get_public_branch_menu,
    get_public_branch_status,
    list_brand_memberships,
    review_branch,
    review_brand,
    search_public_catalog,
    set_branch_item_price,
    transfer_branch_brand,
    update_branch_closure,
    update_opening_hour,
)
from app.models.authentication import AuthAuditLog
from app.models.catalog import (
    Branch,
    BranchItem,
    Brand,
    BrandMembershipBranch,
    Category,
    Item,
    Menu,
)
from app.models.identity import Role, User
from app.models.stores import Store
from app.schemas.catalog import (
    BranchBrandUpdateRequest,
    BranchClosureUpdateRequest,
    BranchCreateRequest,
    BranchItemUpdateRequest,
    BranchReviewRequest,
    BrandCreateRequest,
    BrandMembershipCreateRequest,
    BrandReviewRequest,
    CategoryCreateRequest,
    ItemCreateRequest,
    MenuCreateRequest,
    OpeningHourCreateRequest,
    OpeningHourExceptionCreateRequest,
    OpeningHourUpdateRequest,
    StoreBranchCreateRequest,
)
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.services.branch_hours import (
    branch_accepts_orders,
    evaluate_branch_open_state,
)
from app.services.orders import _test_branch_query, quote_order
from app.services.password import hash_password

UTC = timezone.utc
AMMAN = ZoneInfo("Asia/Amman")
FULL_DAY_END = time(23, 59, 59, 999999)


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
        phone_verified_at=datetime.now(UTC),
    )
    session.add(user)
    session.flush()
    return user


def _brand(session: Session, admin: User, *, approved: bool = True):
    brand = create_brand(
        BrandCreateRequest(name=f"Gap brand {uuid.uuid4().hex[:6]}"), admin, session
    )
    if approved:
        brand = review_brand(
            brand.id, BrandReviewRequest(review_status="approved"), admin, session
        )
    return brand


def _branch(session: Session, admin: User, brand, *, tz: str = "Asia/Amman"):
    return create_branch(
        brand.id,
        BranchCreateRequest(
            name=f"Gap branch {uuid.uuid4().hex[:6]}",
            timezone_name=tz,
            latitude=31.9539,
            longitude=35.9106,
        ),
        admin,
        session,
    )


def _approve_branch(session: Session, admin: User, branch, brand) -> None:
    # A full-week confirmed interval makes the branch public; individual tests
    # override the current day with exceptions for deterministic open/closed.
    for day in range(7):
        hour = create_opening_hour(
            branch.id,
            OpeningHourCreateRequest(
                day_of_week=day, opens_at=time(0), closes_at=FULL_DAY_END
            ),
            admin,
            session,
        )
        update_opening_hour(
            branch.id,
            hour.id,
            OpeningHourUpdateRequest(verification_status="confirmed"),
            admin,
            session,
        )
    review_brand(brand.id, BrandReviewRequest(review_status="approved"), admin, session)
    review_branch(
        branch.id, BranchReviewRequest(review_status="approved"), admin, session
    )


def _today_amman() -> date:
    return datetime.now(UTC).astimezone(AMMAN).date()


def _open_today(session: Session, admin: User, branch) -> None:
    create_opening_hour_exception(
        branch.id,
        OpeningHourExceptionCreateRequest(
            exception_date=_today_amman(),
            is_closed=False,
            opens_at=time(0),
            closes_at=FULL_DAY_END,
        ),
        admin,
        session,
    )


def _catalog_item(session: Session, admin: User, branch, *, available: bool = True):
    menu = create_menu(
        branch.id,
        MenuCreateRequest(name=f"Menu {uuid.uuid4().hex[:6]}"),
        admin,
        session,
    )
    category = create_category(
        branch.id,
        menu.id,
        CategoryCreateRequest(name=f"Category {uuid.uuid4().hex[:6]}"),
        admin,
        session,
    )
    item = create_item(
        branch.id,
        category.id,
        ItemCreateRequest(name=f"Item {uuid.uuid4().hex[:6]}"),
        admin,
        session,
    )
    set_branch_item_price(
        branch.id,
        item.id,
        BranchItemUpdateRequest(price=Decimal("2.500"), is_available=available),
        admin,
        session,
    )
    return item


def _confirm_hour(
    session: Session, admin: User, branch, *, day: int, opens: time, closes: time
):
    hour = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=day, opens_at=opens, closes_at=closes),
        admin,
        session,
    )
    return update_opening_hour(
        branch.id,
        hour.id,
        OpeningHourUpdateRequest(verification_status="confirmed"),
        admin,
        session,
    )


# ---------------------------------------------------------------------------
# Orderability vs availability
# ---------------------------------------------------------------------------


def test_open_branch_available_item_is_orderable_everywhere(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _approve_branch(db_session, admin, branch, brand)
    _open_today(db_session, admin, branch)
    item = _catalog_item(db_session, admin, branch)

    status = get_public_branch_status(branch.id, db_session)
    assert status.is_open is True
    assert status.accepts_orders is True
    menu_item = get_public_branch_menu(branch.id, db_session)[0].categories[0].items[0]
    assert menu_item.is_available is True
    assert menu_item.is_orderable is True
    search_row = next(
        row
        for row in search_public_catalog(
            item.name, db_session, None, None, 10000, 20
        ).results
        if row.item_id == item.id
    )
    assert search_row.is_available is True
    assert search_row.is_orderable is True


def test_open_branch_unavailable_item_is_not_orderable(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _approve_branch(db_session, admin, branch, brand)
    _open_today(db_session, admin, branch)
    item = _catalog_item(db_session, admin, branch, available=False)

    status = get_public_branch_status(branch.id, db_session)
    assert status.accepts_orders is True
    menu_item = get_public_branch_menu(branch.id, db_session)[0].categories[0].items[0]
    assert menu_item.is_available is False
    assert menu_item.is_orderable is False
    search_row = next(
        row
        for row in search_public_catalog(
            item.name, db_session, None, None, 10000, 20
        ).results
        if row.item_id == item.id
    )
    assert search_row.is_available is False
    assert search_row.is_orderable is False


def test_closed_branch_keeps_item_availability_but_blocks_orderability(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _approve_branch(db_session, admin, branch, brand)
    item = _catalog_item(db_session, admin, branch)
    # Close the current local date with an exception.
    create_opening_hour_exception(
        branch.id,
        OpeningHourExceptionCreateRequest(
            exception_date=_today_amman(), is_closed=True, reason="Holiday"
        ),
        admin,
        db_session,
    )

    status = get_public_branch_status(branch.id, db_session)
    assert status.is_open is False
    assert status.accepts_orders is False
    menu_item = get_public_branch_menu(branch.id, db_session)[0].categories[0].items[0]
    assert menu_item.is_available is True
    assert menu_item.is_orderable is False
    search_row = next(
        row
        for row in search_public_catalog(
            item.name, db_session, None, None, 10000, 20
        ).results
        if row.item_id == item.id
    )
    assert search_row.is_available is True
    assert search_row.is_orderable is False


def test_temporary_closure_blocks_orders_without_touching_availability(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _approve_branch(db_session, admin, branch, brand)
    _open_today(db_session, admin, branch)
    _catalog_item(db_session, admin, branch)

    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) + timedelta(hours=1), reason="Power cut"
        ),
        admin,
        db_session,
    )
    assert get_public_branch_status(branch.id, db_session).accepts_orders is False
    menu_item = get_public_branch_menu(branch.id, db_session)[0].categories[0].items[0]
    assert menu_item.is_available is True
    assert menu_item.is_orderable is False
    assert get_public_branch_menu(branch.id, db_session)[0].branch_is_open is False

    # An expired closure no longer blocks anything.
    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) - timedelta(minutes=1)
        ),
        admin,
        db_session,
    )
    assert get_public_branch_status(branch.id, db_session).accepts_orders is True


def test_public_surfaces_share_one_orderability_definition(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _approve_branch(db_session, admin, branch, brand)
    _open_today(db_session, admin, branch)
    item = _catalog_item(db_session, admin, branch)

    def assert_surfaces_agree() -> None:
        status = get_public_branch_status(branch.id, db_session)
        menus = get_public_branch_menu(branch.id, db_session)
        menu_items = [
            menu_item
            for menu in menus
            for category in menu.categories
            for menu_item in category.items
        ]
        assert all(menu.branch_is_open is status.is_open for menu in menus)
        assert menu_items
        for menu_item in menu_items:
            assert menu_item.is_orderable is (
                menu_item.is_available and status.accepts_orders
            )
        rows = [
            row
            for row in search_public_catalog(
                item.name, db_session, None, None, 10000, 20
            ).results
            if row.branch_id == branch.id
        ]
        assert rows
        for row in rows:
            assert row.is_orderable is (row.is_available and status.accepts_orders)
            assert row.is_orderable is menu_items[0].is_orderable
            assert row.is_available is menu_items[0].is_available

    assert_surfaces_agree()
    assert get_public_branch_status(branch.id, db_session).accepts_orders is True
    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) + timedelta(hours=1), reason="Consistency"
        ),
        admin,
        db_session,
    )
    assert_surfaces_agree()
    status = get_public_branch_status(branch.id, db_session)
    assert status.is_open is False
    assert status.accepts_orders is False
    menu_item = get_public_branch_menu(branch.id, db_session)[0].categories[0].items[0]
    assert menu_item.is_available is True
    update_branch_closure(
        branch.id, BranchClosureUpdateRequest(closed_until=None), admin, db_session
    )
    assert_surfaces_agree()


def test_branch_without_schedule_is_not_orderable(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _catalog_item(db_session, admin, branch)

    # A draft branch is not public, so use the service for the schedule rule.
    state = evaluate_branch_open_state(db_session, branch)
    assert state.source == "no_schedule"
    assert state.is_open is False
    assert branch_accepts_orders(branch, state) is False
    with pytest.raises(HTTPException) as not_public:
        get_public_branch_status(branch.id, db_session)
    assert not_public.value.status_code == 404


# ---------------------------------------------------------------------------
# Opening-hours correctness
# ---------------------------------------------------------------------------


def test_opening_and_closing_boundaries_are_exact(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _confirm_hour(db_session, admin, branch, day=1, opens=time(9), closes=time(17))
    # 2026-11-24 is Tuesday; Asia/Amman is UTC+3.
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 5, 59, 59, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 14, 0, tzinfo=UTC)
    ).is_open
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 13, 59, 59, tzinfo=UTC)
    ).is_open


def test_overnight_interval_boundaries(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _confirm_hour(db_session, admin, branch, day=1, opens=time(22), closes=time(2))
    # Tuesday 22:00 -> Wednesday 02:00 local.
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 19, 0, tzinfo=UTC)
    ).is_open
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 22, 59, 59, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 23, 0, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 18, 59, 59, tzinfo=UTC)
    ).is_open


def test_timezone_is_applied_per_branch(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    utc_branch = _branch(db_session, admin, brand, tz="UTC")
    amman_branch = _branch(db_session, admin, brand, tz="Asia/Amman")
    _confirm_hour(db_session, admin, utc_branch, day=1, opens=time(9), closes=time(10))
    _confirm_hour(
        db_session, admin, amman_branch, day=1, opens=time(12), closes=time(12, 30)
    )
    # 09:00 UTC is 09:00 in UTC and 12:00 in Amman.
    instant = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
    assert evaluate_branch_open_state(db_session, utc_branch, at=instant).is_open
    assert evaluate_branch_open_state(db_session, amman_branch, at=instant).is_open
    # 09:45 UTC is inside the UTC branch interval but past the Amman one.
    boundary = datetime(2026, 11, 24, 9, 45, tzinfo=UTC)
    assert evaluate_branch_open_state(db_session, utc_branch, at=boundary).is_open
    assert not evaluate_branch_open_state(db_session, amman_branch, at=boundary).is_open


def test_priority_temporary_closure_over_exception_and_weekly(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _confirm_hour(
        db_session,
        admin,
        branch,
        day=_today_amman().weekday(),
        opens=time(0),
        closes=FULL_DAY_END,
    )
    _open_today(db_session, admin, branch)
    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) + timedelta(hours=1), reason="Maintenance"
        ),
        admin,
        db_session,
    )
    branch_row = db_session.get(Branch, branch.id)
    assert branch_row is not None
    state = evaluate_branch_open_state(db_session, branch_row)
    assert state.source == "temporary_closure"
    assert state.is_open is False
    assert branch_accepts_orders(branch, state) is False

    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(closed_until=None),
        admin,
        db_session,
    )
    state = evaluate_branch_open_state(db_session, branch_row)
    assert state.source == "exception"
    assert state.is_open is True


def test_exception_overrides_weekly_and_dates_are_independent(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _confirm_hour(db_session, admin, branch, day=1, opens=time(9), closes=time(17))
    closed = create_opening_hour_exception(
        branch.id,
        OpeningHourExceptionCreateRequest(
            exception_date=date(2026, 11, 24), reason="Holiday"
        ),
        admin,
        db_session,
    )
    assert closed.is_closed is True
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
    ).is_open
    # Next Tuesday keeps the weekly interval.
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    ).is_open
    # Duplicate date is rejected, not silently merged.
    with pytest.raises(HTTPException) as duplicate:
        with db_session.begin_nested():
            create_opening_hour_exception(
                branch.id,
                OpeningHourExceptionCreateRequest(
                    exception_date=date(2026, 11, 24),
                    is_closed=False,
                    opens_at=time(10),
                    closes_at=time(11),
                ),
                admin,
                db_session,
            )
    assert duplicate.value.status_code == 409


# ---------------------------------------------------------------------------
# Brand membership isolation, transfer and deactivation
# ---------------------------------------------------------------------------


def test_brand_membership_unrestricted_and_scoped(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    first = _branch(db_session, admin, brand)
    second = _branch(db_session, admin, brand)
    third = _branch(db_session, admin, brand)
    owner = _user(db_session, "customer")

    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=owner.id, role_key="owner"),
        admin,
        db_session,
    )
    for branch in (first, second, third):
        create_menu(
            branch.id,
            MenuCreateRequest(name=f"Owner menu {uuid.uuid4().hex[:6]}"),
            owner,
            db_session,
        )

    manager = _user(db_session, "customer")
    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(
            user_id=manager.id, role_key="manager", branch_ids=[second.id]
        ),
        admin,
        db_session,
    )
    create_menu(
        second.id, MenuCreateRequest(name="Scoped manager"), manager, db_session
    )
    for branch in (first, third):
        with pytest.raises(HTTPException) as denied:
            create_menu(
                branch.id, MenuCreateRequest(name="Out of scope"), manager, db_session
            )
        assert denied.value.status_code == 403


def test_foreign_brand_branch_is_denied(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand_a = _brand(db_session, admin)
    brand_b = _brand(db_session, admin)
    branch_a = _branch(db_session, admin, brand_a)
    branch_b = _branch(db_session, admin, brand_b)
    owner_a = _user(db_session, "customer")
    create_brand_membership(
        brand_a.id,
        BrandMembershipCreateRequest(user_id=owner_a.id, role_key="owner"),
        admin,
        db_session,
    )
    with pytest.raises(HTTPException) as denied:
        create_menu(branch_b.id, MenuCreateRequest(name="Foreign"), owner_a, db_session)
    assert denied.value.status_code == 403
    create_menu(branch_a.id, MenuCreateRequest(name="Own"), owner_a, db_session)


def test_shared_store_does_not_leak_brand_scope(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand_a = _brand(db_session, admin)
    brand_b = _brand(db_session, admin)
    branch_a = _branch(db_session, admin, brand_a)
    # Add a second brand's branch to the *same* store.
    branch_b = create_store_branch(
        branch_a.store_id,
        StoreBranchCreateRequest(
            brand_id=brand_b.id,
            name=f"Shared store branch {uuid.uuid4().hex[:6]}",
            timezone_name="Asia/Amman",
            latitude=31.9539,
            longitude=35.9106,
        ),
        admin,
        db_session,
    )
    owner_a = _user(db_session, "customer")
    create_brand_membership(
        brand_a.id,
        BrandMembershipCreateRequest(user_id=owner_a.id, role_key="owner"),
        admin,
        db_session,
    )
    create_menu(branch_a.id, MenuCreateRequest(name="A"), owner_a, db_session)
    with pytest.raises(HTTPException) as denied:
        create_menu(branch_b.id, MenuCreateRequest(name="B"), owner_a, db_session)
    assert denied.value.status_code == 403


def test_transfer_is_atomic_when_a_later_step_fails(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = _user(db_session, "admin")
    brand_a = _brand(db_session, admin)
    brand_b = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand_a)
    scoped_owner = _user(db_session, "customer")
    other_owner = _user(db_session, "customer")
    create_brand_membership(
        brand_a.id,
        BrandMembershipCreateRequest(
            user_id=scoped_owner.id, role_key="manager", branch_ids=[branch.id]
        ),
        admin,
        db_session,
    )
    create_brand_membership(
        brand_b.id,
        BrandMembershipCreateRequest(user_id=other_owner.id, role_key="owner"),
        admin,
        db_session,
    )
    create_menu(
        branch.id, MenuCreateRequest(name="Before failure"), scoped_owner, db_session
    )

    savepoint = db_session.begin_nested()

    def fail_response(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("response build failed after flush")

    monkeypatch.setattr(catalog_routes, "_branch_response", fail_response)
    with pytest.raises(RuntimeError, match="response build failed"):
        catalog_routes.transfer_branch_brand(
            branch.id, BranchBrandUpdateRequest(brand_id=brand_b.id), admin, db_session
        )
    savepoint.rollback()
    monkeypatch.undo()
    db_session.expire_all()

    branch_row = db_session.get(Branch, branch.id)
    assert branch_row is not None
    assert branch_row.brand_id == brand_a.id
    assert (
        db_session.scalar(
            select(BrandMembershipBranch.branch_id).where(
                BrandMembershipBranch.branch_id == branch.id,
                BrandMembershipBranch.brand_id == brand_a.id,
            )
        )
        is not None
    )
    # Old scoped access survives the rollback; new-brand access never began.
    create_menu(
        branch.id, MenuCreateRequest(name="After failure"), scoped_owner, db_session
    )
    with pytest.raises(HTTPException) as denied:
        create_menu(
            branch.id,
            MenuCreateRequest(name="After failure B"),
            other_owner,
            db_session,
        )
    assert denied.value.status_code == 403


def test_branch_transfer_moves_authorization(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand_a = _brand(db_session, admin)
    brand_b = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand_a)
    owner_a = _user(db_session, "customer")
    owner_b = _user(db_session, "customer")
    create_brand_membership(
        brand_a.id,
        BrandMembershipCreateRequest(user_id=owner_a.id, role_key="owner"),
        admin,
        db_session,
    )
    create_brand_membership(
        brand_b.id,
        BrandMembershipCreateRequest(user_id=owner_b.id, role_key="owner"),
        admin,
        db_session,
    )
    create_menu(
        branch.id, MenuCreateRequest(name="Before transfer"), owner_a, db_session
    )
    with pytest.raises(HTTPException) as denied:
        create_menu(branch.id, MenuCreateRequest(name="Before"), owner_b, db_session)
    assert denied.value.status_code == 403

    transfer_branch_brand(
        branch.id, BranchBrandUpdateRequest(brand_id=brand_b.id), admin, db_session
    )
    assert (
        db_session.scalar(
            select(BrandMembershipBranch.branch_id).where(
                BrandMembershipBranch.branch_id == branch.id,
                BrandMembershipBranch.brand_id == brand_a.id,
            )
        )
        is None
    )
    with pytest.raises(HTTPException) as old_brand_denied:
        create_menu(branch.id, MenuCreateRequest(name="After old"), owner_a, db_session)
    assert old_brand_denied.value.status_code == 403
    create_menu(branch.id, MenuCreateRequest(name="After new"), owner_b, db_session)
    audit = db_session.scalar(
        select(AuthAuditLog)
        .where(AuthAuditLog.event_type == "admin.catalog.branch_brand_changed")
        .order_by(AuthAuditLog.created_at.desc())
        .limit(1)
    )
    assert audit is not None
    assert audit.details["branch_id"] == str(branch.id)
    assert audit.details["previous_brand_id"] == str(brand_a.id)
    assert audit.details["new_brand_id"] == str(brand_b.id)


def test_deactivated_brand_or_store_revokes_brand_scope(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    owner = _user(db_session, "customer")
    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=owner.id, role_key="owner"),
        admin,
        db_session,
    )
    create_menu(
        branch.id, MenuCreateRequest(name="Before deactivation"), owner, db_session
    )

    review_brand(
        brand.id, BrandReviewRequest(review_status="rejected"), admin, db_session
    )
    with pytest.raises(HTTPException) as brand_denied:
        create_menu(
            branch.id, MenuCreateRequest(name="Rejected brand"), owner, db_session
        )
    assert brand_denied.value.status_code == 403

    review_brand(
        brand.id, BrandReviewRequest(review_status="approved"), admin, db_session
    )
    create_menu(branch.id, MenuCreateRequest(name="Re-approved"), owner, db_session)

    store = db_session.get(Store, branch.store_id)
    assert store is not None
    store.is_active = False
    db_session.flush()
    with pytest.raises(HTTPException) as store_denied:
        create_menu(
            branch.id, MenuCreateRequest(name="Inactive store"), owner, db_session
        )
    assert store_denied.value.status_code == 403


def test_unapproved_brand_membership_does_not_authorize(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin, approved=False)
    branch = _branch(db_session, admin, brand)
    owner = _user(db_session, "customer")
    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=owner.id, role_key="owner"),
        admin,
        db_session,
    )
    with pytest.raises(HTTPException) as denied:
        create_menu(branch.id, MenuCreateRequest(name="Draft brand"), owner, db_session)
    assert denied.value.status_code == 403


def test_brand_deletion_is_blocked_by_references(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    _branch(db_session, admin, brand)
    row = db_session.get(Brand, brand.id)
    assert row is not None
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.delete(row)
            db_session.flush()


def test_membership_branch_ids_are_deterministically_ordered(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branches = [_branch(db_session, admin, brand) for _ in range(3)]
    owner = _user(db_session, "customer")
    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(
            user_id=owner.id,
            role_key="manager",
            branch_ids=[branch.id for branch in branches],
        ),
        admin,
        db_session,
    )
    ids = list_brand_memberships(brand.id, admin, db_session)[0].branch_ids
    assert ids == sorted(ids)
    assert set(ids) == {branch.id for branch in branches}


# ---------------------------------------------------------------------------
# Order validation consistency
# ---------------------------------------------------------------------------


def _order_fixture(session: Session):
    row = session.execute(
        select(
            Branch,
            BranchItem,
            Item,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
        )
        .join(BranchItem, BranchItem.branch_id == Branch.id)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            Branch.is_test_data.is_(True),
            Branch.test_data_retired.is_(False),
            Branch.test_service_status == "open",
            Branch.delivery_policy_source == "test_fixture",
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == Branch.id,
        )
        .order_by(Branch.id, Item.id)
        .limit(1)
    ).one_or_none()
    assert row is not None
    return row


def test_order_quote_is_blocked_while_branch_is_closed(db_session: Session) -> None:
    branch, _branch_item, item, latitude, longitude = _order_fixture(db_session)
    admin = _user(db_session, "admin")
    customer = _user(db_session, "customer")
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="Acceptance test address",
        latitude=float(latitude) + 0.0001,
        longitude=float(longitude) + 0.0001,
    )
    assert db_session.scalar(text("SELECT current_database()")) == "sofra_test"
    quote = quote_order(db_session, customer, payload)
    assert quote.branch_id == branch.id

    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) + timedelta(hours=1), reason="Closure test"
        ),
        admin,
        db_session,
    )
    with pytest.raises(HTTPException) as closed:
        quote_order(db_session, customer, payload)
    assert closed.value.status_code == 409

    update_branch_closure(
        branch.id, BranchClosureUpdateRequest(closed_until=None), admin, db_session
    )
    assert quote_order(db_session, customer, payload).branch_id == branch.id


def test_order_eligibility_is_not_environment_gated(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch, _branch_item, item, latitude, longitude = _order_fixture(db_session)
    admin = _user(db_session, "admin")
    customer = _user(db_session, "customer")
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="Environment independence address",
        latitude=float(latitude) + 0.0001,
        longitude=float(longitude) + 0.0001,
    )
    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) + timedelta(hours=1), reason="Env test"
        ),
        admin,
        db_session,
    )
    # The service-level eligibility gate does not consult the process environment.
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    with pytest.raises(HTTPException) as closed:
        quote_order(db_session, customer, payload)
    assert closed.value.status_code == 409
    update_branch_closure(
        branch.id, BranchClosureUpdateRequest(closed_until=None), admin, db_session
    )
    assert quote_order(db_session, customer, payload).branch_id == branch.id


def test_order_validation_locks_the_branch_row_against_closure(
    db_session: Session, test_engine
) -> None:
    branch_id = db_session.scalar(
        select(Branch.id)
        .where(Branch.is_test_data.is_(True))
        .order_by(Branch.id)
        .limit(1)
    )
    assert branch_id is not None
    compiled = str(
        _test_branch_query(branch_id).compile(dialect=postgresql.dialect())
    ).upper()
    assert "FOR UPDATE" in compiled
    assert "OF BRANCHES" in compiled

    holder = test_engine.connect()
    contender = test_engine.connect()
    try:
        holder_transaction = holder.begin()
        holder.execute(
            text("SELECT id FROM branches WHERE id = :id FOR UPDATE"),
            {"id": branch_id},
        )
        contender_transaction = contender.begin()
        contender.execute(text("SET LOCAL statement_timeout = '500ms'"))
        with pytest.raises(OperationalError):
            contender.execute(
                text(
                    "UPDATE branches SET "
                    "temporarily_closed_until = now() + interval '1 hour', "
                    "temporary_closure_reason = 'lock probe' "
                    "WHERE id = :id"
                ),
                {"id": branch_id},
            )
        contender_transaction.rollback()
        holder_transaction.rollback()
    finally:
        contender.close()
        holder.close()
