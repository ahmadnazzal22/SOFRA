# SOFRA database image: PostgreSQL 18 + PostGIS 3.7 + pgvector 0.8.7 + pg_cron 1.6.8.
#
# The base image is pinned by multi-arch digest (verified from Docker Hub on
# 2026-11-20). pgvector and pg_cron are compiled from pinned official release
# tags; no nightly, RC, or community DLL/source is used.
ARG POSTGIS_IMAGE=postgis/postgis:18-3.7@sha256:fe440a27c6567aefa932e988962e5827bb2c29e4b97dac2ca5268f5eafe10262
FROM ${POSTGIS_IMAGE}

ARG PGVECTOR_VERSION=0.8.7
ARG PG_CRON_VERSION=v1.6.8

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        git \
        postgresql-server-dev-18; \
    rm -rf /var/lib/apt/lists/*

RUN set -eux; \
    git clone --depth 1 --branch "v${PGVECTOR_VERSION}" https://github.com/pgvector/pgvector.git /tmp/pgvector-src; \
    make -C /tmp/pgvector-src -j"$(nproc)"; \
    make -C /tmp/pgvector-src install; \
    rm -rf /tmp/pgvector-src

RUN set -eux; \
    git clone --depth 1 --branch "${PG_CRON_VERSION}" https://github.com/citusdata/pg_cron.git /tmp/pgcron-src; \
    make -C /tmp/pgcron-src -j"$(nproc)"; \
    make -C /tmp/pgcron-src install; \
    rm -rf /tmp/pgcron-src

# Versions are surfaced by the health check through pg_available_extensions.
LABEL org.sofra.database.postgres="18" \
      org.sofra.database.postgis="3.7" \
      org.sofra.database.pgvector="${PGVECTOR_VERSION}" \
      org.sofra.database.pgcron="${PG_CRON_VERSION}"
