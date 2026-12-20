"""Brand-scoped memberships, opening-hour exceptions and branch operations.

Additive Phase D completion revision. It builds on the current single head
(``f20261123cour``) and never rewrites the intentional Phase D / Phase C
branch that merges at ``d20261120pyld``.

What is added:

* ``brand_memberships`` — explicit brand-scoped membership. A store owner is
  never promoted automatically: a row exists only when SOFRA grants it.
* ``brand_membership_branches`` — optional branch scope for a brand membership.
  Composite foreign keys make it impossible to scope a membership to a branch
  of a different brand.
* ``branches.temporarily_closed_until`` / ``temporary_closure_reason`` —
  operator-initiated temporary closure (distinct from catalogue review).
* ``branches.delivery_enabled`` — branch-level delivery switch next to the
  existing radius and fee columns.
* ``branch_opening_hour_exceptions`` — dated holiday / exception overrides for
  the weekly ``branch_opening_hours`` schedule.
* ``branches`` unique ``(id, brand_id)`` and brand index, required for the
  composite scope foreign key and for brand branch listing.

No data is seeded and no existing row is modified. Downgrade refuses to drop
authorization or operator data; when the new tables are empty it removes only
what this revision created.

Revision ID: g20261124scope
Revises: f20261123cour
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "g20261124scope"
down_revision = "f20261123cour"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "brand_membership_branches",
    "brand_memberships",
    "branch_opening_hour_exceptions",
)


def upgrade() -> None:
    op.add_column(
        "branches",
        sa.Column(
            "temporarily_closed_until", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "branches",
        sa.Column("temporary_closure_reason", sa.String(length=280), nullable=True),
    )
    op.add_column(
        "branches",
        sa.Column(
            "delivery_enabled",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_branches_temporary_closure",
        "branches",
        "(temporarily_closed_until IS NULL AND temporary_closure_reason IS NULL) "
        "OR temporarily_closed_until IS NOT NULL",
    )
    op.create_unique_constraint("uq_branches_id_brand", "branches", ["id", "brand_id"])
    op.create_index("ix_branches_brand_id", "branches", ["brand_id"])

    op.create_table(
        "brand_memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role_key", sa.String(length=16), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="active", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role_key IN ('owner', 'manager')", name="ck_brand_memberships_role_key"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'revoked')",
            name="ck_brand_memberships_status",
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "brand_id", "user_id", name="uq_brand_memberships_brand_user"
        ),
        sa.UniqueConstraint("brand_id", "id", name="uq_brand_memberships_brand_id"),
    )

    op.create_table(
        "brand_membership_branches",
        sa.Column("brand_membership_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["brand_membership_id", "brand_id"],
            ["brand_memberships.id", "brand_memberships.brand_id"],
            name="fk_brand_membership_branches_membership",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id", "brand_id"],
            ["branches.id", "branches.brand_id"],
            name="fk_brand_membership_branches_branch",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("brand_membership_id", "branch_id"),
    )

    op.create_table(
        "branch_opening_hour_exceptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("exception_date", sa.Date(), nullable=False),
        sa.Column("is_closed", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=True),
        sa.Column("closes_at", sa.Time(), nullable=True),
        sa.Column("reason", sa.String(length=280), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(is_closed AND opens_at IS NULL AND closes_at IS NULL) "
            "OR (NOT is_closed AND opens_at IS NOT NULL AND closes_at IS NOT NULL "
            "AND opens_at <> closes_at)",
            name="ck_branch_opening_hour_exceptions_times",
        ),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "branch_id",
            "exception_date",
            name="uq_branch_opening_hour_exceptions_date",
        ),
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        connection = op.get_bind()
        for table in ("brand_memberships", "branch_opening_hour_exceptions"):
            has_data = connection.scalar(
                sa.select(sa.literal(1))
                .select_from(sa.table(table, sa.column("id")))
                .limit(1)
            )
            if has_data:
                raise RuntimeError(
                    f"Refusing to drop non-empty {table}; brand scopes and "
                    "opening-hour exceptions must be preserved."
                )
    op.drop_table("branch_opening_hour_exceptions")
    op.drop_table("brand_membership_branches")
    op.drop_table("brand_memberships")
    op.drop_index("ix_branches_brand_id", table_name="branches")
    op.drop_constraint("uq_branches_id_brand", "branches", type_="unique")
    op.drop_constraint("ck_branches_temporary_closure", "branches", type_="check")
    op.drop_column("branches", "delivery_enabled")
    op.drop_column("branches", "temporary_closure_reason")
    op.drop_column("branches", "temporarily_closed_until")
