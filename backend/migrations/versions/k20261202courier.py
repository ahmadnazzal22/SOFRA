"""k20261202courier - Add courier tracking tables

Revision ID: k20261202courier
Revision Notes: Adds 5 courier management tables. Reconciled courier_cash_settlements
schema with existing database (includes store_id, period_start/end, recorded_by_user_id
from pre-existing table alongside status, idempotency_key, transfer_reference, confirmed_by_user_id,
etc. from migration design).

This migration is idempotent for existing tables to support databases where courier
tables were created manually or by earlier reconciled runs.
"""

import os
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'k20261202courier'
down_revision = 'p20261201deliveryexc'
branch_labels = None
depends_on = None


_SCHEMA = os.getenv("SOFRA_DB_SCHEMA") or None

def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return insp.has_table(name, schema=_SCHEMA)


def _has_index(table: str, name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(ix.get("name") == name for ix in insp.get_indexes(table, schema=_SCHEMA))


def _has_column(table: str, name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(c.get("name") == name for c in insp.get_columns(table, schema=_SCHEMA))


def upgrade():
    # ### courier_profiles ###
    if not _has_table('courier_profiles'):
        op.create_table(
            'courier_profiles',
            sa.Column('user_id', sa.UUID(), nullable=False),
            sa.Column('availability', sa.VARCHAR(length=8), nullable=False,
                      server_default=sa.text("'offline'::character varying")),
            sa.Column('wallet_blocked', sa.BOOLEAN(), nullable=False,
                      server_default=sa.text('false')),
            sa.Column('wallet_blocked_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=False,
                      server_default=sa.text('now()')),
            sa.CheckConstraint(
                "availability IN ('online', 'offline')",
                name='ck_courier_profiles_availability'),
            sa.CheckConstraint(
                "wallet_blocked_at IS NOT NULL OR wallet_blocked IS FALSE",
                name='ck_courier_profiles_wallet_blocked'),
            sa.PrimaryKeyConstraint('user_id',
                                    name='courier_profiles_pkey'),
        )
    if _has_table('courier_profiles') and not _has_index('courier_profiles', 'ix_courier_profiles_user_id'):
        op.create_index('ix_courier_profiles_user_id',
                        'courier_profiles', ['user_id'], unique=False)

    # ### courier_offers ###
    if not _has_table('courier_offers'):
        op.create_table(
            'courier_offers',
            sa.Column('id', sa.UUID(), nullable=False,
                      server_default=sa.text('gen_random_uuid()')),
            sa.Column('order_id', sa.UUID(), nullable=False),
            sa.Column('courier_id', sa.UUID(), nullable=False),
            sa.Column('created_by_user_id', sa.UUID(), nullable=False),
            sa.Column('status', sa.VARCHAR(length=12), nullable=False,
                      server_default=sa.text("'pending'::character varying")),
            sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False,
                      server_default=sa.text('now()')),
            sa.Column('responded_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('cancelled_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('accepted_delivery_id', sa.UUID(), nullable=True),
            sa.CheckConstraint(
                "status IN ('pending', 'accepted', 'rejected', 'cancelled', 'expired')",
                name='ck_courier_offers_status'),
            sa.PrimaryKeyConstraint('id',
                                    name='courier_offers_pkey'),
        )
    if _has_table('courier_offers'):
        # widen status constraint for existing DBs created by k20261126
        op.execute("ALTER TABLE courier_offers DROP CONSTRAINT IF EXISTS ck_courier_offers_status")
        op.execute("ALTER TABLE courier_offers ADD CONSTRAINT ck_courier_offers_status CHECK (status IN ('pending', 'accepted', 'rejected', 'cancelled', 'expired'))")
    if _has_table('courier_offers'):
        if not _has_index('courier_offers', 'ix_courier_offers_courier_status'):
            op.create_index(
                'ix_courier_offers_courier_status',
                'courier_offers', ['courier_id', 'status', 'created_at'],
                unique=False)
        if not _has_index('courier_offers', 'ix_courier_offers_order'):
            op.create_index(
                'ix_courier_offers_order',
                'courier_offers', ['order_id', 'created_at'],
                unique=False)
        if not _has_index('courier_offers', 'uq_courier_offers_live_order'):
            op.create_index(
                'uq_courier_offers_live_order',
                'courier_offers', ['order_id'],
                unique=True,
                postgresql_where=sa.text("status = 'pending'::character varying"))

    # ### courier_cash_settlements ###
    if not _has_table('courier_cash_settlements'):
        op.create_table(
            'courier_cash_settlements',
            sa.Column('id', sa.UUID(), nullable=False,
                      server_default=sa.text('gen_random_uuid()')),
            # Historical/preserved fields (source of truth for existing records)
            sa.Column('store_id', sa.UUID(), nullable=True),
            sa.Column('courier_id', sa.UUID(), nullable=False),
            sa.Column('amount', sa.NUMERIC(precision=10, scale=3), nullable=False),
            sa.Column('currency', sa.VARCHAR(length=3), nullable=False,
                      server_default=sa.text("'JOD'::character varying")),
            sa.Column('period_start', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('period_end', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('recorded_by_user_id', sa.UUID(), nullable=True),
            sa.Column('notes', sa.TEXT(), nullable=True),
            sa.Column('status', sa.VARCHAR(length=12), nullable=False,
                      server_default=sa.text("'pending'::character varying")),
            sa.Column('transfer_reference', sa.VARCHAR(length=160), nullable=True),
            sa.Column('note', sa.VARCHAR(length=500), nullable=True),
            sa.Column('destination_version_id', sa.UUID(), nullable=True),
            sa.Column('destination_snapshot', sa.JSON(), nullable=True),
            sa.Column('idempotency_key', sa.VARCHAR(length=200), nullable=True),
            sa.Column('created_by_user_id', sa.UUID(), nullable=True),
            sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False,
                      server_default=sa.text('now()')),
            sa.Column('confirmed_by_user_id', sa.UUID(), nullable=True),
            sa.Column('confirmed_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('rejected_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('rejection_reason', sa.TEXT(), nullable=True),
            sa.CheckConstraint('amount > 0', name='ck_courier_cash_settlements_amount_positive'),
            sa.CheckConstraint(
                "status IN ('pending', 'confirmed', 'rejected')",
                name='ck_courier_cash_settlements_status'),
            sa.PrimaryKeyConstraint('id', name='courier_cash_settlements_pkey'),
        )
    else:
        # Reconcile existing table additively - preserve all existing data/columns.
        bind = op.get_bind()
        insp = sa.inspect(bind)
        existing_cols = {c['name'] for c in insp.get_columns('courier_cash_settlements', schema=_SCHEMA)}
        # Historical/preserved columns - add if missing (nullable, no fabricated data)
        for col, coltype in [
            ('store_id', sa.UUID()), ('period_start', sa.TIMESTAMP(timezone=True)),
            ('period_end', sa.TIMESTAMP(timezone=True)), ('recorded_by_user_id', sa.UUID()),
            ('notes', sa.TEXT()),
        ]:
            if col not in existing_cols:
                op.add_column('courier_cash_settlements', sa.Column(col, coltype, nullable=True))
        # App/additive columns
        if 'note' not in existing_cols:
            op.add_column('courier_cash_settlements', sa.Column('note', sa.String(length=500), nullable=True))
        if 'destination_version_id' not in existing_cols:
            op.add_column('courier_cash_settlements', sa.Column('destination_version_id', sa.UUID(), nullable=True))
        if 'destination_snapshot' not in existing_cols:
            op.add_column('courier_cash_settlements', sa.Column('destination_snapshot', sa.JSON(), nullable=True))
        if 'created_by_user_id' not in existing_cols:
            op.add_column('courier_cash_settlements', sa.Column('created_by_user_id', sa.UUID(), nullable=True))
        # Backfill created_by_user_id from recorded_by_user_id only where needed (preserved semantic link)
        if 'created_by_user_id' in {c['name'] for c in insp.get_columns('courier_cash_settlements', schema=_SCHEMA)}:
            if 'recorded_by_user_id' in {c['name'] for c in insp.get_columns('courier_cash_settlements', schema=_SCHEMA)}:
                op.execute(sa.text("""
                    UPDATE courier_cash_settlements
                    SET created_by_user_id = recorded_by_user_id
                    WHERE created_by_user_id IS NULL AND recorded_by_user_id IS NOT NULL
                """))
        # Do not tighten nullability on idempotency_key/created_by_user_id - preserve existing rows.
        if 'status' not in existing_cols:
            op.add_column('courier_cash_settlements', sa.Column('status', sa.VARCHAR(length=12), nullable=False, server_default=sa.text("'pending'")))

    if _has_table('courier_cash_settlements') and _has_index('courier_cash_settlements', 'ix_courier_settlements_courier'):
        op.drop_index('ix_courier_settlements_courier', table_name='courier_cash_settlements')
    if _has_table('courier_cash_settlements') and not _has_index('courier_cash_settlements', 'ix_courier_cash_settlements_courier'):
        op.create_index(
            'ix_courier_cash_settlements_courier',
            'courier_cash_settlements', ['courier_id', 'status', 'created_at'],
            unique=False)

    # ### order_deliveries ###
    if not _has_table('order_deliveries'):
        op.create_table(
            'order_deliveries',
            sa.Column('id', sa.UUID(), nullable=False,
                      server_default=sa.text('gen_random_uuid()')),
            sa.Column('order_id', sa.UUID(), nullable=False),
            sa.Column('courier_id', sa.UUID(), nullable=False),
            sa.Column('assigned_by_user_id', sa.UUID(), nullable=False),
            sa.Column('state', sa.VARCHAR(length=16), nullable=False,
                      server_default=sa.text("'assigned'::character varying")),
            sa.Column('assigned_at', sa.TIMESTAMP(timezone=True), nullable=False,
                      server_default=sa.text('now()')),
            sa.Column('picked_up_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('delivered_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('cancelled_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('last_latitude', sa.NUMERIC(precision=10, scale=7), nullable=True),
            sa.Column('last_longitude', sa.NUMERIC(precision=10, scale=7), nullable=True),
            sa.Column('last_location_at', sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('cumulative_distance_m', sa.INTEGER(),
                      nullable=False, server_default=sa.text('0')),
            sa.Column('ping_count', sa.INTEGER(),
                      nullable=False, server_default=sa.text('0')),
            sa.CheckConstraint(
                'cumulative_distance_m >= 0',
                name='ck_order_deliveries_distance_nonneg'),
            sa.PrimaryKeyConstraint('id',
                                    name='order_deliveries_pkey'),
            sa.UniqueConstraint('order_id',
                                name='order_deliveries_order_id_key'),
        )
    if _has_table('order_deliveries'):
        if not _has_index('order_deliveries', 'ix_order_deliveries_courier_assigned'):
            op.create_index(
                'ix_order_deliveries_courier_assigned',
                'order_deliveries', ['courier_id', 'assigned_at'],
                unique=False)
        if not _has_index('order_deliveries', 'ix_order_deliveries_state_assigned'):
            op.create_index(
                'ix_order_deliveries_state_assigned',
                'order_deliveries', ['state', 'assigned_at'],
                unique=False)

    # ### order_location_pings ###
    if not _has_table('order_location_pings'):
        op.create_table(
            'order_location_pings',
            sa.Column('id', sa.UUID(), nullable=False,
                      server_default=sa.text('gen_random_uuid()')),
            sa.Column('order_id', sa.UUID(), nullable=False),
            sa.Column('courier_id', sa.UUID(), nullable=False),
            sa.Column('latitude', sa.NUMERIC(precision=10, scale=7),
                      nullable=False),
            sa.Column('longitude', sa.NUMERIC(precision=10, scale=7),
                      nullable=False),
            sa.Column('accuracy_m', sa.NUMERIC(precision=10, scale=2), nullable=True),
            sa.Column('segment_distance_m', sa.INTEGER(),
                      nullable=False, server_default=sa.text('0')),
            sa.Column('cumulative_distance_m', sa.INTEGER(),
                      nullable=False, server_default=sa.text('0')),
            sa.Column('recorded_at', sa.TIMESTAMP(timezone=True),
                      nullable=False, server_default=sa.text('now()')),
            sa.Column('received_at', sa.TIMESTAMP(timezone=True),
                      nullable=False, server_default=sa.text('now()')),
            sa.CheckConstraint(
                'latitude BETWEEN -90 AND 90',
                name='ck_order_location_pings_latitude'),
            sa.CheckConstraint(
                'longitude BETWEEN -180 AND 180',
                name='ck_order_location_pings_longitude'),
            sa.PrimaryKeyConstraint('id',
                                    name='order_location_pings_pkey'),
        )
    if _has_table('order_location_pings'):
        if not _has_index('order_location_pings', 'ix_order_location_pings_order_recorded'):
            op.create_index(
                'ix_order_location_pings_order_recorded',
                'order_location_pings', ['order_id', 'recorded_at'],
                unique=False)
        if not _has_index('order_location_pings', 'ix_order_location_pings_courier_received'):
            op.create_index(
                'ix_order_location_pings_courier_received',
                'order_location_pings', ['courier_id', 'received_at'],
                unique=False)


def downgrade():
    # This reconciliation migration is additive/idempotent. Core tables are owned by
    # earlier migrations (f20261123/k20261126); dropping them here breaks the downgrade
    # chain. Only remove indexes that this migration may have added.
    for idx, tbl in [
        ('ix_order_location_pings_courier_received', 'order_location_pings'),
        ('ix_order_location_pings_order_recorded', 'order_location_pings'),
        ('ix_order_deliveries_state_assigned', 'order_deliveries'),
        ('ix_order_deliveries_courier_assigned', 'order_deliveries'),
        ('uq_courier_offers_live_order', 'courier_offers'),
        ('ix_courier_offers_order', 'courier_offers'),
        ('ix_courier_offers_courier_status', 'courier_offers'),
        ('ix_courier_cash_settlements_courier', 'courier_cash_settlements'),
        ('ix_courier_profiles_user_id', 'courier_profiles'),
    ]:
        if _has_table(tbl) and _has_index(tbl, idx):
            op.drop_index(idx, table_name=tbl)
