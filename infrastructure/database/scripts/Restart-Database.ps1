. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')
Invoke-Compose restart
Wait-DatabaseHealthy
Write-Host 'SOFRA database restarted; persistent data retained.'
