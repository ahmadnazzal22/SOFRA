# KORSERA Phase 9 — Database Migration Approval Plan (B6)

**Generated:** 2026-11-21  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master`  
**Status:** PREPARED FOR APPROVAL — **NOT EXECUTED, NOT AUTHORIZED**

This is a read-only plan. No migration was applied to any shared, staging, dev or production database. All Phase 9 verification used disposable random-port PostgreSQL clusters (`sofra_test`) with teardown. The target environment, window, backup owner and executor must be supplied and approved in writing by the owner before any command below is run.

---

## 1. Scope and current source state

| Field | Value |
|---|---|
| Migration tool | Alembic (`backend/alembic.ini`, `script_location = migrations`) |
| Number of revisions | 13 Python revision files in `backend/migrations/versions/` |
| Source head | `e20261121fin` — "Add the persistent financial core: ledger, payments, refunds, settlements, COD, courier earnings, discount allocation, income/expense and audit tables." |
| Other heads | none in this checkout; local disposable clusters upgrade cleanly to `e20261121fin` |
| Target environment | **TO BE NAMED BY OWNER** — no default is assumed |
| Target current revision | **UNKNOWN** — must be read with `alembic current` on the target before approval; never guessed |
| Target PostgreSQL version / extensions | **UNKNOWN** — must be read on target; `d20261111catalog` runs `CREATE EXTENSION IF NOT EXISTS postgis` |
| Approval artifact | Completed block in §7, or an equivalent written approval attached to this plan |

### Revision inventory (from migration docstrings, not invented)

| # | Revision | Purpose | Risk note |
|---:|---|---|---|
| 1 | `c20261110_auth` | Authentication and authorization schema | Foundational tables/triggers; must be first |
| 2 | `c20261111invotp` | Allow OTP purpose for account invitations | Enum/purpose change |
| 3 | `c20261112perm` | Seed approved store permission catalogue and role grants | Seeds permission rows; requires catalogue review |
| 4 | `c20261112audit` | Make `auth_audit_logs` append-only | Installs REVOKE/triggers; destructive to mutate after go-live |
| 5 | `c20261113mfa` | Administrative MFA credentials and short-lived challenges | Sensitive credential table; rotation procedure required |
| 6 | `d20261111catalog` | Phase D catalog and store permissions | Requires PostGIS extension |
| 7 | `d20261111src` | Immutable, source-attributed catalog import staging | Immutability triggers |
| 8 | `d20261114zrq` | Auditable test-catalog metadata and branch delivery fixtures | Test-only fixtures — **must not be loaded into a live ledger environment** |
| 9 | `d20261115ord` | Test-only order snapshots and status audit events | Test-only fixtures — same restriction |
| 10 | `d20261116storebranch` | Allow one Store to own multiple Branch records | Relationship change |
| 11 | `d20261117assistantmemory` | Assistant memory consent and records | Consent-governed data |
| 12 | `d20261120pyld` | Promotions, delivery pricing and loyalty ledger | Immutability triggers, seeded pricing rows |
| 13 | `e20261121fin` | Persistent financial core | Immutable journal/audit tables, triggers, financial seed data |

Every revision file defines both `upgrade()` and `downgrade()`; this is necessary but **not sufficient** for rollback — the downgrade path must be rehearsed on a restored copy before approval (§5).

---

## 2. Preconditions (all must be true before execution)

1. Written approval per §7 with the named target environment, database, window, executor and rollback owner.
2. Confirmation that the target is an **authorized non-production** target for this phase — no shared/prod migration is in scope.
3. Verified logical backup of the target database, with recorded checksum and retention location (§3).
4. `alembic current` and `alembic heads` output captured from the target and attached to the approval.
5. Target PostgreSQL version and available extensions recorded; PostGIS availability confirmed.
6. Test-only fixture revisions 8 and 9 explicitly excluded or accepted for the named target (owner decision).
7. Named attendee for go/no-go and a named rollback owner present for the whole window.

---

## 3. Backup plan (commands are templates — not executed here)

```powershell
# Run from the approved operator host with credentials injected from the secret manager.
# No value is printed or stored in this repository.
pg_dump --format=custom --no-owner --no-privileges `
  --dbname="$env:APPROVED_DATABASE_URL" `
  --file="sofra_pre_migration_<env>_<timestamp>.dump"
