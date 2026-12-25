# Genuine local CodeQL analysis using the pinned offline CLI bundle.
# Produces real SARIF 2.1.0 results with per-language categories.
# NOT a GitHub upload: repo/admin authorization is still required for B2.
$ErrorActionPreference = 'Continue'
$codeql = 'C:\dev\SOFRA\quality\tools\codeql\codeql\codeql.exe'
$root = 'C:\dev\SOFRA'
$dbRoot = Join-Path $root 'quality\cache\codeql-db'
$reports = Join-Path $root 'quality\reports'
New-Item -ItemType Directory -Force -Path $dbRoot | Out-Null

# CodeQL's JavaScript extractor follows node_modules/.venv trees when given the
# repository root, which made database creation unusable here. Build an explicit
# first-party source root from Git-tracked and untracked-but-not-ignored files,
# excluding generated/tool directories. This is still genuine CLI analysis of
# the repository's own source, just with dependency/vendor trees omitted.
function New-CodeqlFilteredSource {
  param(
    [string]$Name,
    [string[]]$Extensions
  )
  $dest = Join-Path $root "quality\cache\codeql-src\$Name"
  if (Test-Path $dest) {
    Remove-Item -LiteralPath $dest -Recurse -Force
  }
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  $paths = @(git -c core.quotepath=false ls-files) + @(git -c core.quotepath=false ls-files --others --exclude-standard)
  $copied = 0
  foreach ($relative in $paths) {
    if ($relative.StartsWith('"') -or [string]::IsNullOrWhiteSpace($relative)) { continue }
    $normalized = $relative -replace '\\', '/'
    try { $ext = [IO.Path]::GetExtension($normalized).ToLowerInvariant() } catch { continue }
    if ($Extensions -notcontains $ext) { continue }
    if ($normalized -match '^(quality/(tools|cache|reports|venv)/|node_modules/|\.next/|\.git/|backend/\.venv|backend/\.venv-sim/|\.worktrees/|test-results/|screenshots/)') { continue }
    $source = Join-Path $root $relative
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { continue }
    $target = Join-Path $dest $relative
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    Copy-Item -LiteralPath $source -Destination $target -Force
    $copied++
  }
  Write-Host "CODEQL_FILTERED_SOURCE=$Name FILES=$copied"
  if ($copied -eq 0) { throw "filtered CodeQL source root is empty: $Name" }
  return $dest
}

$webSource = New-CodeqlFilteredSource -Name 'js-actions' -Extensions @(
  '.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.json', '.yml', '.yaml'
)

$langs = @(
  @{ Lang = 'python'; Source = (Join-Path $root 'backend'); Suite = 'codeql/python-queries:codeql-suites/python-security-extended.qls'; Category = '/language:python' },
  @{ Lang = 'javascript-typescript'; Source = $webSource; Suite = 'codeql/javascript-queries:codeql-suites/javascript-security-extended.qls'; Category = '/language:javascript-typescript' },
  @{ Lang = 'actions'; Source = $webSource; Suite = 'codeql/actions-queries:codeql-suites/actions-security-extended.qls'; Category = '/language:actions' }
)

$summary = @()

foreach ($lang in $langs) {
  $name = $lang.Lang
  $db = Join-Path $dbRoot $name
  $dbLog = Join-Path $reports "codeql-$name-db.log"
  $anLog = Join-Path $reports "codeql-$name-analyze.log"
  $sarif = Join-Path $reports "codeql-$name.sarif"

  Write-Host "CODEQL_DB_CREATE_START=$name"
  & $codeql database create --language=$name --source-root=$($lang.Source) --overwrite $db 2>&1 | Out-File -FilePath $dbLog -Encoding utf8
  $dbExit = $LASTEXITCODE
  Write-Host "CODEQL_DB_CREATE_EXIT=$name=$dbExit"
  if ($dbExit -ne 0) {
    $summary += [pscustomobject]@{ language = $name; stage = 'database-create'; exitCode = $dbExit; sarif = $null }
    continue
  }

  Write-Host "CODEQL_ANALYZE_START=$name"
  & $codeql database analyze $db --format=sarif-latest --output=$sarif --sarif-category=$($lang.Category) $($lang.Suite) 2>&1 | Out-File -FilePath $anLog -Encoding utf8
  $anExit = $LASTEXITCODE
  $sarifOk = Test-Path $sarif
  Write-Host "CODEQL_ANALYZE_EXIT=$name=$anExit SARIF_EXISTS=$sarifOk"
  $summary += [pscustomobject]@{ language = $name; stage = 'analyze'; exitCode = $anExit; sarif = if ($sarifOk) { "quality/reports/codeql-$name.sarif" } else { $null } }
}

$summaryJson = Join-Path $reports 'codeql-local-summary.json'
$summary | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 $summaryJson
Write-Host "CODEQL_LOCAL_SUMMARY=$summaryJson"
