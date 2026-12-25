<#
.SYNOPSIS
Opt-in verifier for OWASP ZAP DOM XSS browser-startup coverage.

.DESCRIPTION
NO ACTION BY DEFAULT. This script only prints its plan unless BOTH -Execute and
a non-empty -ApprovalReference are supplied. When explicitly approved, it:

  * verifies the pinned browser driver exists and matches the installed browser;
  * starts a read-only process watcher for the browser/driver processes;
  * invokes the existing authorized local-only scan wrapper
    (quality\run-zap-active.ps1) with the additive DOM XSS parameters;
  * analyzes fresh ZAP/console evidence and additive scope/stat evidence;
  * writes new timestamped evidence files under quality\reports;
  * fails closed if browser launch or scanner execution is not proven.

It does NOT download or install anything. It does NOT change ZAP scope, context,
Protect mode, inScopeOnly, target, proxy, port guards, config.xml, database, or
infrastructure. Raw historical evidence is never overwritten.

.EXAMPLE
Dry run (no action):
  powershell -NoProfile -File quality\verify-zap-domxss-startup.ps1

.EXAMPLE
Approved execution (only after explicit owner approval):
  powershell -NoProfile -File quality\verify-zap-domxss-startup.ps1 `
    -ApprovalReference '<OWNER_APPROVAL_ID>' `
    -DomXssBrowser chrome-headless `
    -DriverPath 'C:\dev\SOFRA\quality\tools\zap\pinned-webdriver\win64\chromedriver.exe' `
    -Execute
#>

