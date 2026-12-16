# install_service.ps1
# Устанавливает J.A.R.V.I.S Web Server как системную службу Windows (NSSM).
# Требует: NSSM (https://nssm.cc/download) — распаковать, например, в C:\nssm
# Запускать от Администратора:
#   powershell -ExecutionPolicy Bypass -File .\install_service.ps1

$ErrorActionPreference = "Stop"

# --- Настройки ---
$ServiceName = "JarvisWeb"
$NssmPath = "C:\nssm\win64\nssm.exe"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $NssmPath)) {
    Write-Host "NSSM not found at $NssmPath" -ForegroundColor Red
    Write-Host "Download from https://nssm.cc/download and extract to C:\nssm" -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $PythonExe)) {
    Write-Host "Python not found at $PythonExe" -ForegroundColor Red
    Write-Host "Expected virtualenv in .venv" -ForegroundColor Yellow
    exit 1
}

Write-Host "Installing service '$ServiceName'..." -ForegroundColor Cyan

& $NssmPath install $ServiceName $PythonExe "-m jarvis.gateway.api.server"
& $NssmPath set $ServiceName AppDirectory $ProjectRoot
& $NssmPath set $ServiceName DisplayName "J.A.R.V.I.S Web Dashboard"
& $NssmPath set $ServiceName Description "JARVIS FastAPI dashboard (auto-start)"
& $NssmPath set $ServiceName Start SERVICE_AUTO_START

# Логи NSSM
$logDir = Join-Path $ProjectRoot "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
& $NssmPath set $ServiceName AppStdout (Join-Path $logDir "service_stdout.log")
& $NssmPath set $ServiceName AppStderr (Join-Path $logDir "service_stderr.log")
& $NssmPath set $ServiceName AppRotateFiles 1
& $NssmPath set $ServiceName AppRotateBytes 5242880

Write-Host "Service installed. Starting..." -ForegroundColor Cyan
& $NssmPath start $ServiceName

Write-Host ""
Write-Host "Done. Useful commands:" -ForegroundColor Green
Write-Host "  nssm start $ServiceName"
Write-Host "  nssm stop $ServiceName"
Write-Host "  nssm restart $ServiceName"
Write-Host "  nssm edit $ServiceName    (GUI для редактирования)"
Write-Host "  nssm remove $ServiceName confirm"