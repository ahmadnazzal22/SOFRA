"""Add admin-dashboard catalog import tracking columns.

Revision ID: s20261205_admin_catalog
Revises: r20261204_google_login
Create Date: 2026-12-05

Adds nullable, additive columns that the SOFRA admin dashboard catalog-import
feature expects on the shared catalog tables:

  brands:        name_en, source_key, source_payload, manually_edited_at
  branches:      source_key, source_payload, manually_edited_at
  menus:         name_en, source_key, source_payload, manually_edited_at
  categories:    name_en, source_key, source_payload, manually_edited_at
  items:         name_en, source_key, source_payload, manually_edited_at
  branch_items:  source_key, source_payload, manually_edited_at

Plus unique constraints uq_<table>_source_key on source_key (nullable, so
multiple NULLs allowed).

Existing rows keep NULL and remain valid. No data is deleted or rewritten.
Downgrade drops only the columns/constraints added here.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "s20261205_admin_catalog"
down_revision = "r20261204googlelogin"
branch_labels = None
depends_on = None


_TABLES_WITH_NAME_EN = ("brands", "menus", "categories", "items")
_ALL_TABLES = ("brands", "branches", "menus", "categories", "items", "branch_items")
_NAME_EN_LEN = {"brands": 160, "menus": 120, "categories": 120, "items": 160}


def _has_column(table, col):
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(c["name"] == col for c in insp.get_columns(table))


def _has_constraint(table, name):
    bind = op.get_bind()
    insp = sa.inspect(bind)
    names = {c["name"] for c in insp.get_unique_constraints(table)}
    names |= {i["name"] for i in insp.get_indexes(table)}
    return name in names


def upgrade():
    # name_en where the admin model declares it
    for t in _TABLES_WITH_NAME_EN:
        if not _has_column(t, "name_en"):
            op.add_column(t, sa.Column("name_en", sa.String(_NAME_EN_LEN[t]), nullable=True))

    # source_key / source_payload / manually_edited_at on all catalog tables
    for t in _ALL_TABLES:
        if not _has_column(t, "source_key"):
            op.add_column(t, sa.Column("source_key", sa.String(128), nullable=True))
        if not _has_column(t, "source_payload"):
            op.add_column(t, sa.Column("source_payload", postgresql.JSONB(), nullable=True))
        if not _has_column(t, "manually_edited_at"):
            op.add_column(t, sa.Column("manually_edited_at", sa.DateTime(timezone=True), nullable=True))

    # unique constraints on source_key
    for t in _ALL_TABLES:
        cname = f"uq_{t}_source_key"
        if not _has_constraint(t, cname):
            op.create_unique_constraint(cname, t, ["source_key"])


def downgrade():
    for t in _ALL_TABLES:
        cname = f"uq_{t}_source_key"
        if _has_constraint(t, cname):
            op.drop_constraint(cname, t, type_="unique")
        if _has_column(t, "manually_edited_at"):
            op.drop_column(t, "manually_edited_at")
        if _has_column(t, "source_payload"):
            op.drop_column(t, "source_payload")
        if _has_column(t, "source_key"):
            op.drop_column(t, "source_key")
    for t in _TABLES_WITH_NAME_EN:
        if _has_column(t, "name_en"):
            op.drop_column(t, "name_en")
