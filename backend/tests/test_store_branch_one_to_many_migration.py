from __future__ import annotations

import runpy
from pathlib import Path

from app.models.catalog import Branch


def test_store_branch_one_to_many_migration_follows_order_head() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "d20261116_store_branch_one_to_many.py"
    )
    migration = runpy.run_path(str(migration_path))

    assert migration["revision"] == "d20261116storebranch"
    assert migration["down_revision"] == "d20261115ord"


def test_branch_model_no_longer_enforces_one_branch_per_store() -> None:
    constraint_names = {
        constraint.name for constraint in Branch.__table__.constraints
    }
    index_names = {index.name for index in Branch.__table__.indexes}
    assert "uq_branches_store_id" not in constraint_names
    assert "ix_branches_store_id" in index_names
    # store_id foreign key preserved
    store_id_col = Branch.__table__.columns["store_id"]
    assert store_id_col.foreign_keys, "store_id must remain a foreign key"