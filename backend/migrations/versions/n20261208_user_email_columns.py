"""Add missing email columns to users (schema/model drift fix).

Revision ID: n20261208useremail
Revises: m20261206google_nonce
Create Date: 2026-12-08

The ORM model declares ``users.email`` and ``users.email_verified_at`` (and
constraints/indexes around email identity) but no migration in the chain
created these columns. On a freshly migrated disposable database any query
selecting the full User model failed with
``UndefinedColumn: column users.email does not exist``.

This migration is strictly additive and idempotent.
"""
from alembic import op
import sqlalchemy as sa


revision = "n20261208useremail"
down_revision = "m20261206google_nonce"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(c["name"] == column for c in insp.get_columns(table))


def _has_constraint(table: str, name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    checks = {c["name"] for c in insp.get_check_constraints(table)}
    uniques = {c["name"] for c in insp.get_unique_constraints(table)}
    indexes = {c["name"] for c in insp.get_indexes(table)}
    return name in checks or name in uniques or name in indexes


def upgrade() -> None:
    if not _has_column("users", "email"):
        op.add_column("users", sa.Column("email", sa.String(320), nullable=True))
    if not _has_column("users", "email_verified_at"):
        op.add_column(
            "users",
            sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        )

    # Constraints/indexes (best-effort idempotent; names match model).
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_checks = {c["name"] for c in insp.get_check_constraints("users")}
    existing_uniques = {c["name"] for c in insp.get_unique_constraints("users")}
    existing_indexes = {c["name"] for c in insp.get_indexes("users")}

    if "ck_users_email_lowercase" not in existing_checks:
        op.create_check_constraint(
            "ck_users_email_lowercase",
            "users",
            "email IS NULL OR email = lower(email)",
        )
    if "ck_users_has_identity" not in existing_checks:
        # Existing rows always have phone_e164; this is safe for fresh DBs.
        op.create_check_constraint(
            "ck_users_has_identity",
            "users",
            "phone_e164 IS NOT NULL OR email IS NOT NULL",
        )
    if "uq_users_email" not in existing_uniques and "uq_users_email" not in existing_indexes:
        op.create_index("uq_users_email", "users", ["email"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_indexes = {c["name"] for c in insp.get_indexes("users")}
    existing_uniques = {c["name"] for c in insp.get_unique_constraints("users")}
    existing_checks = {c["name"] for c in insp.get_check_constraints("users")}

    if "uq_users_email" in existing_indexes:
        op.drop_index("uq_users_email", table_name="users")
    elif "uq_users_email" in existing_uniques:
        op.drop_constraint("uq_users_email", "users", type_="unique")
    if "ck_users_has_identity" in existing_checks:
        op.drop_constraint("ck_users_has_identity", "users", type_="check")
    if "ck_users_email_lowercase" in existing_checks:
        op.drop_constraint("ck_users_email_lowercase", "users", type_="check")
    if _has_column("users", "email_verified_at"):
        op.drop_column("users", "email_verified_at")
    if _has_column("users", "email"):
        op.drop_column("users", "email")
