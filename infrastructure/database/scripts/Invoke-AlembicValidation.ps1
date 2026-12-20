. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

# Offline validation never contacts a database, but Alembic still reads the
# configured URL. Point it at sofra_test through the process environment only.
$env:DATABASE_URL = Get-DatabaseUrl -Database sofra_test -Role sofra_migrations
$env:SOFRA_MIGRATION_DATABASE = 'sofra_test'
$env:SOFRA_MIGRATION_CONFIRM = ''
Remove-Item Env:\SOFRA_TESTING -ErrorAction SilentlyContinue

$backend = Join-Path $script:RepoRoot 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Backend virtualenv not found: $python" }

$artifactDir = Join-Path $script:DatabaseRoot 'artifacts'
if (-not (Test-Path -LiteralPath $artifactDir)) {
    New-Item -ItemType Directory -Path $artifactDir | Out-Null
}

function Write-Artifact {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][AllowEmptyString()][string[]]$Lines
    )
    $path = Join-Path $artifactDir $Name
    [System.IO.File]::WriteAllText(
        $path,
        (($Lines -join [Environment]::NewLine) + [Environment]::NewLine),
        (New-Object System.Text.UTF8Encoding($false))
    )
    return $path
}

$failures = [System.Collections.Generic.List[string]]::new()
$summary = [System.Collections.Generic.List[string]]::new()

Push-Location $backend
try {
    $heads = @(& $python -m alembic heads)
    if ($LASTEXITCODE -ne 0) { throw 'alembic heads failed.' }
    $headsPath = Write-Artifact -Name 'alembic_heads.txt' -Lines $heads
    $summary.Add("HEADS_COUNT=$($heads.Count)")
    $summary.Add("HEAD=$($heads[0].Trim())")
    if ($heads.Count -ne 1) { $failures.Add("Expected exactly one head, got $($heads.Count).") }

    $history = @(& $python -m alembic history --verbose)
    if ($LASTEXITCODE -ne 0) { throw 'alembic history --verbose failed.' }
    $historyPath = Write-Artifact -Name 'alembic_history.txt' -Lines $history
    $summary.Add("HISTORY_LINES=$($history.Count)")

    $upgradeSql = @(& $python -m alembic upgrade head --sql)
    if ($LASTEXITCODE -ne 0) { throw 'alembic upgrade head --sql failed.' }
    $upgradePath = Write-Artifact -Name 'alembic_validation_upgrade.sql' -Lines $upgradeSql
    $summary.Add("UPGRADE_SQL_BYTES=$((Get-Item -LiteralPath $upgradePath).Length)")

    $downgradeSql = @(& $python -m alembic downgrade head:base --sql)
    if ($LASTEXITCODE -ne 0) { throw 'alembic downgrade head:base --sql failed.' }
    $downgradePath = Write-Artifact -Name 'alembic_validation_downgrade.sql' -Lines $downgradeSql
    $summary.Add("DOWNGRADE_SQL_BYTES=$((Get-Item -LiteralPath $downgradePath).Length)")

    $upgradeText = [System.IO.File]::ReadAllText($upgradePath)
    $downgradeText = [System.IO.File]::ReadAllText($downgradePath)
    foreach ($needle in @('CREATE TABLE', 'bronze', 'promotions.read', 'delivery.pricing.read')) {
        if (-not $upgradeText.Contains($needle)) { $failures.Add("Upgrade SQL is missing expected text: $needle") }
    }
    if (-not $downgradeText.Contains('DROP TABLE')) { $failures.Add('Downgrade SQL is missing DROP TABLE.') }
    if ($upgradeText -match 'VALUES\s*\(\s*NULL\s*,') {
        $failures.Add('Upgrade SQL still contains a NULL-leading seed row.')
    }
}
finally {
    Pop-Location
}

if ($failures.Count -gt 0) {
    $summary.Add('RESULT=FAIL')
    $failures | ForEach-Object { $summary.Add("FAILURE=$_") }
    Write-Artifact -Name 'alembic_validation_summary.txt' -Lines $summary | Out-Null
    $failures | ForEach-Object { Write-Error $_ }
    exit 1
}

$summary.Add('RESULT=PASS')
$summaryPath = Write-Artifact -Name 'alembic_validation_summary.txt' -Lines $summary
$summary | ForEach-Object { Write-Host $_ }
Write-Host "ALEMBIC_VALIDATION_ARTIFACTS $artifactDir"
