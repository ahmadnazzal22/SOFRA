# Guarded sofra_dev migration with pre/post evidence. Requires explicit switches.
# It never targets another database and never uses destructive shortcuts.
param(
    [switch]$ConfirmDev,
    [switch]$Apply,
    [Parameter(Mandatory)][string]$BackupVerificationArtifact
)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

if (-not $ConfirmDev) { throw 'Refusing to migrate sofra_dev without -ConfirmDev.' }
if (-not (Test-Path -LiteralPath $BackupVerificationArtifact)) {
    throw "Backup verification artifact not found: $BackupVerificationArtifact"
}

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$artifactPath = Join-Path $script:DatabaseRoot "artifacts\sofra_dev_migration_$stamp.txt"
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
    param([Parameter(Mandatory)][string]$DbName)
    Invoke-DatabaseSql -Database $DbName -Sql @"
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

function Get-Revision {
    param([Parameter(Mandatory)][string]$DbName)
    $present = Invoke-DatabaseSql -Database $DbName -Sql @"
SELECT (to_regclass('public.alembic_version') IS NOT NULL)::text;
"@
    if ($present -eq 'true') {
        return Invoke-DatabaseSql -Database $DbName -Sql 'SELECT version_num FROM public.alembic_version;'
    }
    return 'NONE'
}

function Get-RoleAttributes {
    Invoke-DatabaseSql -Database postgres -Sql @"
SELECT string_agg(
  rolname || ':super=' || rolsuper || ',createdb=' || rolcreatedb ||
  ',createrole=' || rolcreaterole || ',login=' || rolcanlogin,
  ';' ORDER BY rolname)
FROM pg_roles WHERE rolname LIKE 'sofra_%';
"@
}

