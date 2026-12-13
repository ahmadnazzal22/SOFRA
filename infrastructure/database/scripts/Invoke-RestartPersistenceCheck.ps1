# Controlled restart check: confirms that a container restart preserves the
# named volume, host port, Alembic revisions, and all table counts. No recreate,
# volume removal, or database overwrite is performed.
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$artifactPath = Join-Path $script:DatabaseRoot "artifacts\restart_persistence_$stamp.txt"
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

function Get-Revision {
    param([Parameter(Mandatory)][string]$Database)
    $present = Invoke-DatabaseSql -Database $Database -Sql @"
SELECT (to_regclass('public.alembic_version') IS NOT NULL)::text;
"@
    if ($present -eq 'true') {
        return Invoke-DatabaseSql -Database $Database -Sql 'SELECT version_num FROM public.alembic_version;'
    }
    return 'NONE'
}

function Get-ContainerFacts {
    $docker = Get-DockerCommand
    $containerId = (& $docker compose --file $script:ComposeFile ps -q db).Trim()
    $mountsJson = (& $docker inspect --format '{{json .Mounts}}' $containerId).Trim()
    $mounts = $null
    if ($mountsJson) { $mounts = $mountsJson | ConvertFrom-Json }
    $dataMount = $mounts | Where-Object { $_.Destination -eq '/var/lib/postgresql' } | Select-Object -First 1
    return [pscustomobject]@{
        Id          = $containerId
        Health      = (& $docker inspect --format '{{.State.Health.Status}}' $containerId).Trim()
        Restarts    = (& $docker inspect --format '{{.RestartCount}}' $containerId).Trim()
        Volume      = if ($dataMount) { [string]$dataMount.Name } else { 'NONE' }
        Port        = (& $docker port sofra-infra-postgres 5432).Trim()
        ServerVer   = Invoke-DatabaseSql -Database postgres -Sql 'SHOW server_version;'
    }
}

try {
    Add-Line "RESTART_PERSISTENCE_STARTED_UTC=$stamp"
    Add-Line "COMMAND=Restart-Database.ps1 (docker compose restart; no down, no -v, no volume delete)"

    $before = Get-ContainerFacts
    $devBefore = Get-TableSnapshot -Database sofra_dev
    $testBefore = Get-TableSnapshot -Database sofra_test
    $devRevisionBefore = Get-Revision -Database sofra_dev
    $testRevisionBefore = Get-Revision -Database sofra_test

    Add-Line "BEFORE_CONTAINER_ID=$($before.Id)"
    Add-Line "BEFORE_HEALTH=$($before.Health)"
    Add-Line "BEFORE_RESTART_COUNT=$($before.Restarts)"
    Add-Line "BEFORE_VOLUME=$($before.Volume)"
    Add-Line "BEFORE_PORT=$($before.Port)"
    Add-Line "BEFORE_SERVER_VERSION=$($before.ServerVer)"
    Add-Line "BEFORE_DEV_SNAPSHOT=$devBefore"
    Add-Line "BEFORE_TEST_SNAPSHOT=$testBefore"
    Add-Line "BEFORE_DEV_REVISION=$devRevisionBefore"
    Add-Line "BEFORE_TEST_REVISION=$testRevisionBefore"

    $restartOutput = & (Join-Path $PSScriptRoot 'Restart-Database.ps1')
    foreach ($line in $restartOutput) { Add-Line "RESTART_SCRIPT: $line" }

    $tcp = Test-NetConnection -ComputerName 127.0.0.1 -Port 55620 -InformationLevel Quiet -WarningAction SilentlyContinue
    Add-Line "HOST_TCP_55620=$tcp"

    $after = Get-ContainerFacts
    $devAfter = Get-TableSnapshot -Database sofra_dev
    $testAfter = Get-TableSnapshot -Database sofra_test
    $devRevisionAfter = Get-Revision -Database sofra_dev
    $testRevisionAfter = Get-Revision -Database sofra_test

    Add-Line "AFTER_CONTAINER_ID=$($after.Id)"
    Add-Line "AFTER_HEALTH=$($after.Health)"
    Add-Line "AFTER_RESTART_COUNT=$($after.Restarts)"
    Add-Line "AFTER_VOLUME=$($after.Volume)"
    Add-Line "AFTER_PORT=$($after.Port)"
    Add-Line "AFTER_SERVER_VERSION=$($after.ServerVer)"
    Add-Line "AFTER_DEV_SNAPSHOT=$devAfter"
    Add-Line "AFTER_TEST_SNAPSHOT=$testAfter"
    Add-Line "AFTER_DEV_REVISION=$devRevisionAfter"
    Add-Line "AFTER_TEST_REVISION=$testRevisionAfter"

    Assert-Equal 'CONTAINER_NOT_RECREATED' $after.Id $before.Id
    Assert-Equal 'HEALTH' $after.Health 'healthy'
    Assert-Equal 'VOLUME_UNCHANGED' $after.Volume $before.Volume
    Assert-Equal 'VOLUME_NAME' $after.Volume 'sofra_infra_pgdata'
    Assert-Equal 'PORT_UNCHANGED' $after.Port $before.Port
    Assert-Equal 'PORT_VALUE' $after.Port '127.0.0.1:55620'
    Assert-Equal 'HOST_TCP' ([string]$tcp) 'True'
    Assert-Equal 'SERVER_VERSION_UNCHANGED' $after.ServerVer $before.ServerVer
    Assert-Equal 'DEV_DATA_UNCHANGED' $devAfter $devBefore
    Assert-Equal 'TEST_DATA_UNCHANGED' $testAfter $testBefore
    Assert-Equal 'DEV_REVISION_UNCHANGED' $devRevisionAfter $devRevisionBefore
    Assert-Equal 'TEST_REVISION_UNCHANGED' $testRevisionAfter $testRevisionBefore

    Add-Line "SUMMARY=failures=$failures"
}
finally {
    [System.IO.File]::WriteAllLines($artifactPath, $lines, (New-Object System.Text.UTF8Encoding($false)))
}

if ($failures -gt 0) {
    throw "Restart persistence check failed with $failures check(s). See $artifactPath"
}

Write-Host "RESTART_PERSISTENCE_OK $artifactPath (failures=0)"
