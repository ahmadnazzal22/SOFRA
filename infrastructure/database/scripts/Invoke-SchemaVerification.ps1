# Verifies both migrated SOFRA databases: schema, Alembic revision, privileges,
# seed data, extensions, isolation, and role boundaries. Writes an evidence
# artifact; never prints secrets.
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$artifactPath = Join-Path $script:DatabaseRoot "artifacts\schema_verification_$stamp.txt"
$lines = [System.Collections.Generic.List[string]]::new()
$failures = 0

function Add-Line {
    param([Parameter(Mandatory)][string]$Text)
    $script:lines.Add($Text)
}

function Assert-Equal {
    param(
        [Parameter(Mandatory)][string]$Label,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Actual,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Expected
    )
    if ($Actual -eq $Expected) {
        Add-Line "CHECK ${Label}=PASS expected='$Expected'"
    }
    else {
        $script:failures++
        Add-Line "CHECK ${Label}=FAIL expected='$Expected' actual='$Actual'"
    }
}

function Assert-Contains {
    param(
        [Parameter(Mandatory)][string]$Label,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Actual,
        [Parameter(Mandatory)][string]$ExpectedPart
    )
    if ($Actual.Contains($ExpectedPart)) {
        Add-Line "CHECK ${Label}=PASS contains='$ExpectedPart'"
    }
    else {
        $script:failures++
        Add-Line "CHECK ${Label}=FAIL missing='$ExpectedPart' actual='$Actual'"
    }
}

function Get-TableSnapshot {
    param([Parameter(Mandatory)][string]$Database)
    Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(
  schemaname || '.' || tablename || '=' ||
  (xpath('/row/c/text()', query_to_xml(
    format('SELECT count(*) AS c FROM %I.%I', schemaname, tablename), false, true, ''
  )))[1]::text,
  ',' ORDER BY schemaname, tablename), 'EMPTY')
FROM pg_tables
WHERE schemaname NOT IN ('pg_catalog', 'information_schema');
"@
}

function Assert-DatabaseSchema {
    param(
        [Parameter(Mandatory)][string]$Database,
        [Parameter(Mandatory)][string]$AppRole
    )
    $prefix = $Database.ToUpperInvariant().Replace('_', '_')

    $revision = Invoke-DatabaseSql -Database $Database -Sql 'SELECT version_num FROM public.alembic_version;'
    $revisionRows = Invoke-DatabaseSql -Database $Database -Sql 'SELECT count(*)::text FROM public.alembic_version;'
    Add-Line "${prefix}_ALEMBIC_REVISION=$revision"
    Add-Line "${prefix}_ALEMBIC_REVISION_ROWS=$revisionRows"
    Assert-Equal "${prefix}_ALEMBIC_REVISION" $revision 'd20261120pyld'
    Assert-Equal "${prefix}_ALEMBIC_REVISION_ROWS" $revisionRows '1'

    $tables = Invoke-DatabaseSql -Database $Database -Sql "SELECT count(*)::text FROM pg_tables WHERE schemaname='public';"
    $constraints = Invoke-DatabaseSql -Database $Database -Sql "SELECT count(*)::text FROM pg_constraint WHERE connamespace='public'::regnamespace;"
    $indexes = Invoke-DatabaseSql -Database $Database -Sql "SELECT count(*)::text FROM pg_indexes WHERE schemaname='public';"
    $triggers = Invoke-DatabaseSql -Database $Database -Sql "SELECT count(*)::text FROM pg_trigger WHERE NOT tgisinternal;"
    Add-Line "${prefix}_PUBLIC_TABLES=$tables"
    Add-Line "${prefix}_PUBLIC_CONSTRAINTS=$constraints"
    Add-Line "${prefix}_PUBLIC_INDEXES=$indexes"
    Add-Line "${prefix}_NON_INTERNAL_TRIGGERS=$triggers"
    Assert-Equal "${prefix}_PUBLIC_TABLES" $tables '50'
    Assert-Equal "${prefix}_PUBLIC_CONSTRAINTS" $constraints '661'
    Assert-Equal "${prefix}_PUBLIC_INDEXES" $indexes '133'
    Assert-Equal "${prefix}_NON_INTERNAL_TRIGGERS" $triggers '9'

    $orderConstraints = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(conname, ',' ORDER BY conname), 'NONE')
