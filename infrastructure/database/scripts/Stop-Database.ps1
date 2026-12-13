. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')
# `stop` preserves the container, its filesystem, and the named volume.
Invoke-Compose stop
Write-Host 'SOFRA database stopped; data volume sofra_infra_pgdata was not removed.'
