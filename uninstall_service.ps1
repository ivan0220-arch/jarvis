# uninstall_service.ps1
# Удаляет службу JarvisWeb. Запускать от Администратора.

$ServiceName = "JarvisWeb"
$NssmPath = "C:\nssm\win64\nssm.exe"

if (-not (Test-Path $NssmPath)) {
    Write-Host "NSSM not found at $NssmPath" -ForegroundColor Red
    exit 1
}

Write-Host "Stopping and removing service '$ServiceName'..." -ForegroundColor Yellow
& $NssmPath stop $ServiceName
& $NssmPath remove $ServiceName confirm

Write-Host "Service removed." -ForegroundColor Green