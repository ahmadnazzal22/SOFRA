param([ValidateSet('sofra_dev', 'sofra_test', 'both')][string]$Database = 'both')
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$targets = if ($Database -eq 'both') { @('sofra_dev', 'sofra_test') } else { @($Database) }
$backupDir = Get-BackupDirectory
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')

foreach ($target in $targets) {
    $fileName = "$target`_$stamp.dump"
    $containerPath = "/backups/$fileName"
    $hostPath = Join-Path $backupDir $fileName

    # pg_dump runs inside the container. Its output file is on the host backup
    # mount, outside the PostgreSQL data directory. No password is in argv.
    & (Get-DockerCommand) compose --file $script:ComposeFile exec -T db pg_dump -U sofra_admin -d $target -Fc -f $containerPath
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed for $target." }

    if (-not (Test-Path -LiteralPath $hostPath) -or ((Get-Item -LiteralPath $hostPath).Length -le 0)) {
        throw "Backup file missing or empty on host: $hostPath"
    }
    $hash = (Get-FileHash -LiteralPath $hostPath -Algorithm SHA256).Hash
    [System.IO.File]::WriteAllText("$hostPath.sha256", "$hash  $fileName$([Environment]::NewLine)")
    Write-Output "BACKUP_OK $target -> $fileName ($((Get-Item -LiteralPath $hostPath).Length) bytes)"
}