[CmdletBinding()]
param(
  [string] $ApprovalReference = '',
  [switch] $Execute,
  [ValidateSet('chrome-headless', 'edge-headless', 'firefox-headless')]
  [string] $DomXssBrowser = 'chrome-headless',
  [string] $DriverPath = 'C:\dev\SOFRA\quality\tools\zap\pinned-webdriver\win64\chromedriver.exe',
  [int] $TargetPort = 3101,
  [int] $ApiPort = 8090,
  [int] $PollSeconds = 900,
  [int] $WatcherIntervalMilliseconds = 500
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$reports = Join-Path $repo 'quality\reports'
$wrapper = Join-Path $repo 'quality\run-zap-active.ps1'
$zapHome = Join-Path $repo 'quality\tools\zap\home-active'
$zapLog = Join-Path $zapHome 'zap.log'
$scopeEvidencePath = Join-Path $reports 'zap-active-scope-verification.json'
$statsPath = Join-Path $reports 'zap-active-domxss-stats.json'

function Get-BrowserExeName {
  param([string] $BrowserId)
  switch ($BrowserId) {
    'chrome-headless'  { return 'chrome.exe' }
    'edge-headless'    { return 'msedge.exe' }
    'firefox-headless' { return 'firefox.exe' }
    default            { return '' }
  }
}

function Get-DriverExeName {
  param([string] $BrowserId)
  switch ($BrowserId) {
    'chrome-headless'  { return 'chromedriver.exe' }
    'edge-headless'    { return 'msedgedriver.exe' }
    'firefox-headless' { return 'geckodriver.exe' }
    default            { return '' }
  }
}

function Write-DryRunPlan {
  Write-Host 'DOMXSS_VERIFIER_MODE=DRY_RUN_NO_ACTION'
  Write-Host "APPROVAL_REFERENCE_PRESENT=$(-not [string]::IsNullOrWhiteSpace($ApprovalReference))"
  Write-Host "EXECUTE_SWITCH_PRESENT=$([bool]$Execute)"
  Write-Host "PLANNED_BROWSER=$DomXssBrowser"
  Write-Host "PLANNED_DRIVER=$DriverPath"
  Write-Host "PLANNED_WRAPPER=$wrapper"
  Write-Host "PLANNED_TARGET=http://127.0.0.1:$TargetPort"
  Write-Host "PLANNED_API_PROXY=http://127.0.0.1:$ApiPort"
  Write-Host 'PLANNED_CHECKS=driver_preflight,port_guard,process_watch,scope,stats,browser_launch,cleanup'
  Write-Host 'NO_DOWNLOAD=1'
  Write-Host 'NO_INSTALL=1'
  Write-Host 'NO_SCAN_STARTED=1'
  Write-Host 'NO_CONFIG_OR_SCOPE_CHANGE=1'
}

if ((-not $Execute) -or [string]::IsNullOrWhiteSpace($ApprovalReference)) {
  Write-DryRunPlan
  if ($Execute -and [string]::IsNullOrWhiteSpace($ApprovalReference)) {
    Write-Host 'EXECUTION_BLOCKED=MISSING_APPROVAL_REFERENCE'
    exit 2
  }
  exit 0
}

New-Item -ItemType Directory -Force $reports | Out-Null

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$consoleLog = Join-Path $reports "zap-active-domxss-console-$stamp.log"
$consoleErrLog = Join-Path $reports "zap-active-domxss-console-error-$stamp.log"
$zapLogCopy = Join-Path $reports "zap-active-domxss-zap-$stamp.log"
$processEvidence = Join-Path $reports "zap-active-domxss-processes-$stamp.json"
$verificationEvidence = Join-Path $reports "zap-active-domxss-verification-$stamp.json"

$browserExe = Get-BrowserExeName $DomXssBrowser
$driverExe = Get-DriverExeName $DomXssBrowser

function Get-ListenerRecords {
  param([int[]] $Ports)
  $all = @()
  foreach ($port in $Ports) {
    $records = @(Get-CimInstance -ClassName MSFT_NetTCPConnection `
      -Namespace 'ROOT/StandardCimv2' -Filter "LocalPort=$port AND State=2" `
      -ErrorAction Stop)
    foreach ($record in $records) {
      $all += [pscustomobject]@{
        port = $port
        pid = [string]$record.OwningProcess
        bind = [string]$record.LocalAddress
      }
    }
  }
  return @($all)
}

function Get-WatchedProcesses {
  $filter = "Name='chromedriver.exe' OR Name='msedgedriver.exe' OR Name='geckodriver.exe' OR Name='chrome.exe' OR Name='msedge.exe' OR Name='firefox.exe' OR Name='java.exe' OR Name='node.exe'"
  return @(Get-CimInstance -ClassName Win32_Process -Filter $filter -ErrorAction SilentlyContinue)
}

function Assert-DriverPreflight {
  if (-not (Test-Path -LiteralPath $wrapper -PathType Leaf)) {
    throw "authorized wrapper not found: $wrapper"
  }
  if (-not (Test-Path -LiteralPath $DriverPath -PathType Leaf)) {
    throw "pinned driver not found: $DriverPath"
  }
  if ((Split-Path -Leaf $DriverPath) -ine $driverExe) {
    throw "driver file name must be $driverExe for $DomXssBrowser"
  }

  $versionText = ((& $DriverPath --version 2>&1 | Out-String).Trim())
  if ([string]::IsNullOrWhiteSpace($versionText)) {
    throw 'driver --version returned no output'
  }

  switch ($DomXssBrowser) {
    'chrome-headless' {
      $browserPath = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
      if (-not (Test-Path -LiteralPath $browserPath -PathType Leaf)) { throw 'Chrome binary not found' }
      $browserMajor = (Get-Item -LiteralPath $browserPath).VersionInfo.ProductVersion.Split('.')[0]
      if ($versionText -notmatch "ChromeDriver\s+$browserMajor\.") {
        throw "ChromeDriver/browser major mismatch: '$versionText' vs Chrome $browserMajor"
      }
    }
    'edge-headless' {
      $browserPath = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
      if (-not (Test-Path -LiteralPath $browserPath -PathType Leaf)) { throw 'Edge binary not found' }
      $browserMajor = (Get-Item -LiteralPath $browserPath).VersionInfo.ProductVersion.Split('.')[0]
      if ($versionText -notmatch "$browserMajor\.") {
        throw "EdgeDriver/browser major mismatch: '$versionText' vs Edge $browserMajor"
      }
    }
    'firefox-headless' {
      if (-not (Get-Command firefox.exe -ErrorAction SilentlyContinue)) { throw 'Firefox binary not found on PATH' }
      if ($versionText -notmatch 'geckodriver') { throw "unexpected geckodriver version output: '$versionText'" }
    }
  }

  $blocking = @(Get-ListenerRecords -Ports @(8000, $TargetPort, $ApiPort))
  if ($blocking.Count -gt 0) {
    $details = ($blocking | ForEach-Object { "$($_.port)=PID:$($_.pid)@$($_.bind)" }) -join ', '
    throw "required ports are not clear before run: $details"
  }

  return $versionText
}

function Find-StatCount {
  param($Node, [int] $Depth = 0)
  if ($null -eq $Node -or $Depth -gt 10) { return $null }

  if ($Node -is [pscustomobject]) {
    foreach ($property in $Node.PSObject.Properties) {
      if ($property.Name -eq 'domxss.gets.count') {
        $match = [regex]::Match([string]$property.Value, '\d+')
        if ($match.Success) { return [int]$match.Value }
      }
      $found = Find-StatCount -Node $property.Value -Depth ($Depth + 1)
      if ($null -ne $found) { return $found }
    }
    return $null
  }

  if ($Node -is [System.Collections.IEnumerable] -and $Node -isnot [string]) {
    foreach ($item in $Node) {
      $found = Find-StatCount -Node $item -Depth ($Depth + 1)
      if ($null -ne $found) { return $found }
    }
    return $null
  }

  $text = [string]$Node
  $match = [regex]::Match($text, 'domxss\.gets\.count\D+(\d+)')
  if ($match.Success) { return [int]$match.Groups[1].Value }
  return $null
}

$driverVersion = Assert-DriverPreflight
Write-Host "APPROVAL_REFERENCE=$ApprovalReference"
Write-Host "DOMXSS_BROWSER=$DomXssBrowser"
Write-Host "DOMXSS_DRIVER_VERSION=$driverVersion"
Write-Host 'DOMXSS_VERIFIER_MODE=EXECUTE'

$argLine = "-NoProfile -NoLogo -ExecutionPolicy Bypass -File `"$wrapper`" " +
  "-TargetPort $TargetPort -ApiPort $ApiPort -PollSeconds $PollSeconds " +
  "-DomXssBrowser $DomXssBrowser -DomXssDriverPath `"$DriverPath`""

$runStart = Get-Date
$powerShellExe = (Get-Command powershell.exe -ErrorAction Stop).Source
$wrapperProc = Start-Process -FilePath $powerShellExe -ArgumentList $argLine `
  -WorkingDirectory $repo -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput $consoleLog -RedirectStandardError $consoleErrLog

$processRows = [System.Collections.Generic.List[object]]::new()
while ($true) {
  try { $wrapperProc.Refresh() } catch { }
  if ($wrapperProc.HasExited) { break }

  $observedAt = Get-Date
  foreach ($process in @(Get-WatchedProcesses)) {
    $created = [datetime]$process.CreationDate
    if ($created -lt $runStart.AddMilliseconds(-1000)) { continue }
    $processRows.Add([pscustomobject]@{
      observedAtUtc = $observedAt.ToUniversalTime().ToString('o')
      name = [string]$process.Name
      processId = [int]$process.ProcessId
      creationDateUtc = $created.ToUniversalTime().ToString('o')
      commandLine = [string]$process.CommandLine
    })
  }
  Start-Sleep -Milliseconds $WatcherIntervalMilliseconds
}

# One final sample catches short-lived browser/driver processes around exit.
$observedAt = Get-Date
foreach ($process in @(Get-WatchedProcesses)) {
  $created = [datetime]$process.CreationDate
  if ($created -lt $runStart.AddMilliseconds(-1000)) { continue }
  $processRows.Add([pscustomobject]@{
    observedAtUtc = $observedAt.ToUniversalTime().ToString('o')
    name = [string]$process.Name
    processId = [int]$process.ProcessId
    creationDateUtc = $created.ToUniversalTime().ToString('o')
    commandLine = [string]$process.CommandLine
  })
}

$wrapperExitCode = $wrapperProc.ExitCode
$processRows | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $processEvidence -Encoding UTF8

$consoleText = if (Test-Path -LiteralPath $consoleLog) { Get-Content -LiteralPath $consoleLog -Raw } else { '' }
$consoleErrorText = if (Test-Path -LiteralPath $consoleErrLog) { Get-Content -LiteralPath $consoleErrLog -Raw } else { '' }
if (Test-Path -LiteralPath $zapLog) {
  Copy-Item -LiteralPath $zapLog -Destination $zapLogCopy -Force
  $zapText = Get-Content -LiteralPath $zapLog -Raw
} else {
  $zapText = ''
}

$ruleStarted = $zapText -match 'DomXssScanRule strength'
$browserFailureCount = @([regex]::Matches($zapText, 'Skipping scanner, failed to start browser')).Count
$skipFailureCount = @([regex]::Matches($zapText, '(?m)^.*skipped plugin \[failed to start or connect to the browser\].*DomXssScanRule.*$')).Count

$maxHostMessages = 0
foreach ($match in @([regex]::Matches($zapText, '(?m)^.*DomXssScanRule.*with\s+(\d+)\s+message\(s\)\s+sent'))) {
  $value = [int]$match.Groups[1].Value
  if ($value -gt $maxHostMessages) { $maxHostMessages = $value }
}

$statsCount = $null
$statsText = ''
if (Test-Path -LiteralPath $statsPath) {
  $statsText = Get-Content -LiteralPath $statsPath -Raw
  try { $statsCount = Find-StatCount -Node ($statsText | ConvertFrom-Json) } catch { $statsCount = $null }
}

$scopeResult = 'MISSING'
$outOfScope = @()
if (Test-Path -LiteralPath $scopeEvidencePath) {
  try {
    $scope = Get-Content -LiteralPath $scopeEvidencePath -Raw | ConvertFrom-Json
    $resultProperty = $scope.PSObject.Properties['result']
    if ($null -ne $resultProperty) { $scopeResult = [string]$resultProperty.Value }
    $outProperty = $scope.PSObject.Properties['outOfScopeUrls']
    if ($null -ne $outProperty) { $outOfScope = @($outProperty.Value | Where-Object { $_ }) }
  } catch { }
}

$portCounts = [ordered]@{}
foreach ($port in @(8000, $TargetPort, $ApiPort)) {
  try { $portCounts["port$port"] = @(Get-ListenerRecords -Ports @($port)).Count }
  catch { $portCounts["port$port"] = -1 }
}

$newPids = @($processRows | ForEach-Object { $_.processId } | Select-Object -Unique)
$aliveNewPids = @()
foreach ($candidatePid in $newPids) {
  if (Get-Process -Id $candidatePid -ErrorAction SilentlyContinue) { $aliveNewPids += $candidatePid }
}

$driverLaunched = @($processRows | Where-Object { $_.name -ieq $driverExe }).Count -gt 0
$headlessLaunched = @($processRows | Where-Object {
    $_.name -ieq $browserExe -and $_.commandLine -match '--headless'
  }).Count -gt 0
$scannerActivity = (($null -ne $statsCount) -and ($statsCount -gt 0)) -or ($maxHostMessages -gt 0)
$portGuardEvidence = ($consoleText -match 'PORT_8000_ISOLATION_CHECK=PASS') -and
  ($consoleText -notmatch 'PORT_8000_LISTENER=')
$scopeEvidence = ($scopeResult -eq 'PASS') -and
  ($outOfScope.Count -eq 0) -and
  ($consoleText -match 'POST_SCAN_SCOPE_VERIFICATION=PASS')
$cleanupOk = @($portCounts.Values | Where-Object { $_ -ne 0 }).Count -eq 0 -and
  $aliveNewPids.Count -eq 0

$checks = [ordered]@{
  WrapperExitCodeZero = ($wrapperExitCode -eq 0)
  RuleStarted = [bool]$ruleStarted
  BrowserStartFailuresZero = ($browserFailureCount -eq 0)
  PluginSkipFailuresZero = ($skipFailureCount -eq 0)
  ScannerActivityProven = [bool]$scannerActivity
  BrowserLaunchObserved = ($driverLaunched -and $headlessLaunched)
  ScopeUnchanged = [bool]$scopeEvidence
  PortGuardUnchanged = [bool]$portGuardEvidence
  CleanupConfirmed = [bool]$cleanupOk
}
$allPass = @($checks.Values | Where-Object { -not $_ }).Count -eq 0

$verification = [pscustomobject]@{
  approvalReference = $ApprovalReference
  executedAtUtc = $runStart.ToUniversalTime().ToString('o')
  mode = 'EXECUTE'
  browser = $DomXssBrowser
  driverPath = $DriverPath
  driverVersion = $driverVersion
  wrapperExitCode = $wrapperExitCode
  result = if ($allPass) { 'PASS' } else { 'FAIL' }
  b4Status = if ($allPass) { 'DOM_XSS_COVERAGE_VERIFIED' } else { 'NOT_FULLY_VERIFIED' }
  productionReady = 'NOT_CLAIMED'
  evidence = [pscustomobject]@{
    consoleLog = $consoleLog
    consoleErrorLog = $consoleErrLog
    zapLogCopy = if (Test-Path -LiteralPath $zapLogCopy) { $zapLogCopy } else { '' }
    processWatcher = $processEvidence
    scopeVerification = $scopeEvidencePath
    domxssStats = $statsPath
  }
  observations = [pscustomobject]@{
    domXssRuleStarted = [bool]$ruleStarted
    browserStartFailureCount = $browserFailureCount
    pluginSkipFailureCount = $skipFailureCount
    maxDomXssMessagesSentInLog = $maxHostMessages
    domxssGetsCount = $statsCount
    domxssStatsRaw = $statsText
    driverProcessObserved = [bool]$driverLaunched
    headlessBrowserProcessObserved = [bool]$headlessLaunched
    observedProcessCount = $processRows.Count
    scopeResult = $scopeResult
    outOfScopeUrls = $outOfScope
    listenerCounts = $portCounts
    aliveNewProcessIds = $aliveNewPids
    consoleErrorTail = if ($consoleErrorText) { (($consoleErrorText -split "`r?`n" | Select-Object -Last 20) -join ' | ') } else { '' }
  }
  checks = [pscustomobject]$checks
}
$verification | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $verificationEvidence -Encoding UTF8

Write-Host "DOMXSS_VERIFIER_RESULT=$($verification.result)"
foreach ($check in $checks.GetEnumerator()) {
  Write-Host ("DOMXSS_CHECK_{0}={1}" -f $check.Key, $(if ($check.Value) { 'PASS' } else { 'FAIL' }))
}
Write-Host "DOMXSS_VERIFICATION_EVIDENCE=$verificationEvidence"
Write-Host "DOMXSS_PROCESS_EVIDENCE=$processEvidence"
Write-Host "B4_STATUS=$($verification.b4Status)"
Write-Host 'PRODUCTION_READY=NOT_CLAIMED'

if ($allPass) { exit 0 }
exit 1
