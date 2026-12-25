"""The main lineage must expose exactly one Alembic head.

The migration collision resolution gave the main (sms-otp) lineage a single
head: the catalog workstream and the authentication/MFA workstream are joined by
the merge revision ``d20261117merge``. These tests pin that shape so a later
migration cannot silently reintroduce a second head, a duplicated revision id,
or a second owner of the test-catalog columns.
"""

from __future__ import annotations

import runpy
from collections import Counter
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

_MIGRATIONS_DIR = Path(__file__).parents[1] / "migrations"
_ENV_VERSIONS_DIR = _MIGRATIONS_DIR / "versions"


def _script_directory() -> ScriptDirectory:
    # ``ScriptDirectory`` parses revision metadata only; it never connects to a
    # database, so the migration target guard is not involved.
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS_DIR))
    return ScriptDirectory.from_config(config)


def test_main_lineage_has_exactly_one_head() -> None:
    assert _script_directory().get_heads() == ["d20261119confirm"]


def test_every_revision_id_is_unique() -> None:
    revisions = [revision.revision for revision in _script_directory().walk_revisions()]
    duplicates = [name for name, count in Counter(revisions).items() if count > 1]
    assert duplicates == []


def test_no_revision_is_unreachable() -> None:
    script = _script_directory()
    reachable = {revision.revision for revision in script.walk_revisions()}
    declared = {
        module["revision"]
        for module in (
            runpy.run_path(str(path))
            for path in _ENV_VERSIONS_DIR.glob("*.py")
            if not path.name.startswith("__")
        )
    }
    assert declared == reachable


def test_merge_revision_joins_both_workstream_heads() -> None:
    merge = runpy.run_path(str(_ENV_VERSIONS_DIR / "d20261117_merge_heads.py"))

    assert merge["revision"] == "d20261117merge"
    assert set(merge["down_revision"]) == {"c20261113mfa", "d20261117provimport"}


def test_zrq_owns_the_test_catalog_columns() -> None:
    # ``d20261114zrq`` is the single owner of ``test_data_key`` / ``is_test_data``.
    zrq = runpy.run_path(str(_ENV_VERSIONS_DIR / "d20261114_zarqa_test_catalog.py"))
    zrq_columns = {
        (table, column.name)
        for table, columns in zrq["_COLUMNS"].items()
        for column in columns
        if column.name in {"test_data_key", "is_test_data"}
    }
    assert ("stores", "test_data_key") in zrq_columns
    assert ("brands", "is_test_data") in zrq_columns

    # The catalog revision that creates the tables must not create them, or a
    # fresh upgrade would fail with a duplicate column.
    catalog_source = (_ENV_VERSIONS_DIR / "d20261111_catalog.py").read_text(
        encoding="utf-8"
    )
    assert 'sa.Column("test_data_key"' not in catalog_source
    assert 'sa.Column("is_test_data"' not in catalog_source

    # The ported provenance revision is additive only.
    provenance_source = (
        _ENV_VERSIONS_DIR / "d20261117_catalog_import_provenance.py"
    ).read_text(encoding="utf-8")
    assert 'sa.Column("test_data_key"' not in provenance_source
    assert 'sa.Column("is_test_data"' not in provenance_source
