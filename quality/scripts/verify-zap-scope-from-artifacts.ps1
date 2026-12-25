# Recompute ZAP scope evidence from already-captured raw artifacts.
# This does NOT run a new scan and does NOT expand the authorized target.
$ErrorActionPreference = 'Stop'
$reports = 'C:\dev\SOFRA\quality\reports'
$target = 'http://127.0.0.1:3101'
$targetPort = '3101'
$includeRegex = '^http://127\.0\.0\.1:3101(?:/.*)?$'
$excludeRegex = '(?!^http://127\.0\.0\.1:3101(?:/.*)?$).*'

function Convert-ToScopeUrl {
  param([string] $Value)
  $value = $Value.Trim()
  if (-not $value) { return '' }
  if ($value.StartsWith('/')) { return "$target$value" }
  if ($value -match '^https?://') { return $value }
  if ($value -notmatch ':\d+$') { $value = "$value`:$targetPort" }
  return "http://$value"
}

$files = @(
  'zap-active-hosts.json',
  'zap-active-sites.json',
  'zap-active-messages.json',
  'zap-active-alerts.json'
)
$observed = @()
foreach ($name in $files) {
  $path = Join-Path $reports $name
  if (-not (Test-Path $path)) { throw "missing artifact: $name" }
  $content = Get-Content -Raw -Encoding utf8 $path | ConvertFrom-Json
  foreach ($item in @($content)) {
    if ($null -eq $item) { continue }
    if ($item -is [string]) {
      $candidate = $item
    } else {
      $candidate = ''
      foreach ($property in @('host', 'site', 'url', 'uri')) {
        $found = $item.PSObject.Properties[$property]
        if ($null -ne $found -and $found.Value) { $candidate = [string]$found.Value; break }
      }
    }
    $normalized = Convert-ToScopeUrl $candidate
    if ($normalized) { $observed += $normalized }
  }
}
$observed = @($observed | Select-Object -Unique)
$outOfScope = @($observed | Where-Object { -not [regex]::IsMatch($_, $includeRegex) } | Select-Object -Unique)
$evidence = [pscustomobject]@{
  target = $target
  includeRegex = $includeRegex
  excludeRegex = $excludeRegex
  mode = 'protect'
  inScopeOnly = $true
  source = 'existing raw ZAP artifacts; no new scan executed'
  observedUrls = $observed
  outOfScopeUrls = $outOfScope
  result = if ($outOfScope.Count -eq 0) { 'PASS' } else { 'FAIL' }
}
$output = Join-Path $reports 'zap-active-scope-verification.json'
$evidence | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 $output
Write-Host "SCOPE_RESULT=$($evidence.result)"
Write-Host "OUT_OF_SCOPE_COUNT=$($outOfScope.Count)"
Write-Host "SCOPE_EVIDENCE=$output"
if ($outOfScope.Count -gt 0) { exit 2 }
