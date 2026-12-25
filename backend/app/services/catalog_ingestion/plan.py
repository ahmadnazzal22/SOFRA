"""Dry-run import planning and safe application for the catalog dataset.

The pipeline never writes to a database directly. It produces a *plan*: a
deterministic list of actions comparing the prepared dataset with a snapshot of
what already exists. Reviewing the plan is the approval step; applying it is a
separate, explicit call.

This separation gives four properties the project requires:

* **Idempotency** - re-planning the same dataset against a snapshot taken from
  its own export yields only ``unchanged`` actions (proved by the CLI's
  ``verify`` command and the tests).
* **Manually verified data is protected** - a snapshot marks which keys a human
  or the merchant owns; with ``protect_verified`` (the default) those become
  ``conflict`` actions instead of silent overwrites.
* **Price changes are explicit** - a changed amount is an ``update`` carrying
  ``before``/``after``. History is never rewritten: orders capture their own
  price, so only future orders see the new amount.
* **Partial failure is contained** - ``apply_plan`` records a failure per action
  and keeps going instead of aborting a half-written import.

The database writer is deliberately *not* implemented here: the catalog models
(``Brand``/``Branch``/``Menu``/``Category``/``Item``/``BranchItem``) are not part
of this worktree's base commit. ``CatalogWriter`` is the contract a thin
SQLAlchemy adapter must satisfy once they land; see
``backend/docs/restaurant_data_pipeline.md``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.services.catalog_ingestion.dataset import CatalogDataset

ENTITY_ORDER: tuple[str, ...] = (
    "brand",
    "branch",
    "menu",
    "category",
    "item",
    "price",
)

OPERATION_CREATE = "create"
OPERATION_UPDATE = "update"
OPERATION_UNCHANGED = "unchanged"
OPERATION_SKIP = "skip"
OPERATION_CONFLICT = "conflict"

# Fields that decide whether an existing record actually changed. Keys and
# provenance are compared separately; these are the user-visible values.
# Only fields an import actually rewrites may be compared. Review status,
# activation and verification are written once at creation and then belong to
# the operator, so comparing them would make every refresh look like an update
# the writer deliberately refuses to perform (and never converge).
_COMPARED_FIELDS: dict[str, tuple[str, ...]] = {
    "brand": ("name", "name_en"),
    "branch": (
        "brand_key",
        "name",
        "address",
        "city",
        "district",
        "latitude",
        "longitude",
        "timezone_name",
    ),
    "menu": ("branch_key", "name", "name_en", "description", "sort_order"),
    "category": ("menu_key", "name", "name_en", "sort_order", "classification_source"),
    "item": (
        "category_key",
        "name",
        "name_en",
        "description",
        "size_note",
        "image_url",
        "sort_order",
        "availability_status",
        "is_available",
    ),
    "price": ("item_key", "branch_key", "amount", "currency"),
}

# Which parent a record cannot exist without. A blocked parent means the child
# has nowhere to live, so it is skipped rather than counted as a new record and
# then failing at write time.
_PARENT_FIELDS: dict[str, tuple[str, ...]] = {
    "branch": ("brand_key",),
    "menu": ("branch_key",),
    "category": ("menu_key",),
    "item": ("category_key",),
    "price": ("item_key", "branch_key"),
}

_ENTITY_METHOD = {
    "brand": "brands",
    "branch": "branches",
    "menu": "menus",
    "category": "categories",
    "item": "items",
    "price": "prices",
}


class CatalogSnapshot(Protocol):
    """Read-only view of the catalog that the plan is compared against."""

    def get(self, entity: str, key: str) -> Mapping[str, Any] | None: ...

    def is_verified(self, key: str) -> bool: ...


@dataclass(frozen=True)
class Snapshot:
    """An immutable snapshot of existing catalog records by ``entity -> key``."""

    records: Mapping[str, Mapping[str, Mapping[str, Any]]] = field(default_factory=dict)
    verified_keys: frozenset[str] = frozenset()

    def get(self, entity: str, key: str) -> Mapping[str, Any] | None:
        return self.records.get(entity, {}).get(key)

    def is_verified(self, key: str) -> bool:
        return key in self.verified_keys

    def keys(self, entity: str) -> frozenset[str]:
        return frozenset(self.records.get(entity, {}))

    @classmethod
    def empty(cls) -> Snapshot:
        return cls({}, frozenset())

    @classmethod
    def from_dataset(cls, dataset: CatalogDataset) -> Snapshot:
        """Use a previously exported dataset as the existing catalog."""
        records: dict[str, dict[str, Mapping[str, Any]]] = {
            entity: {} for entity in ENTITY_ORDER
        }
        for entity, attribute in _ENTITY_METHOD.items():
            for record in getattr(dataset, attribute):
                payload = record.to_dict()
                records[entity][record.key] = payload
        verified = {
            record.key
            for record in dataset.brands
            if getattr(record, "is_verified", False)
        } | {
            record.key
            for record in dataset.branches
            if getattr(record, "data_verification_status", "") == "verified"
        }
        return cls(records, frozenset(verified))

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> Snapshot:
        """Load a snapshot from a dataset JSON document (export or API dump)."""
        records: dict[str, dict[str, Mapping[str, Any]]] = {
            entity: {} for entity in ENTITY_ORDER
        }
        for entity, attribute in _ENTITY_METHOD.items():
            for raw in payload.get(attribute, ()) or ():
                if isinstance(raw, Mapping) and isinstance(raw.get("key"), str):
                    records[entity][raw["key"]] = raw
        verified = {
            brand["key"]
            for brand in payload.get("brands", ()) or ()
            if isinstance(brand, Mapping) and brand.get("is_verified")
        } | {
            branch["key"]
            for branch in payload.get("branches", ()) or ()
            if isinstance(branch, Mapping)
            and branch.get("data_verification_status") == "verified"
        }
        return cls(records, frozenset(verified))


@dataclass(frozen=True)
class ImportPolicy:
    """How the plan may treat existing data."""

    protect_verified: bool = True
    update_prices: bool = True
    dry_run: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "protect_verified": self.protect_verified,
            "update_prices": self.update_prices,
            "dry_run": self.dry_run,
        }


@dataclass(frozen=True)
class CatalogAction:
    entity: str
    key: str
    operation: str
    reasons: tuple[str, ...] = ()
    before: Mapping[str, Any] | None = None
    after: Mapping[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity": self.entity,
            "key": self.key,
            "operation": self.operation,
            "reasons": list(self.reasons),
            "before": dict(self.before) if self.before else None,
            "after": dict(self.after) if self.after else None,
        }


@dataclass(frozen=True)
class PlanSummary:
    create: int = 0
    update: int = 0
    unchanged: int = 0
    skip: int = 0
    conflict: int = 0

    @property
    def total(self) -> int:
        return self.create + self.update + self.unchanged + self.skip + self.conflict

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "create": self.create,
            "update": self.update,
            "unchanged": self.unchanged,
            "skip": self.skip,
            "conflict": self.conflict,
        }


@dataclass(frozen=True)
class ImportPlan:
    source_sha256: str
    dataset_sha256: str
    policy: ImportPolicy
    actions: tuple[CatalogAction, ...]
    summary: PlanSummary

    def of(self, operation: str) -> tuple[CatalogAction, ...]:
        return tuple(action for action in self.actions if action.operation == operation)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_sha256": self.source_sha256,
            "dataset_sha256": self.dataset_sha256,
            "policy": self.policy.to_dict(),
            "summary": self.summary.to_dict(),
            "actions": [action.to_dict() for action in self.actions],
        }


def _changed(entity: str, before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    for field_name in _COMPARED_FIELDS[entity]:
        if field_name not in after:
            continue
        if before.get(field_name) == after[field_name]:
            continue
        # The writer never clears these from a source that omits them, so a
        # stored value with a null in the source is not a pending change.
        if (
            field_name in NEVER_CLEAR_WHEN_NULL
            and after[field_name] is None
            and before.get(field_name) is not None
        ):
            continue
        return True
    return False


# A source that omits a location field must never erase what an operator or a
# partner recorded. Shared by the plan (so it converges) and the writer.
NEVER_CLEAR_WHEN_NULL: frozenset[str] = frozenset({"address", "city", "district"})


def _price_changed(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    return str(before.get("amount")) != str(after.get("amount"))


def build_import_plan(
    dataset: CatalogDataset,
    snapshot: Snapshot | CatalogSnapshot,
    *,
    policy: ImportPolicy | None = None,
) -> ImportPlan:
    """Compare a prepared dataset with a snapshot and describe the work."""
    selected = policy or ImportPolicy()
    blocked = dataset.blocking_keys()
    actions: list[CatalogAction] = []
    counts = {
        OPERATION_CREATE: 0,
        OPERATION_UPDATE: 0,
        OPERATION_UNCHANGED: 0,
        OPERATION_SKIP: 0,
        OPERATION_CONFLICT: 0,
    }

    for entity in ENTITY_ORDER:
        attribute = _ENTITY_METHOD[entity]
        for record in getattr(dataset, attribute):
            key = record.key
            after = record.to_dict()
            if key in blocked:
                codes = sorted(
                    {
                        issue.code
                        for issue in dataset.issues
                        if issue.key == key and issue.blocking
                    }
                )
                actions.append(
                    CatalogAction(
                        entity,
                        key,
                        OPERATION_SKIP,
                        reasons=tuple(f"blocked:{code}" for code in codes)
                        or ("blocked:unresolved_issue",),
                    )
                )
                counts[OPERATION_SKIP] += 1
                continue

            blocked_parent = next(
                (
                    parent_key
                    for parent_field in _PARENT_FIELDS.get(entity, ())
                    if (parent_key := after.get(parent_field)) in blocked
                ),
                None,
            )
            if blocked_parent is not None:
                actions.append(
                    CatalogAction(
                        entity,
                        key,
                        OPERATION_SKIP,
                        (f"blocked_parent:{blocked_parent}",),
                    )
                )
                counts[OPERATION_SKIP] += 1
                continue

            before = snapshot.get(entity, key)
            if before is None:
                actions.append(
                    CatalogAction(
                        entity, key, OPERATION_CREATE, ("new_record",), None, after
                    )
                )
                counts[OPERATION_CREATE] += 1
                continue

            if not _changed(entity, before, after):
                actions.append(
                    CatalogAction(
                        entity, key, OPERATION_UNCHANGED, ("identical",), before, after
                    )
                )
                counts[OPERATION_UNCHANGED] += 1
                continue

            if entity == "price" and not selected.update_prices:
                actions.append(
                    CatalogAction(
                        entity,
                        key,
                        OPERATION_SKIP,
                        ("price_updates_disabled",),
                        before,
                        after,
                    )
                )
                counts[OPERATION_SKIP] += 1
                continue

            if selected.protect_verified and snapshot.is_verified(key):
                actions.append(
                    CatalogAction(
                        entity,
                        key,
                        OPERATION_CONFLICT,
                        ("protected_verified_record",),
                        before,
                        after,
                    )
                )
                counts[OPERATION_CONFLICT] += 1
                continue

            reasons: list[str] = []
            if entity == "price" and _price_changed(before, after):
                reasons.append("price_changed")
            reasons.extend(
                f"field_changed:{field_name}"
                for field_name in _COMPARED_FIELDS[entity]
                if field_name in after
                and before.get(field_name) != after[field_name]
                and not (entity == "price" and field_name == "amount")
            )
            actions.append(
                CatalogAction(
                    entity,
                    key,
                    OPERATION_UPDATE,
                    tuple(reasons) or ("changed",),
                    before,
                    after,
                )
            )
            counts[OPERATION_UPDATE] += 1

    return ImportPlan(
        source_sha256=dataset.source.source_sha256,
        dataset_sha256=dataset.source.dataset_sha256,
        policy=selected,
        actions=tuple(actions),
        summary=PlanSummary(**counts),
    )


class CatalogWriter(Protocol):
    """Contract a database adapter must implement to apply a plan.

    ``upsert`` returns ``"created"``, ``"updated"`` or ``"unchanged"`` and must
    be idempotent on ``(entity, key)``. It receives only the record payload, so
    the adapter owns transaction boundaries, SQLAlchemy models and any
    model-specific column mapping.
    """

    def upsert(self, entity: str, key: str, payload: Mapping[str, Any]) -> str: ...


class InMemoryCatalogWriter:
    """Test/demo writer: keeps the catalog in a dict, validates the contract."""

    def __init__(self) -> None:
        self._records: dict[str, dict[str, Mapping[str, Any]]] = {
            entity: {} for entity in ENTITY_ORDER
        }
        self.calls: list[tuple[str, str]] = []
        self.fail_keys: set[str] = set()

    def upsert(self, entity: str, key: str, payload: Mapping[str, Any]) -> str:
        self.calls.append((entity, key))
        if key in self.fail_keys:
            raise RuntimeError(f"simulated failure for {key}")
        bucket = self._records.setdefault(entity, {})
        result = "updated" if key in bucket else "created"
        bucket[key] = dict(payload)
        return result

    @property
    def records(self) -> Mapping[str, Mapping[str, Mapping[str, Any]]]:
        return {entity: dict(records) for entity, records in self._records.items()}

    def count(self, entity: str) -> int:
        return len(self._records.get(entity, {}))


@dataclass
class ApplyReport:
    applied: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    conflicts: list[tuple[str, str]] = field(default_factory=list)
    failures: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return len(self.failures)

    @property
    def ok(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "conflicts": [list(item) for item in self.conflicts],
            "failures": [list(item) for item in self.failures],
            "failed": self.failed,
        }


def apply_plan(
    writer: CatalogWriter,
    plan: ImportPlan,
    *,
    actions: Iterable[CatalogAction] | None = None,
) -> ApplyReport:
    """Apply create/update actions one by one, isolating per-record failures."""
    report = ApplyReport()
    selected = actions if actions is not None else plan.actions
    for action in selected:
        if action.operation == OPERATION_CONFLICT:
            report.conflicts.append((action.entity, action.key))
            report.skipped += 1
            continue
        if action.operation in (OPERATION_SKIP, OPERATION_UNCHANGED):
            report.skipped += 1
            continue
        if action.after is None:  # pragma: no cover - defensive
            report.failures.append((action.entity, action.key, "missing payload"))
            continue
        try:
            result = writer.upsert(action.entity, action.key, action.after)
        except Exception as exc:  # noqa: BLE001 - recorded, never swallowed
            report.failures.append((action.entity, action.key, type(exc).__name__))
            continue
        report.applied += 1
        if result == "created":
            report.created += 1
        else:
            report.updated += 1
    return report


__all__ = [
    "ApplyReport",
    "CatalogAction",
    "CatalogSnapshot",
    "CatalogWriter",
    "ImportPlan",
    "ImportPolicy",
    "InMemoryCatalogWriter",
    "OPERATION_CONFLICT",
    "OPERATION_CREATE",
    "OPERATION_SKIP",
    "OPERATION_UNCHANGED",
    "OPERATION_UPDATE",
    "PlanSummary",
    "Snapshot",
    "apply_plan",
    "build_import_plan",
]
