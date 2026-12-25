<#
.SYNOPSIS
Runs an AUTHORIZED, local-only OWASP ZAP active scan against a disposable
loopback Next.js target on 127.0.0.1:3101.

.DESCRIPTION
Explicit scope guarantees:
  * fresh isolated ZAP home/session and a per-run API key (never printed);
  * daemon bound to 127.0.0.1, updates/add-on checks disabled, Protect mode;
  * one context whose ONLY include regex is ^http://127.0.0.1:3101(/.*)?$
  * a fail-closed exclude regex for every other URL;
  * ascan/action/scan with inScopeOnly=true (no contextId override);
  * post-scan verification that every URL seen by ZAP matches the scope;
  * immediate abort/stop on any scope violation.

No spider, AJAX spider, fuzzer, quickurl, forced browse or ATTACK mode is used.
The target is a local production build with no backend; /api routes return 502
and are reported as observed, not suppressed.
#>

[CmdletBinding()]
param(
  [int] $TargetPort = 3101,
  [int] $ApiPort = 8090,
  [int] $PollSeconds = 900,
  [ValidateSet('', 'chrome-headless', 'edge-headless', 'firefox-headless')]
  [string] $DomXssBrowser = '',
  [string] $DomXssDriverPath = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Continue'

$repo = Split-Path -Parent $PSScriptRoot
$reports = Join-Path $repo 'quality\reports'
New-Item -ItemType Directory -Force $reports | Out-Null

$javaBin = 'C:\Program Files\Eclipse Adoptium\jdk-21.0.13.10002-hotspot\bin'
$zapAppDir = Join-Path $repo 'quality\tools\zap\Zed Attack Proxy'
$zapBat = Join-Path $zapAppDir 'zap.bat'
$zapHome = Join-Path $repo 'quality\tools\zap\home-active'
$target = "http://127.0.0.1:$TargetPort"
$apiBase = "http://127.0.0.1:$ApiPort"
# ZAP 2.17 daemon mode shares the API and proxy listener on -port.
$proxy = "http://127.0.0.1:$ApiPort"
$contextName = 'SOFRA_LOCAL_3101'
$includeRegex = '^http://127\.0\.0\.1:3101(?:/.*)?$'
$excludeRegex = '(?!^http://127\.0\.0\.1:3101(?:/.*)?$).*'
$apiKey = [guid]::NewGuid().ToString('N')

$nextProc = $null
$zapProc = $null
$scanId = $null
$scopeOk = $false

function Stop-Tree {
  param([System.Diagnostics.Process] $Process)
  if ($null -eq $Process) { return }
  try { & taskkill.exe /PID $Process.Id /T /F 2>&1 | Out-Null } catch { }
}

function Stop-PortOwner {
  param([int[]] $Ports)
  foreach ($port in $Ports) {
    $owners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($owner in $owners) {
      $address = $owner.LocalAddress
      if ($address -notin @('127.0.0.1', '::1', '0.0.0.0')) {
        throw "refusing to stop listener on non-loopback address $address"
      }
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

function Invoke-Zap {
  param(
    [string] $Path,
    [hashtable] $Query = @{},
    [string] $Method = 'Get',
    [int] $TimeoutSec = 30
  )
  $parts = @()
  foreach ($key in $Query.Keys) {
    $parts += "$([uri]::EscapeDataString($key))=$([uri]::EscapeDataString([string]$Query[$key]))"
  }
  $url = "$apiBase/JSON/$Path/"
  if ($parts.Count -gt 0) { $url += '?' + ($parts -join '&') }
  Write-Host "ZAP_API_CALL=$Method $Path"
  try {
    return Invoke-RestMethod -Uri $url -Method $Method `
      -Headers @{ 'X-ZAP-API-Key' = $apiKey } -TimeoutSec $TimeoutSec -ErrorAction Stop
  } catch {
    $detail = ''
    if ($_.Exception.Response) {
      try {
        $reader = [System.IO.StreamReader]::new($_.Exception.Response.GetResponseStream())
        $detail = $reader.ReadToEnd()
      } catch { }
    }
    Write-Host "ZAP_API_ERROR=$Path $($_.Exception.Message) $detail"
    throw
  }
}

function Convert-ToArray {
  param($Value)
  if ($null -eq $Value) { return @() }
  if ($Value -is [string]) { return @($Value) }
  if ($Value -is [System.Collections.IEnumerable] -and $Value -isnot [pscustomobject]) {
    return @($Value)
  }
  if ($Value -is [pscustomobject]) {
    foreach ($property in $Value.PSObject.Properties) {
      if ($property.Value -is [System.Collections.IEnumerable] -and $property.Value -isnot [string]) {
        return @($property.Value)
      }
    }
  }
  return @($Value)
}

function Convert-ToScopeUrl {
  param([string] $Value)
  $value = $Value.Trim()
  if (-not $value) { return '' }
  if ($value.StartsWith('/')) { return "$target$value" }
  if ($value -match '^https?://') { return $value }
  # core/view/hosts returns bare hosts. Assume the authorized scheme and port so
  # the legitimate proxy host is not falsely reported as out of scope.
  if ($value -notmatch ':\d+$') { $value = "$value`:$TargetPort" }
  return "http://$value"
}

function Test-InScope {
  param([string] $Url)
  if ([string]::IsNullOrWhiteSpace($Url)) { return $false }
  return [regex]::IsMatch((Convert-ToScopeUrl $Url), $includeRegex)
}

function Assert-Port8000Isolation {
  # Fail-closed isolation guard. No process may be listening on TCP 8000 on ANY
  # bind address before an active scan is sent: the loopback frontend proxies
  # BFF calls to that backend, which would open a path to the database.
  # Read-only: never stops a process or changes network/port configuration.
  $guardPort = 8000
  $blockReason = ''
  try {
    # Query the authoritative TCP table directly. Unlike Get-NetTCPConnection,
    # an empty result is not an error; -ErrorAction Stop still makes any real
    # CIM/permission failure fatal. No address filter: 127.0.0.1, ::1, 0.0.0.0,
    # :: and interface-specific binds must all be detected.
    $listeners = @(Get-CimInstance -ClassName MSFT_NetTCPConnection `
      -Namespace 'ROOT/StandardCimv2' -Filter "LocalPort=$guardPort AND State=2" `
      -ErrorAction Stop)
    foreach ($listener in $listeners) {
      if ($null -eq $listener) { $blockReason = 'empty listener record'; break }
      $bind = [string]$listener.LocalAddress
      $ownerPid = [string]$listener.OwningProcess
      $port = [string]$listener.LocalPort
      if ([string]::IsNullOrWhiteSpace($bind) -or [string]::IsNullOrWhiteSpace($ownerPid) -or $port -ne "$guardPort") {
        $blockReason = "ambiguous listener record (bind='$bind', pid='$ownerPid', port='$port')"
        break
      }
      Write-Host "PORT_8000_LISTENER=PID:$ownerPid BIND:$bind STATE:Listen"
      $blockReason = "PORT_8000_LISTENER_PRESENT=PID $ownerPid bound to $bind`:$guardPort (TCP Listen); refusing active scan because backend isolation is not proven"
      break
    }
  } catch {
    $blockReason = "PORT_8000_VERIFICATION_ERROR=$($_.Exception.Message); refusing active scan (fail closed)"
  }
  if ($blockReason) {
    Write-Host 'PORT_8000_ISOLATION_CHECK=FAIL'
    throw $blockReason
  }
  Write-Host 'PORT_8000_ISOLATION_CHECK=PASS'
}

function Get-DomXssDriverProperty {
  param([string] $BrowserId)
  switch ($BrowserId) {
    'chrome-headless'  { return 'webdriver.chrome.driver' }
    'edge-headless'    { return 'webdriver.edge.driver' }
    'firefox-headless' { return 'webdriver.gecko.driver' }
    default            { return '' }
  }
}

function Assert-DomXssPrerequisites {
  if ([string]::IsNullOrWhiteSpace($DomXssBrowser)) { return }
  if ([string]::IsNullOrWhiteSpace($DomXssDriverPath) -or -not (Test-Path -LiteralPath $DomXssDriverPath -PathType Leaf)) {
    throw 'DOM XSS driver path is required and must exist'
  }
  $driverVersionText = (& $DomXssDriverPath --version 2>&1 | Out-String).Trim()
  $browserPath = switch ($DomXssBrowser) {
    'chrome-headless'  { 'C:\Program Files\Google\Chrome\Application\chrome.exe' }
    'edge-headless'    { 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe' }
    default            { '' }
  }
  if ($DomXssBrowser -eq 'firefox-headless') {
    if (-not (Get-Command firefox.exe -ErrorAction SilentlyContinue)) { throw 'Firefox binary not found on PATH' }
    if ($driverVersionText -notmatch 'geckodriver') { throw "unexpected geckodriver version: $driverVersionText" }
  }
  if ($browserPath) {
    if (-not (Test-Path -LiteralPath $browserPath -PathType Leaf)) { throw "browser binary not found: $browserPath" }
    if ($DomXssBrowser -eq 'chrome-headless') {
      $browserMajor = (Get-Item -LiteralPath $browserPath).VersionInfo.ProductVersion.Split('.')[0]
      if ($driverVersionText -notmatch "ChromeDriver\s+$browserMajor\.") {
        throw "ChromeDriver/browser major mismatch: $driverVersionText vs Chrome $browserMajor"
      }
    }
  }
  Write-Host "DOMXSS_BROWSER=$DomXssBrowser"
  Write-Host "DOMXSS_DRIVER_VERSION=$driverVersionText"
}

function Add-DomXssBrowserHardening {
  # Keep every request generated by the automation browser inside the authorized
  # loopback target. Chrome background services otherwise contact Google hosts
  # through ZAP's proxy, which is outside the approved scope.
  if ($DomXssBrowser -ne 'chrome-headless') { return }
  $hardeningArgs = @(
    '--disable-background-networking',
    '--disable-component-update',
    '--disable-domain-reliability',
    '--disable-sync',
    '--no-first-run',
    '--disable-default-apps',
    '--metrics-recording-only',
    '--disable-client-side-phishing-detection',
    '--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching,OptimizationTargetPrediction,Translate,MediaRouter,AutofillServerCommunication'
  )
  foreach ($argument in $hardeningArgs) {
    Invoke-Zap -Path 'selenium/action/addBrowserArgument' -Query @{
      browser = 'chrome'; argument = $argument; enabled = 'true'
    } | Out-Null
  }
  try {
    $applied = @(Convert-ToArray (Invoke-Zap -Path 'selenium/view/getBrowserArguments' -Method Get -Query @{ browser = 'chrome' }))
    Write-Host "DOMXSS_CHROME_HARDENING_ARGUMENTS=$($applied.Count)"
  } catch {
    Write-Host "DOMXSS_CHROME_HARDENING_VERIFY_UNAVAILABLE=$($_.Exception.Message)"
  }
}

try {
  $java = Join-Path $javaBin 'java.exe'
  $jar = Join-Path $zapAppDir 'zap-2.17.0.jar'
  if (-not (Test-Path $zapBat -PathType Leaf)) { throw 'zap.bat not found' }
  if (-not (Test-Path $java -PathType Leaf)) { throw 'Java 21 not found' }
  if (-not (Test-Path $jar -PathType Leaf)) { throw 'ZAP jar not found' }
  Assert-DomXssPrerequisites

  foreach ($port in @($TargetPort, $ApiPort)) {
    $existing = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($existing) { throw "port $port is already in use; refusing to touch an unrelated process" }
  }

  Remove-Item -Recurse -Force $zapHome -ErrorAction SilentlyContinue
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
  $daemonOut = Join-Path $reports 'zap-active-daemon.stdout.log'
  $daemonErr = Join-Path $reports 'zap-active-daemon.stderr.log'
  $jvmArgs = @('-Xmx1024m')
  if (-not [string]::IsNullOrWhiteSpace($DomXssDriverPath)) {
    $driverProperty = Get-DomXssDriverProperty $DomXssBrowser
    if (-not $driverProperty) { throw "No driver property mapping for $DomXssBrowser" }
    $jvmArgs += "-D$driverProperty=`"$DomXssDriverPath`""
  }

  $zapArgs = $jvmArgs + @(
    '-jar', ('"' + $jar + '"'),
    '-daemon', '-host', '127.0.0.1', '-port', "$ApiPort",
    '-dir', ('"' + $zapHome + '"'),
    '-newsession', 'sofra-active',
    '-config', "api.key=$apiKey",
    '-config', 'api.addrs.addr.name=127.0.0.1',
    '-config', 'api.addrs.addr.regex=false',
    '-config', 'start.checkForUpdates=false',
    '-config', 'start.checkAddonUpdates=false',
    '-config', 'start.installAddonUpdates=false',
    '-config', 'start.installScannerRules=false',
    '-silent'
  )
  if (-not [string]::IsNullOrWhiteSpace($DomXssBrowser)) {
    $zapArgs += @('-config', "rules.domxss.browserid=$DomXssBrowser")
  }
  $zapProc = Start-Process -FilePath $java -ArgumentList $zapArgs `
    -WorkingDirectory $zapAppDir -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $daemonOut -RedirectStandardError $daemonErr

  $apiReady = $false
  for ($i = 0; $i -lt 60; $i++) {
    try {
      $v = Invoke-Zap -Path 'core/view/version' -Method Get -TimeoutSec 3
      if ($v.version) { $apiReady = $true; $zapVersion = $v.version; break }
    } catch { }
    Start-Sleep -Seconds 2
  }
  if (-not $apiReady) {
    $tailErr = if (Test-Path $daemonErr) { (Get-Content $daemonErr -Tail 15) -join ' | ' } else { '<no stderr>' }
    throw "ZAP API did not become ready. stderr: $tailErr"
  }
  Write-Host "ZAP_API_READY=$zapVersion"
  Add-DomXssBrowserHardening

  # Protect mode: active scanning is restricted to the explicit scope.
  $modeResult = Invoke-Zap -Path 'core/action/setMode' -Query @{ mode = 'protect' }
  $mode = (Invoke-Zap -Path 'core/view/mode' -Method Get).mode
  if ($mode -ne 'protect') { throw "failed to set Protect mode (got $mode)" }
  Write-Host "ZAP_MODE=$mode"

  # Build and verify the single in-scope context. A fresh ZAP home always
  # contains a "Default Context"; remove every non-target context so only the
  # explicitly scoped context can possibly be in scope.
  $preContexts = @(Convert-ToArray (Invoke-Zap -Path 'context/view/contextList' -Method Get))
  foreach ($existingContext in $preContexts) {
    if ($existingContext -ne $contextName) {
      Invoke-Zap -Path 'context/action/removeContext' -Query @{ contextName = $existingContext } | Out-Null
      Write-Host "REMOVED_NON_TARGET_CONTEXT=$existingContext"
    }
  }

  Invoke-Zap -Path 'context/action/newContext' -Query @{ contextName = $contextName } | Out-Null
  Invoke-Zap -Path 'context/action/includeInContext' -Query @{ contextName = $contextName; regex = $includeRegex } | Out-Null
  Invoke-Zap -Path 'context/action/excludeFromContext' -Query @{ contextName = $contextName; regex = $excludeRegex } | Out-Null
  Invoke-Zap -Path 'context/action/setContextInScope' -Query @{ contextName = $contextName; booleanInScope = 'true' } | Out-Null

  $contexts = @(Convert-ToArray (Invoke-Zap -Path 'context/view/contextList' -Method Get))
  Write-Host "CONTEXTS=$($contexts -join ',')"
  if ($contexts.Count -ne 1 -or $contexts[0] -ne $contextName) {
    throw "unexpected context list: $($contexts -join ',')"
  }
  $includes = @(Convert-ToArray (Invoke-Zap -Path 'context/view/includeRegexs' -Method Get -Query @{ contextName = $contextName }))
  $excludes = @(Convert-ToArray (Invoke-Zap -Path 'context/view/excludeRegexs' -Method Get -Query @{ contextName = $contextName }))
  if ($includes.Count -ne 1 -or $includes[0] -ne $includeRegex) { throw 'include scope mismatch; aborting' }
  if ($excludes.Count -ne 1 -or $excludes[0] -ne $excludeRegex) { throw 'exclude scope mismatch; aborting' }
  Write-Host "SCOPE_INCLUDE=$includeRegex"
  Write-Host 'SCOPE_VERIFIED=PASS'

  # Active-scan exclusions: identical fail-closed negative regex.
  Invoke-Zap -Path 'ascan/action/clearExcludedFromScan' | Out-Null
  Invoke-Zap -Path 'ascan/action/excludeFromScan' -Query @{ regex = $excludeRegex } | Out-Null

  # Seed ZAP's sites tree: the active scanner rejects a URL that has never
  # been seen through the proxy. Ordinary GETs only, limited to the target.
  Write-Host 'DRIVING_PROXIED_REQUESTS'
  $paths = @('/', '/signin', '/manage', '/manage/finance', '/manage/pricing')
  foreach ($path in $paths) {
    & curl.exe --silent --show-error --proxy $proxy '--noproxy=' --max-time 30 `
      --user-agent 'KORSERA-active-verification/1.0' --output NUL "$target$path" 2>&1 | Out-Null
  }
  Write-Host "PROXIED_REQUESTS=$($paths.Count)"

  # Fail closed before sending any attack: proxy setup or site-tree seeding may
  # have observed a host outside the authorized loopback target. Abort here so
  # no active-scan payload can be sent until strict scope is proven again.
  $preHosts = @(Convert-ToArray (Invoke-Zap -Path 'core/view/hosts' -Method Get))
  $preSites = @(Convert-ToArray (Invoke-Zap -Path 'core/view/sites' -Method Get))
  $preUrls = @()
  foreach ($collection in @($preHosts, $preSites)) {
    foreach ($item in $collection) {
      if ($item -is [string] -and -not [string]::IsNullOrWhiteSpace($item)) {
        $preUrls += (Convert-ToScopeUrl $item)
      }
    }
  }
  $preUrls = @($preUrls | Where-Object { $_ } | Select-Object -Unique)
  $preOutOfScope = @($preUrls | Where-Object { -not (Test-InScope $_) } | Select-Object -Unique)
  if ($preOutOfScope.Count -gt 0) {
    throw "PRE_SCAN_OUT_OF_SCOPE_URLS=$($preOutOfScope -join ',')"
  }
  Write-Host 'PRE_SCAN_SCOPE_VERIFICATION=PASS'

  # Last gate before any attack payload is sent. A running :8000 backend would
  # turn the loopback BFF into a bridge; stop here with PID/bind evidence, and
  # fail closed if the listener state cannot be verified unambiguously.
  Assert-Port8000Isolation

  Write-Host 'STARTING_ACTIVE_SCAN'
  $scan = Invoke-Zap -Path 'ascan/action/scan' -Query @{
    url = $target; recurse = 'true'; inScopeOnly = 'true'
  } -TimeoutSec 60
  $scanId = [string]($scan.scan)
  if ([string]::IsNullOrWhiteSpace($scanId)) { throw 'active scan did not return a scan id' }
  Write-Host "SCAN_ID=$scanId"

  $status = ''
  $deadline = (Get-Date).AddSeconds($PollSeconds)
  while ((Get-Date) -lt $deadline) {
    $status = [string](Invoke-Zap -Path 'ascan/view/status' -Method Get -Query @{ scanId = $scanId }).status
    if ($status -eq '100') { break }

    # Fail fast during the scan: stop immediately if the browser or any rule
    # introduces a host outside the single authorized loopback target.
    $liveHosts = @(Convert-ToArray (Invoke-Zap -Path 'core/view/hosts' -Method Get -TimeoutSec 15))
    $liveOutOfScope = @()
    foreach ($liveHost in $liveHosts) {
      if ($liveHost -is [string] -and -not [string]::IsNullOrWhiteSpace($liveHost)) {
        $liveUrl = Convert-ToScopeUrl $liveHost
        if (-not (Test-InScope $liveUrl)) { $liveOutOfScope += $liveUrl }
      }
    }
    if ($liveOutOfScope.Count -gt 0) {
      try { Invoke-Zap -Path 'ascan/action/stop' -Query @{ scanId = $scanId } | Out-Null } catch { }
      Write-Host 'MID_SCAN_SCOPE_VERIFICATION=FAIL'
      throw "MID_SCAN_OUT_OF_SCOPE_URLS=$($liveOutOfScope -join ',')"
    }
    Start-Sleep -Seconds 5
  }
  if ($status -ne '100') {
    try { Invoke-Zap -Path 'ascan/action/stop' -Query @{ scanId = $scanId } | Out-Null } catch { }
    throw "active scan did not finish (status=$status)"
  }
  Write-Host 'ACTIVE_SCAN_STATUS=100'

  # Fail-closed verification of every URL ZAP observed.
  $hosts = @(Convert-ToArray (Invoke-Zap -Path 'core/view/hosts' -Method Get))
  $sites = @(Convert-ToArray (Invoke-Zap -Path 'core/view/sites' -Method Get))
  $messages = @(Convert-ToArray (Invoke-Zap -Path 'core/view/messages' -Method Get))
  $alerts = @(Convert-ToArray (Invoke-Zap -Path 'alert/view/alerts' -Method Get -TimeoutSec 60))

  $urls = @()
  foreach ($collection in @($hosts, $sites, $messages, $alerts)) {
    foreach ($item in $collection) {
      # ZAP list endpoints return scalar strings after Convert-ToArray; treating
      # them as objects made every host/site invisible to the scope check.
      if ($item -is [string]) {
        if (-not [string]::IsNullOrWhiteSpace($item)) {
          $urls += (Convert-ToScopeUrl $item)
        }
        continue
      }
      foreach ($property in @('host', 'site', 'url', 'uri')) {
        $value = $item.PSObject.Properties[$property]
        if ($null -ne $value -and $value.Value) {
          $urls += (Convert-ToScopeUrl ([string]$value.Value))
        }
      }
    }
  }
  $urls = @($urls | Where-Object { $_ } | Select-Object -Unique)
  $outOfScope = @($urls | Where-Object { -not (Test-InScope $_) } | Select-Object -Unique)
  $scopeEvidence = [pscustomobject]@{
    target = $target
    includeRegex = $includeRegex
    excludeRegex = $excludeRegex
    mode = $mode
    inScopeOnly = $true
    observedUrls = $urls
    outOfScopeUrls = $outOfScope
    result = if ($outOfScope.Count -eq 0) { 'PASS' } else { 'FAIL' }
  }
  $scopeEvidence | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-scope-verification.json')
  if ($outOfScope.Count -gt 0) { throw "OUT_OF_SCOPE_URLS=$($outOfScope -join ',')" }
  $scopeOk = $true
  Write-Host 'POST_SCAN_SCOPE_VERIFICATION=PASS'

  $alertSummary = Invoke-Zap -Path 'alert/view/alertsSummary' -Method Get
  $count = (Invoke-Zap -Path 'core/view/numberOfMessages' -Method Get).numberOfMessages
  $alerts | ConvertTo-Json -Depth 12 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-alerts.json')
  $alertSummary | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-alerts-summary.json')
  $hosts | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-hosts.json')
  $sites | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-sites.json')
  $messages | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-messages.json')

  $reportResult = 'SKIPPED'
  try {
    $htmlReport = Join-Path $reports 'zap-active-report.html'
    Invoke-Zap -Path 'reports/action/generate' -Query @{
      title = 'KORSERA local loopback active scan'
      template = 'traditional-html'
      reportDir = $reports
      reportFileName = 'zap-active-report.html'
    } -TimeoutSec 60 | Out-Null
    if (Test-Path $htmlReport -PathType Leaf) { $reportResult = 'GENERATED' }
  } catch { $reportResult = 'UNAVAILABLE' }

  $summary = [pscustomobject]@{
    target = $target
    zapVersion = $zapVersion
    mode = $mode
    context = $contextName
    inScopeOnly = $true
    scanId = $scanId
    status = $status
    messagesInZap = [int]$count
    alertCount = @($alerts).Count
    alertSummary = $alertSummary
    htmlReport = $reportResult
    scopeVerification = 'PASS'
    activeScanRun = $true
  }
  $summary | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-summary.json')

  try {
    $domxssStats = Invoke-Zap -Path 'stats/view/stats' -Query @{ key = 'domxss.gets.count' } -TimeoutSec 15
    $statsOut = Join-Path $reports 'zap-active-domxss-stats.json'
    $domxssStats | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $statsOut -Encoding UTF8
    Write-Host "DOMXSS_STATS_SAVED=$statsOut"
  } catch {
    Write-Host "DOMXSS_STATS_UNAVAILABLE=$($_.Exception.Message)"
  }

  Write-Host "MESSAGES_IN_ZAP=$($summary.messagesInZap)"
  Write-Host "ALERT_COUNT=$($summary.alertCount)"
  Write-Host "HTML_REPORT=$reportResult"
  Write-Host 'ZAP_ACTIVE_SCAN=PASS'
  exit 0
}
catch {
  Write-Host 'ZAP_ACTIVE_SCAN=FAIL'
  Write-Host "ERROR=$($_.Exception.Message)"
  $failure = [pscustomobject]@{
    target = $target
    activeScanRun = $true
    scopeVerification = if ($scopeOk) { 'PASS' } else { 'NOT_VERIFIED' }
    error = $_.Exception.Message
  }
  $failure | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 (Join-Path $reports 'zap-active-summary.json')
  if ($scanId -and $zapProc -and -not $zapProc.HasExited) {
    try { Invoke-Zap -Path 'ascan/action/stop' -Query @{ scanId = $scanId } | Out-Null } catch { }
  }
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
