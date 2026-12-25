"""SQLAlchemy implementation of the pipeline's ``CatalogWriter`` contract.

Responsibilities, and deliberately nothing else:

* **snapshot()** — read every imported row (``source_key IS NOT NULL``) and
  return exactly the dataset payload it was built from, plus the set of keys a
  human owns. Returning the stored payload verbatim is what makes the plan's
  idempotency check exact: no float/text/numeric round-trip can invent a diff.
* **upsert()** — create or update one row from a dataset payload, resolving
  parents by their ``source_key`` and never touching an edited row. Updates
  change descriptive content only: review status, activation, verification and
  availability are written once at creation and then owned by the operator, so
  a data refresh can never silently unpublish a live catalog.

Every upsert runs inside a SAVEPOINT. ``apply_plan`` records per-action
failures and continues; with a raw session a single failed flush would leave the
transaction unusable, so the savepoint is what makes that containment real.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Branch,
    BranchItem,
    Brand,
    Category,
    Item,
    Menu,
)
from app.services.catalog_ingestion.plan import (
    ENTITY_ORDER,
    NEVER_CLEAR_WHEN_NULL,
    Snapshot,
)


class CatalogImportError(RuntimeError):
    """Raised when a payload cannot be mapped onto the catalog safely."""


_ENTITY_MODEL: dict[str, type[Any]] = {
    "brand": Brand,
    "branch": Branch,
    "menu": Menu,
    "category": Category,
    "item": Item,
    "price": BranchItem,
}

# Fields the source keeps owning on every import: descriptive menu content.
# Anything not listed is either derived (ids, timestamps), owned by the partner
# (availability, opening hours, delivery) or stored only as the payload for
# provenance.
_SOURCE_OWNED_FIELDS: dict[str, tuple[str, ...]] = {
    "brand": ("name", "name_en"),
    "branch": ("name", "address", "city", "district", "timezone_name"),
    "menu": ("name", "name_en", "description", "sort_order"),
    "category": ("name", "name_en", "sort_order", "classification_source"),
    "item": ("name", "name_en", "description", "image_url", "sort_order"),
}

# Decisions that are written once, when the row is created, and then belong to
# the operator forever. A later import must never reset an approved brand or
# branch back to ``draft``, deactivate an activated menu, or clear the
# verification a reviewer recorded: doing so silently unpublishes a live
# catalog on the next data refresh. These values are only *defaults* for a new
# row.
_CREATE_ONLY_FIELDS: dict[str, tuple[str, ...]] = {
    "brand": ("review_status", "is_active"),
    "branch": ("review_status", "data_verification_status"),
    "menu": ("is_active",),
}


_DEFAULT_TIMEZONE = "Asia/Amman"


def _decimal(value: Any, field_name: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError) as exc:  # pragma: no cover - defensive
        raise CatalogImportError(f"{field_name} is not a number: {value!r}") from exc


class SqlCatalogWriter:
    """Write a catalog dataset into the SOFRA catalog for one store."""

    def __init__(self, session: Session, store_id: uuid.UUID) -> None:
        self.session = session
        self.store_id = store_id

    # ------------------------------------------------------------------ read

    def snapshot(self) -> Snapshot:
        """Return the imported catalog as the pipeline's comparison snapshot."""
        records: dict[str, dict[str, Mapping[str, Any]]] = {
            entity: {} for entity in ENTITY_ORDER
        }
        verified: set[str] = set()

        for entity, model in _ENTITY_MODEL.items():
            rows = self.session.execute(
                select(
                    model.source_key,
                    model.source_payload,
                    model.manually_edited_at,
                ).where(model.source_key.is_not(None))
            ).all()
            for key, payload, edited_at in rows:
                if not isinstance(payload, dict):
                    continue
                records[entity][key] = payload
                if edited_at is not None:
                    verified.add(key)

        # A branch marked verified through the explicit verification channel is
        # protected even if nobody has edited it since the import.
        verified.update(
            key
            for key in self.session.scalars(
                select(Branch.source_key).where(
                    Branch.source_key.is_not(None),
                    Branch.data_verification_status == "verified",
                )
            )
        )
        return Snapshot(records, frozenset(verified))

    # ----------------------------------------------------------------- write

    def upsert(self, entity: str, key: str, payload: Mapping[str, Any]) -> str:
        """Create or update one row; ``"created"`` / ``"updated"``."""
        model = _ENTITY_MODEL.get(entity)
        if model is None:
            raise CatalogImportError(f"unknown catalog entity {entity!r}")

        with self.session.begin_nested():
            row = self.session.scalar(select(model).where(model.source_key == key))
            if row is None:
                row = self._create(entity, key, payload)
                self.session.add(row)
                self.session.flush()
                return "created"

            if getattr(row, "manually_edited_at", None) is not None:
                # Belt and braces: the plan already turns these into conflicts.
                raise CatalogImportError(
                    f"{entity} {key} was edited by a human; refusing to overwrite"
                )
            self._assert_store_scope(entity, row)
            self._update(entity, row, payload)
            row.source_payload = dict(payload)
            self.session.flush()
            return "updated"

    # ------------------------------------------------------------- internals

    def _assert_store_scope(self, entity: str, row: Any) -> None:
        """Refuse to update a row that belongs to a different store.

        Brands are shared catalog entries, so they are not store-scoped. Every
        other entity resolves to exactly one store through its branch; an
        import must never move or rewrite another store's catalog.
        """
        if entity == "brand":
            return
        if entity == "branch":
            belongs = row.store_id == self.store_id
        else:
            statement = select(Branch.store_id)
            if entity == "price":
                statement = statement.where(Branch.id == row.branch_id)
            elif entity == "menu":
                statement = statement.join(Menu, Menu.branch_id == Branch.id).where(
                    Menu.id == row.id
                )
            elif entity == "category":
                statement = (
                    statement.join(Menu, Menu.branch_id == Branch.id)
                    .join(Category, Category.menu_id == Menu.id)
                    .where(Category.id == row.id)
                )
            else:  # item
                statement = (
                    statement.join(Menu, Menu.branch_id == Branch.id)
                    .join(Category, Category.menu_id == Menu.id)
                    .join(Item, Item.category_id == Category.id)
                    .where(Item.id == row.id)
                )
            belongs = self.session.scalar(statement) == self.store_id
        if not belongs:
            raise CatalogImportError(
                f"{entity} {row.source_key} belongs to another store"
            )

    def _parent(self, entity: str, key: Any, store_scoped: bool = False) -> Any:
        model = _ENTITY_MODEL[entity]
        if not isinstance(key, str) or not key:
            raise CatalogImportError(f"missing parent {entity} key in payload")
        statement = select(model).where(model.source_key == key)
        if store_scoped:
            statement = statement.where(model.store_id == self.store_id)
        parent = self.session.scalar(statement)
        if parent is None:
            raise CatalogImportError(f"parent {entity} {key} is not imported yet")
        return parent

    def _create(self, entity: str, key: str, payload: Mapping[str, Any]) -> Any:
        if entity == "brand":
            name = str(payload.get("name") or "").strip()
            collision = self.session.scalar(
                select(Brand.id)
                .where(
                    func.btrim(Brand.name) == name,
                    Brand.source_key.is_distinct_from(key),
                    # Fixture brands (``is_test_data``) are seeded demo/test rows,
                    # not authoritative catalog. Letting one block a real import
                    # made a dataset import fail on every database seeded by a
                    # test fixture; only a real same-named brand is a genuine
                    # duplicate worth refusing.
                    Brand.is_test_data.is_(False),
                )
                .limit(1)
            )
            if collision is not None:
                # A differently-keyed brand with the same name is almost always
                # a re-parse that produced new keys. Creating it would duplicate
                # a restaurant instead of updating it.
                raise CatalogImportError(
                    f"a brand named {name!r} already exists ({collision}); "
                    "refusing to create a duplicate"
                )
            return Brand(
                name=payload["name"],
                name_en=payload.get("name_en"),
                review_status=payload.get("review_status") or "pending_review",
                is_active=bool(payload.get("is_active", False)),
                source_key=key,
                source_payload=dict(payload),
            )

        if entity == "branch":
            brand = self._parent("brand", payload.get("brand_key"))
            return Branch(
                brand_id=brand.id,
                store_id=self.store_id,
                name=payload["name"],
                address=payload.get("address"),
                city=payload.get("city"),
                district=payload.get("district"),
                timezone_name=payload.get("timezone_name") or _DEFAULT_TIMEZONE,
                location=self._location(payload),
                review_status=payload.get("review_status") or "draft",
                data_verification_status=(
                    payload.get("data_verification_status") or "unverified"
                ),
                source_key=key,
                source_payload=dict(payload),
            )

        if entity == "menu":
            branch = self._parent(
                "branch", payload.get("branch_key"), store_scoped=True
            )
            return Menu(
                branch_id=branch.id,
                name=payload["name"],
                name_en=payload.get("name_en"),
                description=payload.get("description"),
                sort_order=int(payload.get("sort_order") or 0),
                is_active=bool(payload.get("is_active", False)),
                source_key=key,
                source_payload=dict(payload),
            )

        if entity == "category":
            menu = self._parent("menu", payload.get("menu_key"))
            return Category(
                menu_id=menu.id,
                name=payload["name"],
                name_en=payload.get("name_en"),
                sort_order=int(payload.get("sort_order") or 0),
                is_active=True,
                classification_source=payload.get("classification_source"),
                source_key=key,
                source_payload=dict(payload),
            )

        if entity == "item":
            category = self._parent("category", payload.get("category_key"))
            return Item(
                category_id=category.id,
                name=payload["name"],
                name_en=payload.get("name_en"),
                description=payload.get("description"),
                image_url=payload.get("image_url"),
                sort_order=int(payload.get("sort_order") or 0),
                is_active=True,
                source_key=key,
                source_payload=dict(payload),
            )

        branch = self._parent("branch", payload.get("branch_key"), store_scoped=True)
        item = self._parent("item", payload.get("item_key"))
        return BranchItem(
            branch_id=branch.id,
            item_id=item.id,
            price=_decimal(payload.get("amount"), "amount"),
            currency=str(payload.get("currency") or "JOD"),
            # The source never states availability; the partner owns it. A new
            # row therefore starts unavailable rather than guessing "available".
            is_available=False,
            source_key=key,
            source_payload=dict(payload),
        )

    def _update(self, entity: str, row: Any, payload: Mapping[str, Any]) -> None:
        if entity == "price":
            # The dataset carries ``amount``/``currency``; the column is ``price``.
            if "amount" in payload:
                row.price = _decimal(payload["amount"], "amount")
            if payload.get("currency"):
                row.currency = str(payload["currency"])
            return

        for field_name in _SOURCE_OWNED_FIELDS[entity]:
            if field_name not in payload:
                continue
            value = payload[field_name]
            if (
                value is None
                and field_name in NEVER_CLEAR_WHEN_NULL
                and getattr(row, field_name, None) is not None
            ):
                continue
            if field_name in ("sort_order",):
                value = int(value or 0)
            setattr(row, field_name, value)

        if entity == "branch" and self._has_coordinates(payload):
            # Never clear coordinates a partner set from a source that lacks them.
            row.location = self._location(payload)

    @staticmethod
    def _has_coordinates(payload: Mapping[str, Any]) -> bool:
        return (
            payload.get("latitude") is not None and payload.get("longitude") is not None
        )

    @classmethod
    def _location(cls, payload: Mapping[str, Any]) -> WKTElement | None:
        if not cls._has_coordinates(payload):
            return None
        return WKTElement(
            f"POINT({payload['longitude']} {payload['latitude']})", srid=4326
        )
