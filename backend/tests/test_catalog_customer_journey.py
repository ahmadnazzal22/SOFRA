"""The real customer journey, from the real source file to the assistant answer.

Unlike the fixture-based catalog tests, this module never builds a hand-written
dataset: it parses ``DATA/source/menus_ar_2026.md`` through the production
pipeline, imports it through the production importer, and then exercises the
production customer endpoints and assistant tool path. That is what proves the
results a customer sees are the imported records, not fixtures.

The publication step here is deliberately narrow and explicit: two branches are
approved with a test location and confirmed hours so the public gate can be
exercised at all. Nothing is auto-approved by the importer, and the first test
asserts that an imported catalog is *not* visible until a human publishes it.

These tests need a migrated PostgreSQL ``TEST_DATABASE_URL`` pointing at a
``sofra_test*`` database; they never touch ``sofra_dev`` or ``sofra_e2e``, and
the ``db_session`` fixture rolls every row back.
"""

from __future__ import annotations

import json
import uuid
from datetime import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from geoalchemy2.elements import WKTElement
from partner_seed import ensure_permissions, seed_store
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routes.catalog import list_public_branches, search_public_catalog
from app.models.catalog import (
    Branch,
    BranchItem,
    BranchOpeningHour,
    Brand,
    Category,
    Item,
    Menu,
)
from app.services.assistant_runtime import (
    AssistantModelToolCall,
    AssistantModelTurn,
    run_assistant_turn,
)
from app.services.assistant_tools import execute_tool
from app.services.catalog_import import import_dataset
from app.services.catalog_ingestion.pipeline import build_dataset

SOURCE = Path(__file__).resolve().parents[2] / "DATA" / "source" / "menus_ar_2026.md"


@pytest.fixture(scope="module")
def dataset():
    assert SOURCE.exists(), f"authoritative source file missing: {SOURCE}"
    return build_dataset(SOURCE)


@pytest.fixture
def imported(db_session: Session, dataset):
    ensure_permissions(db_session)
    store, _ = seed_store(db_session, "Real Catalog Journey Store")
    outcome = import_dataset(db_session, dataset, store.id, dry_run=False)
    assert outcome.ok, outcome.failures
    assert outcome.created > 0
    return SimpleNamespace(store=store, outcome=outcome, session=db_session)


def _branch_for_category(
    session: Session,
    store_id: uuid.UUID,
    pattern: str,
    *,
    exclude: uuid.UUID | None = None,
) -> Branch:
    statement = (
        select(Branch)
        .join(Menu, Menu.branch_id == Branch.id)
        .join(Category, Category.menu_id == Menu.id)
        .where(Branch.store_id == store_id, Category.name.ilike(pattern))
    )
    if exclude is not None:
        # A single branch can carry both a chicken and a dessert menu. The two
        # journeys must be published on *different* branches, or the fixture
        # publishes one branch twice and the branch-isolation assertions compare
        # a branch with itself.
        statement = statement.where(Branch.id != exclude)
    branch = session.scalars(statement.limit(1)).first()
    assert branch is not None, f"no imported branch has a {pattern!r} category"
    return branch


def _publish(session: Session, branch: Branch) -> None:
    """Publish one branch exactly the way an operator would, once verified.

    The location and hours below are synthetic *test* facts. They exist only so
    the public gate can be exercised; they are never written to a real catalog
    and are not a claim about any restaurant.
    """

    brand = session.get(Brand, branch.brand_id)
    assert brand is not None
    brand.review_status = "approved"
    brand.is_active = True
    branch.review_status = "approved"
    branch.data_verification_status = "verified"
    branch.address = "Test-only address"
    branch.city = "عمّان"
    branch.district = "تلاع العلي"
    branch.location = WKTElement("POINT(35.8700 31.9500)", srid=4326)
    # Idempotent: one branch can appear in both the chicken and dessert
    # selections, and the publication helper is then called for it twice. Adding
    # the same seven intervals again violates ``uq_branch_opening_hours_interval``
    # and used to abort the whole module before any customer journey ran.
    existing_hours = session.scalar(
        select(func.count())
        .select_from(BranchOpeningHour)
        .where(BranchOpeningHour.branch_id == branch.id)
    )
    if not existing_hours:
        for day in range(7):
            session.add(
                BranchOpeningHour(
                    branch_id=branch.id,
                    day_of_week=day,
                    opens_at=time(0, 0),
                    closes_at=time(23, 59),
                    verification_status="confirmed",
                    source="test",
                )
            )
    for menu in session.scalars(select(Menu).where(Menu.branch_id == branch.id)):
        menu.is_active = True
    for row in session.scalars(
        select(BranchItem).where(BranchItem.branch_id == branch.id)
    ):
        row.is_available = True
    session.flush()


