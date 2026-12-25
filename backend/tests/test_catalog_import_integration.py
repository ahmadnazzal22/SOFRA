"""End-to-end integration: ingested dataset ↔ SOFRA catalog ↔ partner API.

These tests are database-backed on purpose. They are the only place where the
pure ingestion pipeline, the SQLAlchemy catalog models and the partner API meet,
so they assert the properties the two workstreams must agree on:

* Store → Branch → Menu → Category → Item is built from one dataset, with the
  branch attached to the target store and never creating a store itself;
* a second import of the same source creates nothing (idempotent keys);
* a changed source updates prices and text but never touches a row a human
  edited;
* a dry run writes no catalog rows, only its audit row;
* another store's catalog is never rewritten by this store's import;
* the imported rows are visible through the partner API exactly like manual
  ones, and remain editable.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from partner_seed import (
    add_membership,
    ensure_permissions,
    ensure_role,
    make_user,
    seed_store,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.main import app
from app.models.catalog import (
    Branch,
    BranchItem,
    Brand,
    CatalogImportRun,
    Category,
    Item,
    Menu,
)
from app.services.catalog_import import import_dataset, mark_manually_edited
from app.services.catalog_import.writer import CatalogImportError, SqlCatalogWriter
from app.services.catalog_ingestion.pipeline import build_dataset
from app.services.catalog_ingestion.plan import (
    OPERATION_CONFLICT,
    ImportPolicy,
    build_import_plan,
)

HEADER = (
    "# قوائم المطاعم\n\n"
    "قائمة تجريبية للاختبارات.\n\n"
    "## مطعم الاختبار\n\n"
    "### قائمة الطعام\n\n"
)

ITEMS_V1 = (
    "-   **برجر لحم:** لحم بقري مشوي --- **2.50 دينار أردني**\n"
    "-   **برجر دجاج:** دجاج مقرمش --- **2.25 دينار أردني**\n"
    "-   **كولا:** مشروب غازي --- **0.75 دينار أردني**\n"
)

# Same keys (labels are unchanged) but a new description on one item.
ITEMS_V2 = (
    "-   **برجر لحم:** لحم بقري مشوي على الفحم --- **2.50 دينار أردني**\n"
    "-   **برجر دجاج:** دجاج مقرمش --- **2.25 دينار أردني**\n"
    "-   **كولا:** مشروب غازي --- **0.75 دينار أردني**\n"
)

# A changed price and a duplicated label with a conflicting price.
ITEMS_V3 = (
    "-   **برجر لحم:** لحم بقري مشوي --- **2.75 دينار أردني**\n"
    "-   **برجر دجاج:** دجاج مقرمش --- **2.25 دينار أردني**\n"
    "-   **كولا:** مشروب غازي --- **0.75 دينار أردني**\n"
    "-   **كولا:** مشروب غازي --- **0.90 دينار أردني**\n"
)


def _dataset(items: str, tmp_path) -> object:
    source = tmp_path / "menus.md"
    source.write_text(HEADER + items, encoding="utf-8")
    return build_dataset(source)


@pytest.fixture
def world(db_session: Session) -> SimpleNamespace:
    ensure_permissions(db_session)
    admin_role = ensure_role(db_session, "admin", "Admin")
    store_a, roles_a = seed_store(db_session, "Import Store A")
    store_b, roles_b = seed_store(db_session, "Import Store B")
    owner = make_user(db_session, "+962790500001")
    outsider = make_user(db_session, "+962790500002")
    admin = make_user(db_session, "+962790500003", global_role=admin_role)
    add_membership(db_session, store_a, owner, roles_a, "owner")
    add_membership(db_session, store_b, outsider, roles_b, "owner")
    return SimpleNamespace(
        session=db_session,
        store_a=store_a,
        store_b=store_b,
        owner=owner,
        outsider=outsider,
        admin=admin,
    )


@pytest.fixture
def make_client(db_session: Session):
    def _make(user) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: user

        def _override_get_db():
            yield db_session

        app.dependency_overrides[get_db] = _override_get_db
        return TestClient(app)

    yield _make
    app.dependency_overrides.clear()


def _count(session: Session, model) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def _import(session: Session, dataset, store_id, **kwargs):
    return import_dataset(session, dataset, store_id, **kwargs)


# ---------------------------------------------------------------------------


def test_import_builds_the_full_branch_scoped_catalog(world, tmp_path) -> None:
    dataset = _dataset(ITEMS_V1, tmp_path)
    session = world.session

    outcome = _import(session, dataset, world.store_a.id, dry_run=False)

    assert outcome.ok, outcome.failures
    assert outcome.created == outcome.plan.summary.create

    # Scope to the store under test: the shared test database may already hold
    # a seeded catalog, so a bare ``select(Branch)`` would pick someone else's row.
    branch = session.scalar(select(Branch).where(Branch.store_id == world.store_a.id))
    assert branch is not None
    brand = session.get(Brand, branch.brand_id)
    assert brand is not None and brand.source_key is not None
    assert branch.store_id == world.store_a.id  # store-scoped, never invented
    assert branch.brand_id == brand.id
    assert branch.source_payload is not None

    menu = session.scalar(select(Menu).where(Menu.branch_id == branch.id))
    assert menu is not None and menu.branch_id == branch.id

    categories = list(
        session.scalars(select(Category).where(Category.menu_id == menu.id))
    )
    assert categories and all(row.menu_id == menu.id for row in categories)

    items = list(
        session.scalars(
            select(Item).where(Item.category_id.in_([row.id for row in categories]))
        )
    )
    assert {row.name for row in items} == {"برجر لحم", "برجر دجاج", "كولا"}
    assert all(row.source_key for row in items)

    prices = {
        row.item.name: row
        for row in session.scalars(
            select(BranchItem).where(BranchItem.branch_id == branch.id)
        )
    }
    assert prices["برجر لحم"].price == Decimal("2.500")
    assert prices["كولا"].price == Decimal("0.750")
    assert all(row.branch_id == branch.id for row in prices.values())
    # Availability is the partner's to set; the import never guesses "available".
    assert all(row.is_available is False for row in prices.values())


def test_reimport_is_idempotent(world, tmp_path) -> None:
    dataset = _dataset(ITEMS_V1, tmp_path)
    session = world.session
    first = _import(session, dataset, world.store_a.id, dry_run=False)
    counts = {
        model.__name__: _count(session, model)
        for model in (Brand, Branch, Menu, Category, Item, BranchItem)
    }

    second = _import(session, dataset, world.store_a.id, dry_run=False)

    assert second.plan.summary.create == 0
    assert second.plan.summary.update == 0
    assert second.created == 0 and second.updated == 0
    assert second.plan.summary.total == first.plan.summary.total
    assert {
        model.__name__: _count(session, model)
        for model in (Brand, Branch, Menu, Category, Item, BranchItem)
    } == counts


def test_dry_run_writes_no_catalog_rows(world, tmp_path) -> None:
    dataset = _dataset(ITEMS_V1, tmp_path)
    session = world.session
    before = {
        model: _count(session, model)
        for model in (Brand, Branch, Menu, Category, Item, BranchItem)
    }

    outcome = _import(session, dataset, world.store_a.id, dry_run=True)

    assert outcome.dry_run is True
    assert outcome.plan.summary.create > 0
    # No row of any catalog table is added (counts are relative to the shared
    # test database's existing content rather than assuming it is empty).
    assert {
        model: _count(session, model)
        for model in (Brand, Branch, Menu, Category, Item, BranchItem)
    } == before
    # The audit row still records what was proposed.
    run = session.scalar(select(CatalogImportRun))
    assert run is not None
    assert run.status == "dry_run" and run.dry_run is True
    assert run.counts["create"] == outcome.plan.summary.create


def test_import_run_records_provenance(world, tmp_path) -> None:
    dataset = _dataset(ITEMS_V1, tmp_path)
    session = world.session

    outcome = _import(session, dataset, world.store_a.id, dry_run=False)

    run = session.scalar(select(CatalogImportRun))
    assert run is not None
    assert run.id == outcome.run_id
    assert run.status == "succeeded"
    assert run.dry_run is False
    assert run.store_id == world.store_a.id
    assert run.dataset_sha256 == outcome.plan.dataset_sha256
    assert run.source_sha256 == dataset.source.source_sha256
    assert run.parser_version == dataset.source.parser_version
    assert run.taxonomy_version == dataset.source.taxonomy_version
    assert run.counts["created"] == outcome.created


def test_changed_price_updates_only_the_branch_price(world, tmp_path) -> None:
    session = world.session
    _import(session, _dataset(ITEMS_V1, tmp_path), world.store_a.id, dry_run=False)
    item = session.scalar(select(Item).where(Item.name == "برجر لحم"))
    original_category = item.category_id

    v3 = tmp_path / "v3"
    v3.mkdir()
    second = _import(session, _dataset(ITEMS_V3, v3), world.store_a.id, dry_run=False)

    price = session.scalar(select(BranchItem).where(BranchItem.item_id == item.id))
    session.refresh(price)
    assert price.price == Decimal("2.750")
    assert price.updated_at is not None
    # The item itself keeps its identity and category across the price change.
    assert item.category_id == original_category
    assert second.updated >= 1
    # The duplicated conflicting label is blocked and never imported a second time.
    assert second.plan.summary.skip >= 1
    assert (
        session.scalar(
            select(func.count()).select_from(Item).where(Item.name == "كولا")
        )
        == 1
    )


def test_manual_edit_is_never_overwritten(world, tmp_path) -> None:
    session = world.session
    _import(session, _dataset(ITEMS_V1, tmp_path), world.store_a.id, dry_run=False)
    item = session.scalar(select(Item).where(Item.name == "برجر لحم"))
    item.name = "برجر لحم مميز"
    item.description = "تعديل يدوي من لوحة المطعم"
    mark_manually_edited(item)
    session.flush()

    second = _import(
        session, _dataset(ITEMS_V2, tmp_path), world.store_a.id, dry_run=False
    )

    session.refresh(item)
    assert item.name == "برجر لحم مميز"
    assert item.description == "تعديل يدوي من لوحة المطعم"
    conflicts = {action.key for action in second.plan.of(OPERATION_CONFLICT)}
    assert item.source_key in conflicts


def test_verified_branch_is_protected_without_any_edit(world, tmp_path) -> None:
    """An explicit verification marks the branch as human-owned.

    The protection is read from the catalog into the plan snapshot, which is
    what turns a would-be update into a conflict. (The synthetic source never
    changes branch-level fields, so this asserts the protection channel rather
    than an update that cannot occur.)
    """
    session = world.session
    _import(session, _dataset(ITEMS_V1, tmp_path), world.store_a.id, dry_run=False)
    branch = session.scalar(select(Branch).where(Branch.store_id == world.store_a.id))

    writer = SqlCatalogWriter(session, world.store_a.id)
    assert not writer.snapshot().is_verified(branch.source_key)

    branch.data_verification_status = "verified"
    session.flush()

    snapshot = writer.snapshot()
    assert snapshot.is_verified(branch.source_key)
    plan = build_import_plan(
        _dataset(ITEMS_V1, tmp_path),
        snapshot,
        policy=ImportPolicy(protect_verified=True),
    )
    assert plan.summary.update == 0


def test_the_same_dataset_is_not_reimported_into_a_second_store(
    world, tmp_path
) -> None:
    """One dataset maps to one catalog, not one copy per store."""
    session = world.session
    dataset = _dataset(ITEMS_V1, tmp_path)
    runs_before = _count(session, CatalogImportRun)
    _import(session, dataset, world.store_a.id, dry_run=False)
    a_branch = session.scalar(
        select(Branch).where(Branch.store_id == world.store_a.id)
    )

    outcome = _import(session, dataset, world.store_b.id, dry_run=False)

    # Nothing is created or updated: the keys already exist and are unchanged.
    assert outcome.plan.summary.create == 0
    assert outcome.plan.summary.update == 0
    assert outcome.applied == 0
    session.refresh(a_branch)
    assert a_branch.store_id == world.store_a.id
    assert (
        session.scalar(
            select(func.count())
            .select_from(Branch)
            .where(Branch.source_key == a_branch.source_key)
        )
        == 1
    )
    # One audit row per import attempt, on top of whatever the db already had.
    assert _count(session, CatalogImportRun) == runs_before + 2


def test_writer_refuses_to_write_another_stores_row(world, tmp_path) -> None:
    """A changed payload for another store's row must fail loudly, not leak."""
    session = world.session
    _import(session, _dataset(ITEMS_V1, tmp_path), world.store_a.id, dry_run=False)
    branch = session.scalar(select(Branch))
    payload = dict(branch.source_payload or {})
    payload["name"] = "اسم من متجر آخر"

    other_store_writer = SqlCatalogWriter(session, world.store_b.id)
    with pytest.raises(CatalogImportError):
        other_store_writer.upsert("branch", branch.source_key, payload)

    session.refresh(branch)
    assert branch.name != "اسم من متجر آخر"


