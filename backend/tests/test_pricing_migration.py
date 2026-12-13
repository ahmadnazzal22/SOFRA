from __future__ import annotations

import runpy
from pathlib import Path

from app.services.store_permissions import PERMISSION_CATALOG, ROLE_PERMISSION_MATRIX

MIGRATION = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "d20261120_promotions_loyalty_delivery.py"
)


def _migration() -> dict[str, object]:
    return runpy.run_path(str(MIGRATION))


def test_migration_merges_the_two_previous_heads() -> None:
    migration = _migration()
    assert migration["revision"] == "d20261120pyld"
    assert set(migration["down_revision"]) == {
        "c20261113mfa",
        "d20261117assistantmemory",
    }


def test_new_permissions_are_seeded_and_granted_consistently() -> None:
    migration = _migration()
    new_permissions = migration["NEW_PERMISSIONS"]
    assert isinstance(new_permissions, dict)
    assert set(new_permissions) == {
        "promotions.read",
        "promotions.manage",
        "delivery.pricing.read",
        "delivery.pricing.manage",
    }
    assert set(new_permissions) <= set(PERMISSION_CATALOG)

    grants = migration["NEW_GRANTS"]
    assert isinstance(grants, dict)
    for role, keys in grants.items():
        # A migration grant may never exceed the approved matrix for that role.
        assert set(keys) <= set(ROLE_PERMISSION_MATRIX[role])
        assert set(keys) <= set(new_permissions)


def test_financial_history_is_protected_by_constraints_and_triggers() -> None:
    source = MIGRATION.read_text(encoding="utf-8")

    assert "uq_promotion_redemptions_order" in source
    assert "uq_loyalty_ledger_idempotency_key" in source
    assert "trg_loyalty_ledger_append_only" in source
    assert "trg_loyalty_ledger_no_truncate" in source
    assert "trg_delivery_fuel_prices_append_only" in source
    assert "uq_delivery_pricing_active_branch" in source
    assert "postgresql_where" in source
    assert "delivery_pricing_policy_id" in source
    assert "coupon_code" in source
    assert "ck_orders_discount_within_subtotal" in source
    assert "DROP EXTENSION" not in source.upper()


def test_downgrade_refuses_to_destroy_financial_history() -> None:
    source = MIGRATION.read_text(encoding="utf-8")
    guard = source.split("def _assert_downgrade_safe() -> None:", 1)[1].split(
        "\ndef downgrade() -> None:", 1
    )[0]
    downgrade = source.split("def downgrade() -> None:", 1)[1]

    # The guard inspects live rows and refuses to drop history; downgrade must
    # run it before any DDL. It is skipped only when generating offline SQL.
    assert "Refusing to drop" in guard
    assert "context.is_offline_mode()" in guard
    for table in (
        "loyalty_ledger_entries",
        "promotion_redemptions",
        "promotions",
        "delivery_fee_quotes",
        "delivery_pricing_policies",
    ):
        assert table in guard
    assert "orders" in guard
    assert downgrade.lstrip().startswith("_assert_downgrade_safe()")
    assert "DELETE FROM" not in downgrade.upper()