FROM pg_constraint
WHERE conrelid='public.orders'::regclass AND contype='c';
"@
    Add-Line "${prefix}_ORDER_CHECK_CONSTRAINTS=$orderConstraints"
    Assert-Contains "${prefix}_ORDER_TOTAL_CONSTRAINT" $orderConstraints 'ck_orders_total_consistent'
    Assert-Contains "${prefix}_ORDER_DISCOUNT_CONSTRAINT" $orderConstraints 'ck_orders_discount_total_consistent'

    $appendTriggers = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(tgname, ',' ORDER BY tgname), 'NONE')
FROM pg_trigger
WHERE NOT tgisinternal
  AND tgrelid IN (
    'public.auth_audit_logs'::regclass,
    'public.delivery_fuel_prices'::regclass,
    'public.loyalty_ledger_entries'::regclass
  );
"@
    Add-Line "${prefix}_APPEND_ONLY_TRIGGERS=$appendTriggers"
    Assert-Equal "${prefix}_APPEND_ONLY_TRIGGERS" $appendTriggers 'trg_auth_audit_logs_append_only,trg_auth_audit_logs_no_truncate,trg_delivery_fuel_prices_append_only,trg_delivery_fuel_prices_no_truncate,trg_loyalty_ledger_append_only,trg_loyalty_ledger_no_truncate'

    $gistIndexes = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(indexname, ',' ORDER BY indexname), 'NONE')
FROM pg_indexes
WHERE schemaname='public' AND indexdef LIKE '%USING gist%';
"@
    Add-Line "${prefix}_GIST_INDEXES=$gistIndexes"
    Assert-Equal "${prefix}_GIST_INDEXES" $gistIndexes 'ix_branches_location_gist,ix_delivery_zones_boundary_gist,ix_orders_delivery_location_gist'

    $geometryColumns = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(
  f_table_name || '.' || f_geometry_column || ':srid=' || srid || ':type=' || type,
  ',' ORDER BY f_table_name), 'NONE')
FROM geometry_columns
WHERE f_table_schema='public';
"@
    Add-Line "${prefix}_GEOMETRY_COLUMNS=$geometryColumns"
    Assert-Equal "${prefix}_GEOMETRY_COLUMNS" $geometryColumns 'branches.location:srid=4326:type=POINT,delivery_zones.boundary:srid=4326:type=POLYGON,orders.delivery_location:srid=4326:type=POINT'

    $spatialRows = Invoke-DatabaseSql -Database $Database -Sql 'SELECT count(*)::text FROM public.spatial_ref_sys;'
    Add-Line "${prefix}_SPATIAL_REF_SYS_ROWS=$spatialRows"
    Assert-Equal "${prefix}_SPATIAL_REF_SYS_ROWS" $spatialRows '8500'

    $grants = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(DISTINCT grantee || ':' || privilege_type, ',' ORDER BY grantee || ':' || privilege_type), 'NONE')
FROM information_schema.role_table_grants
WHERE table_schema='public' AND grantee LIKE 'sofra_%';
"@
    Add-Line "${prefix}_ROLE_TABLE_GRANTS=$grants"

    $appGrants = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(DISTINCT privilege_type, ',' ORDER BY privilege_type), 'NONE')
FROM information_schema.role_table_grants
WHERE table_schema='public' AND grantee='$AppRole';
"@
    Add-Line "${prefix}_APP_GRANTS=$appGrants"
    Assert-Equal "${prefix}_APP_GRANTS" $appGrants 'DELETE,INSERT,SELECT,UPDATE'

    $appTruncate = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(DISTINCT grantee, ',' ORDER BY grantee), 'NONE')
