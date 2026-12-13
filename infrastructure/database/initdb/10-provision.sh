#!/usr/bin/env bash
# Runs once, only when sofra_infra_pgdata is empty.
# Creates the two databases, least-privilege roles, all mandatory extensions,
# default privileges, and the restricted monitoring role. No business seed data.
set -euo pipefail

secret() {
  local file="/run/secrets/$1"
  if [[ ! -s "$file" ]]; then
    echo "Missing secret: $1" >&2
    exit 1
  fi
  cat "$file"
}

ADMIN_PASS="$(secret sofra_admin_password)"       # used by POSTGRES_PASSWORD_FILE too
DEV_PASS="$(secret sofra_app_dev_password)"
TEST_PASS="$(secret sofra_app_test_password)"
MIGRATE_PASS="$(secret sofra_migrations_password)"
MONITOR_PASS="$(secret sofra_monitor_password)"
unset ADMIN_PASS

psql_admin() {
  psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname postgres "$@"
}

psql_admin <<SQL
-- Provisioning roles. None of these roles is used by the application as superuser.
CREATE ROLE sofra_migrations LOGIN PASSWORD '${MIGRATE_PASS}';
CREATE ROLE sofra_app_dev LOGIN PASSWORD '${DEV_PASS}';
CREATE ROLE sofra_app_test LOGIN PASSWORD '${TEST_PASS}';
CREATE ROLE sofra_monitor LOGIN PASSWORD '${MONITOR_PASS}' NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT pg_read_all_stats TO sofra_monitor;

-- The admin role exists only for provisioning/backups. It is never used by the
-- backend, migrations, tests, or monitoring connections.
CREATE DATABASE sofra_dev OWNER sofra_migrations;
CREATE DATABASE sofra_test OWNER sofra_migrations;
SQL
unset DEV_PASS TEST_PASS MIGRATE_PASS MONITOR_PASS

provision_database() {
  local database="$1"
  local app_role="$2"

  psql_admin --dbname "$database" <<SQL
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO sofra_migrations;
GRANT USAGE ON SCHEMA public TO ${app_role}, sofra_monitor;

-- Mandatory extensions. Created by the provisioning superuser, never by the
-- application role. IF NOT EXISTS keeps re-running this script harmless.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS btree_gin;
CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER DEFAULT PRIVILEGES FOR ROLE sofra_migrations IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${app_role};
ALTER DEFAULT PRIVILEGES FOR ROLE sofra_migrations IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO ${app_role};
ALTER DEFAULT PRIVILEGES FOR ROLE sofra_migrations IN SCHEMA public
  GRANT EXECUTE ON FUNCTIONS TO ${app_role};

GRANT SELECT ON TABLE public.spatial_ref_sys TO ${app_role}, sofra_monitor;

-- Monitoring data must not be exposed to ordinary application users.
REVOKE ALL ON pg_stat_statements FROM PUBLIC;
GRANT SELECT ON pg_stat_statements TO sofra_monitor;

REVOKE ALL ON DATABASE ${database} FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE ${database} TO ${app_role}, sofra_migrations, sofra_monitor;
SQL
}

provision_database sofra_dev sofra_app_dev
provision_database sofra_test sofra_app_test

# pg_cron is a single-database extension. It lives in `postgres`; no jobs are
# scheduled by this infrastructure. Business workflows stay in the backend.
psql_admin <<'SQL'
CREATE EXTENSION IF NOT EXISTS pg_cron;
REVOKE ALL ON SCHEMA cron FROM PUBLIC;
GRANT USAGE ON SCHEMA cron TO sofra_monitor;
SQL

echo "SOFRA database provisioning completed."
