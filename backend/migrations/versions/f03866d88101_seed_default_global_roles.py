"""seed_default_global_roles

Revision ID: f03866d88101
Revises: v20261211_staff_role
Create Date: 2026-12-19 23:23:19.607064

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f03866d88101'
down_revision: Union[str, None] = 'v20261211_staff_role'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO roles (id, key, name)
        SELECT gen_random_uuid(), 'customer', 'Customer'
        WHERE NOT EXISTS (SELECT 1 FROM roles WHERE key = 'customer')
        """
    )
    op.execute(
        """
        INSERT INTO roles (id, key, name)
        SELECT gen_random_uuid(), 'courier', 'Courier'
        WHERE NOT EXISTS (SELECT 1 FROM roles WHERE key = 'courier')
        """
    )
    op.execute(
        """
        INSERT INTO roles (id, key, name)
        SELECT gen_random_uuid(), 'admin', 'Admin'
        WHERE NOT EXISTS (SELECT 1 FROM roles WHERE key = 'admin')
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM roles WHERE key = 'admin' AND NOT EXISTS (SELECT 1 FROM users WHERE role_id = roles.id)")
    op.execute("DELETE FROM roles WHERE key = 'courier' AND NOT EXISTS (SELECT 1 FROM users WHERE role_id = roles.id)")
    op.execute("DELETE FROM roles WHERE key = 'customer' AND NOT EXISTS (SELECT 1 FROM users WHERE role_id = roles.id)")