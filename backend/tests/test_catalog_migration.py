from __future__ import annotations

import runpy
from pathlib import Path

from app.services.store_permissions import PERMISSION_CATALOG, ROLE_PERMISSION_MATRIX


def test_phase_d_permission_seed_matches_code_and_phase_c_seed() -> None:
    migration_directory = Path(__file__).parents[1] / "migrations" / "versions"
    phase_d = runpy.run_path(str(migration_directory / "d20261111_catalog.py"))
    phase_c = runpy.run_path(str(migration_directory / "c20261112_permission_seed.py"))

    expected_grants = {
        role: set(permission_keys)
        for role, permission_keys in ROLE_PERMISSION_MATRIX.items()
    }
    assert phase_d["_PERMISSIONS"] == PERMISSION_CATALOG
    assert phase_d["_PERMISSIONS"] == phase_c["PERMISSIONS"]
    assert {
        role: set(permission_keys)
        for role, permission_keys in phase_d["_ROLE_GRANTS"].items()
    } == expected_grants
    assert phase_d["_ROLE_GRANTS"] == phase_c["ROLE_GRANTS"]
    assert {key: phase_d["_permission_id"](key) for key in PERMISSION_CATALOG} == {
        key: phase_c["_permission_id"](key) for key in PERMISSION_CATALOG
    }


def test_phase_d_migration_is_independent_and_non_destructive() -> None:
    migration_path = (
        Path(__file__).parents[1] / "migrations" / "versions" / "d20261111_catalog.py"
    )
    phase_d = runpy.run_path(str(migration_path))
    migration_source = migration_path.read_text(encoding="utf-8")
    downgrade_source = migration_source.split("def downgrade() -> None:", 1)[1]

    assert phase_d["down_revision"] == "c20261111invotp"
    assert "Refusing to drop non-empty" in downgrade_source
    assert "DROP EXTENSION" not in downgrade_source.upper()


def test_phase_c_permission_downgrade_preserves_shared_catalogue_data() -> None:
    migration_directory = Path(__file__).parents[1] / "migrations" / "versions"
    phase_c = runpy.run_path(str(migration_directory / "c20261112_permission_seed.py"))
    source = (migration_directory / "c20261112_permission_seed.py").read_text(
        encoding="utf-8"
    )
    downgrade_source = source.split("def downgrade() -> None:", 1)[1]

    assert phase_c["down_revision"] == "c20261111invotp"
    assert "DELETE FROM" not in downgrade_source.upper()
    assert "shared with Phase D" in downgrade_source


def test_zarqa_test_catalog_migration_is_d_only_and_data_preserving() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "d20261114_zarqa_test_catalog.py"
    )
    migration = runpy.run_path(str(migration_path))
    source = migration_path.read_text(encoding="utf-8")
    downgrade_source = source.split("def downgrade() -> None:", 1)[1]

    assert migration["revision"] == "d20261114zrq"
    assert migration["down_revision"] == "d20261111src"
    assert set(migration["_COLUMNS"]) == {
        "stores",
        "brands",
        "branches",
        "menus",
        "categories",
        "items",
        "branch_items",
    }
    assert "CREATE EXTENSION" not in source.upper()
    assert "INSERT INTO" not in source.upper()
    assert "DELETE FROM" not in source.upper()
    assert "Refusing to remove populated" in downgrade_source
