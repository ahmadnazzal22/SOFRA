"""Plan and apply a restaurant-data import against the SOFRA catalog.

The service is intentionally small: the pipeline owns parsing, normalization,
validation and the diff; this module only adds the database-specific pieces —
the catalog snapshot, the transactional apply, and the audit row.

Transaction policy: nothing here commits. The caller (a script, a management
command or a test) owns the transaction boundary, so an import is either
committed as one unit or rolled back completely. Per-record failures are
contained by SAVEPOINTs inside :class:`SqlCatalogWriter`, not by committing
partially.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Branch,
    BranchItem,
    Brand,
    CatalogImportRun,
    Category,
    Item,
    Menu,
)
from app.services.catalog_import.writer import CatalogImportError, SqlCatalogWriter
from app.services.catalog_ingestion.dataset import CatalogDataset
from app.services.catalog_ingestion.plan import (
    ImportPlan,
    ImportPolicy,
    apply_plan,
    build_import_plan,
)


@dataclass(frozen=True)
class ImportOutcome:
    """What an import attempt did (or would do, for a dry run)."""

    plan: ImportPlan
    dry_run: bool
    applied: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    conflicts: tuple[tuple[str, str], ...] = ()
    failures: tuple[tuple[str, str, str], ...] = ()
    run_id: uuid.UUID | None = None
    # The earlier *applied* run with the identical dataset hash, if any. Used by
    # the CLI to report an `already_applied` import instead of letting an
    # operator believe a second refresh did work.
    previous_run_id: uuid.UUID | None = None

    @property
    def already_applied(self) -> bool:
        return (
            self.previous_run_id is not None
            and not self.plan.summary.create
            and not self.plan.summary.update
        )

    @property
    def failed(self) -> int:
        return len(self.failures)

    @property
    def ok(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "summary": self.plan.summary.to_dict(),
            "applied": self.applied,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "conflicts": [list(item) for item in self.conflicts],
            "failures": [list(item) for item in self.failures],
            "failed": self.failed,
            "dataset_sha256": self.plan.dataset_sha256,
            "run_id": str(self.run_id) if self.run_id else None,
            "previous_run_id": (
                str(self.previous_run_id) if self.previous_run_id else None
            ),
            "already_applied": self.already_applied,
        }


def plan_import(
    session: Session,
    dataset: CatalogDataset,
    store_id: uuid.UUID,
    *,
    policy: ImportPolicy | None = None,
) -> ImportPlan:
    """Diff a dataset against what this store already has."""
    return build_import_plan(
        dataset, SqlCatalogWriter(session, store_id).snapshot(), policy=policy
    )


def import_dataset(
    session: Session,
    dataset: CatalogDataset,
    store_id: uuid.UUID,
    *,
    policy: ImportPolicy | None = None,
    dry_run: bool = True,
    actor_user_id: uuid.UUID | None = None,
    record_run: bool = True,
) -> ImportOutcome:
    """Plan, then (unless ``dry_run``) apply, an import for one store.

    ``dry_run`` is the default because an import writes across six tables. The
    caller must have established that the store may hold these records.
    """
    selected = policy or ImportPolicy()
    writer = SqlCatalogWriter(session, store_id)
    plan = build_import_plan(dataset, writer.snapshot(), policy=selected)
    previous_run_id = _previous_applied_run(session, store_id, plan.dataset_sha256)

    if dry_run:
        run_id = (
            _record_run(
                session,
                dataset,
                store_id,
                plan,
                actor_user_id=actor_user_id,
                dry_run=True,
                status="dry_run",
                counts=plan.summary.to_dict(),
            )
            if record_run
            else None
        )
        return ImportOutcome(
            plan=plan,
            dry_run=True,
            skipped=plan.summary.skip + plan.summary.conflict,
            conflicts=tuple(
                (action.entity, action.key) for action in plan.of("conflict")
            ),
            run_id=run_id,
            previous_run_id=previous_run_id,
        )

    counts_before = _imported_row_counts(session, store_id)
    report = apply_plan(writer, plan)
    _assert_no_imported_rows_lost(session, store_id, counts_before)
    status = "succeeded" if report.ok else ("partial" if report.applied else "failed")
    counts = {
        **plan.summary.to_dict(),
        "applied": report.applied,
        "created": report.created,
        "updated": report.updated,
        "failed": report.failed,
    }
    run_id = (
        _record_run(
            session,
            dataset,
            store_id,
            plan,
            actor_user_id=actor_user_id,
            dry_run=False,
            status=status,
            counts=counts,
        )
        if record_run
        else None
    )
    return ImportOutcome(
        plan=plan,
        dry_run=False,
        applied=report.applied,
        created=report.created,
        updated=report.updated,
        skipped=report.skipped,
        conflicts=tuple(report.conflicts),
        failures=tuple(report.failures),
        run_id=run_id,
        previous_run_id=previous_run_id,
    )


def _previous_applied_run(
    session: Session, store_id: uuid.UUID, dataset_sha256: str
) -> uuid.UUID | None:
    """Return the earlier successful apply of the exact same dataset, if any."""

    return session.scalar(
        select(CatalogImportRun.id)
        .where(
            CatalogImportRun.store_id == store_id,
            CatalogImportRun.dataset_sha256 == dataset_sha256,
            CatalogImportRun.dry_run.is_(False),
            CatalogImportRun.status == "succeeded",
        )
        .order_by(CatalogImportRun.created_at.desc())
        .limit(1)
    )


def _imported_row_counts(session: Session, store_id: uuid.UUID) -> dict[str, int]:
    """Count this store's imported rows per entity (``source_key IS NOT NULL``).

    Used as an invariant around an apply: an import may add or update rows, but
    it must never make a previously imported row disappear. Brands are global
    catalog entries, so they are counted separately.
    """

    branch_scope = select(Branch.id).where(Branch.store_id == store_id)
    return {
        "brand": int(
            session.scalar(
                select(func.count())
                .select_from(Brand)
                .where(Brand.source_key.is_not(None))
            )
            or 0
        ),
        "branch": int(
            session.scalar(
                select(func.count())
                .select_from(Branch)
                .where(Branch.store_id == store_id, Branch.source_key.is_not(None))
            )
            or 0
        ),
        "menu": int(
            session.scalar(
                select(func.count())
                .select_from(Menu)
                .join(Branch, Branch.id == Menu.branch_id)
                .where(Branch.id.in_(branch_scope), Menu.source_key.is_not(None))
            )
            or 0
        ),
        "category": int(
            session.scalar(
                select(func.count())
                .select_from(Category)
                .join(Menu, Menu.id == Category.menu_id)
                .join(Branch, Branch.id == Menu.branch_id)
                .where(Branch.id.in_(branch_scope), Category.source_key.is_not(None))
            )
            or 0
        ),
        "item": int(
            session.scalar(
                select(func.count())
                .select_from(Item)
                .join(Category, Category.id == Item.category_id)
                .join(Menu, Menu.id == Category.menu_id)
                .join(Branch, Branch.id == Menu.branch_id)
                .where(Branch.id.in_(branch_scope), Item.source_key.is_not(None))
            )
            or 0
        ),
        "price": int(
            session.scalar(
                select(func.count())
                .select_from(BranchItem)
                .join(Branch, Branch.id == BranchItem.branch_id)
                .where(
                    Branch.id.in_(branch_scope),
                    BranchItem.source_key.is_not(None),
                )
            )
            or 0
        ),
    }


def _assert_no_imported_rows_lost(
    session: Session, store_id: uuid.UUID, before: dict[str, int]
) -> None:
    """Fail the import if any previously imported row is no longer present."""

    after = _imported_row_counts(session, store_id)
    lost = {key: before[key] - after[key] for key in before if after[key] < before[key]}
    if lost:
        detail = ", ".join(f"{key}: -{count}" for key, count in sorted(lost.items()))
        raise CatalogImportError(
            "import would remove previously imported rows ("
            f"{detail}); refusing and leaving the transaction to roll back"
        )


def _record_run(
    session: Session,
    dataset: CatalogDataset,
    store_id: uuid.UUID,
    plan: ImportPlan,
    *,
    actor_user_id: uuid.UUID | None,
    dry_run: bool,
    status: str,
    counts: dict[str, Any],
) -> uuid.UUID:
    """Persist the audit row that ties this run to the exact source bytes."""
    source = dataset.source
    run = CatalogImportRun(
        store_id=store_id,
        created_by_user_id=actor_user_id,
        dataset_sha256=plan.dataset_sha256,
        source_sha256=getattr(source, "source_sha256", None),
        source_path=getattr(source, "source_path", None),
        schema_version=getattr(source, "schema_version", None),
        parser_version=getattr(source, "parser_version", None),
        taxonomy_version=getattr(source, "taxonomy_version", None),
        status=status,
        dry_run=dry_run,
        counts=counts,
        notes=("dry run: nothing was written to the catalog" if dry_run else None),
    )
    session.add(run)
    session.flush()
    return run.id