def test_writer_refuses_to_overwrite_an_edited_row(world, tmp_path) -> None:
    session = world.session
    dataset = _dataset(ITEMS_V1, tmp_path)
    _import(session, dataset, world.store_a.id, dry_run=False)
    item = session.scalar(select(Item))
    mark_manually_edited(item)
    session.flush()

    writer = SqlCatalogWriter(session, world.store_a.id)
    payload = dict(item.source_payload or {})
    with pytest.raises(CatalogImportError):
        writer.upsert("item", item.source_key, payload)


def test_imported_catalog_is_visible_and_editable_through_the_partner_api(
    world, tmp_path, make_client
) -> None:
    session = world.session
    _import(session, _dataset(ITEMS_V1, tmp_path), world.store_a.id, dry_run=False)
    branch = session.scalar(select(Branch).where(Branch.store_id == world.store_a.id))
    menu = session.scalar(select(Menu).where(Menu.branch_id == branch.id))
    client = make_client(world.owner)

    branches = client.get(f"/partner/stores/{world.store_a.id}/branches")
    assert branches.status_code == 200
    ids = [row["id"] for row in branches.json()]
    assert str(branch.id) in ids

    catalog = client.get(
        f"/partner/stores/{world.store_a.id}/branches/{branch.id}/menus/{menu.id}/catalog"
    )
    assert catalog.status_code == 200
    items = [
        item for category in catalog.json()["categories"] for item in category["items"]
    ]
    assert {item["name"] for item in items} == {"برجر لحم", "برجر دجاج", "كولا"}
    assert all(item["source_key"] for item in items)
    assert all(
        item["branch_item"]["price"] == "2.500"
        for item in items
        if item["name"] == "برجر لحم"
    )

    target = next(item for item in items if item["name"] == "برجر لحم")
    edited = client.patch(
        f"/partner/stores/{world.store_a.id}/branches/{branch.id}/items/{target['id']}",
        json={"name": "برجر لحم فاخر"},
    )
    assert edited.status_code == 200
    assert edited.json()["manually_edited_at"] is not None

    priced = client.put(
        f"/partner/stores/{world.store_a.id}/branches/{branch.id}/items/{target['id']}/price",
        json={"price": "3.100", "currency": "JOD", "is_available": True},
    )
    assert priced.status_code == 200
    assert priced.json()["is_available"] is True

    # The manual edit is now protected from the next import.
    session.expire_all()
    outcome = _import(
        session, _dataset(ITEMS_V2, tmp_path), world.store_a.id, dry_run=False
    )
    assert target["source_key"] in {
        action.key for action in outcome.plan.of(OPERATION_CONFLICT)
    }


