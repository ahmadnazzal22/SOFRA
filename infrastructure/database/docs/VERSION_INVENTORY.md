# Version inventory and compatibility rationale

Verified on 2026-11-20 against official release sources and re-confirmed after
the final migration and validation pass. Only stable releases were selected; no
Nightly, RC, Beta, or unverified binaries are used. PostgreSQL 18.7 remains the
accepted baseline because no verified stable PG19 pgvector build was available.

| Component | Selected version | Rationale |
| --- | --- | --- |
| Rancher Desktop | 1.25.0 | Latest stable release. Provides Moby (`dockerd`) and Docker Compose compatibility while preserving existing WSL2 distributions when upgraded in place. |
| Docker Engine (inside Rancher Desktop) | 29.9.2 | Bundled stable engine in Rancher Desktop 1.25.0. |
| Docker Compose | 5.7.0 | Bundled stable Compose plugin in Rancher Desktop 1.25.0. |
| PostgreSQL | 18.7 | Latest stable PostgreSQL 18 minor at provisioning time. PostgreSQL 19.0 was released on 2026-11-19, but the critical pgvector extension has no verified stable PG19 build. |
| PostGIS | 3.7.0 | Official release supports PostgreSQL 14–19; the Windows bundle is available for PG18. Used through the pinned `postgis/postgis:18-3.7` image. |
| pgvector | 0.8.7 | Latest stable release with the relevant security fixes. Official Docker tags are available through PostgreSQL 18 only; this is the reason for holding the baseline at PG18. |
| pg_cron | v1.6.8 | Latest stable tag; official README documents PostgreSQL 18 packages. Installed only in `postgres`; no jobs are scheduled. |
| pgAdmin 4 | 9.19 | Latest stable official desktop release for database administration. |
| DBeaver Community | 26.2.5 | Latest stable official release for cross-database inspection and query work. |
| Alembic | 1.20.1 | Existing backend-pinned migration tool. Offline SQL rendering compatibility was verified after migration fixes. |
| psycopg | 3.x | Existing backend driver; enforced by `app.core.config.get_database_url()`. |

## Why PostgreSQL 18.7 and not 19

PostgreSQL 19.0 is a stable upstream release, but the SOFRA schema depends on
`vector`. The official pgvector 0.8.7 image matrix ends at PostgreSQL 18, and no
stable PG19 package/build was announced at verification time. Adopting PG19
would require compiling unreleased or unofficial extension artifacts, which
violates the stable-only requirement. The stack should move to PG19 only after
pgvector and every other critical extension publishes verified stable support.

## Base image pin

The PostGIS base image is pinned by multi-arch digest:

```text
postgis/postgis:18-3.7@sha256:fe440a27c6567aefa932e988962e5827bb2c29e4b97dac2ca5268f5eafe10262
```

pgvector and pg_cron are compiled inside that image from their official release
tags (`v0.8.7` and `v1.6.8`). No source from forks or pre-release branches is
used.

## Deferred extensions

The following were evaluated but not installed because there is no current
architectural or configuration requirement:

- `pgaudit` — no audit-policy configuration exists in the application.
- `hypopg` — no hypothetical-index workflow exists.
- `pg_partman` — no partitioned table lifecycle exists.

They can be added later through the same pinned-build pattern if a concrete use
case is approved.
