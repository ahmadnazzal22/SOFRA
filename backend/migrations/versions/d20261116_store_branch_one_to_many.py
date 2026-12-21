"""Allow one Store to own multiple Branch records.

Removes the unique constraint ``uq_branches_store_id`` that enforced a
one-to-one relationship between ``stores`` and ``branches``, and adds a
non-unique index ``ix_branches_store_id`` to keep branch lookups by store
efficient. The ``store_id`` foreign key is preserved.

This is an additive, data-preserving migration: no rows are created,
updated, or deleted.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "d20261116storebranch"
down_revision = "d20261115ord"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Offline SQL generation cannot inspect live data; it renders the DDL only.
    if not context.is_offline_mode():
        has_constraint = op.get_bind().scalar(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM pg_constraint "
                "WHERE conname = 'uq_branches_store_id' "
                "AND conrelid = 'branches'::regclass)"
            )
        )
        if has_constraint:
            duplicate_rows = op.get_bind().execute(
                sa.text(
                    "SELECT store_id FROM branches "
                    "GROUP BY store_id HAVING count(*) > 1"
                )
            ).fetchall()
            if duplicate_rows:
                raise RuntimeError(
                    "Refusing to drop uq_branches_store_id: duplicate store_id rows "
                    f"already exist: {duplicate_rows}"
                )
            op.drop_constraint("uq_branches_store_id", "branches", type_="unique")
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_branches_store_id ON branches (store_id)'
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        duplicate_rows = op.get_bind().execute(
            sa.text(
                "SELECT store_id FROM branches "
                "GROUP BY store_id HAVING count(*) > 1"
            )
        ).fetchall()
        if duplicate_rows:
            raise RuntimeError(
                "Refusing to recreate uq_branches_store_id: multiple branches per "
                f"store now exist: {duplicate_rows}"
            )

    op.drop_index("ix_branches_store_id", table_name="branches")
    op.create_unique_constraint(
        "uq_branches_store_id", "branches", ["store_id"]
    )