"""Phase D completion: brand scope, opening-hour exceptions and branch closure.

Every test runs against the disposable PostgreSQL cluster built from the full
Alembic chain; each test is rolled back at the end.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes.catalog import (
    create_branch,
    create_brand,
    create_brand_membership,
    create_category,
    create_item,
    create_menu,
    create_opening_hour,
    create_opening_hour_exception,
    get_public_branch_menu,
    get_public_branch_status,
    list_brand_branches,
    list_brand_memberships,
    list_brands,
    list_managed_brand_branches,
    list_public_brands,
    review_branch,
    review_brand,
    search_public_catalog,
    set_branch_item_price,
    update_branch_closure,
    update_branch_settings,
    update_brand_membership,
    update_opening_hour,
    update_opening_hour_exception,
)
from app.models.catalog import (
    Branch,
    BrandMembership,
    BrandMembershipBranch,
)
from app.models.identity import Role, User
from app.models.stores import StoreMembership, StoreRole
from app.schemas.catalog import (
    BranchClosureUpdateRequest,
    BranchCreateRequest,
    BranchItemUpdateRequest,
    BranchReviewRequest,
    BranchSettingsUpdateRequest,
    BrandCreateRequest,
    BrandMembershipCreateRequest,
    BrandMembershipUpdateRequest,
    BrandReviewRequest,
    CategoryCreateRequest,
    ItemCreateRequest,
    MenuCreateRequest,
    OpeningHourCreateRequest,
    OpeningHourExceptionCreateRequest,
    OpeningHourExceptionUpdateRequest,
    OpeningHourUpdateRequest,
)
from app.services.branch_hours import evaluate_branch_open_state
from app.services.password import hash_password

UTC = timezone.utc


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


def _user(session: Session, role_key: str = "customer") -> User:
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


def _brand(
    session: Session, admin: User, label: str = "Brand", *, approved: bool = True
) -> object:
    brand = create_brand(
        BrandCreateRequest(name=f"{label} {uuid.uuid4().hex[:6]}"), admin, session
    )
    if approved:
        brand = review_brand(
            brand.id, BrandReviewRequest(review_status="approved"), admin, session
        )
    return brand


def _branch(
    session: Session,
    admin: User,
    brand,
    *,
    name: str = "Branch",
    timezone_name: str = "Asia/Amman",
):
    return create_branch(
        brand.id,
        BranchCreateRequest(
            name=f"{name} {uuid.uuid4().hex[:6]}",
            timezone_name=timezone_name,
            latitude=31.9539,
            longitude=35.9106,
        ),
        admin,
        session,
    )


def _approve_branch(session: Session, admin: User, branch, brand) -> None:
    hour = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=0, opens_at=time(9), closes_at=time(17)),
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


def _store_membership(session: Session, user: User, store_id, role_key: str) -> None:
    role = session.scalar(
        select(StoreRole).where(
            StoreRole.store_id == store_id, StoreRole.key == role_key
        )
    )
    assert role is not None
    session.add(
        StoreMembership(
            store_id=store_id,
            user_id=user.id,
            store_role_id=role.id,
            status="active",
        )
    )
    session.flush()


def test_brand_owner_scope_covers_every_branch_but_is_never_automatic(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch_a = _branch(db_session, admin, brand, name="A")
    branch_b = _branch(db_session, admin, brand, name="B")
    user = _user(db_session)

    # A store owner is not a brand owner: store-scoped membership cannot reach
    # the sibling branch, and no brand membership was created implicitly.
    _store_membership(db_session, user, branch_a.store_id, "owner")
    create_menu(
        branch_a.id, MenuCreateRequest(name="Store-scoped menu"), user, db_session
    )
    with pytest.raises(HTTPException) as sibling_denied:
        create_menu(
            branch_b.id, MenuCreateRequest(name="Sibling menu"), user, db_session
        )
    assert sibling_denied.value.status_code == 403
    assert (
        db_session.scalar(
            select(BrandMembership.id).where(
                BrandMembership.brand_id == brand.id,
                BrandMembership.user_id == user.id,
            )
        )
        is None
    )

    membership = create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=user.id, role_key="owner"),
        admin,
        db_session,
    )
    assert membership.branch_ids == []
    # The brand scope now covers both branches of the brand.
    create_menu(
        branch_b.id, MenuCreateRequest(name="Brand-scoped menu"), user, db_session
    )
    listed = list_managed_brand_branches(brand.id, user, db_session, 0, 200)
    assert {row.id for row in listed} == {branch_a.id, branch_b.id}


def test_brand_manager_scope_restricts_branches_and_scope_updates(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch_a = _branch(db_session, admin, brand, name="A")
    branch_b = _branch(db_session, admin, brand, name="B")
    other_brand = _brand(db_session, admin, "Other")
    other_branch = _branch(db_session, admin, other_brand, name="Other")
    manager = _user(db_session)

    membership = create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(
            user_id=manager.id, role_key="manager", branch_ids=[branch_a.id]
        ),
        admin,
        db_session,
    )
    assert membership.branch_ids == [branch_a.id]
    create_menu(branch_a.id, MenuCreateRequest(name="Scoped menu"), manager, db_session)
    with pytest.raises(HTTPException) as outside_scope:
        create_menu(
            branch_b.id, MenuCreateRequest(name="Outside scope"), manager, db_session
        )
    assert outside_scope.value.status_code == 403
    assert [
        row.id
        for row in list_managed_brand_branches(brand.id, manager, db_session, 0, 200)
    ] == [branch_a.id]

    updated = update_brand_membership(
        brand.id,
        membership.id,
        BrandMembershipUpdateRequest(branch_ids=[branch_a.id, branch_b.id]),
        admin,
        db_session,
    )
    assert set(updated.branch_ids) == {branch_a.id, branch_b.id}
    create_menu(
        branch_b.id, MenuCreateRequest(name="Now in scope"), manager, db_session
    )

    with pytest.raises(HTTPException) as foreign_branch:
        update_brand_membership(
            brand.id,
            membership.id,
            BrandMembershipUpdateRequest(branch_ids=[other_branch.id]),
            admin,
            db_session,
        )
    assert foreign_branch.value.status_code == 422
    # The response orders scoped branch ids by id, not by creation order.
    assert set(list_brand_memberships(brand.id, admin, db_session)[0].branch_ids) == {
        branch_a.id,
        branch_b.id,
    }


def test_brand_membership_status_and_duplicate_guards(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    user = _user(db_session)
    membership = create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=user.id, role_key="owner"),
        admin,
        db_session,
    )
    update_brand_membership(
        brand.id,
        membership.id,
        BrandMembershipUpdateRequest(status="revoked"),
        admin,
        db_session,
    )
    with pytest.raises(HTTPException) as revoked:
        create_menu(
            branch.id, MenuCreateRequest(name="Revoked scope"), user, db_session
        )
    assert revoked.value.status_code == 403

    with pytest.raises(HTTPException) as duplicate:
        create_brand_membership(
            brand.id,
            BrandMembershipCreateRequest(user_id=user.id, role_key="manager"),
            admin,
            db_session,
        )
    assert duplicate.value.status_code == 409

    with pytest.raises(ValidationError):
        BrandMembershipCreateRequest(user_id=user.id, role_key="order_staff")


def test_brand_scope_database_constraints(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    other_brand = _brand(db_session, admin, "Other")
    branch = _branch(db_session, admin, brand)
    other_branch = _branch(db_session, admin, other_brand, name="Other")
    user = _user(db_session)
    membership = BrandMembership(
        brand_id=brand.id, user_id=user.id, role_key="owner", status="active"
    )
    db_session.add(membership)
    db_session.flush()

    # The composite foreign key refuses a branch that belongs to another brand.
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(
                BrandMembershipBranch(
                    brand_membership_id=membership.id,
                    brand_id=brand.id,
                    branch_id=other_branch.id,
                )
            )
            db_session.flush()

    # Only approved store-role keys may be used at brand scope.
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(
                BrandMembership(
                    brand_id=other_brand.id,
                    user_id=user.id,
                    role_key="order_staff",
                    status="active",
                )
            )
            db_session.flush()

    assert (
        db_session.scalar(select(Branch.id).where(Branch.id == branch.id)) == branch.id
    )


def test_public_brand_listing_only_returns_approved_active_brands(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    approved = _brand(db_session, admin, "Approved")
    branch = _branch(db_session, admin, approved)
    _approve_branch(db_session, admin, branch, approved)
    _branch(db_session, admin, approved, name="Draft sibling")
    draft = _brand(db_session, admin, "Draft", approved=False)
    _branch(db_session, admin, draft)

    brands = {row.id: row for row in list_public_brands(db_session, 0, 50)}
    assert approved.id in brands
    assert draft.id not in brands
    assert brands[approved.id].branch_count == 1


def test_opening_hours_are_evaluated_in_branch_timezone(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand, timezone_name="Asia/Amman")
    hour = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=1, opens_at=time(9), closes_at=time(17)),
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
    pending = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=2, opens_at=time(9), closes_at=time(17)),
        admin,
        db_session,
    )
    assert pending.verification_status == "proposed"

    # Tuesday 2026-11-24 12:00 Asia/Amman == 09:00 UTC.
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 15, 0, tzinfo=UTC)
    ).is_open
    # Wednesday 12:00 local has only an unconfirmed proposal.
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
    ).is_open

    # Overnight interval: Tuesday 22:00 -> Wednesday 02:00 local.
    update_opening_hour(
        branch.id,
        hour.id,
        OpeningHourUpdateRequest(opens_at=time(22), closes_at=time(2)),
        admin,
        db_session,
    )
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 20, 0, tzinfo=UTC)
    ).is_open
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 22, 30, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 25, 0, 0, tzinfo=UTC)
    ).is_open


def test_opening_hour_exceptions_override_weekly_schedule(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    hour = create_opening_hour(
        branch.id,
        OpeningHourCreateRequest(day_of_week=1, opens_at=time(9), closes_at=time(17)),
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

    closed = create_opening_hour_exception(
        branch.id,
        OpeningHourExceptionCreateRequest(
            exception_date=date(2026, 11, 24), reason="Holiday"
        ),
        admin,
        db_session,
    )
    state = evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
    )
    assert not state.is_open
    assert state.source == "exception"
    assert state.reason == "Holiday"

    with pytest.raises(HTTPException) as duplicate:
        with db_session.begin_nested():
            create_opening_hour_exception(
                branch.id,
                OpeningHourExceptionCreateRequest(exception_date=date(2026, 11, 24)),
                admin,
                db_session,
            )
    assert duplicate.value.status_code == 409

    updated = update_opening_hour_exception(
        branch.id,
        closed.id,
        OpeningHourExceptionUpdateRequest(
            is_closed=False, opens_at=time(10), closes_at=time(12)
        ),
        admin,
        db_session,
    )
    assert updated.is_closed is False
    assert evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 8, 0, tzinfo=UTC)
    ).is_open
    assert not evaluate_branch_open_state(
        db_session, branch, at=datetime(2026, 11, 24, 10, 30, tzinfo=UTC)
    ).is_open

    with pytest.raises(ValidationError):
        OpeningHourExceptionCreateRequest(
            exception_date=date(2026, 12, 1),
            is_closed=True,
            opens_at=time(10),
            closes_at=time(12),
        )


def test_temporary_closure_and_branch_settings(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    closed_until = datetime.now(UTC) + timedelta(hours=2)

    status = update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(closed_until=closed_until, reason="Maintenance"),
        admin,
        db_session,
    )
    assert status.is_temporarily_closed
    assert not status.is_open
    assert status.reason == "Maintenance"

    settings = update_branch_settings(
        branch.id,
        BranchSettingsUpdateRequest(
            timezone_name="Asia/Amman",
            delivery_enabled=False,
            delivery_radius_m=5000,
            delivery_fee=Decimal("0.750"),
            delivery_policy_source="operator",
        ),
        admin,
        db_session,
    )
    assert settings.delivery_enabled is False
    assert settings.delivery_radius_m == 5000
    assert settings.delivery_fee == Decimal("0.750")
    assert settings.temporarily_closed_until is not None

    with pytest.raises(ValidationError):
        BranchSettingsUpdateRequest(delivery_radius_m=0)
    with pytest.raises(ValidationError):
        BranchClosureUpdateRequest(reason="No end time")

    cleared = update_branch_closure(
        branch.id, BranchClosureUpdateRequest(closed_until=None), admin, db_session
    )
    assert cleared.is_temporarily_closed is False
    assert cleared.source == "no_schedule"


def test_public_status_and_menu_respect_temporary_closure(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    _approve_branch(db_session, admin, branch, brand)
    menu = create_menu(
        branch.id, MenuCreateRequest(name="Closure menu"), admin, db_session
    )
    category = create_category(
        branch.id,
        menu.id,
        CategoryCreateRequest(name="Closure category"),
        admin,
        db_session,
    )
    item = create_item(
        branch.id,
        category.id,
        ItemCreateRequest(name="Closure item"),
        admin,
        db_session,
    )
    set_branch_item_price(
        branch.id,
        item.id,
        BranchItemUpdateRequest(price=Decimal("2.500"), is_available=True),
        admin,
        db_session,
    )

    public = get_public_branch_status(branch.id, db_session)
    assert public.is_temporarily_closed is False
    open_menu = get_public_branch_menu(branch.id, db_session)[0]
    # The public menu carries the same opening state the status endpoint reports.
    assert open_menu.branch_is_open is public.is_open
    assert open_menu.categories[0].items[0].is_available is True
    assert open_menu.categories[0].items[0].is_orderable is public.accepts_orders

    update_branch_closure(
        branch.id,
        BranchClosureUpdateRequest(
            closed_until=datetime.now(UTC) + timedelta(hours=1),
            reason="Power cut",
        ),
        admin,
        db_session,
    )
    closed_menu = get_public_branch_menu(branch.id, db_session)[0]
    assert closed_menu.branch_is_open is False
    # Item availability is unchanged by the closure; only orderability is.
    assert closed_menu.categories[0].items[0].is_available is True
    assert closed_menu.categories[0].items[0].is_orderable is False
    search = search_public_catalog(item.name, db_session, None, None, 10000, 20)
    closed_rows = [row for row in search.results if row.item_id == item.id]
    assert [row.is_available for row in closed_rows] == [True]
    assert [row.is_orderable for row in closed_rows] == [False]

    update_branch_closure(
        branch.id, BranchClosureUpdateRequest(closed_until=None), admin, db_session
    )
    assert (
        get_public_branch_menu(branch.id, db_session)[0]
        .categories[0]
        .items[0]
        .is_available
    )


def test_brand_branch_listing_does_not_scale_queries_with_branch_count(
    db_session: Session, test_engine
) -> None:
    """Coordinates for the whole page come from one PostGIS query (no N+1)."""
    from sqlalchemy import event

    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    _branch(db_session, admin, brand, name="One")

    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(test_engine, "before_cursor_execute", record)
    try:
        statements.clear()
        list_brand_branches(brand.id, admin, db_session)
        one_branch_queries = len(statements)

        _branch(db_session, admin, brand, name="Two")
        _branch(db_session, admin, brand, name="Three")
        statements.clear()
        listed = list_brand_branches(brand.id, admin, db_session)
        three_branch_queries = len(statements)
    finally:
        event.remove(test_engine, "before_cursor_execute", record)

    assert len(listed) == 3
    # No N+1 growth: the three-branch listing needs no more queries than
    # the one-branch listing (the first call may pay one lazy relationship
    # load for the caller's role, which the scope check now touches).
    assert three_branch_queries <= one_branch_queries
    assert three_branch_queries <= 6


def test_staff_brand_listing_is_scoped_to_active_memberships(
    db_session: Session,
) -> None:
    admin = _user(db_session, "admin")
    brand_a = _brand(db_session, admin, label="Alpha")
    branch_a = _branch(db_session, admin, brand_a, name="AlphaMain")
    brand_b = _brand(db_session, admin, label="Beta")
    branch_b = _branch(db_session, admin, brand_b, name="BetaMain")

    staff = _user(db_session, "staff")
    _store_membership(db_session, staff, branch_a.store_id, "owner")

    assert {row.id for row in list_brands(staff, db_session, 0, 50)} == {brand_a.id}
    assert {brand_a.id, brand_b.id} <= {
        row.id for row in list_brands(admin, db_session, 0, 50)
    }
    assert [row.id for row in list_brand_branches(brand_a.id, staff, db_session)] == [
        branch_a.id
    ]
    with pytest.raises(HTTPException) as other_brand:
        list_brand_branches(brand_b.id, staff, db_session)
    assert other_brand.value.status_code == 404

    suspended = _user(db_session, "staff")
    _store_membership(db_session, suspended, branch_b.store_id, "owner")
    membership = db_session.scalar(
        select(StoreMembership).where(StoreMembership.user_id == suspended.id)
    )
    membership.status = "suspended"
    db_session.flush()
    with pytest.raises(HTTPException) as suspended_denied:
        list_brands(suspended, db_session, 0, 50)
    assert suspended_denied.value.status_code == 403

    customer = _user(db_session)
    with pytest.raises(HTTPException) as customer_denied:
        list_brands(customer, db_session, 0, 50)
    assert customer_denied.value.status_code == 403


def test_branch_scope_permission_is_required_for_settings(db_session: Session) -> None:
    admin = _user(db_session, "admin")
    brand = _brand(db_session, admin)
    branch = _branch(db_session, admin, brand)
    outsider = _user(db_session)

    with pytest.raises(HTTPException) as denied:
        update_branch_settings(
            branch.id,
            BranchSettingsUpdateRequest(delivery_radius_m=1000),
            outsider,
            db_session,
        )
    assert denied.value.status_code == 403

    owner = _user(db_session)
    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=owner.id, role_key="owner"),
        admin,
        db_session,
    )
    allowed = update_branch_settings(
        branch.id,
        BranchSettingsUpdateRequest(delivery_radius_m=1000),
        owner,
        db_session,
    )
    assert allowed.delivery_radius_m == 1000

    # A scoped manager cannot change settings (owner-only permission).
    manager = _user(db_session)
    create_brand_membership(
        brand.id,
        BrandMembershipCreateRequest(user_id=manager.id, role_key="manager"),
        admin,
        db_session,
    )
    with pytest.raises(HTTPException) as manager_denied:
        update_branch_settings(
            branch.id,
            BranchSettingsUpdateRequest(delivery_radius_m=2000),
            manager,
            db_session,
        )
    assert manager_denied.value.status_code == 403
