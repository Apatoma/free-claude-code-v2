param(
    [string]$ServerHost = "127.0.0.1",
    [int]$Port = 8082,
    [string]$AuthToken = "freecc",
    [switch]$NoClaude,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ClaudeArgs
)

$ErrorActionPreference = "Stop"

function Test-ServerHealthy {
    param(
        [string]$HealthUrl,
        [int]$TimeoutSeconds = 30
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $res = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 3
            if ($res.StatusCode -eq 200) {
                return $true
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }

    return $false
}

function Ensure-ServerRunning {
    param(
        [string]$ServerHost,
        [int]$ServerPort
    )

    $healthUrl = "http://$ServerHost`:$ServerPort/health"
    if (Test-ServerHealthy -HealthUrl $healthUrl -TimeoutSeconds 2) {
        Write-Host "Proxy ya estaba activo en $healthUrl"
        return
    }

    $repoRoot = Split-Path -Parent $PSScriptRoot
    $command = "Set-Location '$repoRoot'; uv run uvicorn server:app --host $ServerHost --port $ServerPort --timeout-graceful-shutdown 5"

    Start-Process powershell -WindowStyle Hidden -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        $command
    ) | Out-Null

    if (-not (Test-ServerHealthy -HealthUrl $healthUrl -TimeoutSeconds 30)) {
        throw "No se pudo iniciar el proxy en $healthUrl"
    }

    Write-Host "Proxy iniciado correctamente en $healthUrl"
}

function Start-Claude {
    param(
        [string]$ServerHost,
        [int]$ServerPort,
        [string]$Token,
        [string[]]$Args
    )

    $baseUrl = "http://$ServerHost`:$ServerPort"
    $env:ANTHROPIC_BASE_URL = $baseUrl
    $env:ANTHROPIC_AUTH_TOKEN = $Token

    Write-Host "ANTHROPIC_BASE_URL=$baseUrl"
    Write-Host "ANTHROPIC_AUTH_TOKEN configurado"

    $claudeCmd = Get-Command claude -ErrorAction SilentlyContinue
    if (-not $claudeCmd) {
        throw "No se encontro el comando 'claude' en PATH"
    }

    if ($Args -and $Args.Count -gt 0) {
        & claude @Args
    } else {
        & claude
    }
}

Ensure-ServerRunning -ServerHost $ServerHost -ServerPort $Port

if ($NoClaude) {
    Write-Host "Modo prueba completado (NoClaude)."
    exit 0
}

Start-Claude -ServerHost $ServerHost -ServerPort $Port -Token $AuthToken -Args $ClaudeArgs
