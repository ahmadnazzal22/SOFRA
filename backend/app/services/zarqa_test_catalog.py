from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from datetime import time
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import select, text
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
from app.models.catalog_sources import (
    SourceCatalogItem,
    SourceMenu,
    SourceRestaurant,
)
from app.models.stores import Store
from app.services.catalog_source_import import ParsedSource, persist_catalog_source
from app.services.store_provisioning import provision_store_roles

_TEST_KEY_PREFIX = "zarqa-test-v1"
_TIMEZONE = "Asia/Amman"
_SERVICE_STATES = ("open", "closed", "unavailable")
_DELIVERY_FEES = (Decimal("0.750"), Decimal("1.000"), Decimal("1.250"))


def _normalized(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w]+", "", normalized, flags=re.UNICODE)


def _key(kind: str, *parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:32]
    return f"{_TEST_KEY_PREFIX}:{kind}:{digest}"


class ImportTargetError(RuntimeError):
    """Raised when an explicit store/branch target is invalid or inconsistent.

    Explicit targeting never falls back to another branch and never creates a
    Store or Branch: an unusable target is a hard error raised before any write.
    """


def _resolve_target_branch(
    session: Session,
    *,
    store_id: uuid.UUID | None,
    branch_id: uuid.UUID | None,
) -> Branch | None:
    """Validate an explicit import target, or return ``None`` for legacy mode.

    Both identifiers are required together: importing into a branch always names
    the store that must own it, so a mismatched pair fails instead of silently
    importing into the wrong branch.
    """
    if store_id is None and branch_id is None:
        return None
    if store_id is None or branch_id is None:
        raise ImportTargetError(
            "A branch-targeted import requires both store_id and branch_id."
        )
    if session.scalar(select(Store.id).where(Store.id == store_id)) is None:
        raise ImportTargetError("The target store does not exist.")
    branch = session.scalar(
        select(Branch).where(Branch.id == branch_id).with_for_update()
    )
    if branch is None:
        raise ImportTargetError("The target branch does not exist.")
    if branch.store_id != store_id:
        raise ImportTargetError(
            "The target branch does not belong to the target store."
        )
    return branch


def _get_or_create(
    session: Session,
    model: type[Any],
    key: str,
    values: dict[str, Any],
    *,
    replace_test_data: bool,
) -> tuple[Any, str]:
    row = session.scalar(
        select(model).where(model.test_data_key == key).with_for_update()
    )
    if row is None:
        row = model(test_data_key=key, **values)
        session.add(row)
        session.flush()
        return row, "created"
    if not replace_test_data:
        return row, "preserved"

    changed = False
    for field, value in values.items():
        if getattr(row, field) != value:
            setattr(row, field, value)
            changed = True
    if changed:
        session.flush()
    return row, "updated" if changed else "preserved"


def _coordinates(restaurant_key: str) -> tuple[float, float]:
    digest = hashlib.sha256(restaurant_key.encode("ascii")).digest()
    latitude_step = int.from_bytes(digest[:2], "big") % 21
    longitude_step = int.from_bytes(digest[2:4], "big") % 25
    latitude = 32.045 + latitude_step * 0.0025
    longitude = 36.045 + longitude_step * 0.003
    return round(latitude, 6), round(longitude, 6)


def _hours_for(restaurant: Any) -> tuple[list[dict[str, Any]], str]:
    if restaurant.hours_proposal:
        return list(restaurant.hours_proposal), "source_heuristic"
    return (
        [
            {
                "day_of_week": day,
                "opens_at": "10:00",
                "closes_at": "22:00",
                "overnight": False,
                "confirmed": False,
            }
            for day in range(7)
        ],
        "generic_test_default",
    )


def _upsert_test_hours(
    session: Session,
    branch: Branch,
    intervals: list[dict[str, Any]],
    source: str,
    *,
    replace_test_data: bool,
) -> tuple[int, int, int]:
    created = 0
    updated = 0
    preserved = 0
    if replace_test_data:
        existing_test_hours = session.scalars(
            select(BranchOpeningHour)
            .where(
                BranchOpeningHour.branch_id == branch.id,
                BranchOpeningHour.source.like("test_fixture%"),
                BranchOpeningHour.verification_status == "proposed",
                BranchOpeningHour.is_active.is_(True),
            )
            .with_for_update()
        )
        for existing in existing_test_hours:
            existing.is_active = False

    for interval in intervals:
        day = int(interval["day_of_week"])
        opens_at = time.fromisoformat(str(interval["opens_at"]))
        closes_at = time.fromisoformat(str(interval["closes_at"]))
        existing = session.scalar(
            select(BranchOpeningHour).where(
                BranchOpeningHour.branch_id == branch.id,
                BranchOpeningHour.day_of_week == day,
                BranchOpeningHour.opens_at == opens_at,
            )
        )
        if existing is not None:
            if (
                replace_test_data
                and existing.source.startswith("test_fixture")
                and existing.verification_status == "proposed"
                and (
                    existing.closes_at != closes_at
                    or not existing.is_active
                )
            ):
                existing.closes_at = closes_at
                existing.is_active = True
                updated += 1
                continue
            preserved += 1
            continue
        session.add(
            BranchOpeningHour(
                branch_id=branch.id,
                day_of_week=day,
                opens_at=opens_at,
                closes_at=closes_at,
                is_active=True,
                source=source,
                verification_status="proposed",
            )
        )
        created += 1
    session.flush()
    return created, updated, preserved


