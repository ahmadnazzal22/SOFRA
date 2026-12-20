param(
    [string[]]$BackendTests = @(
        'tests/test_catalog_migration.py',
        'tests/test_order_migration.py',
        'tests/test_pricing_migration.py',
        'tests/test_store_branch_one_to_many_migration.py',
        'tests/test_audit_append_only.py',
        'tests/test_orders_integration.py',
        'tests/test_catalog_crud_integration.py',
        'tests/test_multi_branch_catalog_ingestion.py',
        'tests/test_dev_provisioning.py',
        'tests/test_permission_provisioning.py',
        'tests/test_test_environment_database_routing.py'
    )
)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

Set-BackendEnvironment -Target sofra_test
$env:SOFRA_TESTING = '1'
$env:SOFRA_ENVIRONMENT = 'test'

$backend = Join-Path $script:RepoRoot 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Backend virtualenv not found: $python" }

# Count every non-system table dynamically so this check also works before
# sofra_dev has been migrated (at that point it contains only spatial_ref_sys).
$snapshotSql = @"
SELECT coalesce(string_agg(
  schemaname || '.' || tablename || '=' ||
  (xpath('/row/c/text()', query_to_xml(
    format('SELECT count(*) AS c FROM %I.%I', schemaname, tablename), false, true, ''
  )))[1]::text,
  ',' ORDER BY schemaname, tablename), '')
FROM pg_tables
WHERE schemaname NOT IN ('pg_catalog', 'information_schema');
"@
$devSnapshot = Invoke-DatabaseSql -Database sofra_dev -Sql $snapshotSql

Push-Location $backend
$previousErrorAction = $ErrorActionPreference
try {
    # pytest emits deprecation warnings on stderr; keep them as output instead
    # of allowing DatabaseCommon.ps1's Stop preference to abort the run.
    $ErrorActionPreference = 'Continue'
    & $python -m pytest -q @BackendTests (Join-Path $script:DatabaseRoot 'tests/test_database_health.py') 2>&1
    $code = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $previousErrorAction
    Pop-Location
}

$devAfter = Invoke-DatabaseSql -Database sofra_dev -Sql $snapshotSql
if ($devSnapshot -ne $devAfter) {
    throw "sofra_dev changed during tests: before=$devSnapshot after=$devAfter"
}
Write-Host "DEV_ISOLATION_OK sofra_dev counts unchanged: $devAfter"
if ($code -ne 0) { throw "Database tests failed (pytest exit $code)." }
Write-Host 'DATABASE_TESTS_PASSED'
