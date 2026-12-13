# `auth_audit_logs` — Append-only & Retention

Status: applied by migration `c20261112audit` (Phase C).

## 1. What the database enforces

| Operation | Result |
|---|---|
| `INSERT` | allowed |
| `UPDATE` (any column) | rejected — `auth_audit_log_reject_mutation()` raises `insufficient_privilege` |
| `DELETE` | rejected — same trigger |
| `TRUNCATE` | rejected — statement-level trigger |

There is **no session-variable (GUC) escape hatch**. Setting
`app.audit_purge`, `session_replication_role` or similar from an application
connection does not bypass the triggers.

## 2. The only maintenance path

```sql
-- SECURITY DEFINER, EXECUTE revoked from PUBLIC.
SELECT auth_audit_log_purge_ids(ARRAY['<uuid>', '<uuid>']::uuid[]);
```

* Accepts an **explicit id list** only — there is no "delete everything older
  than X" helper, so a bug cannot silently erase the whole trail.
* Temporarily disables the row trigger, deletes those ids, re-enables the
  trigger (also on error, via the exception handler).
* Takes an `ACCESS EXCLUSIVE` lock while disabled: run it in a maintenance
  window, never on the request path.

## 3. Required production privilege separation (important)

The trigger is enforced by PostgreSQL for every role, including the table
owner, **unless** a role disables it (`ALTER TABLE … DISABLE TRIGGER`). A
superuser or the table owner can do that. Therefore the append-only promise
depends on the deployment using a least-privileged application role:

```sql
-- Run once, as the schema owner (migration role), NOT from the app:
CREATE ROLE sofra_app LOGIN PASSWORD '<from secret manager>' NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE sofra TO sofra_app;
GRANT USAGE ON SCHEMA public TO sofra_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sofra_app;
-- audit rows: no UPDATE/DELETE grant is needed; the trigger also rejects them
GRANT SELECT, INSERT ON auth_audit_logs TO sofra_app;

CREATE ROLE sofra_audit_maintainer NOLOGIN NOSUPERUSER;
GRANT EXECUTE ON FUNCTION auth_audit_log_purge_ids(uuid[]) TO sofra_audit_maintainer;
```

The current local development roles (`sofra` in `sofra_test`/`sofra_dev`) are
**superuser and own the tables**, which is convenient locally but must not be
used in production: an app connection that owns the table could disable the
trigger. The test suite proves the guarantee using a dedicated
non-privileged role instead of relying on the local superuser.

## 4. Future retention policy (not implemented)

1. Decide the retention window (e.g. 180 days for authentication events).
2. Add a scheduled job that: selects the ids to expire **with a limit**,
   calls `auth_audit_log_purge_ids(ids)` in batches, and writes the purge
   summary to an external log (purging must itself be auditable).
3. Keep the purge role separate from the application role and from the
   migration role.
4. Consider an `auth_audit_log_purge_events` table (schema change, needs
   approval) if purges must be queryable from the app.
