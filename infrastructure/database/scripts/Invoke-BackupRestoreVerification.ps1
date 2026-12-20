# Verifies backup/restore for one live database using a NEW isolated target.
# Never overwrites sofra_dev or sofra_test. Writes an evidence artifact; no secrets.
param(
    [ValidateSet('sofra_dev', 'sofra_test')][string]$Database = 'sofra_test'
)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$artifactPath = Join-Path $script:DatabaseRoot "artifacts\backup_restore_verification_${Database}_$stamp.txt"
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

try {
    Add-Line "BACKUP_RESTORE_VERIFICATION_STARTED_UTC=$stamp"
    Add-Line "SOURCE_DATABASE=$Database"
    Add-Line "STRATEGY=fresh_target_no_force_no_overwrite"

    $sourceBefore = Get-TableSnapshot -DbName $Database
    $devBefore = Get-TableSnapshot -DbName sofra_dev
    $testBefore = Get-TableSnapshot -DbName sofra_test
    $sourceRevisionBefore = Get-Revision -DbName $Database
    $devRevisionBefore = Get-Revision -DbName sofra_dev
    $testRevisionBefore = Get-Revision -DbName sofra_test
    Add-Line "SOURCE_BEFORE=$sourceBefore"
    Add-Line "SOFRA_DEV_BEFORE=$devBefore"
    Add-Line "SOFRA_TEST_BEFORE=$testBefore"
    Add-Line "SOURCE_REVISION_BEFORE=$sourceRevisionBefore"
    Add-Line "SOFRA_DEV_REVISION_BEFORE=$devRevisionBefore"
    Add-Line "SOFRA_TEST_REVISION_BEFORE=$testRevisionBefore"

    $backupOutput = & (Join-Path $PSScriptRoot 'Backup-Database.ps1') -Database $Database
    foreach ($line in $backupOutput) { Add-Line "BACKUP_SCRIPT: $line" }
    $pattern = "^BACKUP_OK $Database -> (\S+) "
    $backupLine = $backupOutput | Where-Object { $_ -match $pattern } | Select-Object -First 1
    if (-not $backupLine) { throw "Backup script did not report a backup file for $Database." }
    $fileName = [regex]::Match($backupLine, $pattern).Groups[1].Value
    $backupPath = Join-Path (Get-BackupDirectory) $fileName
    if (-not (Test-Path -LiteralPath $backupPath)) { throw "Backup file missing: $fileName" }

    $expectedHash = (Get-Content -LiteralPath "$backupPath.sha256" -Raw).Trim().Split(' ')[0]
    $actualHash = (Get-FileHash -LiteralPath $backupPath -Algorithm SHA256).Hash
    Add-Line "BACKUP_FILE=$fileName"
    Add-Line "BACKUP_BYTES=$((Get-Item -LiteralPath $backupPath).Length)"
    Add-Line "BACKUP_SHA256=$actualHash"
    Assert-Equal 'BACKUP_CHECKSUM' $actualHash $expectedHash

    $docker = Get-DockerCommand
    $toc = & $docker compose --file $script:ComposeFile exec -T db pg_restore -l "/backups/$fileName"
    if ($LASTEXITCODE -ne 0 -or -not $toc -or $toc.Count -eq 0) {
        throw "pg_restore could not read the backup TOC: $fileName"
    }
    Add-Line "BACKUP_FORMAT=custom (pg_restore --list succeeded)"
    Add-Line "BACKUP_TOC_ENTRIES=$($toc.Count)"

    $target = "sofra_restore_verify_${Database}_$stamp"
    $exists = Invoke-DatabaseSql -Database postgres -Sql "SELECT 1 FROM pg_database WHERE datname='$target';"
    if ($exists -eq '1') { throw "Restore target already exists; refusing to reuse it: $target" }

    $restoreOutput = & (Join-Path $PSScriptRoot 'Restore-Database.ps1') -BackupFile $backupPath -TargetDatabase $target
    foreach ($line in $restoreOutput) { Add-Line "RESTORE_SCRIPT: $line" }
    Add-Line "RESTORE_TARGET=$target"
    Add-Line "RESTORE_TARGET_RETAINED=true (no drop command is issued by this workflow)"

    $targetSnapshot = Get-TableSnapshot -DbName $target
    $targetRevision = Get-Revision -DbName $target
    Add-Line "RESTORE_TARGET_TABLE_SNAPSHOT=$targetSnapshot"
    Add-Line "RESTORE_TARGET_REVISION=$targetRevision"
    Assert-Equal 'RESTORE_TARGET_MATCHES_SOURCE' $targetSnapshot $sourceBefore
    Assert-Equal 'RESTORE_TARGET_HEAD' $targetRevision $sourceRevisionBefore

    $devAfter = Get-TableSnapshot -DbName sofra_dev
    $testAfter = Get-TableSnapshot -DbName sofra_test
    $devRevisionAfter = Get-Revision -DbName sofra_dev
    $testRevisionAfter = Get-Revision -DbName sofra_test
    Add-Line "SOFRA_DEV_AFTER=$devAfter"
    Add-Line "SOFRA_TEST_AFTER=$testAfter"
    Add-Line "SOFRA_DEV_REVISION_AFTER=$devRevisionAfter"
    Add-Line "SOFRA_TEST_REVISION_AFTER=$testRevisionAfter"
    Assert-Equal 'SOFRA_DEV_NOT_OVERWRITTEN' $devAfter $devBefore
    Assert-Equal 'SOFRA_TEST_NOT_OVERWRITTEN' $testAfter $testBefore
    Assert-Equal 'SOFRA_DEV_REVISION_UNCHANGED' $devRevisionAfter $devRevisionBefore
    Assert-Equal 'SOFRA_TEST_REVISION_UNCHANGED' $testRevisionAfter $testRevisionBefore

    $databases = Invoke-DatabaseSql -Database postgres -Sql @"
SELECT string_agg(datname, ',' ORDER BY datname)
FROM pg_database
WHERE datname LIKE 'sofra_%';
"@
    Add-Line "DATABASES_AFTER_RESTORE=$databases"

    Add-Line "SUMMARY=failures=$failures"
}
finally {
    [System.IO.File]::WriteAllLines($artifactPath, $lines, (New-Object System.Text.UTF8Encoding($false)))
}

if ($failures -gt 0) {
    throw "Backup/restore verification failed for $Database with $failures check(s). See $artifactPath"
}

Write-Host "BACKUP_RESTORE_VERIFICATION_OK $Database $artifactPath (failures=0)"
