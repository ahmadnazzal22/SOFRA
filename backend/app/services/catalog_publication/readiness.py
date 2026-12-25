"""Publication readiness: what still blocks a branch from the public catalog.

The rules here mirror the predicates the customer-facing endpoints actually
apply, so a branch reported as ``publicly_visible`` is one a customer search can
reach, and a blocked branch lists the exact requirement it fails.

Approval is not simulated: the evaluator never sets a review status, a location
or availability. It only reports the difference between the stored state and the
state the public gates require.

Blockers (each one alone hides the branch from customers):

``store_inactive``        the owning store is disabled
``test_data``             the row is a test fixture, excluded from the real catalog
``brand_not_approved``    brand review status is not ``approved``
``brand_inactive``        brand is not active
``branch_not_approved``   branch review status is not ``approved``
``location_missing``      no verified coordinates, so approval is refused
``opening_hours_missing`` no active *confirmed* hours, so approval is refused
``no_active_menu``        every menu is inactive, so item search joins nothing
``no_available_items``    no active item in an active menu is marked available

Warnings (visible, but worth fixing):

``city_missing``          branch city is empty, so city filters cannot match
``district_missing``      branch district is empty
``items_missing_price``   active-menu items without a branch price
``items_unavailable``     priced items not yet marked available
``menu_chain_inactive``   some menus are inactive while others are active
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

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

BLOCKER_CODES: tuple[str, ...] = (
    "test_data",
    "store_inactive",
    "brand_not_approved",
    "brand_inactive",
    "branch_not_approved",
    "location_missing",
    "opening_hours_missing",
    "no_active_menu",
    "no_available_items",
)

_BLOCKER_MESSAGES: dict[str, str] = {
    "test_data": "test fixture rows are never part of the real public catalog",
    "store_inactive": "the owning store is not active",
    "brand_not_approved": "brand review status is not 'approved'",
    "brand_inactive": "brand is not active",
    "branch_not_approved": "branch review status is not 'approved'",
    "location_missing": "no verified branch location (coordinates)",
    "opening_hours_missing": "no active confirmed opening-hours interval",
    "no_active_menu": "no active menu on this branch",
    "no_available_items": "no available item in an active menu",
}


@dataclass(frozen=True)
class BranchPublicationFacts:
    """Everything the public gate needs to know about one branch.

    Plain values only: the evaluator has no ORM or session dependency, so a test
    can state a catalog state directly and assert the diagnosis.
    """

    branch_id: str
    branch_name: str
    brand_id: str
    brand_name: str
    store_id: str
    store_name: str
    branch_review_status: str
    brand_review_status: str
    brand_is_active: bool
    store_is_active: bool
    has_location: bool
    city: str | None
    district: str | None
    confirmed_opening_hours: int
    total_menus: int
    active_menus: int
    active_menu_items: int
    priced_items: int
    available_items: int
    is_test_data: bool = False
    source_key: str | None = None


@dataclass(frozen=True)
class BranchReadiness:
    """The diagnosis for one branch."""

    facts: BranchPublicationFacts
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def publicly_visible(self) -> bool:
        return not self.blockers

    @property
    def blocker_details(self) -> tuple[str, ...]:
        return tuple(f"{code}: {_BLOCKER_MESSAGES[code]}" for code in self.blockers)

    def to_dict(self) -> dict[str, Any]:
        f = self.facts
        return {
            "branch_id": f.branch_id,
            "branch_name": f.branch_name,
            "brand_id": f.brand_id,
            "brand_name": f.brand_name,
            "store_id": f.store_id,
            "store_name": f.store_name,
            "source_key": f.source_key,
            "branch_review_status": f.branch_review_status,
            "brand_review_status": f.brand_review_status,
            "brand_is_active": f.brand_is_active,
            "store_is_active": f.store_is_active,
            "has_location": f.has_location,
            "city": f.city,
            "district": f.district,
            "confirmed_opening_hours": f.confirmed_opening_hours,
            "menus": {"total": f.total_menus, "active": f.active_menus},
            "items": {
                "active_menu_items": f.active_menu_items,
                "priced": f.priced_items,
                "available": f.available_items,
            },
            "is_test_data": f.is_test_data,
            "publicly_visible": self.publicly_visible,
            "blockers": list(self.blockers),
            "blocker_details": list(self.blocker_details),
            "warnings": list(self.warnings),
        }


def _is_blank(value: str | None) -> bool:
    return value is None or not value.strip()


def evaluate_branch(facts: BranchPublicationFacts) -> BranchReadiness:
    """Return the blockers and warnings for a branch.

    The order of ``blockers`` is fixed (see :data:`BLOCKER_CODES`) so reports are
    stable and diffable.
    """

    blockers: list[str] = []
    if facts.is_test_data:
        blockers.append("test_data")
    if not facts.store_is_active:
        blockers.append("store_inactive")
    if facts.brand_review_status != "approved":
        blockers.append("brand_not_approved")
    if not facts.brand_is_active:
        blockers.append("brand_inactive")
    if facts.branch_review_status != "approved":
        blockers.append("branch_not_approved")
    if not facts.has_location:
        blockers.append("location_missing")
    if facts.confirmed_opening_hours < 1:
        blockers.append("opening_hours_missing")
    if facts.active_menus < 1:
        blockers.append("no_active_menu")
    if facts.available_items < 1:
        blockers.append("no_available_items")

    warnings: list[str] = []
    if _is_blank(facts.city):
        warnings.append("city_missing")
    if _is_blank(facts.district):
        warnings.append("district_missing")
    if facts.active_menus and facts.priced_items < facts.active_menu_items:
        warnings.append("items_missing_price")
    if facts.priced_items > facts.available_items:
        warnings.append("items_unavailable")
    if facts.active_menus and facts.active_menus < facts.total_menus:
        warnings.append("menu_chain_inactive")

    return BranchReadiness(
        facts=facts, blockers=tuple(blockers), warnings=tuple(warnings)
    )


@dataclass(frozen=True)
class CatalogReadiness:
    """The whole catalog's publication state for one database (or store)."""

    generated_at: datetime
    store_id: str | None
    branches: tuple[BranchReadiness, ...] = ()
    brands: dict[str, int] = field(default_factory=dict)

    @property
    def visible_branches(self) -> tuple[BranchReadiness, ...]:
        return tuple(row for row in self.branches if row.publicly_visible)

    def blocker_counts(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for row in self.branches:
            counts.update(row.blockers)
        return {code: counts.get(code, 0) for code in BLOCKER_CODES}

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at.isoformat(),
            "store_id": self.store_id,
            "brands": self.brands,
            "summary": {
                "branches": len(self.branches),
                "publicly_visible_branches": len(self.visible_branches),
                "blockers_by_code": self.blocker_counts(),
            },
            "branches": [row.to_dict() for row in self.branches],
        }


