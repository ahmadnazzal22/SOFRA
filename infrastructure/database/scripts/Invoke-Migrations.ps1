param(
    [Parameter(Mandatory)][ValidateSet('sofra_test', 'sofra_dev')][string]$Target,
    [switch]$ConfirmDev,
    [switch]$SkipOfflineRender
)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

if ($Target -eq 'sofra_dev' -and -not $ConfirmDev) {
    throw 'Refusing to migrate sofra_dev without -ConfirmDev.'
}

$backend = Join-Path $script:RepoRoot 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Backend virtualenv not found: $python" }

$env:DATABASE_URL = Get-DatabaseUrl -Database $Target -Role sofra_migrations
$env:TEST_DATABASE_URL = Get-DatabaseUrl -Database sofra_test -Role sofra_app_test
$env:SOFRA_MIGRATION_DATABASE = $Target
$env:SOFRA_MIGRATION_CONFIRM = if ($Target -eq 'sofra_dev') { 'sofra_dev' } else { '' }
Remove-Item Env:\SOFRA_TESTING -ErrorAction SilentlyContinue

Push-Location $backend
try {
    $heads = @(& $python -m alembic heads)
    if ($LASTEXITCODE -ne 0) { throw 'alembic heads failed.' }
    if (($heads | Measure-Object).Count -ne 1) { throw "Expected exactly one Alembic head, got: $($heads -join '; ')" }
    Write-Host "ALEMBIC_HEAD_OK $($heads[0].Trim())"

    if (-not $SkipOfflineRender) {
        $artifactDir = Join-Path $script:DatabaseRoot 'artifacts'
        if (-not (Test-Path -LiteralPath $artifactDir)) { New-Item -ItemType Directory -Path $artifactDir | Out-Null }
        $sqlPath = Join-Path $artifactDir "offline_${Target}_head.sql"
        $sql = & $python -m alembic upgrade head --sql
        if ($LASTEXITCODE -ne 0) { throw 'Offline migration render failed.' }
        $text = ($sql -join [Environment]::NewLine) + [Environment]::NewLine
        [System.IO.File]::WriteAllText($sqlPath, $text, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "OFFLINE_SQL_OK $sqlPath ($((Get-Item -LiteralPath $sqlPath).Length) bytes)"
    }

    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Online migration to $Target failed." }
    Write-Host "MIGRATION_OK $Target -> $($heads[0].Trim())"
}
finally {
    Pop-Location
}
