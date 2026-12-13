"""Multi-branch catalog ingestion isolation.

Proves that a single ``Store`` owning two ``Branch`` records keeps strictly
branch-scoped menus, categories, items, prices and availability, and that the
ingestion pathway never leaks data into the other branch.

Ingestion pathway under test
----------------------------
``app.services.catalog_source_import.parse_catalog_source`` parses a markdown
source document and ``app.services.zarqa_test_catalog.import_zarqa_test_catalog``
materialises Brand → Store → **one** Branch → Menu → Category → Item →
BranchItem rows. Its branch key is built from the restaurant identity plus the
literal ``"1"``, so the importer creates exactly one branch per store and cannot
target an existing second branch.
``test_ingestion_creates_exactly_one_branch_per_store`` asserts that documented
behaviour; the remaining scenarios then build the second
branch through the approved store-scoped API (``POST /stores/{id}/branches``)
and its catalog through the branch-scoped catalog endpoints, which is the
pathway that actually exists for a second branch. No production code is
modified or mocked.

Everything runs inside ``http_env``'s single connection and is rolled back, so
``sofra_test`` is left unchanged.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.orders import OrderItem
from app.models.stores import Store
from app.services.catalog_source_import import ParsedSource, parse_catalog_source
from app.services.zarqa_test_catalog import import_zarqa_test_catalog
from tests.test_http_auth import HttpAuthEnvironment, _auth
from tests.test_store_branch_http_auth import (
    _branch_count,
    _provision_owner,
    _register_and_login,
)

RESTAURANT_NAME = "مطعم اختبار تعدد الفروع"
STORE_NAME = f"{RESTAURANT_NAME} (اختبار)"
SOURCE_PATH = "tests/sources/multi_branch_catalog_source.md"
SHARED_ITEM_NAME = "شاورما دجاج"
SECOND_ITEM_NAME = "برجر لحم"
INGESTED_MENU_NAME = "القائمة الرئيسية"
SECOND_MENU_NAME = "قائمة الفرع الثاني"
SECOND_CATEGORY_NAME = "قسم الفرع الثاني"
SOURCE_PRICE = Decimal("3.500")
SECOND_PRICE = Decimal("4.250")

SOURCE = """# قائمة مصدر اختبار
## {restaurant}
### {menu}
- **{item_a}** 3.50 دينار أردني
- **{item_b}** 5.00 دينار أردني
""".format(
    restaurant=RESTAURANT_NAME,
    menu=INGESTED_MENU_NAME,
    item_a=SHARED_ITEM_NAME,
    item_b=SECOND_ITEM_NAME,
)

# Same restaurant/menu/item identities, different price: used to prove that a
# replacing re-ingest updates its own branch and leaves the other branch alone.
SOURCE_REPLACING = """# قائمة مصدر اختبار
## {restaurant}
### {menu}
- **{item_a}** 4.00 دينار أردني
- **{item_b}** 5.00 دينار أردني
""".format(
    restaurant=RESTAURANT_NAME,
    menu=INGESTED_MENU_NAME,
    item_a=SHARED_ITEM_NAME,
    item_b=SECOND_ITEM_NAME,
)

SOURCE_UNRELATED = """# قائمة مصدر اختبار
## مطعم اختبار فشل الاستيراد
### قائمة
- **صنف اختبار** 1.00 دينار أردني
"""


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _ingest(
    env: HttpAuthEnvironment,
    *,
    replace_test_data: bool = False,
    content: str = SOURCE,
) -> None:
    """Run the real importer on one connection, committed into the savepoint."""
    parsed = parse_catalog_source(SOURCE_PATH, content)
    with env.session() as session:
        import_zarqa_test_catalog(
            session, parsed, replace_test_data=replace_test_data
        )
        session.commit()


def _locate_ingested(
    env: HttpAuthEnvironment,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    """Return (store_id, branch_id, brand_id, menu_id, shared_item_id)."""
    with env.session() as session:
        store = session.scalar(select(Store).where(Store.name == STORE_NAME))
        assert store is not None, "ingestion must create the test store"
        branch = session.scalar(
            select(Branch).where(
                Branch.store_id == store.id, Branch.is_test_data.is_(True)
            )
        )
        assert branch is not None, "ingestion must create one test branch"
        menu = session.scalar(
            select(Menu)
            .where(Menu.branch_id == branch.id)
            .order_by(Menu.name)
        )
        assert menu is not None
        item = session.scalar(
            select(Item)
            .join(Category, Category.id == Item.category_id)
            .where(Category.menu_id == menu.id, Item.name == SHARED_ITEM_NAME)
        )
        assert item is not None
        return store.id, branch.id, branch.brand_id, menu.id, item.id


def _create_second_branch(
    client: TestClient,
    token: str,
    store_id: uuid.UUID,
    brand_id: uuid.UUID,
) -> uuid.UUID:
    response = client.post(
        f"/stores/{store_id}/branches",
        json={
            "brand_id": str(brand_id),
            "name": "الفرع الثاني — اختبار",
            "timezone_name": "Asia/Amman",
            "address": "عنوان الفرع الثاني الاختباري",
            "latitude": 32.06,
            "longitude": 36.07,
        },
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _create_menu(
    client: TestClient, token: str, branch_id: uuid.UUID, name: str
) -> uuid.UUID:
    response = client.post(
        f"/branches/{branch_id}/menus",
        json={"name": name},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _create_category(
    client: TestClient,
    token: str,
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    name: str,
) -> uuid.UUID:
    response = client.post(
        f"/branches/{branch_id}/menus/{menu_id}/categories",
        json={"name": name},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _create_item(
    client: TestClient,
    token: str,
    branch_id: uuid.UUID,
    category_id: uuid.UUID,
    name: str,
) -> uuid.UUID:
    response = client.post(
        f"/branches/{branch_id}/categories/{category_id}/items",
        json={"name": name},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _set_price(
    client: TestClient,
    token: str,
    branch_id: uuid.UUID,
    item_id: uuid.UUID,
    price: Decimal,
    *,
    is_available: bool,
) -> None:
    response = client.put(
        f"/branches/{branch_id}/items/{item_id}/price",
        json={
            "price": str(price),
            "currency": "JOD",
            "is_available": is_available,
        },
        headers=_auth(token),
    )
    assert response.status_code == 200, response.text


def _menus(
    client: TestClient, token: str, branch_id: uuid.UUID
) -> list[dict[str, object]]:
    response = client.get(
        f"/branches/{branch_id}/menus", headers=_auth(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


def _catalog(
    client: TestClient,
    token: str,
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
) -> dict[str, object]:
    response = client.get(
        f"/branches/{branch_id}/menus/{menu_id}/catalog", headers=_auth(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


def _catalog_items(catalog: dict[str, object]) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for category in catalog["categories"]:  # type: ignore[index]
        items.extend(category["items"])
    return items


def _catalog_item(
    catalog: dict[str, object], name: str
) -> dict[str, object]:
    for item in _catalog_items(catalog):
        if item["name"] == name:
            return item
    raise AssertionError(f"{name} is missing from the branch catalog")


def _branch_item(
    env: HttpAuthEnvironment, branch_id: uuid.UUID, item_id: uuid.UUID
) -> tuple[Decimal, bool]:
    with env.session() as session:
        row = session.scalar(
            select(BranchItem).where(
                BranchItem.branch_id == branch_id,
                BranchItem.item_id == item_id,
            )
        )
        assert row is not None, "the branch must own a price row for the item"
        return Decimal(row.price), bool(row.is_available)


def _branch_counts(
    env: HttpAuthEnvironment, branch_id: uuid.UUID
) -> dict[str, int]:
    with env.session() as session:
        menu_ids = list(
            session.scalars(select(Menu.id).where(Menu.branch_id == branch_id))
        )
        category_ids = (
            list(
                session.scalars(
                    select(Category.id).where(Category.menu_id.in_(menu_ids))
                )
            )
            if menu_ids
            else []
        )
        item_ids = (
            list(
                session.scalars(
                    select(Item.id).where(Item.category_id.in_(category_ids))
                )
            )
            if category_ids
            else []
        )
        branch_items = session.scalar(
            select(func.count())
            .select_from(BranchItem)
            .where(BranchItem.branch_id == branch_id)
        )
        return {
            "menus": len(menu_ids),
            "categories": len(category_ids),
            "items": len(item_ids),
            "branch_items": int(branch_items or 0),
        }


def _item_ids_by_name(
    env: HttpAuthEnvironment, branch_id: uuid.UUID
) -> dict[str, uuid.UUID]:
    with env.session() as session:
        rows = session.execute(
            select(Item.name, Item.id)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(Menu.branch_id == branch_id)
        ).all()
        return {name: item_id for name, item_id in rows}


def _branch_lat_long(
    env: HttpAuthEnvironment, branch_id: uuid.UUID
) -> tuple[float, float]:
    with env.session() as session:
        row = session.execute(
            select(func.ST_Y(Branch.location), func.ST_X(Branch.location)).where(
                Branch.id == branch_id
            )
        ).one()
        assert row[0] is not None and row[1] is not None
        return float(row[0]), float(row[1])


@dataclass(frozen=True)
class Scenario:
    env: HttpAuthEnvironment
    client: TestClient
    token: str
    phone: str
    store_id: uuid.UUID
    brand_id: uuid.UUID
    ingested_branch_id: uuid.UUID
    second_branch_id: uuid.UUID
    ingested_menu_id: uuid.UUID
    ingested_item_id: uuid.UUID
    second_menu_id: uuid.UUID
    second_item_id: uuid.UUID


def _scenario(
    env: HttpAuthEnvironment, client: TestClient
) -> Scenario:
    """One store, two branches, each with its own catalog, via real pathways."""
    phone, token = _register_and_login(env, client)
    _ingest(env)
    (
        store_id,
        ingested_branch_id,
        brand_id,
        ingested_menu_id,
        ingested_item_id,
    ) = _locate_ingested(env)
    _provision_owner(env, store_id, phone)

    second_branch_id = _create_second_branch(client, token, store_id, brand_id)
    second_menu_id = _create_menu(
        client, token, second_branch_id, SECOND_MENU_NAME
    )
    second_category_id = _create_category(
        client, token, second_branch_id, second_menu_id, SECOND_CATEGORY_NAME
    )
    second_item_id = _create_item(
        client, token, second_branch_id, second_category_id, SHARED_ITEM_NAME
    )

    _set_price(
        client, token, second_branch_id, second_item_id, SECOND_PRICE,
        is_available=True,
    )
    _set_price(
        client, token, ingested_branch_id, ingested_item_id, SOURCE_PRICE,
        is_available=True,
    )
    return Scenario(
        env=env,
        client=client,
        token=token,
        phone=phone,
        store_id=store_id,
        brand_id=brand_id,
        ingested_branch_id=ingested_branch_id,
        second_branch_id=second_branch_id,
        ingested_menu_id=ingested_menu_id,
        ingested_item_id=ingested_item_id,
        second_menu_id=second_menu_id,
        second_item_id=second_item_id,
    )


# --------------------------------------------------------------------------- #
# Scenario A — multiple branches under one Store
# --------------------------------------------------------------------------- #
def test_ingestion_creates_exactly_one_branch_per_store(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    """Documents the ingestion contract: the importer owns one branch per store."""
    env, _ = http_env
    _ingest(env)
    store_id, branch_id, _, _, _ = _locate_ingested(env)

    assert _branch_count(env, store_id) == 1
    with env.session() as session:
        store = session.scalar(select(Store).where(Store.id == store_id))
        assert store is not None and store.is_active is True
        branch = session.scalar(select(Branch).where(Branch.id == branch_id))
        assert branch is not None
        assert branch.store_id == store_id
        assert branch.is_test_data is True
        assert branch.location_source == "synthetic_zarqa_grid_v1"


def test_two_branches_share_one_store_with_independent_catalogs(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    # Both branches belong to the same store.
    assert _branch_count(env, s.store_id) == 2
    with env.session() as session:
        store_ids = set(
            session.scalars(
                select(Branch.store_id).where(
                    Branch.id.in_([s.ingested_branch_id, s.second_branch_id])
                )
            )
        )
        assert store_ids == {s.store_id}

    # Each branch exposes only its own menus.
    ingested_menus = _menus(client, s.token, s.ingested_branch_id)
    second_menus = _menus(client, s.token, s.second_branch_id)
    assert [row["name"] for row in ingested_menus] == [INGESTED_MENU_NAME]
    assert [row["name"] for row in second_menus] == [SECOND_MENU_NAME]

    # Persisted, not just rendered: menu rows carry the right branch_id.
    with env.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Menu)
                .where(Menu.branch_id == s.ingested_branch_id)
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(Menu)
                .where(Menu.branch_id == s.second_branch_id)
            )
            == 1
        )


# --------------------------------------------------------------------------- #
# Scenario B — independent menus
# --------------------------------------------------------------------------- #
def test_menu_updates_and_reingestion_do_not_touch_the_other_branch(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    renamed = "قائمة الفرع الثاني المعدلة"
    response = client.patch(
        f"/branches/{s.second_branch_id}/menus/{s.second_menu_id}",
        json={"name": renamed},
        headers=_auth(s.token),
    )
    assert response.status_code == 200, response.text

    with env.session() as session:
        ingested_menu = session.scalar(
            select(Menu).where(Menu.id == s.ingested_menu_id)
        )
        second_menu = session.scalar(
            select(Menu).where(Menu.id == s.second_menu_id)
        )
        assert ingested_menu is not None and second_menu is not None
        assert ingested_menu.name == INGESTED_MENU_NAME
        assert second_menu.name == renamed
        assert ingested_menu.branch_id == s.ingested_branch_id
        assert second_menu.branch_id == s.second_branch_id

    # Re-ingesting the source branch leaves the other branch's menu alone.
    _ingest(env, replace_test_data=True, content=SOURCE_REPLACING)
    with env.session() as session:
        second_menu = session.scalar(
            select(Menu).where(Menu.id == s.second_menu_id)
        )
        assert second_menu is not None
        assert second_menu.name == renamed
        assert second_menu.is_active is True


# --------------------------------------------------------------------------- #
# Scenario C — independent categories and items
# --------------------------------------------------------------------------- #
def test_categories_and_items_resolve_within_their_own_branch(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    ingested_items = _item_ids_by_name(env, s.ingested_branch_id)
    second_items = _item_ids_by_name(env, s.second_branch_id)

    # Same logical food name, but two distinct Item rows in two branch trees.
    assert ingested_items[SHARED_ITEM_NAME] == s.ingested_item_id
    assert second_items[SHARED_ITEM_NAME] == s.second_item_id
    assert ingested_items[SHARED_ITEM_NAME] != second_items[SHARED_ITEM_NAME]
    assert SECOND_ITEM_NAME in ingested_items
    assert SECOND_ITEM_NAME not in second_items

    # Neither branch's catalog exposes the other branch's items.
    ingested_catalog = _catalog(
        client, s.token, s.ingested_branch_id, s.ingested_menu_id
    )
    second_catalog = _catalog(
        client, s.token, s.second_branch_id, s.second_menu_id
    )
    ingested_names = {row["name"] for row in _catalog_items(ingested_catalog)}
    second_names = {row["name"] for row in _catalog_items(second_catalog)}
    assert ingested_names == {SHARED_ITEM_NAME, SECOND_ITEM_NAME}
    assert second_names == {SHARED_ITEM_NAME}

    # The shared name resolves to each branch's own row and price record.
    ingested_row = _catalog_item(ingested_catalog, SHARED_ITEM_NAME)
    second_row = _catalog_item(second_catalog, SHARED_ITEM_NAME)
    assert str(ingested_row["id"]) == str(s.ingested_item_id)
    assert str(second_row["id"]) == str(s.second_item_id)

    # An item in one branch is not priced in the other branch.
    with env.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(BranchItem)
                .where(
                    BranchItem.branch_id == s.second_branch_id,
                    BranchItem.item_id == s.ingested_item_id,
                )
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(BranchItem)
                .where(
                    BranchItem.branch_id == s.ingested_branch_id,
                    BranchItem.item_id == s.second_item_id,
                )
            )
            == 0
        )


# --------------------------------------------------------------------------- #
# Scenario D — independent prices
# --------------------------------------------------------------------------- #
def test_prices_are_branch_scoped_and_keep_decimal_precision(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    # The ingested branch keeps the parsed source price; the second branch its own.
    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id) == (
        SOURCE_PRICE,
        True,
    )
    assert _branch_item(env, s.second_branch_id, s.second_item_id) == (
        SECOND_PRICE,
        True,
    )

    # Each branch's catalog returns its own price.
    ingested_catalog = _catalog(
        client, s.token, s.ingested_branch_id, s.ingested_menu_id
    )
    second_catalog = _catalog(
        client, s.token, s.second_branch_id, s.second_menu_id
    )
    ingested_price = _catalog_item(ingested_catalog, SHARED_ITEM_NAME)["branch_item"]
    second_price = _catalog_item(second_catalog, SHARED_ITEM_NAME)["branch_item"]
    assert ingested_price is not None and second_price is not None
    assert Decimal(str(ingested_price["price"])) == SOURCE_PRICE  # type: ignore[index]
    assert Decimal(str(second_price["price"])) == SECOND_PRICE  # type: ignore[index]

    # Updating branch A's price does not move branch B's price.
    updated = Decimal("3.750")
    _set_price(
        client, s.token, s.ingested_branch_id, s.ingested_item_id, updated,
        is_available=True,
    )
    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id)[0] == updated
    assert _branch_item(env, s.second_branch_id, s.second_item_id)[0] == SECOND_PRICE

    # Precision survives the round trip: 3 decimals, no float drift.
    with env.session() as session:
        stored = session.scalar(
            select(BranchItem.price).where(
                BranchItem.branch_id == s.ingested_branch_id,
                BranchItem.item_id == s.ingested_item_id,
            )
        )
        assert stored == updated
        assert str(stored) == "3.750"

    # Re-ingesting branch A (non-replacing) preserves its manual price and
    # leaves branch B untouched.
    _ingest(env)
    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id)[0] == updated
    assert _branch_item(env, s.second_branch_id, s.second_item_id)[0] == SECOND_PRICE


# --------------------------------------------------------------------------- #
# Scenario E — independent availability
# --------------------------------------------------------------------------- #
def test_availability_changes_stay_inside_their_branch(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id) == (
        SOURCE_PRICE,
        True,
    )
    assert _branch_item(env, s.second_branch_id, s.second_item_id) == (
        SECOND_PRICE,
        True,
    )

    # Mark unavailable in branch A only.
    _set_price(
        client, s.token, s.ingested_branch_id, s.ingested_item_id, SOURCE_PRICE,
        is_available=False,
    )
    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id) == (
        SOURCE_PRICE,
        False,
    )
    assert _branch_item(env, s.second_branch_id, s.second_item_id) == (
        SECOND_PRICE,
        True,
    )

    # The other branch's catalog still reports the item as available.
    second_catalog = _catalog(
        client, s.token, s.second_branch_id, s.second_menu_id
    )
    second_row = _catalog_item(second_catalog, SHARED_ITEM_NAME)["branch_item"]
    assert second_row is not None
    assert second_row["is_available"] is True  # type: ignore[index]

    # Re-ingesting branch A does not re-enable it, and does not touch branch B.
    _ingest(env)
    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id)[1] is False
    assert _branch_item(env, s.second_branch_id, s.second_item_id) == (
        SECOND_PRICE,
        True,
    )


# --------------------------------------------------------------------------- #
# Scenario F — re-ingestion, idempotency, transactionality
# --------------------------------------------------------------------------- #
def test_reingestion_is_idempotent_and_confined_to_its_branch(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    ingested_before = _branch_counts(env, s.ingested_branch_id)
    second_before = _branch_counts(env, s.second_branch_id)
    assert ingested_before == {
        "menus": 1,
        "categories": 1,
        "items": 2,
        "branch_items": 2,
    }

    # Non-replacing re-ingest: nothing duplicated, nothing replaced.
    _ingest(env)
    assert _branch_counts(env, s.ingested_branch_id) == ingested_before
    assert _branch_counts(env, s.second_branch_id) == second_before

    # Replacing re-ingest with a different price: the contract updates its own
    # branch only, and still creates no duplicates.
    _ingest(env, replace_test_data=True, content=SOURCE_REPLACING)
    assert _branch_counts(env, s.ingested_branch_id) == ingested_before
    assert _branch_counts(env, s.second_branch_id) == second_before
    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id)[0] == Decimal(
        "4.000"
    )
    assert _branch_item(env, s.second_branch_id, s.second_item_id) == (
        SECOND_PRICE,
        True,
    )

    with env.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(BranchItem)
                .where(
                    BranchItem.branch_id == s.ingested_branch_id,
                    BranchItem.item_id == s.ingested_item_id,
                )
            )
            == 1
        )
        # The second branch's menu is still active (retirement only touches
        # rows owned by the importer's test-data key namespace).
        second_menu = session.scalar(
            select(Menu).where(Menu.id == s.second_menu_id)
        )
        assert second_menu is not None and second_menu.is_active is True


def test_failed_ingestion_leaves_no_partial_catalog(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    _ingest(env)
    store_id, _, _, _, _ = _locate_ingested(env)
    branches_before = _branch_count(env, store_id)

    # Rejected before any write: the importer refuses a source with no restaurants.
    with env.session() as session:
        with pytest.raises(ValueError, match="no restaurant records"):
            import_zarqa_test_catalog(
                session, SimpleNamespace(restaurants=())  # type: ignore[arg-type]
            )

    # A failure raised by the caller discards the ingestion's own writes.
    parsed = parse_catalog_source(SOURCE_PATH, SOURCE_UNRELATED)
    assert isinstance(parsed, ParsedSource)
    with pytest.raises(RuntimeError, match="forced failure"):
        with env.session() as session:
            import_zarqa_test_catalog(session, parsed)
            raise RuntimeError("forced failure")

    with env.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Store)
                .where(Store.name == "مطعم اختبار فشل الاستيراد (اختبار)")
            )
            == 0
        )
    assert _branch_count(env, store_id) == branches_before


# --------------------------------------------------------------------------- #
# Scenario G — cross-branch isolation through real endpoints
# --------------------------------------------------------------------------- #
def test_cross_branch_reads_and_updates_are_rejected(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    s = _scenario(env, client)

    # Branch A cannot read branch B's branch-scoped catalog.
    cross_read = client.get(
        f"/branches/{s.ingested_branch_id}/menus/{s.second_menu_id}/catalog",
        headers=_auth(s.token),
    )
    assert cross_read.status_code == 404, cross_read.text
    reverse_read = client.get(
        f"/branches/{s.second_branch_id}/menus/{s.ingested_menu_id}/catalog",
        headers=_auth(s.token),
    )
    assert reverse_read.status_code == 404, reverse_read.text

    # Menu listings never contain the other branch's menu.
    ingested_menu_ids = {
        row["id"] for row in _menus(client, s.token, s.ingested_branch_id)
    }
    second_menu_ids = {
        row["id"] for row in _menus(client, s.token, s.second_branch_id)
    }
    assert ingested_menu_ids == {str(s.ingested_menu_id)}
    assert second_menu_ids == {str(s.second_menu_id)}

    # Cross-branch price updates are rejected and mutate nothing.
    cross_price = client.put(
        f"/branches/{s.ingested_branch_id}/items/{s.second_item_id}/price",
        json={"price": "99.000", "currency": "JOD", "is_available": False},
        headers=_auth(s.token),
    )
    assert cross_price.status_code == 404, cross_price.text
    reverse_price = client.put(
        f"/branches/{s.second_branch_id}/items/{s.ingested_item_id}/price",
        json={"price": "99.000", "currency": "JOD", "is_available": False},
        headers=_auth(s.token),
    )
    assert reverse_price.status_code == 404, reverse_price.text

    assert _branch_item(env, s.ingested_branch_id, s.ingested_item_id) == (
        SOURCE_PRICE,
        True,
    )
    assert _branch_item(env, s.second_branch_id, s.second_item_id) == (
        SECOND_PRICE,
        True,
    )

    # Cross-branch menu updates are rejected as well.
    cross_menu = client.patch(
        f"/branches/{s.ingested_branch_id}/menus/{s.second_menu_id}",
        json={"name": "تعديل غير مصرح"},
        headers=_auth(s.token),
    )
    assert cross_menu.status_code == 404, cross_menu.text
    with env.session() as session:
        second_menu = session.scalar(
            select(Menu).where(Menu.id == s.second_menu_id)
        )
        assert second_menu is not None and second_menu.name == SECOND_MENU_NAME


# --------------------------------------------------------------------------- #
# Scenario H — historical order snapshots
# --------------------------------------------------------------------------- #
def test_order_snapshot_survives_a_branch_price_change(
    http_env: tuple[HttpAuthEnvironment, TestClient], monkeypatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    env, client = http_env
    s = _scenario(env, client)
    latitude, longitude = _branch_lat_long(env, s.ingested_branch_id)

    created = client.post(
        "/orders",
        json={
            "branch_id": str(s.ingested_branch_id),
            "items": [{"item_id": str(s.ingested_item_id), "quantity": 2}],
            "delivery_address": "عنوان توصيل اختباري",
            "latitude": latitude,
            "longitude": longitude,
        },
        headers={**_auth(s.token), "Idempotency-Key": f"multi-branch:{uuid.uuid4()}"},
    )
    assert created.status_code == 201, created.text
    order = created.json()
    assert Decimal(str(order["items"][0]["unit_price"])) == SOURCE_PRICE
    order_id = order["id"]

    # Change the branch price after the order exists.
    _set_price(
        client, s.token, s.ingested_branch_id, s.ingested_item_id,
        Decimal("9.999"), is_available=True,
    )

    fetched = client.get(f"/orders/{order_id}", headers=_auth(s.token))
    assert fetched.status_code == 200, fetched.text
    snapshot = fetched.json()
    assert Decimal(str(snapshot["items"][0]["unit_price"])) == SOURCE_PRICE
    assert Decimal(str(snapshot["subtotal"])) == Decimal("7.000")

    # Persisted snapshot, read directly.
    with env.session() as session:
        row = session.scalar(
            select(OrderItem).where(OrderItem.order_id == uuid.UUID(order_id))
        )
        assert row is not None
        assert Decimal(row.unit_price) == SOURCE_PRICE
        assert Decimal(row.line_total) == Decimal("7.000")
