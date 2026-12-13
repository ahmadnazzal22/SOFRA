"""Branch-targeted catalog ingestion: targeting, scope and isolation.

Covers the production importer's explicit-target contract
(``import_zarqa_test_catalog(..., store_id=..., branch_id=...)``):

* a branch-targeted import writes into an existing branch without creating or
  modifying its Brand, Store or Branch;
* two branches of one Store can be imported independently, including the same
  item name at different prices;
* ``replace_test_data=True`` retires **only** importer-owned rows inside the
  targeted branch, never a sibling branch, another Store, or operator-created
  rows;
* invalid targets fail before any write.

All work runs inside ``http_env``'s rolled-back transaction on ``sofra_test``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import and_, func, select

from app.models.catalog import Branch, BranchItem, Brand, Category, Item, Menu
from app.models.stores import Store
from app.services.catalog_source_import import parse_catalog_source
from app.services.zarqa_test_catalog import (
    ImportTargetError,
    import_zarqa_test_catalog,
)
from tests.test_http_auth import HttpAuthEnvironment

SOURCE_PATH = "tests/sources/targeted_branch_source.md"
SHARED_ITEM = "شاورما دجاج"
ONLY_IN_A_ITEM = "بطاطا مقلية"
ONLY_IN_C_ITEM = "منسف"

SOURCE_A = f"""# مصدر اختبار
## مطعم ألف
### قائمة ألف
- **{SHARED_ITEM}** 3.50 دينار أردني
- **{ONLY_IN_A_ITEM}** 1.25 دينار أردني
"""

SOURCE_A_REPLACED = f"""# مصدر اختبار
## مطعم ألف
### قائمة ألف
- **{SHARED_ITEM}** 3.75 دينار أردني
"""

SOURCE_B = f"""# مصدر اختبار
## مطعم باء
### قائمة باء
- **{SHARED_ITEM}** 4.25 دينار أردني
"""

SOURCE_C = f"""# مصدر اختبار
## مطعم جيم
### قائمة جيم
- **{ONLY_IN_C_ITEM}** 7.00 دينار أردني
"""

SOURCE_TWO_RESTAURANTS = f"""# مصدر اختبار
## مطعم ألف
### قائمة ألف
- **{SHARED_ITEM}** 3.50 دينار أردني
## مطعم باء
### قائمة باء
- **{SHARED_ITEM}** 4.25 دينار أردني
"""


@dataclass(frozen=True)
class Targets:
    store_a: uuid.UUID
    branch_a: uuid.UUID
    branch_b: uuid.UUID
    store_c: uuid.UUID
    branch_c: uuid.UUID


def _create_targets(env: HttpAuthEnvironment) -> Targets:
    """Two stores: A owns two branches, C owns one. Created as operator data."""
    with env.session() as session:
        brand = Brand(
            name=f"Target Brand {uuid.uuid4().hex[:8]}",
            review_status="draft",
            is_active=False,
        )
        session.add(brand)
        session.flush()
        store_a = Store(name=f"Target Store A {uuid.uuid4().hex[:8]}", is_active=True)
        store_c = Store(name=f"Target Store C {uuid.uuid4().hex[:8]}", is_active=True)
        session.add_all([store_a, store_c])
        session.flush()

        def branch(store: Store, label: str) -> Branch:
            row = Branch(
                brand_id=brand.id,
                store_id=store.id,
                name=f"فرع {label}",
                address=f"عنوان فرع {label}",
                timezone_name="Asia/Amman",
            )
            session.add(row)
            session.flush()
            return row

        branch_a = branch(store_a, "A")
        branch_b = branch(store_a, "B")
        branch_c = branch(store_c, "C")
        targets = Targets(
            store_a=store_a.id,
            branch_a=branch_a.id,
            branch_b=branch_b.id,
            store_c=store_c.id,
            branch_c=branch_c.id,
        )
        session.commit()
    return targets


def _import(
    env: HttpAuthEnvironment,
    content: str,
    *,
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    replace_test_data: bool = False,
) -> dict[str, Any]:
    parsed = parse_catalog_source(SOURCE_PATH, content)
    with env.session() as session:
        stats = import_zarqa_test_catalog(
            session,
            parsed,
            replace_test_data=replace_test_data,
            store_id=store_id,
            branch_id=branch_id,
        )
        session.commit()
    return stats


def _snapshot(env: HttpAuthEnvironment, branch_id: uuid.UUID) -> dict[str, list]:
    """Field-by-field catalog snapshot of one branch, stable for comparison."""
    with env.session() as session:
        menus = session.execute(
            select(Menu.id, Menu.name, Menu.is_active, Menu.test_data_key)
            .where(Menu.branch_id == branch_id)
            .order_by(Menu.name)
        ).all()
        categories = session.execute(
            select(Category.id, Category.name, Category.is_active)
            .join(Menu, Menu.id == Category.menu_id)
            .where(Menu.branch_id == branch_id)
            .order_by(Category.name)
        ).all()
        items = session.execute(
            select(Item.id, Item.name, Item.is_active)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(Menu.branch_id == branch_id)
            .order_by(Item.name)
        ).all()
        branch_items = session.execute(
            select(
                BranchItem.item_id,
                BranchItem.price,
                BranchItem.is_available,
                BranchItem.test_data_key,
            )
            .where(BranchItem.branch_id == branch_id)
            .order_by(BranchItem.item_id)
        ).all()
    return {
        "menus": [tuple(row) for row in menus],
        "categories": [tuple(row) for row in categories],
        "items": [tuple(row) for row in items],
        "branch_items": [
            (row[0], str(row[1]), row[2], row[3]) for row in branch_items
        ],
    }


def _item_price(
    env: HttpAuthEnvironment, branch_id: uuid.UUID, item_name: str
) -> tuple[uuid.UUID, Decimal, bool]:
    with env.session() as session:
        row = session.execute(
            select(Item.id, BranchItem.price, BranchItem.is_available)
            .join(BranchItem, BranchItem.item_id == Item.id)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(Menu.branch_id == branch_id, Item.name == item_name)
        ).one()
        return row[0], Decimal(row[1]), bool(row[2])


def _item_names(env: HttpAuthEnvironment, branch_id: uuid.UUID) -> set[str]:
    with env.session() as session:
        return set(
            session.scalars(
                select(Item.name)
                .join(Category, Category.id == Item.category_id)
                .join(Menu, Menu.id == Category.menu_id)
                .where(Menu.branch_id == branch_id)
            )
        )


def _branch_rows(env: HttpAuthEnvironment, store_id: uuid.UUID) -> list[tuple]:
    with env.session() as session:
        return [
            tuple(row)
            for row in session.execute(
                select(Branch.id, Branch.name, Branch.store_id, Branch.is_test_data)
                .where(Branch.store_id == store_id)
                .order_by(Branch.id)
            ).all()
        ]


# --------------------------------------------------------------------------- #
# A — two branches, one Store
# --------------------------------------------------------------------------- #
def test_targeted_import_populates_two_branches_of_one_store(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    stores_before = _store_count(env)
    brand_before = _brand_count(env)

    stats_a = _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    stats_b = _import(env, SOURCE_B, store_id=t.store_a, branch_id=t.branch_b)

    # No Store, Brand or Branch was created by a targeted import.
    assert _store_count(env) == stores_before
    assert _brand_count(env) == brand_before
    assert len(_branch_rows(env, t.store_a)) == 2
    assert {row[2] for row in _branch_rows(env, t.store_a)} == {t.store_a}

    assert stats_a["replacement_scope"] == "none"
    assert stats_a["target_store_id"] == str(t.store_a)
    assert stats_a["target_branch_id"] == str(t.branch_a)
    assert stats_b["imported_branch_ids"] == [str(t.branch_b)]

    # Each branch holds only its own catalog.
    assert _item_names(env, t.branch_a) == {SHARED_ITEM, ONLY_IN_A_ITEM}
    assert _item_names(env, t.branch_b) == {SHARED_ITEM}

    item_a, price_a, available_a = _item_price(env, t.branch_a, SHARED_ITEM)
    item_b, price_b, _ = _item_price(env, t.branch_b, SHARED_ITEM)
    assert item_a != item_b
    assert (price_a, available_a) == (Decimal("3.500"), True)
    assert price_b == Decimal("4.250")

    with env.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(BranchItem)
                .where(
                    BranchItem.branch_id == t.branch_a,
                    BranchItem.item_id == item_b,
                )
            )
            == 0
        )


# --------------------------------------------------------------------------- #
# B — independent branch replacement
# --------------------------------------------------------------------------- #
def test_replacing_one_branch_leaves_the_sibling_unchanged(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_B, store_id=t.store_a, branch_id=t.branch_b)
    sibling_before = _snapshot(env, t.branch_b)
    branches_before = _branch_rows(env, t.store_a)

    stats = _import(
        env,
        SOURCE_A_REPLACED,
        store_id=t.store_a,
        branch_id=t.branch_a,
        replace_test_data=True,
    )

    assert stats["replacement_scope"] == "branch"
    assert stats["retired_rows"] == {
        "brands": 0,
        "stores": 0,
        "branches": 0,
        "menus": 0,
        "categories": 0,
        "items": 1,
        "branch_items": 1,
    }

    # Branch A reflects the replacement: new price, removed item retired.
    _, price_a, _ = _item_price(env, t.branch_a, SHARED_ITEM)
    assert price_a == Decimal("3.750")
    assert _item_names(env, t.branch_a) == {SHARED_ITEM, ONLY_IN_A_ITEM}
    with env.session() as session:
        retired_item = session.scalar(
            select(Item)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(Menu.branch_id == t.branch_a, Item.name == ONLY_IN_A_ITEM)
        )
        assert retired_item is not None and retired_item.is_active is False
        menu = session.scalar(
            select(Menu).where(Menu.branch_id == t.branch_a)
        )
        assert menu is not None and menu.is_active is True

    # Branch B is untouched, field for field; the tree is unchanged too.
    assert _snapshot(env, t.branch_b) == sibling_before
    assert _branch_rows(env, t.store_a) == branches_before


# --------------------------------------------------------------------------- #
# C — cross-store protection
# --------------------------------------------------------------------------- #
def test_replacing_a_branch_leaves_other_stores_unchanged(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_C, store_id=t.store_c, branch_id=t.branch_c)

    other_store_before = _snapshot(env, t.branch_c)
    with env.session() as session:
        store_row = session.execute(
            select(Store.id, Store.name, Store.is_active).where(
                Store.id == t.store_c
            )
        ).one()
        branch_row = session.execute(
            select(
                Branch.id,
                Branch.name,
                Branch.review_status,
                Branch.test_data_retired,
            ).where(Branch.id == t.branch_c)
        ).one()

    _import(
        env,
        SOURCE_A_REPLACED,
        store_id=t.store_a,
        branch_id=t.branch_a,
        replace_test_data=True,
    )

    assert _snapshot(env, t.branch_c) == other_store_before
    with env.session() as session:
        assert (
            session.execute(
                select(Store.id, Store.name, Store.is_active).where(
                    Store.id == t.store_c
                )
            ).one()
            == store_row
        )
        assert (
            session.execute(
                select(
                    Branch.id,
                    Branch.name,
                    Branch.review_status,
                    Branch.test_data_retired,
                ).where(Branch.id == t.branch_c)
            ).one()
            == branch_row
        )


# --------------------------------------------------------------------------- #
# D — price independence
# --------------------------------------------------------------------------- #
def test_prices_stay_independent_under_targeted_replacement(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_B, store_id=t.store_a, branch_id=t.branch_b)

    assert _item_price(env, t.branch_a, SHARED_ITEM)[1] == Decimal("3.500")
    assert _item_price(env, t.branch_b, SHARED_ITEM)[1] == Decimal("4.250")

    _import(
        env,
        SOURCE_A_REPLACED,
        store_id=t.store_a,
        branch_id=t.branch_a,
        replace_test_data=True,
    )

    price_a = _item_price(env, t.branch_a, SHARED_ITEM)[1]
    price_b = _item_price(env, t.branch_b, SHARED_ITEM)[1]
    assert price_a == Decimal("3.750")
    assert price_b == Decimal("4.250")
    # Numeric(10,3) precision is preserved through the importer write path.
    assert str(price_a) == "3.750"
    assert str(price_b) == "4.250"


# --------------------------------------------------------------------------- #
# E — availability independence
# --------------------------------------------------------------------------- #
def test_availability_stays_independent_under_reimport(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_B, store_id=t.store_a, branch_id=t.branch_b)

    # Operator action: make the item available in both branches.
    for branch_id in (t.branch_a, t.branch_b):
        _set_availability(env, branch_id, SHARED_ITEM, True)
    assert _item_price(env, t.branch_b, SHARED_ITEM)[2] is True

    # Operator action: unavailable in branch A only.
    _set_availability(env, t.branch_a, SHARED_ITEM, False)
    sibling_before = _snapshot(env, t.branch_b)

    # A non-replacing re-import preserves both branches' availability.
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    assert _item_price(env, t.branch_a, SHARED_ITEM)[2] is False
    assert _item_price(env, t.branch_b, SHARED_ITEM)[2] is True
    assert _snapshot(env, t.branch_b) == sibling_before

    # A replacing re-import recomputes only its own branch.
    _import(
        env,
        SOURCE_A,
        store_id=t.store_a,
        branch_id=t.branch_a,
        replace_test_data=True,
    )
    assert _item_price(env, t.branch_b, SHARED_ITEM)[2] is True
    assert _snapshot(env, t.branch_b) == sibling_before


def _set_availability(
    env: HttpAuthEnvironment,
    branch_id: uuid.UUID,
    item_name: str,
    available: bool,
) -> None:
    with env.session() as session:
        row = session.scalar(
            select(BranchItem)
            .join(Item, Item.id == BranchItem.item_id)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(
                and_(
                    Menu.branch_id == branch_id,
                    BranchItem.branch_id == branch_id,
                    Item.name == item_name,
                )
            )
            .with_for_update()
        )
        assert row is not None
        row.is_available = available
        session.commit()


# --------------------------------------------------------------------------- #
# F — invalid targeting fails safely
# --------------------------------------------------------------------------- #
def test_invalid_targets_fail_without_writing_anything(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    before_a = _snapshot(env, t.branch_a)
    before_b = _snapshot(env, t.branch_b)
    stores_before = _store_count(env)
    branches_before = _branch_count(env)

    parsed = parse_catalog_source(SOURCE_PATH, SOURCE_B)
    cases: list[tuple[dict[str, Any], str]] = [
        ({"store_id": uuid.uuid4(), "branch_id": t.branch_a}, "store does not exist"),
        ({"store_id": t.store_a, "branch_id": uuid.uuid4()}, "branch does not exist"),
        (
            {"store_id": t.store_a, "branch_id": t.branch_c},
            "does not belong to the target store",
        ),
        ({"store_id": t.store_a}, "both store_id and branch_id"),
        ({"branch_id": t.branch_a}, "both store_id and branch_id"),
    ]
    for kwargs, message in cases:
        with env.session() as session:
            with pytest.raises(ImportTargetError, match=message):
                import_zarqa_test_catalog(session, parsed, **kwargs)

    # A multi-restaurant source cannot be aimed at a single branch.
    multi = parse_catalog_source(SOURCE_PATH, SOURCE_TWO_RESTAURANTS)
    with env.session() as session:
        with pytest.raises(ImportTargetError, match="exactly one restaurant"):
            import_zarqa_test_catalog(
                session, multi, store_id=t.store_a, branch_id=t.branch_a
            )

    # Nothing was written or retired anywhere.
    assert _snapshot(env, t.branch_a) == before_a
    assert _snapshot(env, t.branch_b) == before_b
    assert _store_count(env) == stores_before
    assert _branch_count(env) == branches_before


# --------------------------------------------------------------------------- #
# G — idempotency
# --------------------------------------------------------------------------- #
def test_repeated_targeted_imports_are_idempotent(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_B, store_id=t.store_a, branch_id=t.branch_b)
    first_a = _snapshot(env, t.branch_a)
    sibling_before = _snapshot(env, t.branch_b)

    # Same source twice, non-replacing: identical rows, no duplicates.
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    assert _snapshot(env, t.branch_a) == first_a
    assert len(first_a["menus"]) == 1

    # Same source twice, replacing: still identical, still no duplicates.
    _import(
        env,
        SOURCE_A,
        store_id=t.store_a,
        branch_id=t.branch_a,
        replace_test_data=True,
    )
    _import(
        env,
        SOURCE_A,
        store_id=t.store_a,
        branch_id=t.branch_a,
        replace_test_data=True,
    )
    assert _snapshot(env, t.branch_a) == first_a
    assert len(first_a["branch_items"]) == 2
    assert _snapshot(env, t.branch_b) == sibling_before


# --------------------------------------------------------------------------- #
# H — transaction rollback
# --------------------------------------------------------------------------- #
def test_failed_replacement_leaves_the_previous_catalog_intact(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    t = _create_targets(env)
    _import(env, SOURCE_A, store_id=t.store_a, branch_id=t.branch_a)
    _import(env, SOURCE_B, store_id=t.store_a, branch_id=t.branch_b)
    before_a = _snapshot(env, t.branch_a)
    before_b = _snapshot(env, t.branch_b)

    # The replacement performs its writes, then the caller fails: everything it
    # did — including the retirement of the removed item — is discarded.
    parsed = parse_catalog_source(SOURCE_PATH, SOURCE_A_REPLACED)
    with pytest.raises(RuntimeError, match="forced failure"):
        with env.session() as session:
            import_zarqa_test_catalog(
                session,
                parsed,
                replace_test_data=True,
                store_id=t.store_a,
                branch_id=t.branch_a,
            )
            raise RuntimeError("forced failure")

    assert _snapshot(env, t.branch_a) == before_a
    assert _snapshot(env, t.branch_b) == before_b
    assert _item_price(env, t.branch_a, SHARED_ITEM)[1] == Decimal("3.500")
    with env.session() as session:
        still_active = session.scalar(
            select(Item)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(Menu.branch_id == t.branch_a, Item.name == ONLY_IN_A_ITEM)
        )
        assert still_active is not None and still_active.is_active is True


# --------------------------------------------------------------------------- #
# helpers bound to the database
# --------------------------------------------------------------------------- #
def _store_count(env: HttpAuthEnvironment) -> int:
    with env.session() as session:
        return int(session.scalar(select(func.count()).select_from(Store)) or 0)


def _brand_count(env: HttpAuthEnvironment) -> int:
    with env.session() as session:
        return int(session.scalar(select(func.count()).select_from(Brand)) or 0)


def _branch_count(env: HttpAuthEnvironment) -> int:
    with env.session() as session:
        return int(session.scalar(select(func.count()).select_from(Branch)) or 0)
