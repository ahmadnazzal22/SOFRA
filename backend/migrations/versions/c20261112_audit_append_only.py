"""Make ``auth_audit_logs`` append-only.

Phase C approval: security audit records must not be modified or deleted after
they are written. Two row-level triggers reject UPDATE and DELETE, and a
statement-level trigger rejects TRUNCATE.

There is deliberately **no GUC/session-variable escape hatch**: a normal
application connection cannot bypass the protection by setting a parameter.
Retention/purge is a separate, explicitly privileged maintenance path:
``auth_audit_log_purge_ids(uuid[])`` is ``SECURITY DEFINER``, its EXECUTE is
revoked from PUBLIC, and it only accepts an explicit id list (never "delete
everything older than X"). Grant it to a dedicated maintenance role; the
application role must not be that role, must not own the table and must not be
superuser (see ``backend/docs/audit_log_retention.md``).

Revision ID: c20261112audit
Revises: c20261112perm
"""

from __future__ import annotations

import os

from alembic import op

revision = "c20261112audit"
down_revision = "c20261112perm"
branch_labels = None
depends_on = None

# The approved test database is shared with an older application whose schema
# owns ``public``. ``sofra_core`` keeps this project's tables and audit records
# separate; unset keeps the historical ``public`` behaviour.
_SCHEMA = os.getenv("SOFRA_DB_SCHEMA") or "sofra_core"
_TABLE = f"{_SCHEMA}.auth_audit_logs"
_REJECT_FUNCTION = f"{_SCHEMA}.auth_audit_log_reject_mutation"
_PURGE_FUNCTION = f"{_SCHEMA}.auth_audit_log_purge_ids"
_TRIGGER_ROW = "trg_auth_audit_logs_append_only"
_TRIGGER_TRUNCATE = "trg_auth_audit_logs_no_truncate"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE FUNCTION {_REJECT_FUNCTION}() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'auth_audit_logs is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        f"CREATE TRIGGER {_TRIGGER_ROW} BEFORE UPDATE OR DELETE ON {_TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION {_REJECT_FUNCTION}()"
    )
    op.execute(
        f"CREATE TRIGGER {_TRIGGER_TRUNCATE} BEFORE TRUNCATE ON {_TABLE} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {_REJECT_FUNCTION}()"
    )
    op.execute(
        f"""
        CREATE FUNCTION {_PURGE_FUNCTION}(p_ids uuid[]) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, {_SCHEMA}
        AS $$
        DECLARE
            removed integer := 0;
        BEGIN
            IF p_ids IS NULL OR cardinality(p_ids) = 0 THEN
                RETURN 0;
            END IF;
            ALTER TABLE {_TABLE} DISABLE TRIGGER {_TRIGGER_ROW};
            DELETE FROM {_TABLE} WHERE id = ANY(p_ids);
            GET DIAGNOSTICS removed = ROW_COUNT;
            ALTER TABLE {_TABLE} ENABLE TRIGGER {_TRIGGER_ROW};
            RETURN removed;
        EXCEPTION WHEN OTHERS THEN
            ALTER TABLE {_TABLE} ENABLE TRIGGER {_TRIGGER_ROW};
            RAISE;
        END;
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {_PURGE_FUNCTION}(uuid[]) FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_PURGE_FUNCTION}(uuid[])")
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER_TRUNCATE} ON {_TABLE}")
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER_ROW} ON {_TABLE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_REJECT_FUNCTION}()")