def _record_action(stats: dict[str, Any], entity: str, action: str) -> None:
    stats[f"{entity}_{action}"] += 1


def _retire_missing_test_rows(
    session: Session,
    active_keys: set[str],
    *,
    branch_ids: tuple[uuid.UUID, ...],
) -> dict[str, int]:
    """Deactivate importer-owned catalog rows that the source no longer contains.

    The scope is **structural and branch-bounded**: only rows inside
    ``branch_ids`` are considered, and only rows this importer owns (a row whose
    ``test_data_key`` carries the importer prefix). Brand, Store and Branch rows
    are never retired: an explicit target is not importer-owned, and in legacy
    mode retiring them could only be done with a global sweep, which is exactly
    the cross-restaurant behaviour this scope replaces. Operator-created rows
    (no importer key) are never touched.
    """
    retired = {
        "brands": 0,
        "stores": 0,
        "branches": 0,
        "menus": 0,
        "categories": 0,
        "items": 0,
        "branch_items": 0,
    }
    if not branch_ids:
        return retired

    importer_rows = f"{_TEST_KEY_PREFIX}:%"
    menus = list(
        session.scalars(
            select(Menu)
            .where(
                Menu.branch_id.in_(branch_ids),
                Menu.test_data_key.like(importer_rows),
            )
            .with_for_update()
        )
    )
    category_rows = list(
        session.scalars(
            select(Category)
            .join(Menu, Menu.id == Category.menu_id)
            .where(
                Menu.branch_id.in_(branch_ids),
                Category.test_data_key.like(importer_rows),
            )
            .with_for_update(of=Category)
        )
    )
    item_rows = list(
        session.scalars(
            select(Item)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .where(
                Menu.branch_id.in_(branch_ids),
                Item.test_data_key.like(importer_rows),
            )
            .with_for_update(of=Item)
        )
    )
    branch_item_rows = list(
        session.scalars(
            select(BranchItem)
            .where(
                BranchItem.branch_id.in_(branch_ids),
                BranchItem.test_data_key.like(importer_rows),
            )
            .with_for_update()
        )
    )

    for row, key, field, value in (
        *((row, "menus", "is_active", False) for row in menus),
        *((row, "categories", "is_active", False) for row in category_rows),
        *((row, "items", "is_active", False) for row in item_rows),
        *((row, "branch_items", "is_available", False) for row in branch_item_rows),
    ):
        if row.test_data_key in active_keys:
            continue
        setattr(row, field, value)
        retired[key] += 1
    session.flush()
    return retired