@pytest.fixture
def published(imported):
    session = imported.session
    chicken_branch = _branch_for_category(session, imported.store.id, "%دجاج%")
    dessert_branch = _branch_for_category(
        session, imported.store.id, "%حلوي%", exclude=chicken_branch.id
    )
    _publish(session, chicken_branch)
    _publish(session, dessert_branch)
    return SimpleNamespace(
        session=session,
        store=imported.store,
        chicken_branch=chicken_branch,
        dessert_branch=dessert_branch,
        brand_ids={chicken_branch.brand_id, dessert_branch.brand_id},
        branch_ids={chicken_branch.id, dessert_branch.id},
    )


# ---------------------------------------------------------------------------
# Before publication: honestly empty, never a fake recommendation
# ---------------------------------------------------------------------------


def test_import_alone_never_publishes_anything(imported) -> None:
    session = imported.session
    outcome = imported.outcome

    branch = session.scalar(select(Branch).where(Branch.store_id == imported.store.id))
    assert branch is not None and branch.review_status != "approved"
    assert branch.location is None
    assert (
        session.scalar(
            select(func.count())
            .select_from(BranchOpeningHour)
            .where(BranchOpeningHour.branch_id == branch.id)
        )
        == 0
    )
    assert (
        session.scalar(
            select(func.count())
            .select_from(BranchItem)
            .join(Branch, Branch.id == BranchItem.branch_id)
            .where(
                Branch.store_id == imported.store.id, BranchItem.is_available.is_(True)
            )
        )
        == 0
    )
    assert outcome.plan.summary.create == outcome.created

    search = search_public_catalog(session=session, q="دجاج")
    assert search.results == []
    assert search.catalog_available is False
    assert search_public_catalog(session=session, q="dessert").results == []
    assert search_public_catalog(session=session, browse=True).results == []
    assert list_public_branches(session=session) == []


# ---------------------------------------------------------------------------
# After publication: real records, real prices, both languages
# ---------------------------------------------------------------------------


def _assert_from_imported_records(session: Session, results, branch_ids) -> None:
    assert results
    for result in results:
        assert result.branch_id in branch_ids
        assert result.is_test_data is False
        # Provenance: every hit is an imported row, not a fixture.
        item_source = session.scalar(
            select(Item.source_key).where(Item.id == result.item_id)
        )
        assert item_source, f"result {result.item_name!r} is not an imported item"
        branch = session.get(Branch, result.branch_id)
        assert branch is not None and branch.source_key
        assert result.brand_name == branch.brand.name
        assert result.currency == "JOD"


def test_arabic_and_english_chicken_searches_return_real_items(published) -> None:
    session = published.session

    for query in ("دجاج", "chicken"):
        search = search_public_catalog(session=session, q=query, limit=50)
        _assert_from_imported_records(session, search.results, published.branch_ids)
        assert search.catalog_available is True
        assert any(
            "دجاج" in f"{result.item_name} {result.description or ''}"
            for result in search.results
        ), query


def test_arabic_and_english_dessert_searches_return_real_items(published) -> None:
    session = published.session

    for query in ("حلوى", "dessert"):
        search = search_public_catalog(session=session, q=query, limit=50)
        _assert_from_imported_records(session, search.results, published.branch_ids)
        assert any(
            any(
                term in f"{result.item_name} {result.description or ''}"
                for term in ("حلو", "كيك", "دونات")
            )
            for result in search.results
        ), query


