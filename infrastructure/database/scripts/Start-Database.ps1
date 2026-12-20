param([switch]$Build)
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

if (-not (Test-Path -LiteralPath (Join-Path $script:SecretDir 'sofra_admin_password.txt'))) {
    throw 'Secrets are missing. Run New-DatabaseSecrets.ps1 first.'
}
if ($Build) {
    Invoke-Compose up -d --build
} else {
    Invoke-Compose up -d
}
Wait-DatabaseHealthy
Write-Host 'SOFRA database runtime is healthy (existing named volume preserved).'
