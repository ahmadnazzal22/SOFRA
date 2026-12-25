"""Seed the isolated browser-test (E2E) environment.

Creates the minimum real world a browser test needs: the permission catalogue,
a store with its four roles, two partner accounts (owner and menu staff) and one
brand. It refuses to run against anything but a disposable ``sofra_e2e``
database, so it can never touch ``sofra_dev`` or production.

Run once per E2E cycle, after ``alembic upgrade head``:

    DATABASE_URL=postgresql+pg8000://.../sofra_e2e \
      PYTHONPATH=. python scripts/seed_e2e_environment.py

The accounts it creates are test accounts with a fixed, well-known password
(``E2E_OWNER_PASSWORD`` below). They exist only in the disposable database.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from decimal import Decimal

from geoalchemy2.elements import WKTElement
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import create_database_engine
from app.models.catalog import Branch, BranchItem, Brand, Category, Item, Menu
from app.models.identity import Role, User
from app.models.ordering import Courier
from app.models.stores import Store, StoreMembership
from app.services.password import hash_password
from app.services.store_provisioning import provision_store_roles

E2E_DATABASE_SUFFIX = "sofra_e2e"

OWNER_PHONE = "+962790000001"
STAFF_PHONE = "+962790000002"
OWNER_PASSWORD = "E2E-Passw0rd!2026"
STAFF_PASSWORD = "E2E-Passw0rd!2026"
CUSTOMER_PHONE = "+962790000003"
COURIER_PHONE = "+962790000004"
CUSTOMER_PASSWORD = "E2E-Passw0rd!2026"
COURIER_PASSWORD = "E2E-Passw0rd!2026"
STORE_NAME = "مطعم الاختبار الآلي"
BRANCH_NAME = "فرع الاختبار الآلي"
MENU_NAME = "قائمة الاختبار الآلي"
CATEGORY_NAME = "أطباق الاختبار"
ITEM_NAME = "طبق الاختبار"
BRANCH_LAT = 31.9539
BRANCH_LNG = 35.9106


def _ensure_user(
    session: Session, phone: str, password: str, role_key: str | None = None
) -> User:
    role = None
    if role_key is not None:
        role = session.scalar(select(Role).where(Role.key == role_key))
        if role is None:
            role = Role(key=role_key, name=role_key.title())
            session.add(role)
            session.flush()
    user = session.scalar(select(User).where(User.phone_e164 == phone))
    if user is None:
        user = User(
            phone_e164=phone,
            password_hash=hash_password(password),
            status="active",
            phone_verified_at=datetime.now(UTC),
            role_id=role.id if role is not None else None,
        )
        session.add(user)
        session.flush()
    else:
        user.password_hash = hash_password(password)
        user.status = "active"
        user.phone_verified_at = user.phone_verified_at or datetime.now(UTC)
        if role is not None:
            user.role_id = role.id
    return user


def _ensure_store(session: Session) -> Store:
    store = session.scalar(select(Store).where(Store.name == STORE_NAME))
    if store is None:
        store = Store(name=STORE_NAME, is_active=True)
        session.add(store)
        session.flush()
    return store


def _ensure_membership(session: Session, store: Store, user: User, role_id) -> None:
    membership = session.scalar(
        select(StoreMembership).where(
            StoreMembership.store_id == store.id,
            StoreMembership.user_id == user.id,
        )
    )
    if membership is None:
        session.add(
            StoreMembership(
                store_id=store.id,
                user_id=user.id,
                store_role_id=role_id,
                status="active",
            )
        )
    else:
        membership.store_role_id = role_id
        membership.status = "active"


def _ensure_brand(session: Session):
    brand = session.scalar(select(Brand).where(Brand.name == "علامة الاختبار"))
    if brand is None:
        brand = Brand(name="علامة الاختبار", is_active=True, is_test_data=True)
        session.add(brand)
        session.flush()
    return brand


def _ensure_orderable_catalog(session: Session, store, brand):
    """A live, verified branch with one priced item for order journeys."""
    branch = session.scalar(
        select(Branch).where(Branch.name == BRANCH_NAME, Branch.store_id == store.id)
    )
    if branch is None:
        branch = Branch(
            store_id=store.id,
            brand_id=brand.id,
            name=BRANCH_NAME,
            address="عمّان — عنوان الاختبار الآلي",
            timezone_name="Asia/Amman",
            location=WKTElement(f"POINT({BRANCH_LNG} {BRANCH_LAT})", srid=4326),
            city="عمّان",
            is_test_data=False,
            review_status="approved",
            data_verification_status="verified",
            location_source="operator",
            test_service_status="open",
            delivery_radius_m=8000,
            delivery_fee=Decimal("1.500"),
            delivery_policy_source="operator",
        )
        session.add(branch)
        session.flush()
    else:
        branch.review_status = "approved"
        branch.data_verification_status = "verified"
        branch.test_service_status = "open"
        branch.location = WKTElement(f"POINT({BRANCH_LNG} {BRANCH_LAT})", srid=4326)
        branch.delivery_radius_m = 8000
        branch.delivery_fee = Decimal("1.500")
        branch.delivery_policy_source = "operator"
    menu = session.scalar(
        select(Menu).where(Menu.branch_id == branch.id, Menu.name == MENU_NAME)
    )
    if menu is None:
        menu = Menu(branch_id=branch.id, name=MENU_NAME, is_active=True)
        session.add(menu)
        session.flush()
    category = session.scalar(
        select(Category).where(
            Category.menu_id == menu.id, Category.name == CATEGORY_NAME
        )
    )
    if category is None:
        category = Category(menu_id=menu.id, name=CATEGORY_NAME, is_active=True)
        session.add(category)
        session.flush()
    item = session.scalar(
        select(Item).where(
            Item.category_id == category.id, Item.name == ITEM_NAME
        )
    )
    if item is None:
        item = Item(category_id=category.id, name=ITEM_NAME, is_active=True)
        session.add(item)
        session.flush()
    price = session.scalar(
        select(BranchItem).where(
            BranchItem.branch_id == branch.id, BranchItem.item_id == item.id
        )
    )
    if price is None:
        price = BranchItem(
            branch_id=branch.id,
            item_id=item.id,
            price=Decimal("4.750"),
            currency="JOD",
            is_available=True,
        )
        session.add(price)
    else:
        price.price = Decimal("4.750")
        price.currency = "JOD"
        price.is_available = True
    return branch, item


def _ensure_courier(session: Session, store, courier: User) -> Courier:
    profile = session.scalar(
        select(Courier).where(
            Courier.store_id == store.id, Courier.user_id == courier.id
        )
    )
    if profile is None:
        profile = Courier(
            store_id=store.id,
            user_id=courier.id,
            display_name="مندوب الاختبار",
            phone_e164=courier.phone_e164,
            is_active=True,
        )
        session.add(profile)
        session.flush()
    else:
        profile.is_active = True
        profile.display_name = "مندوب الاختبار"
    return profile


def main() -> int:
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url or E2E_DATABASE_SUFFIX not in database_url:
        print(
            "Refusing to seed: DATABASE_URL must point at the disposable "
            f"'{E2E_DATABASE_SUFFIX}' database.",
            file=sys.stderr,
        )
        return 2

    engine = create_database_engine()
    with Session(engine) as session:
        store = _ensure_store(session)
        roles = provision_store_roles(session, store.id)
        owner = _ensure_user(session, OWNER_PHONE, OWNER_PASSWORD)
        staff = _ensure_user(session, STAFF_PHONE, STAFF_PASSWORD)
        _ensure_membership(session, store, owner, roles["owner"].id)
        _ensure_membership(session, store, staff, roles["menu_staff"].id)
        brand = _ensure_brand(session)
        _ensure_orderable_catalog(session, store, brand)
        customer = _ensure_user(
            session, CUSTOMER_PHONE, CUSTOMER_PASSWORD, "customer"
        )
        courier = _ensure_user(
            session, COURIER_PHONE, COURIER_PASSWORD, "courier"
        )
        _ensure_courier(session, store, courier)
        session.commit()
        print(f"store_id={store.id}")
        print(f"owner={OWNER_PHONE}")
        print(f"menu_staff={STAFF_PHONE}")
        print(f"customer={customer.phone_e164}")
        print(f"courier={courier.phone_e164}")
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