def import_zarqa_test_catalog(
    session: Session,
    source: ParsedSource,
    *,
    replace_test_data: bool = False,
    store_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Materialise a parsed source into the branch-scoped test catalog.

    Two modes, both restricted to ``sofra_test``:

    * **Legacy mode** (no target): Brand, Store and one Branch are derived from
      each source restaurant and created or updated as before.
    * **Branch-targeted mode** (``store_id`` + ``branch_id``): the catalog is
      written into an existing branch. Brand, Store and Branch are never created
      or modified; the branch must belong to the given store, and the source must
      describe exactly one restaurant. Derived keys are scoped to the branch, so
      the same item name in two branches of one store stays independent.

    ``replace_test_data`` deactivates importer-owned rows that the source no
    longer contains. Its scope is the branch subtree only — for targeted imports
    that single branch, for legacy imports the branches this source resolves to.
    It never sweeps other branches, other stores, or operator-created rows.
    """
    db_name = session.scalar(text("SELECT current_database()"))
    if not (isinstance(db_name, str) and (db_name == "sofra_test" or bool(
        re.match(r"^sofra_test_[a-z0-9_]+$", db_name)))):
        raise RuntimeError("Test catalog import is restricted to sofra_test.")
    if not source.restaurants:
        raise ValueError("The source contains no restaurant records.")

    target_branch = _resolve_target_branch(
        session, store_id=store_id, branch_id=branch_id
    )
    if target_branch is not None and len(source.restaurants) != 1:
        raise ImportTargetError(
            "A branch-targeted import requires a source with exactly one "
            f"restaurant; this source has {len(source.restaurants)}."
        )
    branch_scope = (
        _key("branch-target", str(target_branch.id))
        if target_branch is not None
        else ""
    )

    session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": 0x534F465241},
    )
    source_result = persist_catalog_source(session, source)
    source_restaurants = {
        row.id: row
        for row in session.scalars(
            select(SourceRestaurant).where(
                SourceRestaurant.batch_id == source_result.batch_id
            )
        )
    }
    source_menus = {
        row.id: row
        for row in session.scalars(
            select(SourceMenu).where(SourceMenu.batch_id == source_result.batch_id)
        )
    }
    source_items = {
        row.id: row
        for row in session.scalars(
            select(SourceCatalogItem).where(
                SourceCatalogItem.batch_id == source_result.batch_id
            )
        )
    }

    stats: dict[str, Any] = {
        "batch_id": str(source_result.batch_id),
        "replace_test_data": replace_test_data,
        "brands_created": 0,
        "brands_updated": 0,
        "brands_preserved": 0,
        "branches_created": 0,
        "branches_updated": 0,
        "branches_preserved": 0,
        "stores_created": 0,
        "stores_updated": 0,
        "stores_preserved": 0,
        "menus_created": 0,
        "menus_updated": 0,
        "menus_preserved": 0,
        "categories_created": 0,
        "categories_updated": 0,
        "categories_preserved": 0,
        "items_created": 0,
        "items_updated": 0,
        "items_preserved": 0,
        "branch_items_created": 0,
        "branch_items_updated": 0,
        "branch_items_preserved": 0,
        "rows_updated": 0,
        "rows_preserved": 0,
        "opening_hours_created": 0,
        "opening_hours_updated": 0,
        "opening_hours_preserved": 0,
        "hours_from_source_heuristics": 0,
        "hours_from_test_defaults": 0,
        "items_without_valid_price": [],
        "restaurant_details": [],
        "target_store_id": str(store_id) if store_id is not None else None,
        "target_branch_id": (
            str(target_branch.id) if target_branch is not None else None
        ),
        "replacement_scope": (
            "none"
            if not replace_test_data
            else ("branch" if target_branch is not None else "source_branches")
        ),
        "imported_branch_ids": [],
    }
    item_group: dict[uuid.UUID, list[Any]] = {}
    menu_group: dict[uuid.UUID, list[Any]] = {}
    active_keys: set[str] = set()
    for parsed_item in source.items:
        item_group.setdefault(parsed_item.restaurant_id, []).append(parsed_item)
    for parsed_menu in source.menus:
        menu_group.setdefault(parsed_menu.restaurant_id, []).append(parsed_menu)

    restaurant_name_occurrences: dict[str, int] = {}
    for index, restaurant in enumerate(source.restaurants):
        source_restaurant = source_restaurants.get(restaurant.id)
        if source_restaurant is None:
            raise RuntimeError(
                f"Missing persisted restaurant source row at line "
                f"{restaurant.source_line}: {restaurant.name}"
            )
        normalized_name = _normalized(restaurant.name)
        occurrence = restaurant_name_occurrences.get(normalized_name, 0)
        restaurant_name_occurrences[normalized_name] = occurrence + 1
        if target_branch is None:
            restaurant_key = _key("restaurant", normalized_name, str(occurrence))
        else:
            # Branch-targeted keys are scoped to the branch, so the same item
            # name in two branches of one store never collides or leaks.
            restaurant_key = _key(
                "restaurant", branch_scope, normalized_name, str(occurrence)
            )

        service_status = _SERVICE_STATES[index % len(_SERVICE_STATES)]
        latitude, longitude = _coordinates(restaurant_key)
        if target_branch is None:
            brand, brand_action = _get_or_create(
                session,
                Brand,
                _key("brand", restaurant_key),
                {
                    "name": restaurant.name[:160],
                    "description": None,
                    "review_status": "draft",
                    "is_active": False,
                    "is_test_data": True,
                    "source_restaurant_id": source_restaurant.id,
                },
                replace_test_data=replace_test_data,
            )
            active_keys.add(brand.test_data_key)
            _record_action(stats, "brands", brand_action)

            store, store_action = _get_or_create(
                session,
                Store,
                _key("store", restaurant_key),
                {"name": f"{restaurant.name[:145]} (اختبار)", "is_active": True},
                replace_test_data=replace_test_data,
            )
            active_keys.add(store.test_data_key)
            _record_action(stats, "stores", store_action)
            provision_store_roles(session, store.id)

            branch_key = _key("branch", restaurant_key, "zarqa", "1")
            branch, branch_action = _get_or_create(
                session,
                Branch,
                branch_key,
                {
                    "brand_id": brand.id,
                    "store_id": store.id,
                    "name": f"{restaurant.name[:130]} — فرع تجريبي 1",
                    "address": (
                        f"عنوان اختباري فقط — نقطة {index + 1}، "
                        "لا يمثل موقعاً حقيقياً"
                    ),
                    "timezone_name": _TIMEZONE,
                    "location": WKTElement(
                        f"POINT({longitude} {latitude})", srid=4326
                    ),
                    "city": "الزرقاء",
                    "district": f"منطقة اختبار {index + 1}",
                    "contact_label": None,
                    "is_test_data": True,
                    "test_data_retired": False,
                    "data_verification_status": "test_fixture",
                    "location_source": "synthetic_zarqa_grid_v1",
                    "test_service_status": service_status,
                    "delivery_radius_m": 7000,
                    "delivery_fee": _DELIVERY_FEES[index % len(_DELIVERY_FEES)],
                    "delivery_policy_source": "test_fixture",
                    "review_status": "draft",
                },
                replace_test_data=replace_test_data,
            )
            active_keys.add(branch.test_data_key)
            _record_action(stats, "branches", branch_action)
            branch_key_for_items = branch.test_data_key or branch_key
        else:
            # An explicit target already exists: Brand, Store and Branch are
            # never created or modified, and store roles are never re-provisioned.
            branch = target_branch
            branch_key_for_items = branch_scope
            stats["brands_preserved"] += 1
            stats["stores_preserved"] += 1
            stats["branches_preserved"] += 1
        if str(branch.id) not in stats["imported_branch_ids"]:
            stats["imported_branch_ids"].append(str(branch.id))

        proposed_hours, hours_basis = _hours_for(restaurant)
        stats[
            "hours_from_source_heuristics"
            if hours_basis == "source_heuristic"
            else "hours_from_test_defaults"
        ] += 1
        hours_created, hours_updated, hours_preserved = _upsert_test_hours(
            session,
            branch,
            proposed_hours,
            "test_fixture_source_heuristic"
            if hours_basis == "source_heuristic"
            else "test_fixture_generic_default",
            replace_test_data=replace_test_data,
        )
        stats["opening_hours_created"] += hours_created
        stats["opening_hours_updated"] += hours_updated
        stats["opening_hours_preserved"] += hours_preserved

        restaurant_menus = menu_group.get(restaurant.id, [])
        generated_placeholder_menu = not restaurant_menus
        if not restaurant_menus:
            restaurant_menus = [
                SimpleNamespace(
                    id=uuid.uuid5(restaurant.id, "test-placeholder-menu"),
                    name="قائمة اختبار — لا توجد قائمة موثقة",
                    source_line=restaurant.source_line,
                )
            ]
        menu_key_occurrences: dict[str, int] = {}
        menus_by_source_id: dict[uuid.UUID, Menu] = {}
        categories_by_menu_id: dict[uuid.UUID, Category] = {}
        for source_menu in restaurant_menus:
            persisted_menu = source_menus.get(source_menu.id)
            if persisted_menu is None and not generated_placeholder_menu:
                raise RuntimeError(
                    f"Missing persisted menu at line {source_menu.source_line}: "
                    f"{restaurant.name}"
                )
            normalized_menu = _normalized(source_menu.name)
            menu_occurrence = menu_key_occurrences.get(normalized_menu, 0)
            menu_key_occurrences[normalized_menu] = menu_occurrence + 1
            menu, menu_action = _get_or_create(
                session,
                Menu,
                _key(
                    "menu",
                    restaurant_key,
                    normalized_menu,
                    str(menu_occurrence),
                ),
                {
                    "branch_id": branch.id,
                    "name": source_menu.name[:120],
                    "description": None,
                    "sort_order": len(menus_by_source_id),
                    "is_active": True,
                    "source_menu_id": (
                        persisted_menu.id if persisted_menu is not None else None
                    ),
                },
                replace_test_data=replace_test_data,
            )
            active_keys.add(menu.test_data_key)
            _record_action(stats, "menus", menu_action)
            menus_by_source_id[source_menu.id] = menu
            category, category_action = _get_or_create(
                session,
                Category,
                _key("category", menu.test_data_key or ""),
                {
                    "menu_id": menu.id,
                    "name": "غير مصنف — المصدر لا يحدد أقساماً",
                    "description": "مجموعة تقنية للاختبار، وليست قسماً من المصدر.",
                    "sort_order": 0,
                    "is_active": True,
                    "classification_source": "test_unclassified",
                },
                replace_test_data=replace_test_data,
            )
            active_keys.add(category.test_data_key)
            _record_action(stats, "categories", category_action)
            categories_by_menu_id[source_menu.id] = category

        default_source_menu_id = restaurant_menus[0].id
        item_occurrences: dict[str, int] = {}
        for item_order, parsed_item in enumerate(item_group.get(restaurant.id, [])):
            persisted_item = source_items.get(parsed_item.id)
            if persisted_item is None:
                raise RuntimeError(
                    f"Missing persisted item at line {parsed_item.source_line}: "
                    f"{restaurant.name}"
                )
            source_menu_id = parsed_item.menu_id or default_source_menu_id
            menu = menus_by_source_id.get(source_menu_id)
            if menu is None:
                source_menu_id = default_source_menu_id
                menu = menus_by_source_id[source_menu_id]
            category = categories_by_menu_id[source_menu_id]
            source_first_line = parsed_item.source_raw.splitlines()[0].strip()
            item_label = parsed_item.source_label or source_first_line
            if not item_label:
                item_label = f"عنصر من المصدر — سطر {parsed_item.source_line}"
            normalized_label = _normalized(item_label)
            item_occurrence = item_occurrences.get(normalized_label, 0)
            item_occurrences[normalized_label] = item_occurrence + 1
            item_key = _key(
                "item",
                restaurant_key,
                normalized_label,
                str(item_occurrence),
            )
            item, item_action = _get_or_create(
                session,
                Item,
                item_key,
                {
                    "category_id": category.id,
                    "name": item_label[:160],
                    "description": parsed_item.source_body or None,
                    "image_url": None,
                    "sort_order": item_order,
                    "is_active": True,
                    "source_item_id": persisted_item.id,
                },
                replace_test_data=replace_test_data,
            )
            active_keys.add(item.test_data_key)
            _record_action(stats, "items", item_action)

            if (
                parsed_item.price_parse_status != "parsed"
                or parsed_item.price_amount is None
                or parsed_item.currency != "JOD"
            ):
                stats["items_without_valid_price"].append(
                    {
                        "restaurant": restaurant.name,
                        "source_line": parsed_item.source_line,
                        "source_label": parsed_item.source_label,
                        "price_status": parsed_item.price_parse_status,
                    }
                )
                continue
            available = service_status == "open" and (
                int.from_bytes(
                    hashlib.sha256(str(parsed_item.id).encode("ascii")).digest()[:2],
                    "big",
                )
                % 10
                != 0
            )
            branch_item, branch_item_action = _get_or_create(
                session,
                BranchItem,
                _key("branch_item", branch_key_for_items, item_key),
                {
                    "branch_id": branch.id,
                    "item_id": item.id,
                    "price": parsed_item.price_amount,
                    "currency": parsed_item.currency,
                    "is_available": available,
                    "source_item_id": persisted_item.id,
                },
                replace_test_data=replace_test_data,
            )
            active_keys.add(branch_item.test_data_key)
            _record_action(stats, "branch_items", branch_item_action)

        stats["restaurant_details"].append(
            {
                "restaurant": restaurant.name,
                "source_line": restaurant.source_line,
                "source_menu_count": len(restaurant_menus),
                "source_item_count": len(item_group.get(restaurant.id, [])),
                "branch_service_status": service_status,
                "hours_basis": hours_basis,
            }
        )

    if replace_test_data:
        stats["retired_rows"] = _retire_missing_test_rows(
            session,
            active_keys,
            branch_ids=tuple(
                uuid.UUID(value) for value in stats["imported_branch_ids"]
            ),
        )
    stats["rows_updated"] = sum(
        stats[f"{entity}_updated"]
        for entity in (
            "brands",
            "stores",
            "branches",
            "menus",
            "categories",
            "items",
            "branch_items",
        )
    )
    stats["rows_preserved"] = sum(
        stats[f"{entity}_preserved"]
        for entity in (
            "brands",
            "stores",
            "branches",
            "menus",
            "categories",
            "items",
            "branch_items",
        )
    )
    stats["source_restaurants"] = len(source.restaurants)
    stats["source_menus"] = len(source.menus)
    stats["source_items"] = len(source.items)
    stats["items_missing_or_invalid_price_count"] = len(
        stats["items_without_valid_price"]
    )
    return stats
