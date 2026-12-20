# Verifies intended application/migration/monitor/admin TCP connections and
# negative cross-database access boundaries. Writes sanitized evidence only.
. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$artifactPath = Join-Path $script:DatabaseRoot "artifacts\application_connectivity_$stamp.txt"
$lines = [System.Collections.Generic.List[string]]::new()
$failures = 0

function Add-Line {
    param([Parameter(Mandatory)][string]$Text)
    $script:lines.Add($Text)
}

function Assert-Equal {
    param(
        [Parameter(Mandatory)][string]$Label,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Actual,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Expected
    )
    if ($Actual -eq $Expected) {
        Add-Line "CHECK ${Label}=PASS expected='$Expected'"
    }
    else {
        $script:failures++
        Add-Line "CHECK ${Label}=FAIL expected='$Expected' actual='$Actual'"
    }
}

function Get-LineValue {
    param(
        [Parameter(Mandatory)][string[]]$Output,
        [Parameter(Mandatory)][string]$Key
    )
    $line = $Output | Where-Object { $_ -like "$Key=*" } | Select-Object -First 1
    if (-not $line) { return '' }
    return ($line -split '=', 2)[1]
}

$cases = @(
    [pscustomobject]@{ Name = 'app_dev_to_dev'; Role = 'sofra_app_dev'; Database = 'sofra_dev'; Expect = 'PASS'; Select = 'true'; Insert = 'true'; Truncate = 'false'; Spatial = 'true'; Stats = 'false' }
    [pscustomobject]@{ Name = 'app_test_to_test'; Role = 'sofra_app_test'; Database = 'sofra_test'; Expect = 'PASS'; Select = 'true'; Insert = 'true'; Truncate = 'false'; Spatial = 'true'; Stats = 'false' }
    [pscustomobject]@{ Name = 'migrations_to_dev'; Role = 'sofra_migrations'; Database = 'sofra_dev'; Expect = 'PASS'; Select = 'true'; Insert = 'true'; Truncate = 'true'; Spatial = 'true'; Stats = 'false' }
    [pscustomobject]@{ Name = 'migrations_to_test'; Role = 'sofra_migrations'; Database = 'sofra_test'; Expect = 'PASS'; Select = 'true'; Insert = 'true'; Truncate = 'true'; Spatial = 'true'; Stats = 'false' }
    [pscustomobject]@{ Name = 'monitor_to_dev'; Role = 'sofra_monitor'; Database = 'sofra_dev'; Expect = 'PASS'; Select = 'false'; Insert = 'false'; Truncate = 'false'; Spatial = 'true'; Stats = 'true' }
    [pscustomobject]@{ Name = 'monitor_to_test'; Role = 'sofra_monitor'; Database = 'sofra_test'; Expect = 'PASS'; Select = 'false'; Insert = 'false'; Truncate = 'false'; Spatial = 'true'; Stats = 'true' }
    [pscustomobject]@{ Name = 'admin_to_postgres'; Role = 'sofra_admin'; Database = 'postgres'; Expect = 'PASS'; Select = ''; Insert = ''; Truncate = ''; Spatial = ''; Stats = '' }
    [pscustomobject]@{ Name = 'app_dev_cannot_connect_test'; Role = 'sofra_app_dev'; Database = 'sofra_test'; Expect = 'FAIL'; Select = ''; Insert = ''; Truncate = ''; Spatial = ''; Stats = '' }
    [pscustomobject]@{ Name = 'app_test_cannot_connect_dev'; Role = 'sofra_app_test'; Database = 'sofra_dev'; Expect = 'FAIL'; Select = ''; Insert = ''; Truncate = ''; Spatial = ''; Stats = '' }
)

$python = Join-Path $script:RepoRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Backend virtualenv not found: $python" }
$probe = Join-Path $script:DatabaseRoot 'tests\check_connectivity.py'

try {
    Add-Line "APPLICATION_CONNECTIVITY_STARTED_UTC=$stamp"
    Add-Line "HOST=127.0.0.1"
    Add-Line "PORT=55620"
    Add-Line "METHOD=psycopg TCP connection through process environment; no credential values are logged"

    foreach ($case in $cases) {
        $env:SOFRA_CONNECT_URL = Get-DatabaseUrl -Database $case.Database -Role $case.Role
        try {
            $output = @(& $python $probe)
            $code = $LASTEXITCODE
        }
        finally {
            Remove-Item Env:\SOFRA_CONNECT_URL -ErrorAction SilentlyContinue
        }

        Add-Line "CASE=$($case.Name) ROLE=$($case.Role) DATABASE=$($case.Database) EXPECTED=$($case.Expect) EXIT=$code"
        foreach ($line in $output) { Add-Line "  $line" }

        if ($case.Expect -eq 'PASS') {
            Assert-Equal "$($case.Name)_EXIT" ([string]$code) '0'
            Assert-Equal "$($case.Name)_RESULT" (Get-LineValue -Output $output -Key 'RESULT') 'PASS'
            Assert-Equal "$($case.Name)_DATABASE" (Get-LineValue -Output $output -Key 'CURRENT_DATABASE') $case.Database
            Assert-Equal "$($case.Name)_ROLE" (Get-LineValue -Output $output -Key 'CURRENT_USER') $case.Role
            if ($case.Database -ne 'postgres') {
                Assert-Equal "$($case.Name)_SELECT" (Get-LineValue -Output $output -Key 'SELECT_PRIVILEGE') $case.Select
                Assert-Equal "$($case.Name)_INSERT" (Get-LineValue -Output $output -Key 'INSERT_PRIVILEGE') $case.Insert
                Assert-Equal "$($case.Name)_TRUNCATE" (Get-LineValue -Output $output -Key 'TRUNCATE_PRIVILEGE') $case.Truncate
                Assert-Equal "$($case.Name)_SPATIAL_SELECT" (Get-LineValue -Output $output -Key 'SPATIAL_SELECT_PRIVILEGE') $case.Spatial
                Assert-Equal "$($case.Name)_STATS_SELECT" (Get-LineValue -Output $output -Key 'STATS_SELECT_PRIVILEGE') $case.Stats
            }
        }
        else {
            if ($code -eq 0) {
                $script:failures++
                Add-Line "CHECK $($case.Name)_DENIED=FAIL expected connection refusal but EXIT=0"
            }
            else {
                Add-Line "CHECK $($case.Name)_DENIED=PASS expected connection refusal EXIT=$code"
            }
            Assert-Equal "$($case.Name)_RESULT" (Get-LineValue -Output $output -Key 'RESULT') 'FAIL'
        }
    }

    Add-Line "SUMMARY=failures=$failures"
}
finally {
    [System.IO.File]::WriteAllLines($artifactPath, $lines, (New-Object System.Text.UTF8Encoding($false)))
}

if ($failures -gt 0) {
    throw "Application connectivity verification failed with $failures check(s). See $artifactPath"
}

Write-Host "APPLICATION_CONNECTIVITY_OK $artifactPath (failures=0)"
