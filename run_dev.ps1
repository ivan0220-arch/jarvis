# run_dev.ps1
# J.A.R.V.I.S Web Dashboard — dev-режим (автоперезагрузка при изменении кода)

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

# Local HTTP development only
$env:JARVIS_COOKIE_SECURE = "0"

Write-Host "Starting dev server with --reload (http://127.0.0.1:8000)" -ForegroundColor Cyan
uvicorn jarvis.gateway.api.server:app --reload --host 127.0.0.1 --port 8000