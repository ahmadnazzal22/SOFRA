# Phase 1 future migration design (Freebuff)

## Current state

The Phase 1 tables live in a separate `integration` schema and a separate
`IntegrationBase.metadata`. They are created and dropped only by
`tests/test_phase1_integration.py`. They are **not** imported by `app.models`,
not registered in Alembic, and not present in production. At Phase 1 handover the head was `i20261126whook`;
the current independent head is `j20261126inbox` from the unrelated customer
notification migration. No Phase 1 migration was applied and no Alembic branch
was changed by Phase 1.

## Why a migration will be needed

A production outbox/inbox must survive process restarts and be writable by a
deployment role. That requires a real schema, tables, indexes and grants.
Phase 1 deliberately does not create them in a shared database; only the design
is recorded here.

## Proposed future revision (design only, not applied)

Create one new Alembic revision per repository on top of its current head.
For Freebuff the current head is `j20261126inbox`; the earlier Phase 1 handover
head was `i20261126whook`. The unrelated notification revision is additive and
must not be modified or merged with the future Phase 1 revision. The revision
should:

1. Create the schema with supported PostgreSQL SQL. The installed Alembic is
   `1.20.1`, which has no dedicated schema-creation operation:

   ```python
   op.execute("CREATE SCHEMA IF NOT EXISTS integration")
   ```

   `IF NOT EXISTS` makes a re-run safe. The migration role owns the new schema;
   the application role must not receive `CREATE`. If the schema already
   exists, verify its owner explicitly instead of assuming ownership was
   transferred.

2. Create `integration.integration_outbox` from
   `app.integration.models.IntegrationOutbox.__table__` with:
   - unique constraints on `event_id` and `idempotency_key`,
   - status and non-negative-attempt checks,
   - index `(owner, status, next_attempt_at)`.

3. Create `integration.integration_inbox` with:
   - unique `(owner, source, event_id)`,
   - statuses `received`, `processing`, `applied`, `deferred`, `ignored`,
     `conflict`, `incompatible`, `failed`, `dead_letter`,
   - non-negative `attempts` and `conflict_count` checks,
   - index `(owner, status, next_attempt_at)`,
   - index `(owner, source, aggregate_id, sequence)`,
   - partial unique index on `(owner, source, aggregate_id, sequence)` for
     active statuses only, so conflict/dead-letter audit rows can coexist
     without allowing two active rows to share a sequence,
   - `raw_body`, `last_error`, `result`, locks and `next_attempt_at` retained for
     audit, retry and deferred replay.

4. Create `integration.integration_inbox_cursor` with:
   - unique `(owner, source, aggregate_id)`,
   - `last_sequence` (last contiguous applied sequence),
   - `highest_seen_sequence`,
   - `gap_detected_at`,
   - check `highest_seen_sequence >= last_sequence`.

5. Apply least-privilege grants. Do not hardcode a role name. Make the role a
   required migration parameter and preflight it:

   ```sql
   SELECT 1 FROM pg_roles WHERE rolname = :integration_app_role;
   ```

   Raise a clear error and stop if the role is absent. Then:

   ```sql
   REVOKE ALL ON SCHEMA integration FROM PUBLIC;
   GRANT USAGE ON SCHEMA integration TO :integration_app_role;
   REVOKE ALL ON TABLE integration.integration_outbox,
       integration.integration_inbox,
       integration.integration_inbox_cursor FROM PUBLIC;
   GRANT SELECT, INSERT, UPDATE ON TABLE
       integration.integration_outbox,
       integration.integration_inbox,
       integration.integration_inbox_cursor
       TO :integration_app_role;
   ```

   Schema grants (`USAGE`/`CREATE`) are different from table DML grants.
   Do not grant `DELETE` by default; audit rows are retained. Primary keys are
   application-generated UUIDs, so no sequence grants are needed — if a
   sequence is ever added, grant `USAGE`/`SELECT` on that sequence explicitly.
   Never grant product-schema write access or secret-table access through this
   revision.

6. Make `downgrade()` explicitly non-destructive to real data. Before dropping
   anything, run `count(*)` on each of the three tables. If any count is
   non-zero, `raise RuntimeError` with an instruction to export/archive the
   rows and use a separately approved destructive operation. Only when all
   three tables are empty may the migration drop the three tables with
   `IF EXISTS` and then the schema with `IF EXISTS`. A pre-activation backup
   and restore drill must be documented; no silent data deletion is permitted.

No data migration is proposed. Do not merge or rewrite Alembic branches in
Phase 1. Do not add product columns such as `paid_amount`; that would be a
separate owner-approved financial-model change.

## Interaction with schema-drift guard

Freebuff already has `tests/test_schema_drift.py`, which compares `app.models`
with the migrated product schema. Keep `IntegrationBase` out of `app.models` so
that guard remains valid. When the revision is approved, add a dedicated
integration-drift guard rather than folding these tables into product metadata.

## Activation checklist (requires owner approval)

- Approve the revision and the target deployment window.
- Confirm the application role exists and review the least-privilege grant set.
- Complete the backup/restore drill and the non-empty downgrade refusal check.
- Load HMAC keys from a secret store, never from tracked `.env` files.
- Choose a production `Transport` and authenticate the peer endpoint.
- Add a worker that calls `claim_batch`/`dispatch_batch`, `retry_failed`,
  `retry_deferred` and `metrics`, with monitoring on pending, processing,
  deferred, conflict and dead-letter counts.
- Run a fresh end-to-end test in an isolated environment before any real
  payment or refund phase.
