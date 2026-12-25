<#
.SYNOPSIS
Runs a passive-only OWASP ZAP scan against an isolated loopback Next.js target.

.DESCRIPTION
Starts the local Next production server bound to 127.0.0.1, starts the pinned
local ZAP daemon with an isolated home and a per-run API key, drives ordinary
GET requests through the ZAP proxy, waits for the passive queue to drain, and
records message and alert counts. No spider, fuzzer, active scan, quickurl or
ATTACK-mode action is used. The API key is generated per run and never printed.
#>

[CmdletBinding()]
param(
  [int] $TargetPort = 3101,
  [int] $ApiPort = 8090
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Continue'

$repo = Split-Path -Parent $PSScriptRoot
$reports = Join-Path $repo 'quality\reports'
New-Item -ItemType Directory -Force $reports | Out-Null

$javaBin = 'C:\Program Files\Eclipse Adoptium\jdk-21.0.13.10002-hotspot\bin'
$zapAppDir = Join-Path $repo 'quality\tools\zap\Zed Attack Proxy'
$zapBat = Join-Path $zapAppDir 'zap.bat'
$zapHome = Join-Path $repo 'quality\tools\zap\home-passive'
$target = "http://127.0.0.1:$TargetPort"
$apiBase = "http://127.0.0.1:$ApiPort"
# In ZAP 2.17 daemon mode the network add-on's main proxy and the API share
# the port supplied by -port. There is no separate proxy listener to drive.
$proxy = "http://127.0.0.1:$ApiPort"
$apiKey = [guid]::NewGuid().ToString('N')

$nextProc = $null
$zapProc = $null

function Stop-Tree {
  param([System.Diagnostics.Process] $Process)
  if ($null -eq $Process) { return }
  # taskkill /T follows cmd.exe -> npx -> node and java child trees on Windows.
  try { & taskkill.exe /PID $Process.Id /T /F 2>&1 | Out-Null } catch { }
}

function Stop-PortOwner {
  param([int[]] $Ports)
  foreach ($port in $Ports) {
    $owners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($owner in $owners) {
      try { & taskkill.exe /PID $owner.OwningProcess /T /F 2>&1 | Out-Null } catch { }
    }
  }
}

function Wait-ForUrl {
  param([string] $Url, [int] $Seconds = 90)
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
      if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { return $true }
    } catch { }
    Start-Sleep -Milliseconds 700
  }
  return $false
}