FROM information_schema.role_table_grants
WHERE table_schema='public' AND privilege_type='TRUNCATE' AND grantee LIKE 'sofra_app_%';
"@
    Add-Line "${prefix}_APP_TRUNCATE_GRANTS=$appTruncate"
    Assert-Equal "${prefix}_APP_TRUNCATE_GRANTS" $appTruncate 'NONE'

    $monitorWriteGrants = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(DISTINCT privilege_type, ',' ORDER BY privilege_type), 'NONE')
FROM information_schema.role_table_grants
WHERE table_schema='public' AND grantee='sofra_monitor' AND privilege_type <> 'SELECT';
"@
    Add-Line "${prefix}_MONITOR_WRITE_GRANTS=$monitorWriteGrants"
    Assert-Equal "${prefix}_MONITOR_WRITE_GRANTS" $monitorWriteGrants 'NONE'

    $duplicateGrants = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(entry || ':' || n, ',' ORDER BY entry), 'NONE')
FROM (
  SELECT grantee || '.' || table_name || ':' || privilege_type AS entry, count(*) AS n
  FROM information_schema.role_table_grants
  WHERE table_schema='public' AND grantee LIKE 'sofra_%'
  GROUP BY grantee, table_name, privilege_type
  HAVING count(*) > 1
) duplicates;
"@
    Add-Line "${prefix}_DUPLICATE_TABLE_GRANTS=$duplicateGrants"
    Assert-Equal "${prefix}_DUPLICATE_TABLE_GRANTS" $duplicateGrants 'NONE'

    $duplicateTables = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT coalesce(string_agg(relname || ':' || n, ',' ORDER BY relname), 'NONE')
FROM (
  SELECT relname, count(*) AS n
  FROM pg_class
  WHERE relnamespace='public'::regnamespace AND relkind='r'
  GROUP BY relname
  HAVING count(*) > 1
) duplicates;
"@
    Add-Line "${prefix}_DUPLICATE_TABLE_NAMES=$duplicateTables"
    Assert-Equal "${prefix}_DUPLICATE_TABLE_NAMES" $duplicateTables 'NONE'

    $tableOwners = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT string_agg(DISTINCT pg_get_userbyid(relowner), ',' ORDER BY pg_get_userbyid(relowner))
FROM pg_class
WHERE relnamespace='public'::regnamespace AND relkind='r';
"@
    Add-Line "${prefix}_TABLE_OWNERS=$tableOwners"
    Assert-Equal "${prefix}_TABLE_OWNERS" $tableOwners 'sofra_admin,sofra_migrations'

    $cron = Invoke-DatabaseSql -Database $Database -Sql "SELECT count(*)::text FROM pg_extension WHERE extname='pg_cron';"
    Add-Line "${prefix}_PG_CRON=$cron"
    Assert-Equal "${prefix}_PG_CRON" $cron '0'

    $snapshot = Get-TableSnapshot -Database $Database
    Add-Line "${prefix}_TABLE_SNAPSHOT=$snapshot"
    return $snapshot
}

