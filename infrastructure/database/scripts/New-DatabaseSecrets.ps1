param([switch]$Force)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$names = @(
    'sofra_admin_password',
    'sofra_app_dev_password',
    'sofra_app_test_password',
    'sofra_migrations_password',
    'sofra_monitor_password'
)

foreach ($name in $names) {
    $path = Join-Path $script:SecretDir "$name.txt"
    if ((Test-Path -LiteralPath $path) -and -not $Force) {
        Write-Host "Kept existing secret file: $name (use -Force to rotate)."
        continue
    }
    $bytes = [byte[]]::new(36)
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }
    $value = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
    [System.IO.File]::WriteAllText($path, $value + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Generated secret file: $name"
}

$envPath = Join-Path $script:DatabaseRoot '.env'
if (-not (Test-Path -LiteralPath $envPath)) {
    Copy-Item -LiteralPath (Join-Path $script:DatabaseRoot '.env.example') -Destination $envPath
    Write-Host 'Created .env from .env.example (no real secrets are stored in it).'
}

$backupDir = 'C:\Users\ahmad\.sofra\database\backups'
if (-not (Test-Path -LiteralPath $backupDir)) {
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    Write-Host "Created backup directory: $backupDir"
}
Write-Host 'Secrets are ready. Never commit the secrets/ directory or the generated .env.'
