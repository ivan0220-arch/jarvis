# run_server.ps1
# J.A.R.V.I.S Web Dashboard — автоперезапуск при падении
# Запуск: правой кнопкой -> "Выполнить с помощью PowerShell" или:
#   powershell -ExecutionPolicy Bypass -File .\run_server.ps1

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$envFile = Join-Path $ProjectRoot ".env"
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([^#][^=]+)=(.+)$') {
            $name = $matches[1].Trim()
            $value = $matches[2].Trim()
            [System.Environment]::SetEnvironmentVariable($name, $value, "Process")
        }
    }
    Write-Host "[env] .env loaded" -ForegroundColor DarkGray
}

$logDir = Join-Path $ProjectRoot "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$logFile = Join-Path $logDir "server_autorestart.log"

function Write-Log {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "$ts | $Message"
    Write-Host $line
    Add-Content -Path $logFile -Value $line -Encoding UTF8
}

Write-Log "=== J.A.R.V.I.S Web Server auto-restart loop ==="

$retryDelay = 3
$maxConsecutiveFailures = 10
$failures = 0

while ($true) {
    Write-Log "Starting server..."
    $startTime = Get-Date

    try {
        python -m jarvis.gateway.api.server
    } catch {
        Write-Log "Exception: $_"
    }

    $exitCode = $LASTEXITCODE
    $uptime = (Get-Date) - $startTime
    Write-Log "Server exited (code=$exitCode, uptime=$($uptime.TotalSeconds.ToString('F1'))s)"

    if ($uptime.TotalSeconds -ge 60) {
        $failures = 0
    } else {
        $failures++
    }

    if ($failures -ge $maxConsecutiveFailures) {
        Write-Log "Too many consecutive failures ($failures). Sleeping 60s..."
        Start-Sleep -Seconds 60
        $failures = 0
    } else {
        Write-Log "Restarting in $retryDelay seconds..."
        Start-Sleep -Seconds $retryDelay
    }
}