try {
    Add-Line "SCHEMA_VERIFICATION_STARTED_UTC=$stamp"
    Add-Line "COMPOSE_PROJECT=sofra-database-infra"
    Add-Line "VOLUME=sofra_infra_pgdata"

    $serverVersion = Invoke-DatabaseSql -Database postgres -Sql 'SHOW server_version;'
    Add-Line "SERVER_VERSION=$serverVersion"
    Assert-Contains 'SERVER_VERSION' $serverVersion '18.7'

    $databases = Invoke-DatabaseSql -Database postgres -Sql @"
SELECT string_agg(datname, ',' ORDER BY datname)
FROM pg_database
WHERE datname IN ('sofra_dev', 'sofra_test');
"@
    Add-Line "DATABASES=$databases"
    Assert-Equal 'DATABASES' $databases 'sofra_dev,sofra_test'

    $devSnapshot = Assert-DatabaseSchema -Database sofra_dev -AppRole sofra_app_dev
    $testSnapshot = Assert-DatabaseSchema -Database sofra_test -AppRole sofra_app_test
    Assert-Equal 'DATABASE_SNAPSHOTS_DISTINCT' (([bool]($devSnapshot -ne $testSnapshot)).ToString().ToLowerInvariant()) 'true'

    $devSchemaSeeds = Invoke-DatabaseSql -Database sofra_dev -Sql @"
SELECT 'permissions=' || (SELECT count(*) FROM public.permissions) ||
       ',loyalty_tiers=' || (SELECT count(*) FROM public.loyalty_tiers) ||
       ',loyalty_program_settings=' || (SELECT count(*) FROM public.loyalty_program_settings);
"@
    Add-Line "DEV_SCHEMA_SEEDS=$devSchemaSeeds"
    Assert-Equal 'DEV_SCHEMA_SEEDS' $devSchemaSeeds 'permissions=14,loyalty_tiers=4,loyalty_program_settings=1'

    foreach ($table in @('brands', 'stores', 'branches', 'items', 'branch_items', 'menus', 'orders', 'users', 'source_restaurants', 'source_catalog_items', 'source_import_batches')) {
        $count = Invoke-DatabaseSql -Database sofra_dev -Sql "SELECT count(*)::text FROM public.$table;"
        Add-Line "DEV_BUSINESS_ROWS_$($table.ToUpperInvariant())=$count"
        Assert-Equal "DEV_BUSINESS_ROWS_$($table.ToUpperInvariant())" $count '0'
    }

    $seedCounts = Invoke-DatabaseSql -Database sofra_test -Sql @"
SELECT 'brands=' || (SELECT count(*) FROM public.brands) ||
       ',stores=' || (SELECT count(*) FROM public.stores) ||
       ',branches=' || (SELECT count(*) FROM public.branches) ||
       ',items=' || (SELECT count(*) FROM public.items) ||
       ',branch_items=' || (SELECT count(*) FROM public.branch_items) ||
       ',hours=' || (SELECT count(*) FROM public.branch_opening_hours) ||
       ',source_restaurants=' || (SELECT count(*) FROM public.source_restaurants) ||
       ',source_catalog_items=' || (SELECT count(*) FROM public.source_catalog_items);
"@
    Add-Line "TEST_SEED_COUNTS=$seedCounts"
    Assert-Equal 'TEST_SEED_COUNTS' $seedCounts 'brands=22,stores=22,branches=22,items=1152,branch_items=1152,hours=154,source_restaurants=22,source_catalog_items=1152'

    $sourceSha = Invoke-DatabaseSql -Database sofra_test -Sql @"
SELECT source_sha256 FROM public.source_import_batches ORDER BY created_at DESC LIMIT 1;
"@
    Add-Line "SOURCE_CATALOG_SHA256=$sourceSha"
    Assert-Equal 'SOURCE_CATALOG_SHA256' $sourceSha 'e30c934904166812c6d96718885b24e0ecee3dcb60012bc5d8694050f007410b'

    $roles = Invoke-DatabaseSql -Database sofra_test -Sql @"
SELECT string_agg(
  rolname || ':super=' || rolsuper || ',createdb=' || rolcreatedb ||
  ',createrole=' || rolcreaterole || ',login=' || rolcanlogin,
  ';' ORDER BY rolname)
FROM pg_roles
WHERE rolname LIKE 'sofra_%';
"@
    Add-Line "ROLE_ATTRIBUTES=$roles"
    Assert-Contains 'ADMIN_IS_SUPERUSER' $roles 'sofra_admin:super=true'
    Assert-Contains 'APP_DEV_IS_NOT_SUPERUSER' $roles 'sofra_app_dev:super=false'
    Assert-Contains 'APP_TEST_IS_NOT_SUPERUSER' $roles 'sofra_app_test:super=false'
    Assert-Contains 'MIGRATIONS_IS_NOT_SUPERUSER' $roles 'sofra_migrations:super=false'
    Assert-Contains 'MONITOR_IS_NOT_SUPERUSER' $roles 'sofra_monitor:super=false'

    $unexpectedSuperusers = Invoke-DatabaseSql -Database sofra_test -Sql @"
SELECT coalesce(string_agg(rolname, ',' ORDER BY rolname), 'NONE')
FROM pg_roles
WHERE rolname LIKE 'sofra_%' AND rolsuper AND rolname <> 'sofra_admin';
"@
    Add-Line "UNEXPECTED_SUPERUSERS=$unexpectedSuperusers"
    Assert-Equal 'UNEXPECTED_SUPERUSERS' $unexpectedSuperusers 'NONE'

    $memberships = Invoke-DatabaseSql -Database sofra_test -Sql @"
SELECT coalesce(string_agg(r.rolname || '<-' || m.rolname, ',' ORDER BY r.rolname, m.rolname), 'NONE')
FROM pg_auth_members am
JOIN pg_roles r ON r.oid=am.roleid
JOIN pg_roles m ON m.oid=am.member
WHERE r.rolname LIKE 'pg_%' OR m.rolname LIKE 'sofra_%';
"@
    Add-Line "RELEVANT_ROLE_MEMBERSHIPS=$memberships"
    Assert-Contains 'MONITOR_STATS_MEMBERSHIP' $memberships 'pg_read_all_stats<-sofra_monitor'

    $connectBoundaries = Invoke-DatabaseSql -Database postgres -Sql @"
SELECT 'app_dev_to_dev=' || has_database_privilege('sofra_app_dev','sofra_dev','CONNECT')::text ||
       ',app_dev_to_test=' || has_database_privilege('sofra_app_dev','sofra_test','CONNECT')::text ||
       ',app_test_to_test=' || has_database_privilege('sofra_app_test','sofra_test','CONNECT')::text ||
       ',app_test_to_dev=' || has_database_privilege('sofra_app_test','sofra_dev','CONNECT')::text ||
       ',monitor_to_dev=' || has_database_privilege('sofra_monitor','sofra_dev','CONNECT')::text ||
       ',monitor_to_test=' || has_database_privilege('sofra_monitor','sofra_test','CONNECT')::text;
"@
    Add-Line "CONNECT_BOUNDARIES=$connectBoundaries"
    Assert-Equal 'CONNECT_BOUNDARIES' $connectBoundaries 'app_dev_to_dev=true,app_dev_to_test=false,app_test_to_test=true,app_test_to_dev=false,monitor_to_dev=true,monitor_to_test=true'

    $cronPostgres = Invoke-DatabaseSql -Database postgres -Sql "SELECT count(*)::text FROM pg_extension WHERE extname='pg_cron';"
    $cronJobs = Invoke-DatabaseSql -Database postgres -Sql 'SELECT count(*)::text FROM cron.job;'
    Add-Line "PG_CRON_POSTGRES=$cronPostgres"
    Add-Line "PG_CRON_JOBS=$cronJobs"
    Assert-Equal 'PG_CRON_POSTGRES' $cronPostgres '1'
    Assert-Equal 'PG_CRON_JOBS' $cronJobs '0'

    Add-Line "SUMMARY=failures=$failures"
}
finally {
    [System.IO.File]::WriteAllLines($artifactPath, $lines, (New-Object System.Text.UTF8Encoding($false)))
}

if ($failures -gt 0) {
    throw "Schema verification failed with $failures check(s). See $artifactPath"
}

Write-Host "SCHEMA_VERIFICATION_OK $artifactPath (failures=0)"