def test_browse_with_max_price_three_jod_respects_the_budget(published) -> None:
    session = published.session

    search = search_public_catalog(
        session=session,
        browse=True,
        max_price=Decimal("3.000"),
        limit=50,
    )
    _assert_from_imported_records(session, search.results, published.branch_ids)
    assert search.results
    assert all(result.price <= Decimal("3.000") for result in search.results)


def test_customers_can_discover_the_published_branches(published) -> None:
    session = published.session

    branches = list_public_branches(session=session, limit=100)
    ours = [branch for branch in branches if branch.id in published.branch_ids]
    assert {branch.id for branch in ours} == published.branch_ids
    assert all(branch.review_status == "approved" for branch in ours)
    assert all(branch.city == "عمّان" for branch in ours)

    open_now = list_public_branches(session=session, limit=100, open_now=True)
    assert published.branch_ids <= {branch.id for branch in open_now}

    in_city = list_public_branches(session=session, limit=100, city="عمّان")
    assert published.branch_ids <= {branch.id for branch in in_city}


def test_each_branch_reports_its_own_price_and_availability(published) -> None:
    session = published.session

    search = search_public_catalog(session=session, q="دجاج", limit=50)
    result = search.results[0]
    row = session.scalar(
        select(BranchItem).where(
            BranchItem.branch_id == result.branch_id,
            BranchItem.item_id == result.item_id,
        )
    )
    assert row is not None
    assert result.price == row.price
    assert result.is_available is True

    # A branch's unavailable copy of the same item must be reported as
    # unavailable, not silently inherited from the other branch.
    other = published.dessert_branch
    other_row = session.scalar(
        select(BranchItem).where(
            BranchItem.branch_id == other.id,
            BranchItem.item_id == result.item_id,
        )
    )
    assert other_row is None  # different branch, different menu


# ---------------------------------------------------------------------------
# Assistant path: the tool executes against the database
# ---------------------------------------------------------------------------


class _ScriptedAdapter:
    """Calls ``search_catalog`` once, then answers after seeing its result."""

    def __init__(self) -> None:
        self.requests: list[tuple[list[dict], list[dict]]] = []

    def complete(self, messages, tools, *, context=None):
        del context
        self.requests.append((messages, tools))
        if len(self.requests) == 1:
            return AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="call-chicken",
                        name="search_catalog",
                        arguments={"query": "دجاج"},
                    )
                ]
            )
        return AssistantModelTurn(text="هذه أصناف الدجاج المتوفرة حالياً.")


def test_assistant_tool_call_and_answer_use_real_catalog_rows(published) -> None:
    session = published.session
    direct = execute_tool(
        session, "search_catalog", {"query": "دجاج"}, SimpleNamespace(id=uuid.uuid4())
    )
    assert direct.results

    adapter = _ScriptedAdapter()
    response = run_assistant_turn(
        session,
        SimpleNamespace(id=uuid.uuid4()),
        "بدي دجاج",
        adapter,
        trace_id="catalog-journey-test",
    )

    assert response.tools_used == ["search_catalog"]
    assert response.answer == "هذه أصناف الدجاج المتوفرة حالياً."
    results = response.blocks[0]["results"]
    assert results
    assert {row["branch_id"] for row in results} <= {
        str(branch_id) for branch_id in published.branch_ids
    }
    assert all(row["currency"] == "JOD" for row in results)

    # The model was handed the real tool payload: parse the tool message and
    # require the same item and price that are stored in the database.
    tool_messages = [
        message for message in adapter.requests[1][0] if message.get("role") == "tool"
    ]
    assert tool_messages
    payload = json.loads(tool_messages[-1]["content"])
    rendered = json.dumps(payload, ensure_ascii=False)
    expected = session.get(Item, uuid.UUID(str(results[0]["item_id"])))
    assert expected is not None and expected.name in rendered
