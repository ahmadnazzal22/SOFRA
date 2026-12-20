from __future__ import annotations

import runpy
from pathlib import Path

from app.models.orders import Order, OrderEvent, OrderItem


def test_order_migration_follows_only_the_phase_d_catalog_head() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "d20261115_order_lifecycle.py"
    )
    migration = runpy.run_path(str(migration_path))

    assert migration["revision"] == "d20261115ord"
    assert migration["down_revision"] == "d20261114zrq"
    assert {Order.__tablename__, OrderItem.__tablename__, OrderEvent.__tablename__} == {
        "orders",
        "order_items",
        "order_events",
    }


def test_order_migration_matches_model_guards_and_is_data_preserving() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "d20261115_order_lifecycle.py"
    )
    migration_source = migration_path.read_text(encoding="utf-8")
    downgrade_source = migration_source.split("def downgrade() -> None:", 1)[1]
    model_constraints = {
        constraint.name
        for table in (Order.__table__, OrderItem.__table__, OrderEvent.__table__)
        for constraint in table.constraints
    }

    assert "ix_order_items_order_id" in migration_source
    assert "ix_order_items_order_id" in {
        index.name for index in OrderItem.__table__.indexes
    }
    assert "actor_type IN ('customer', 'store', 'admin')" in migration_source
    assert "ck_order_events_actor_type" in model_constraints
    assert "Refusing to remove persisted orders" in downgrade_source
    assert "CREATE EXTENSION" not in migration_source.upper()
    assert "DELETE FROM" not in migration_source.upper()
