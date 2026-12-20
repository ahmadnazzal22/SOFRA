. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$failures = [System.Collections.Generic.List[string]]::new()
function Assert-Equal {
    param([string]$Name, [string]$Actual, [string]$Expected)
    if ($Actual -ne $Expected) { $failures.Add("${Name}: expected '$Expected', got '$Actual'") }
}
function Assert-Contains {
    param([string]$Name, [string]$Actual, [string[]]$Expected)
    foreach ($item in $Expected) {
        if ($Actual -notmatch [regex]::Escape($item)) { $failures.Add("${Name}: missing '$item'") }
    }
}

$version = Invoke-DatabaseSql -Database postgres -Sql "SHOW server_version;"
Assert-Contains 'PostgreSQL major' $version @('18.')
if ($failures.Count -gt 0) { $failures.ToArray() | ForEach-Object { Write-Error $_ }; exit 1 }

$minor = ($version -split ' ')[0]
$preload = Invoke-DatabaseSql -Database postgres -Sql "SHOW shared_preload_libraries;"
Assert-Contains 'shared_preload_libraries' $preload @('pg_stat_statements', 'pg_cron')
$timezone = Invoke-DatabaseSql -Database postgres -Sql "SHOW timezone;"
Assert-Equal 'timezone' $timezone 'UTC'

$databases = Invoke-DatabaseSql -Database postgres -Sql "SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database WHERE datname IN ('sofra_dev','sofra_test');"
Assert-Equal 'databases' $databases 'sofra_dev,sofra_test'

foreach ($database in @('sofra_dev', 'sofra_test')) {
    $extensions = Invoke-DatabaseSql -Database $database -Sql @"
SELECT string_agg(extname || '=' || extversion, ',' ORDER BY extname)
FROM pg_extension
WHERE extname IN ('postgis','vector','pg_stat_statements','pg_trgm','unaccent','btree_gin','btree_gist');
"@
    Assert-Contains "$database extensions" $extensions @(
        'postgis=3.7', 'vector=0.8.7', 'pg_stat_statements=', 'pg_trgm=',
        'unaccent=', 'btree_gin=', 'btree_gist='
    )

    $roles = Invoke-DatabaseSql -Database $database -Sql @"
SELECT string_agg(rolname || ':super=' || rolsuper || ':login=' || rolcanlogin, ',' ORDER BY rolname)
FROM pg_roles
WHERE rolname IN ('sofra_app_dev','sofra_app_test','sofra_migrations','sofra_monitor');
"@
    Assert-Contains "$database roles" $roles @(
        'sofra_app_dev:super=false:login=true',
        'sofra_app_test:super=false:login=true',
        'sofra_migrations:super=false:login=true',
        'sofra_monitor:super=false:login=true'
    )
}

$cron = Invoke-DatabaseSql -Database postgres -Sql "SELECT extversion FROM pg_extension WHERE extname='pg_cron';"
Assert-Contains 'pg_cron version' $cron @('1.6')

if ($failures.Count -gt 0) {
    Write-Error "Database health check FAILED with $($failures.Count) problem(s):"
    $failures | ForEach-Object { Write-Error " - $_" }
    exit 1
}

Write-Host "Database health check PASSED (PostgreSQL $minor; databases: $databases; 7 mandatory extensions in each database)."