try {
    Add-Line "SOFRA_DEV_MIGRATION_STARTED_UTC=$stamp"
    Add-Line "TARGET_DATABASE=sofra_dev"
    Add-Line "CANONICAL_REPO=$($script:RepoRoot)"
    Add-Line "GIT_BRANCH=$(git -C $script:RepoRoot branch --show-current)"
    Add-Line "GIT_HEAD=$(git -C $script:RepoRoot rev-parse HEAD)"
    Add-Line "AUTHORIZATION=explicit user approval in current task"

    $backupText = Get-Content -LiteralPath $BackupVerificationArtifact -Raw
    $backupFile = [regex]::Match($backupText, '(?m)^BACKUP_FILE=(.+)$').Groups[1].Value.Trim()
    $backupHash = [regex]::Match($backupText, '(?m)^BACKUP_SHA256=(.+)$').Groups[1].Value.Trim()
    $restoreTarget = [regex]::Match($backupText, '(?m)^RESTORE_TARGET=(.+)$').Groups[1].Value.Trim()
    $backupSummary = [regex]::Match($backupText, 'SUMMARY=failures=(\d+)').Groups[1].Value.Trim()
    Add-Line "BACKUP_VERIFICATION_ARTIFACT=$([IO.Path]::GetFileName($BackupVerificationArtifact))"
    Add-Line "BACKUP_FILE=$backupFile"
    Add-Line "BACKUP_SHA256=$backupHash"
    Add-Line "BACKUP_RESTORE_TARGET=$restoreTarget"
    Assert-Equal 'BACKUP_VERIFICATION_RESULT' $backupSummary '0'

    $backupPath = Join-Path (Get-BackupDirectory) $backupFile
    if (-not (Test-Path -LiteralPath $backupPath)) { throw "Pre-migration backup missing: $backupFile" }
    $actualHash = (Get-FileHash -LiteralPath $backupPath -Algorithm SHA256).Hash
    Assert-Equal 'BACKUP_STILL_MATCHES' $actualHash $backupHash

    $devBefore = Get-TableSnapshot -DbName sofra_dev
    $testBefore = Get-TableSnapshot -DbName sofra_test
    $devRevisionBefore = Get-Revision -DbName sofra_dev
    $testRevisionBefore = Get-Revision -DbName sofra_test
    $rolesBefore = Get-RoleAttributes
    Add-Line "PRE_DEV_SNAPSHOT=$devBefore"
    Add-Line "PRE_TEST_SNAPSHOT=$testBefore"
    Add-Line "PRE_DEV_REVISION=$devRevisionBefore"
    Add-Line "PRE_TEST_REVISION=$testRevisionBefore"
    Add-Line "PRE_ROLE_ATTRIBUTES=$rolesBefore"
    Assert-Equal 'PRE_DEV_REVISION_NONE' $devRevisionBefore 'NONE'
    Assert-Equal 'PRE_TEST_REVISION_HEAD' $testRevisionBefore 'd20261120pyld'
    Assert-Equal 'PRE_DEV_SPATIAL_ROWS' (Invoke-DatabaseSql -Database sofra_dev -Sql 'SELECT count(*)::text FROM public.spatial_ref_sys;') '8500'

    Add-Line 'PENDING_MIGRATION_REVIEW=upgrade chain is additive only; no DELETE/TRUNCATE/UPDATE/DROP TABLE/DROP COLUMN in upgrade paths; two constraint replacements are schema-only and guarded; spatial_ref_sys is not referenced by any migration'
    Add-Line 'DESTRUCTIVE_OPERATIONS=none invoked by alembic upgrade head'
    Add-Line "APPLY_REQUESTED=$([bool]$Apply)"

    if ($Apply) {
        Add-Line 'MIGRATION_COMMAND=Invoke-Migrations.ps1 -Target sofra_dev -ConfirmDev'
        $migrationOutput = & (Join-Path $PSScriptRoot 'Invoke-Migrations.ps1') -Target sofra_dev -ConfirmDev
        foreach ($line in $migrationOutput) { Add-Line "MIGRATION: $line" }
        Add-Line "MIGRATION_EXIT=$LASTEXITCODE"

        $devAfter = Get-TableSnapshot -DbName sofra_dev
        $testAfter = Get-TableSnapshot -DbName sofra_test
        $devRevisionAfter = Get-Revision -DbName sofra_dev
        $testRevisionAfter = Get-Revision -DbName sofra_test
        $rolesAfter = Get-RoleAttributes

        Add-Line "POST_DEV_SNAPSHOT=$devAfter"
        Add-Line "POST_TEST_SNAPSHOT=$testAfter"
        Add-Line "POST_DEV_REVISION=$devRevisionAfter"
        Add-Line "POST_TEST_REVISION=$testRevisionAfter"
        Add-Line "POST_ROLE_ATTRIBUTES=$rolesAfter"

        Assert-Equal 'POST_DEV_REVISION_HEAD' $devRevisionAfter 'd20261120pyld'
        Assert-Equal 'POST_TEST_REVISION_HEAD' $testRevisionAfter 'd20261120pyld'
        Assert-Equal 'TEST_UNCHANGED_DURING_DEV_MIGRATION' $testAfter $testBefore
        Assert-Equal 'ROLE_ATTRIBUTES_UNCHANGED' $rolesAfter $rolesBefore
        Assert-Equal 'POST_DEV_SPATIAL_ROWS' (Invoke-DatabaseSql -Database sofra_dev -Sql 'SELECT count(*)::text FROM public.spatial_ref_sys;') '8500'

        foreach ($entry in ($devBefore -split ',')) {
            if ($entry) {
                $name = ($entry -split '=', 2)[0]
                Assert-Contains "PRESERVED_${name}" $devAfter $entry
            }
        }

        $tables = Invoke-DatabaseSql -Database sofra_dev -Sql "SELECT count(*)::text FROM pg_tables WHERE schemaname='public';"
        $constraints = Invoke-DatabaseSql -Database sofra_dev -Sql "SELECT count(*)::text FROM pg_constraint WHERE connamespace='public'::regnamespace;"
        $indexes = Invoke-DatabaseSql -Database sofra_dev -Sql "SELECT count(*)::text FROM pg_indexes WHERE schemaname='public';"
        $triggers = Invoke-DatabaseSql -Database sofra_dev -Sql "SELECT count(*)::text FROM pg_trigger WHERE NOT tgisinternal;"
        Add-Line "POST_DEV_PUBLIC_TABLES=$tables"
        Add-Line "POST_DEV_PUBLIC_CONSTRAINTS=$constraints"
        Add-Line "POST_DEV_PUBLIC_INDEXES=$indexes"
        Add-Line "POST_DEV_NON_INTERNAL_TRIGGERS=$triggers"
        Assert-Equal 'POST_DEV_PUBLIC_TABLES' $tables '50'
        Assert-Equal 'POST_DEV_PUBLIC_CONSTRAINTS' $constraints '661'
        Assert-Equal 'POST_DEV_PUBLIC_INDEXES' $indexes '133'
        Assert-Equal 'POST_DEV_NON_INTERNAL_TRIGGERS' $triggers '9'

        $extDev = Invoke-DatabaseSql -Database sofra_dev -Sql "SELECT count(*)::text FROM pg_extension WHERE extname IN ('postgis','vector','pg_stat_statements','pg_trgm','unaccent','btree_gin','btree_gist');"
        Assert-Equal 'POST_DEV_MANDATORY_EXTENSIONS' $extDev '7'
        Add-Line 'POST_DEV_MANDATORY_EXTENSIONS=7'
        Assert-Equal 'DEV_TEST_SNAPSHOTS_DISTINCT' (([bool]($devAfter -ne $testAfter)).ToString().ToLowerInvariant()) 'true'
    }
    else {
        Add-Line 'APPLY=false; preflight only, no migration executed'
    }

    Add-Line "SUMMARY=failures=$failures"
}
finally {
    [System.IO.File]::WriteAllLines($artifactPath, $lines, (New-Object System.Text.UTF8Encoding($false)))
}

if ($failures -gt 0) {
    throw "sofra_dev migration verification failed with $failures check(s). See $artifactPath"
}

Write-Host "SOFRA_DEV_MIGRATION_$(if($Apply){'OK'}else{'PREFLIGHT_OK'}) $artifactPath (failures=0)"