Get-FileHash "sofra_pre_migration_<env>_<timestamp>.dump" -Algorithm SHA256
```

- Store the dump and its SHA-256 in the owner-approved backup location with the retention period stated in the approval.
- Verify restorability by restoring into a **separate disposable** database and running `alembic current` there; record the result. A backup that has never been restored is not a rollback plan.

---

## 4. Execution plan (not executed)

```powershell
cd backend
# 1. Read-only state capture
.venv\Scripts\python.exe -m alembic current
.venv\Scripts\python.exe -m alembic heads
# 2. Rehearse on the restored disposable copy first
$env:DATABASE_URL = "<disposable restore URL injected by operator>"
.venv\Scripts\python.exe -m alembic upgrade e20261121fin
.venv\Scripts\python.exe -m alembic current
# 3. Only after go/no-go and approval, on the named target
$env:DATABASE_URL = "<approved target URL injected by operator>"
.venv\Scripts\python.exe -m alembic upgrade e20261121fin
# 4. Post-checks
.venv\Scripts\python.exe -m alembic current
```

`DATABASE_URL` is injected from the owner's secret manager at run time; it is never written to a file, log or report by this plan.

### Proposed window (a proposal, not an authorization)

- Owner nominates a low-traffic maintenance slot; suggested shape: **T-30 min** verified backup and `alembic current` capture, **T-15 min** go/no-go with named approver, **T0** upgrade, **T+15 min** post-checks and finance API smoke test, **T+30 min** decision to keep or roll back.
- Suggested duration: 60 minutes including verification and rollback reserve. No calendar date is invented here.

---

## 5. Rollback plan

1. **Primary:** `alembic downgrade <previous_revision>` on the same target, using the pre-recorded revision id; all 13 revisions implement `downgrade()`.
2. **Mandatory rehearsal:** run the downgrade on the restored disposable copy before the target window; capture exit code and post-state. Some operations (append-only triggers, permission seeds, immutable-ledger functions, `CREATE EXTENSION`) need explicit verification that the downgrade reverses them cleanly.
3. **Fallback:** if downgrade fails or data has changed since backup, restore the verified `pg_dump` into a **new** database, point the application at it only after owner approval, and retain the original database untouched until sign-off.
4. Never drop, truncate or overwrite the pre-migration database during the window.
5. Record the actual rollback decision, executor and timestamps in the approval artifact.

---

## 6. Risk register

| Risk | Control |
|---|---|
| Target already at a different revision | `alembic current` gate; stop on mismatch |
| PostGIS unavailable | Verify extension availability before go/no-go; stop if absent |
| Append-only/immutability triggers block legitimate later writes | Rehearse upgrade + downgrade + finance smoke tests on restored copy |
| Permission/MFA seed rows conflict with existing rows | Compare seed catalogue on target before upgrade; approval required for conflicts |
| Test-only catalog/order fixtures leak into a live ledger | Owner decision in §2 item 6; prefer excluding revisions 8–9 from live targets |
| Long locks on large tables | Owner-nominated low-traffic window; measure duration in rehearsal; abort on timeout |
| Migration applied to wrong environment | Explicit `DATABASE_URL` injection + printed target name in operator log; no default URL |
| Secrets exposed during execution | Env injection only; no values in commands, logs or reports |

---

## 7. Owner approval block (to be completed by the owner — not signed here)

```
Target environment name: ______________________________________________
Target database name: _________________________________________________
Target current revision (alembic current output attached): ____________
PostgreSQL version / PostGIS availability: ____________________________
Decision on test-only revisions 8 and 9:  [ ] exclude  [ ] accept  [ ] other: ______
Verified backup file + SHA-256 + location: ____________________________
Proposed window (date/time/timezone, owner-supplied): _________________
Executor name: ________________________________________________________
Rollback owner name: __________________________________________________
Go/no-go approver name: _______________________________________________

Written approval (type name and date; signature or equivalent signed artifact):
  ____________________________________________________________________

Decision: [ ] APPROVED AS PLANNED  [ ] APPROVED WITH CHANGES (attach)  [ ] REJECTED
```

**Until this block is completed, B6 remains BLOCKED and no migration command in §4 may be run against any shared, staging, dev or production database.**