try {
  $java = Join-Path $javaBin 'java.exe'
  $jar = Join-Path $zapAppDir 'zap-2.17.0.jar'
  if (-not (Test-Path $zapBat -PathType Leaf)) { throw 'zap.bat not found' }
  if (-not (Test-Path $java -PathType Leaf)) { throw 'Java 21 not found' }
  if (-not (Test-Path $jar -PathType Leaf)) { throw 'ZAP jar not found' }
  foreach ($port in @($TargetPort, $ApiPort)) {
    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) { throw "port $port is already in use; refusing to touch an unrelated process" }
  }

  New-Item -ItemType Directory -Force $zapHome | Out-Null

  Write-Host 'STARTING_TARGET'
  $nextProc = Start-Process -FilePath 'cmd.exe' `
    -ArgumentList '/c', "npx next start -p $TargetPort -H 127.0.0.1" `
    -WorkingDirectory $repo -PassThru -WindowStyle Hidden
  if (-not (Wait-ForUrl -Url "$target/signin" -Seconds 120)) {
    throw "isolated target did not become ready at $target"
  }
  Write-Host "TARGET_READY=$target"

  Write-Host 'STARTING_ZAP_DAEMON'
  # Launch the pinned Java + JAR directly. Routing through cmd.exe stripped the
  # quotes around the "Zed Attack Proxy" path and prevented the daemon starting.
  $daemonOut = Join-Path $reports 'zap-passive-daemon.stdout.log'
  $daemonErr = Join-Path $reports 'zap-passive-daemon.stderr.log'
  $zapArgs = @(
    '-Xmx512m',
    '-jar', ('"' + $jar + '"'),
    '-daemon', '-port', "$ApiPort",
    '-dir', ('"' + $zapHome + '"'),
    '-config', "api.key=$apiKey"
  )
  $zapProc = Start-Process -FilePath $java -ArgumentList $zapArgs `
    -WorkingDirectory $zapAppDir -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $daemonOut -RedirectStandardError $daemonErr

  $apiReady = $false
  for ($i = 0; $i -lt 60; $i++) {
    try {
      $v = Invoke-RestMethod -Uri "$apiBase/JSON/core/view/version/" -Headers @{ 'X-ZAP-API-Key' = $apiKey } -TimeoutSec 3 -ErrorAction Stop
      if ($v.version) { $apiReady = $true; $zapVersion = $v.version; break }
    } catch { }
    Start-Sleep -Seconds 2
  }
  if (-not $apiReady) {
    $tailOut = if (Test-Path $daemonOut) { (Get-Content $daemonOut -Tail 15) -join ' | ' } else { '<no stdout>' }
    $tailErr = if (Test-Path $daemonErr) { (Get-Content $daemonErr -Tail 15) -join ' | ' } else { '<no stderr>' }
    throw "ZAP API did not become ready. stdout: $tailOut stderr: $tailErr"
  }
  Write-Host "ZAP_API_READY=$zapVersion"

  # Passive scanning only. Ensure scope restriction does not silently drop proxied messages.
  Invoke-RestMethod -Uri "$apiBase/JSON/pscan/action/setScanOnlyInScope/" -Method Post `
    -Headers @{ 'X-ZAP-API-Key' = $apiKey } -Body @{ onlyInScope = 'false' } | Out-Null

  Write-Host 'DRIVING_PROXIED_REQUESTS'
  # curl.exe honours an explicit proxy for loopback targets; PowerShell's
  # Invoke-WebRequest bypassed it even with WebProxy.BypassProxyOnLocal = false.
  $paths = @('/', '/signin', '/manage', '/manage/finance', '/manage/pricing')
  $driven = 0
  $succeeded = 0
  foreach ($path in $paths) {
    & curl.exe --silent --show-error --proxy $proxy --noproxy '' --max-time 30 `
      --user-agent 'KORSERA-passive-verification/1.0' --output NUL "$target$path" 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { $succeeded++ }
    # Redirects and backend 502s are still messages in ZAP, so every attempt counts.
    $driven++
  }
  Write-Host "PROXIED_REQUESTS=$driven"
  Write-Host "PROXY_SUCCESSES=$succeeded"

  $records = -1
  for ($i = 0; $i -lt 45; $i++) {
    $p = Invoke-RestMethod -Uri "$apiBase/JSON/pscan/view/recordsToScan/" `
      -Headers @{ 'X-ZAP-API-Key' = $apiKey } -TimeoutSec 10
    $records = [int]($p.recordsToScan)
    if ($records -eq 0) { break }
    Start-Sleep -Seconds 2
  }
  $messages = Invoke-RestMethod -Uri "$apiBase/JSON/core/view/numberOfMessages/" `
    -Headers @{ 'X-ZAP-API-Key' = $apiKey } -TimeoutSec 10
  $alerts = Invoke-RestMethod -Uri "$apiBase/JSON/alert/view/alerts/" `
    -Headers @{ 'X-ZAP-API-Key' = $apiKey } -TimeoutSec 30
  $alertItems = @($alerts)
  if ($alerts -is [pscustomobject] -and $alerts.PSObject.Properties.Name -contains 'alerts') {
    $alertItems = @($alerts.alerts)
  }

  $alertItems | ConvertTo-Json -Depth 12 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-passive-alerts.json')
  $summary = [pscustomobject]@{
    target = $target
    zapVersion = $zapVersion
    proxiedRequests = $driven
    messagesInZap = [int]($messages.numberOfMessages)
    recordsToScan = $records
    alertCount = @($alertItems).Count
    mode = 'passive-only'
    activeScanRun = $false
  }
  $summary | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-passive-summary.json')

  Write-Host "ZAP_VERSION=$zapVersion"
  Write-Host "MESSAGES_IN_ZAP=$($summary.messagesInZap)"
  Write-Host "RECORDS_TO_SCAN=$records"
  Write-Host "ALERT_COUNT=$($summary.alertCount)"
  if ($summary.messagesInZap -le 0) { throw 'passive scan verification failed: ZAP captured no messages' }
  if ($records -ne 0) { throw "passive queue did not drain: $records records remain" }
  Write-Host 'ZAP_PASSIVE_SCAN=PASS'
  exit 0
}
catch {
  Write-Host "ZAP_PASSIVE_SCAN=FAIL"
  Write-Host "ERROR=$($_.Exception.Message)"
  exit 1
}
finally {
  if ($zapProc -and -not $zapProc.HasExited) {
    try {
      Invoke-RestMethod -Uri "$apiBase/JSON/core/action/shutdown/" -Method Post `
        -Headers @{ 'X-ZAP-API-Key' = $apiKey } -TimeoutSec 5 -ErrorAction SilentlyContinue | Out-Null
    } catch { }
    Start-Sleep -Seconds 2
  }
  Stop-Tree -Process $zapProc
  Stop-Tree -Process $nextProc
  Stop-PortOwner -Ports @($TargetPort, $ApiPort)
}