def _visible_item_subquery(*, available: bool):
    """Items that a customer can actually reach through an active menu chain."""

    statement = (
        select(func.count())
        .select_from(BranchItem)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            BranchItem.branch_id == Branch.id,
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            BranchItem.price > 0,
        )
    )
    if available:
        statement = statement.where(BranchItem.is_available.is_(True))
    return statement.scalar_subquery()


def collect_readiness(
    session: Session, *, store_id: uuid.UUID | None = None
) -> CatalogReadiness:
    """Read the catalog's publication state with `SELECT`s only."""

    confirmed_hours = (
        select(func.count())
        .select_from(BranchOpeningHour)
        .where(
            BranchOpeningHour.branch_id == Branch.id,
            BranchOpeningHour.is_active.is_(True),
            BranchOpeningHour.verification_status == "confirmed",
        )
        .scalar_subquery()
    )
    total_menus = (
        select(func.count())
        .select_from(Menu)
        .where(Menu.branch_id == Branch.id)
        .scalar_subquery()
    )
    active_menus = (
        select(func.count())
        .select_from(Menu)
        .where(Menu.branch_id == Branch.id, Menu.is_active.is_(True))
        .scalar_subquery()
    )
    active_menu_items = (
        select(func.count())
        .select_from(BranchItem)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            BranchItem.branch_id == Branch.id,
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
        )
        .scalar_subquery()
    )

    statement = (
        select(
            Branch.id,
            Branch.name,
            Branch.review_status,
            Branch.source_key,
            Branch.is_test_data,
            Branch.city,
            Branch.district,
            Branch.location.is_not(None),
            Brand.id,
            Brand.name,
            Brand.review_status,
            Brand.is_active,
            Store.id,
            Store.name,
            Store.is_active,
            confirmed_hours.label("confirmed_hours"),
            total_menus.label("total_menus"),
            active_menus.label("active_menus"),
            active_menu_items.label("active_menu_items"),
            _visible_item_subquery(available=False).label("priced_items"),
            _visible_item_subquery(available=True).label("available_items"),
        )
        .join(Brand, Brand.id == Branch.brand_id)
        .join(Store, Store.id == Branch.store_id)
        .order_by(Store.name, Brand.name, Branch.name)
    )
    if store_id is not None:
        statement = statement.where(Branch.store_id == store_id)

    rows = session.execute(statement).all()
    branches = tuple(
        evaluate_branch(
            BranchPublicationFacts(
                branch_id=str(branch_id),
                branch_name=branch_name,
                brand_id=str(brand_id),
                brand_name=brand_name,
                store_id=str(row_store_id),
                store_name=store_name,
                branch_review_status=branch_review_status,
                brand_review_status=brand_review_status,
                brand_is_active=bool(brand_is_active),
                store_is_active=bool(store_is_active),
                has_location=bool(has_location),
                city=city,
                district=district,
                confirmed_opening_hours=int(confirmed or 0),
                total_menus=int(total or 0),
                active_menus=int(active or 0),
                active_menu_items=int(active_items or 0),
                priced_items=int(priced or 0),
                available_items=int(available or 0),
                is_test_data=bool(is_test_data),
                source_key=source_key,
            )
        )
        for (
            branch_id,
            branch_name,
            branch_review_status,
            source_key,
            is_test_data,
            city,
            district,
            has_location,
            brand_id,
            brand_name,
            brand_review_status,
            brand_is_active,
            row_store_id,
            store_name,
            store_is_active,
            confirmed,
            total,
            active,
            active_items,
            priced,
            available,
        ) in rows
    )

    brand_statement = select(Brand.review_status, Brand.is_active)
    if store_id is not None:
        brand_statement = brand_statement.where(
            Brand.id.in_(select(Branch.brand_id).where(Branch.store_id == store_id))
        )
    brand_rows = list(session.execute(brand_statement).all())

    return CatalogReadiness(
        generated_at=datetime.now(timezone.utc),
        store_id=str(store_id) if store_id is not None else None,
        branches=branches,
        brands={
            "total": len(brand_rows),
            "approved": sum(1 for status, _ in brand_rows if status == "approved"),
            "active": sum(1 for _, active in brand_rows if active),
        },
    )