def test_a_seeded_fixture_brand_does_not_block_a_real_import(
    world, tmp_path
) -> None:
    """Regression: fixture rows must never collide with authoritative catalog.

    A database seeded by the demo/test fixtures already holds brands such as
    ``مطعم الاختبار`` with ``is_test_data = true`` and no ``source_key``. The
    duplicate-name guard used to count those as real catalog, so importing the
    authoritative dataset failed on every seeded test database with
    ``CatalogImportError``. Only a *real* same-named brand may block an import.
    """
    session = world.session
    dataset = _dataset(ITEMS_V1, tmp_path)
    fixture = Brand(
        name="مطعم الاختبار", is_test_data=True, test_data_key="fixture:brand"
    )
    session.add(fixture)
    session.flush()

    outcome = _import(session, dataset, world.store_a.id, dry_run=False)

    assert outcome.ok, outcome.failures
    imported = session.scalar(
        select(Brand).where(
            Brand.source_key.is_not(None), Brand.name == "مطعم الاختبار"
        )
    )
    assert imported is not None
    assert imported.id != fixture.id
    session.refresh(fixture)
    assert fixture.source_key is None  # the fixture row is not adopted or edited


def test_a_real_brand_with_the_same_name_still_blocks_the_import(
    world, tmp_path
) -> None:
    """The duplicate guard keeps protecting real (non-fixture) catalog rows."""
    session = world.session
    dataset = _dataset(ITEMS_V1, tmp_path)
    session.add(
        Brand(name="مطعم الاختبار", is_test_data=False, source_key="brand:other-parse")
    )
    session.flush()

    outcome = _import(session, dataset, world.store_a.id, dry_run=False)

    # The brand is refused, and because nothing creates its parent branch the
    # rest of that dataset's records fail too (contained per-record failures).
    assert outcome.failed >= 1
    brand_failure = next(item for item in outcome.failures if item[0] == "brand")
    assert brand_failure[2] == "CatalogImportError"
    assert (
        session.scalar(
            select(func.count())
            .select_from(Brand)
            .where(Brand.source_key.is_not(None), Brand.is_test_data.is_(False))
        )
        == 1
    )


def test_outsider_cannot_read_the_imported_catalog(
    world, tmp_path, make_client
) -> None:
    session = world.session
    _import(session, _dataset(ITEMS_V1, tmp_path), world.store_a.id, dry_run=False)
    branch = session.scalar(select(Branch))

    client = make_client(world.outsider)
    response = client.get(f"/partner/stores/{world.store_a.id}/branches/{branch.id}")
    assert response.status_code == 404
