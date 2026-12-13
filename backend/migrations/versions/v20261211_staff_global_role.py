"""Add global staff role.

Revision ID: v20261211_staff_role
Revises: u20261211_user_username
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "v20261211_staff_role"
down_revision = "u20261211_user_username"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.drop_constraint("ck_roles_key", "roles", type_="check")
    op.create_check_constraint(
        "ck_roles_key", "roles", "key IN ('customer', 'courier', 'admin', 'staff')"
    )
    op.execute(
        """
        INSERT INTO roles (id, key, name)
        SELECT gen_random_uuid(), 'staff', 'Staff'
        WHERE NOT EXISTS (SELECT 1 FROM roles WHERE key = 'staff')
        """
    )

def downgrade() -> None:
    op.execute("DELETE FROM roles WHERE key = 'staff' AND NOT EXISTS (SELECT 1 FROM users WHERE role_id = roles.id)")
    op.drop_constraint("ck_roles_key", "roles", type_="check")
    op.create_check_constraint(
        "ck_roles_key", "roles", "key IN ('customer', 'courier', 'admin')"
    )
