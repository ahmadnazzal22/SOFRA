param(
    [Parameter(Mandatory)][string]$BackupFile,
    [Parameter(Mandatory)][string]$TargetDatabase,
    [switch]$Force
)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

if ($TargetDatabase -notmatch '^[a-z][a-z0-9_]*$') { throw 'Invalid target database name.' }
if (-not (Test-Path -LiteralPath $BackupFile)) { throw "Backup file not found: $BackupFile" }

$shaPath = "$BackupFile.sha256"
if (Test-Path -LiteralPath $shaPath) {
    $expected = (Get-Content -LiteralPath $shaPath -Raw).Trim().Split(' ')[0]
    $actual = (Get-FileHash -LiteralPath $BackupFile -Algorithm SHA256).Hash
    if ($actual -ne $expected) { throw 'Backup checksum mismatch; refusing to restore.' }
}

$exists = Invoke-DatabaseSql -Database postgres -Sql "SELECT 1 FROM pg_database WHERE datname='$TargetDatabase';"
if ($exists -eq '1' -and -not $Force) {
    throw "Target '$TargetDatabase' already exists. Use -Force only if you are certain its data may be replaced."
}
if ($exists -ne '1') {
    & (Get-DockerCommand) compose --file $script:ComposeFile exec -T db createdb -U sofra_admin -O sofra_migrations $TargetDatabase
    if ($LASTEXITCODE -ne 0) { throw "Could not create restore target '$TargetDatabase'." }
}

$containerFile = "/tmp/sofra_restore_$([guid]::NewGuid().ToString('N')).dump"
& (Get-DockerCommand) cp $BackupFile "sofra-infra-postgres:$containerFile"
if ($LASTEXITCODE -ne 0) { throw 'Could not copy backup into container.' }

try {
    # --exit-on-error without --clean: the target is a fresh database. With
    # -Force on an existing target, --clean --if-exists replaces objects.
    $restoreArgs = @('compose', '--file', $script:ComposeFile, 'exec', '-T', 'db',
                     'pg_restore', '-U', 'sofra_admin', '-d', $TargetDatabase, '--no-owner', '--no-privileges')
    if ($Force) { $restoreArgs += @('--clean', '--if-exists') }
    $restoreArgs += $containerFile
    & (Get-DockerCommand) @restoreArgs
    if ($LASTEXITCODE -ne 0) { throw 'pg_restore reported errors.' }
}
finally {
    & (Get-DockerCommand) compose --file $script:ComposeFile exec -T db rm -f $containerFile | Out-Null
}

$tables = Invoke-DatabaseSql -Database $TargetDatabase -Sql "SELECT count(*) FROM pg_tables WHERE schemaname='public';"
Write-Output "RESTORE_OK $TargetDatabase -> $BackupFile (public tables: $tables)"
