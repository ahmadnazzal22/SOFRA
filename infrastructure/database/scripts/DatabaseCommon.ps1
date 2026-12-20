# Shared helpers for SOFRA database infrastructure scripts.
# No secret value is ever written to stdout or to a saved command.
$ErrorActionPreference = 'Stop'

# Docker Compose 5 can open an interactive menu when stdout is attached. These
# scripts are non-interactive; disable it so `up -d` and `restart` always return.
if (-not $env:COMPOSE_MENU) { $env:COMPOSE_MENU = 'false' }

$script:DatabaseRoot = Split-Path -Parent $PSScriptRoot
# C:\dev\SOFRA\infrastructure\database -> C:\dev\SOFRA
$script:RepoRoot = Split-Path -Parent (Split-Path -Parent $script:DatabaseRoot)
$script:SecretDir = Join-Path $script:DatabaseRoot 'secrets'
$script:ComposeFile = Join-Path $script:DatabaseRoot 'docker-compose.yml'

function Get-Secret {
    param([Parameter(Mandatory)][string]$Name)
    $path = Join-Path $script:SecretDir "$Name.txt"
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Secret '$Name' is missing. Run scripts/New-DatabaseSecrets.ps1 first."
    }
    return (Get-Content -LiteralPath $path -Raw).Trim()
}

function Get-DockerCommand {
    $cmd = Get-Command docker -ErrorAction SilentlyContinue
    if ($cmd) {
        $dockerPath = $cmd.Source
    }
    else {
        $known = @(
            'C:\Program Files\Rancher Desktop\resources\resources\win32\bin\docker.exe',
            'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
        )
        $dockerPath = $known | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (-not $dockerPath) {
            throw 'docker CLI not found. Start Rancher Desktop and retry.'
        }
    }

    # The Rancher Desktop CLI directory contains docker-credential-wincred.exe.
    # Child processes need it on PATH or image pulls fail during `docker build`.
    $dockerDir = Split-Path -Parent $dockerPath
    if (($env:PATH -split ';') -notcontains $dockerDir) {
        $env:PATH = "$dockerDir;$env:PATH"
    }
    return $dockerPath
}

function Invoke-Compose {
    param([Parameter(ValueFromRemainingArguments)][string[]]$ComposeArgs)
    $docker = Get-DockerCommand
    & $docker compose --file $script:ComposeFile @ComposeArgs
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($ComposeArgs -join ' ') failed ($LASTEXITCODE)." }
}

function Invoke-DatabaseSql {
    param(
        [Parameter(Mandatory)][string]$Database,
        [Parameter(Mandatory)][string]$Sql,
        [string]$User = 'sofra_admin'
    )
    # Local socket authentication inside the container; no password in argv.
    $args = @('exec', '-T', 'db', 'psql', '-v', 'ON_ERROR_STOP=1', '-X', '-q', '-A', '-t',
              '-U', $User, '-d', $Database, '-c', $Sql)
    $docker = Get-DockerCommand
    $output = & $docker compose --file $script:ComposeFile @args
    if ($LASTEXITCODE -ne 0) { throw "SQL failed in '$Database'." }
    if ($null -eq $output) { return '' }
    return (($output | ForEach-Object { "$_" }) -join "`n").Trim()
}

function Get-DatabaseUrl {
    param(
        [Parameter(Mandatory)][ValidateSet('sofra_dev', 'sofra_test', 'postgres')][string]$Database,
        [Parameter(Mandatory)][ValidateSet('sofra_app_dev', 'sofra_app_test', 'sofra_migrations', 'sofra_monitor', 'sofra_admin')][string]$Role,
        [string]$Driver = 'postgresql+psycopg'
    )
    $secretMap = @{
        sofra_app_dev = 'sofra_app_dev_password'
        sofra_app_test = 'sofra_app_test_password'
        sofra_migrations = 'sofra_migrations_password'
        sofra_monitor = 'sofra_monitor_password'
        sofra_admin = 'sofra_admin_password'
    }
    $password = Get-Secret $secretMap[$Role]
    return "$Driver`://$Role`:$password@127.0.0.1:55620/$Database"
}

function Set-BackendEnvironment {
    # Backend tests route writes exclusively through TEST_DATABASE_URL. Keep
    # DATABASE_URL pointing at the isolated dev database so the infrastructure
    # health suite can assert that the two targets really are distinct.
    param([Parameter(Mandatory)][ValidateSet('sofra_dev', 'sofra_test')][string]$Target)
    $env:DATABASE_URL = Get-DatabaseUrl -Database sofra_dev -Role sofra_app_dev
    $env:TEST_DATABASE_URL = Get-DatabaseUrl -Database sofra_test -Role sofra_app_test
    $env:MIGRATION_DATABASE_URL = Get-DatabaseUrl -Database sofra_test -Role sofra_migrations
    $env:ADMIN_DATABASE_URL = Get-DatabaseUrl -Database postgres -Role sofra_admin
    $env:ADMIN_TEST_DATABASE_URL = Get-DatabaseUrl -Database sofra_test -Role sofra_admin
    $env:SOFRA_TEST_DATABASE_NAME = $Target
}

function Get-BackupDirectory {
    $configured = $env:SOFRA_BACKUP_DIR
    if (-not $configured) {
        $envFile = Join-Path $script:DatabaseRoot '.env'
        if (Test-Path -LiteralPath $envFile) {
            $line = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^\s*SOFRA_BACKUP_DIR\s*=' } | Select-Object -First 1
            if ($line) { $configured = ($line -split '=', 2)[1].Trim() }
        }
    }
    if (-not $configured) { $configured = 'C:\Users\ahmad\.sofra\database\backups' }
    if (-not (Test-Path -LiteralPath $configured)) {
        New-Item -ItemType Directory -Path $configured -Force | Out-Null
    }
    return $configured
}

function Wait-DatabaseHealthy {
    param([int]$TimeoutSeconds = 240)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $state = (& (Get-DockerCommand) compose --file $script:ComposeFile ps -q db 2>$null)
        if ($LASTEXITCODE -eq 0 -and $state) {
            $health = (& (Get-DockerCommand) inspect --format '{{.State.Health.Status}}' $state 2>$null).Trim()
            if ($health -eq 'healthy') { return }
        }
        Start-Sleep -Seconds 3
    }
    throw 'Database container did not become healthy before timeout.'
}
